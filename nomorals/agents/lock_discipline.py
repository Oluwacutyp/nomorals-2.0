"""Lock-discipline ratchet: acquire/release pairing nobody checks.

A lock acquired and never released deadlocks every later waiter; a
release that only runs on the happy path leaks the lock on the first
exception; ``acquire(blocking=False)`` whose result is discarded
proceeds *without* the lock while reading like it holds it; acquiring
a non-reentrant ``Lock`` twice in one function deadlocks on itself;
and releasing a lock nobody acquired raises (``Lock`` /
``BoundedSemaphore``) or silently inflates the count (``Semaphore``).

This organ statically finds those sites for locks it can *prove* are
locks -- constructed in the same file from ``threading`` / ``asyncio``
/ ``multiprocessing`` / ``_thread`` constructors, including
``self._lock = threading.Lock()`` in ``__init__`` paired across
methods of the same file.  ``with lock:`` / ``async with lock:``,
acquire with release in ``finally``, checked non-blocking acquires,
reentrant double-acquire, and cross-method acquire/release pairs are
counted in the denominator, never flagged.  Acquire/release on a
receiver that merely *looks* like a lock is counted unknown, never
guessed; shadowed constructor roots are counted, never trusted.

Pure stdlib over path -> text mappings.  No wiring, no census.
"""

from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = [
    "scan_lock_discipline",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

_MODULES = {"threading", "asyncio", "multiprocessing", "_thread"}
_CONSTRUCTORS = {
    "Lock": "lock",
    "RLock": "rlock",
    "Semaphore": "semaphore",
    "BoundedSemaphore": "bounded_semaphore",
    "allocate_lock": "lock",
}
_NONREENTRANT = {"lock"}
_HINTS = ("lock", "mutex", "semaphore", "sem")


def _is_test(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _File:
    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.module_alias: dict[str, str] = {}  # local name -> real module
        self.ctor_alias: dict[str, str] = {}  # local name -> lock kind
        self.shadowed: set[str] = set()
        self.locks: dict[str, str] = {}  # receiver dotted -> kind
        self._imports()
        self._constructions()

    def _imports(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    root = a.name.split(".")[0]
                    if root in _MODULES:
                        self.module_alias[a.asname or root] = root
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in _MODULES:
                    for a in node.names:
                        if a.name in _CONSTRUCTORS:
                            self.ctor_alias[a.asname or a.name] = _CONSTRUCTORS[a.name]
        # A module-level rebinding of an imported root shadows it.
        for node in self.tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and (
                        t.id in self.module_alias or t.id in self.ctor_alias
                    ):
                        self.shadowed.add(t.id)

    def _ctor_kind(self, call: ast.Call) -> str | None:
        func = call.func
        if isinstance(func, ast.Name):
            if func.id in self.shadowed:
                return None
            return self.ctor_alias.get(func.id)
        dotted = _dotted(func)
        if not dotted:
            return None
        parts = dotted.split(".")
        if len(parts) >= 2 and parts[-1] in _CONSTRUCTORS:
            root = self.module_alias.get(parts[0])
            if root and parts[0] not in self.shadowed:
                return _CONSTRUCTORS[parts[-1]]
        return None

    def _constructions(self) -> None:
        for node in ast.walk(self.tree):
            value = None
            targets: list[ast.AST] = []
            if isinstance(node, ast.Assign):
                value, targets = node.value, list(node.targets)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                value, targets = node.value, [node.target]
            if isinstance(value, ast.Call):
                kind = self._ctor_kind(value)
                if kind:
                    for t in targets:
                        name = _dotted(t)
                        if name:
                            self.locks[name] = kind


def _functions(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    out: list[tuple[str, ast.AST]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((f"{prefix}{child.name}", child))
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    out.append(("<module>", tree))
    return out


def _own_nodes(func: ast.AST) -> list[ast.AST]:
    """Nodes belonging to func itself, not nested functions/classes."""
    out: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def _parents(func: ast.AST) -> dict[int, ast.AST]:
    out: dict[int, ast.AST] = {}
    for node in ast.walk(func):
        for child in ast.iter_child_nodes(node):
            out[id(child)] = node
    return out


def _in_finally(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    cur = node
    while id(cur) in parents:
        parent = parents[id(cur)]
        if isinstance(parent, ast.Try) and any(
            cur is stmt or _contains(stmt, cur) for stmt in parent.finalbody
        ):
            return True
        cur = parent
    return False


def _contains(root: ast.AST, target: ast.AST) -> bool:
    return any(n is target for n in ast.walk(root))


def _conditional(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    cur = node
    while id(cur) in parents:
        parent = parents[id(cur)]
        if isinstance(parent, (ast.If, ast.IfExp, ast.While, ast.For, ast.AsyncFor)):
            # In the test/iter expression itself is not conditional.
            test = getattr(parent, "test", None) or getattr(parent, "iter", None)
            if test is None or not _contains(test, node):
                return True
        cur = parent
    return False


def _nonblocking(call: ast.Call) -> bool | None:
    """True non-blocking, False blocking, None unprovable."""
    for kw in call.keywords:
        if kw.arg is None:
            return None
        if kw.arg == "blocking":
            if isinstance(kw.value, ast.Constant):
                return not bool(kw.value.value)
            return None
        if kw.arg == "timeout":
            if isinstance(kw.value, ast.Constant):
                return kw.value.value is not None
            return None
    if call.args:
        first = call.args[0]
        if isinstance(first, ast.Constant):
            return not bool(first.value)
        return None
    return False


def scan_lock_discipline(
    sources: Any,
    *,
    exclusions: Any = (),
    include_tests: bool = False,
) -> dict[str, Any]:
    if not isinstance(sources, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in sources.items()
    ):
        return {"verdict": "bad_input", "field": "sources", "sites": []}
    if not isinstance(exclusions, (list, tuple)) or not all(
        isinstance(e, str) for e in exclusions
    ):
        return {"verdict": "bad_input", "field": "exclusions", "sites": []}
    if not sources:
        return {"verdict": "no_sources", "sites": [], "denominator": 0}

    sites: list[dict[str, Any]] = []
    counts = {
        "with_lock": 0,
        "finally_release": 0,
        "checked_nonblocking": 0,
        "cross_method_pair": 0,
        "reentrant_double": 0,
        "unknown_receiver": 0,
        "shadowed": 0,
        "excluded_files": 0,
        "test_files_exempt": 0,
        "lock_constructions": 0,
    }
    used_exclusions: set[str] = set()
    parse_errors: list[str] = []
    scanned = 0

    for path in sorted(sources):
        if any(fnmatch.fnmatch(path, pat) for pat in exclusions):
            counts["excluded_files"] += 1
            used_exclusions.update(
                pat for pat in exclusions if fnmatch.fnmatch(path, pat)
            )
            continue
        if _is_test(path) and not include_tests:
            counts["test_files_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_errors.append(path)
            continue
        scanned += 1
        info = _File(tree)
        counts["lock_constructions"] += len(info.locks)
        counts["shadowed"] += len(info.shadowed)

        # File-level acquire/release receivers for cross-method pairing.
        file_acquire: set[str] = set()
        file_release: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                recv = _dotted(node.func.value)
                if recv in info.locks:
                    if node.func.attr == "acquire":
                        file_acquire.add(recv)
                    elif node.func.attr == "release":
                        file_release.add(recv)

        ordinals: dict[tuple[str, str, str], int] = {}

        def add(qual: str, kind: str, recv: str, detail: str, line: int) -> None:
            key = (qual, kind, recv)
            ordinals[key] = ordinals.get(key, 0) + 1
            sites.append(
                {
                    "id": f"{path}:{qual}:{kind}:{recv}#{ordinals[key]}",
                    "path": path,
                    "qualname": qual,
                    "kind": kind,
                    "receiver": recv,
                    "detail": detail,
                    "line": line,
                }
            )

        for qual, func in _functions(tree):
            nodes = _own_nodes(func)
            parents = _parents(func)
            read_names = {
                n.id
                for n in nodes
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
            }
            events: list[tuple[int, str, str, ast.Call]] = []  # line, op, recv, call
            for node in nodes:
                if isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        recv = _dotted(item.context_expr)
                        if recv in info.locks:
                            counts["with_lock"] += 1
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    op = node.func.attr
                    if op not in ("acquire", "release"):
                        continue
                    recv = _dotted(node.func.value)
                    if recv is None:
                        continue
                    if recv not in info.locks:
                        if any(h in recv.lower() for h in _HINTS):
                            counts["unknown_receiver"] += 1
                        continue
                    events.append((node.lineno, op, recv, node))
            events.sort(key=lambda e: e[0])
            acquires = [e for e in events if e[1] == "acquire"]
            releases = [e for e in events if e[1] == "release"]

            for line, _op, recv, call in acquires:
                kind = info.locks[recv]
                nb = _nonblocking(call)
                parent = parents.get(id(call))
                discarded = isinstance(parent, ast.Expr)
                assigned_unread = False
                if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
                    t = parent.targets[0]
                    if isinstance(t, ast.Name) and t.id not in read_names:
                        assigned_unread = True
                    if isinstance(t, ast.Name) and t.id == "_":
                        assigned_unread = True
                if nb is True:
                    if discarded or assigned_unread:
                        add(
                            qual,
                            "ignored_nonblocking_acquire",
                            recv,
                            f"{kind} acquire may fail; result discarded, "
                            "code proceeds without the lock",
                            line,
                        )
                    else:
                        counts["checked_nonblocking"] += 1
                same_releases = [r for r in releases if r[2] == recv]
                if not same_releases:
                    if recv in file_release:
                        counts["cross_method_pair"] += 1
                    else:
                        add(
                            qual,
                            "acquire_without_release",
                            recv,
                            f"{kind} acquired, no release in function or file",
                            line,
                        )
                elif any(_in_finally(r[3], parents) for r in same_releases):
                    counts["finally_release"] += 1
                elif all(_conditional(r[3], parents) for r in same_releases):
                    add(
                        qual,
                        "conditional_release",
                        recv,
                        f"{kind} release only on a conditional path",
                        line,
                    )
                else:
                    add(
                        qual,
                        "release_not_in_finally",
                        recv,
                        f"{kind} release on happy path only; exception leaks lock",
                        line,
                    )

            balance: dict[str, int] = {}
            for line, op, recv, _call in events:
                kind = info.locks[recv]
                if op == "acquire":
                    if balance.get(recv, 0) >= 1:
                        if kind in _NONREENTRANT:
                            add(
                                qual,
                                "double_acquire_nonreentrant",
                                recv,
                                f"{kind} acquired twice without release; self-deadlock",
                                line,
                            )
                        else:
                            counts["reentrant_double"] += 1
                    balance[recv] = balance.get(recv, 0) + 1
                else:
                    if balance.get(recv, 0) == 0:
                        if recv in file_acquire and not any(
                            a[2] == recv for a in acquires
                        ):
                            counts["cross_method_pair"] += 1
                        elif not any(a[2] == recv for a in acquires):
                            add(
                                qual,
                                "release_without_acquire",
                                recv,
                                f"{kind} released with no acquire in function or file",
                                line,
                            )
                    balance[recv] = max(0, balance.get(recv, 0) - 1)

    denominator = (
        counts["with_lock"]
        + counts["finally_release"]
        + counts["checked_nonblocking"]
        + counts["cross_method_pair"]
        + counts["reentrant_double"]
        + len(sites)
    )
    result: dict[str, Any] = {
        "sites": sites,
        "counts": counts,
        "denominator": denominator,
        "unused_exclusions": [e for e in exclusions if e not in used_exclusions],
        "parse_errors": parse_errors,
    }
    if parse_errors:
        result["verdict"] = "unknown"
    elif scanned == 0:
        result["verdict"] = "unknown"
        result["reason"] = "all sources excluded or exempt"
    elif denominator == 0 and counts["lock_constructions"] == 0:
        result["verdict"] = "no_lock_sites"
    elif sites:
        result["verdict"] = "lock_discipline_found"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(scan: dict[str, Any], *, exclusions: Any = (), recorded_at: float) -> dict[str, Any]:
    return {
        "sites": sorted(s["id"] for s in scan.get("sites", [])),
        "exclusions": list(exclusions),
        "recorded_at": recorded_at,
    }


def check_ratchet(
    scan: dict[str, Any],
    baseline: Any,
    *,
    now_s: float,
    max_age_s: float = 30 * 24 * 3600,
) -> dict[str, Any]:
    if not isinstance(baseline, dict) or not isinstance(baseline.get("sites"), list):
        return {"verdict": "bad_input", "field": "baseline"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown", "reason": "scan cannot ratchet"}
    recorded = baseline.get("recorded_at")
    if not isinstance(recorded, (int, float)) or isinstance(recorded, bool):
        return {"verdict": "bad_input", "field": "baseline.recorded_at"}
    if recorded > now_s or now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline", "recorded_at": recorded}
    base_excl = set(baseline.get("exclusions", []))
    # Exclusion widening is judged in validate_baseline_transition; here a
    # scan that excluded files the baseline did not is unknown, not clean.
    if scan.get("counts", {}).get("excluded_files", 0) and not base_excl:
        return {"verdict": "unknown", "reason": "exclusions not in baseline"}
    known = set(baseline["sites"])
    new = [s for s in scan.get("sites", []) if s["id"] not in known]
    if new:
        return {"verdict": "regression", "new_sites": new}
    return {"verdict": "pass", "sites": len(scan.get("sites", []))}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"verdict": "bad_input", "field": "baseline"}
    old_sites, new_sites = set(old.get("sites", [])), set(new.get("sites", []))
    blessed = sorted(new_sites - old_sites)
    if blessed:
        return {"verdict": "regression", "reason": "blessing new sites", "sites": blessed}
    widened = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if widened:
        return {"verdict": "regression", "reason": "exclusion widening", "exclusions": widened}
    return {"verdict": "pass"}
