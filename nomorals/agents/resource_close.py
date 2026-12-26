"""Resource-close ratchet: handle fate nobody checks.

A file, socket, database connection, archive or child process that is
opened and never closed leaks a descriptor until garbage collection
happens to run -- and on CPython refcounting usually hides it, right
up to the long-lived process that exhausts its descriptor table, the
Windows delete that fails because the handle is still open, or the
child that stays a zombie because nobody waited.  A ``close()`` that
only runs on the happy path leaks on the first exception; a chained
``open(p).read()`` makes the handle unreachable the moment the
expression ends; reassigning the name orphans the first handle.

Ruff's SIM115 (in the selected SIM family) nudges builtin ``open()``
toward ``with``, but it proves nothing about fate: it cannot see
sockets, sqlite connections, archives, ``Popen`` children, a close
that is conditional, or a handle overwritten before closing, and it
flags a finally-closed handle the same as a leaked one.  This organ
statically finds close-pairing breaks for resources it can *prove*
are resources -- constructed in the same file from known stdlib
constructors (builtin/``io`` open, ``socket``, ``sqlite3``,
``subprocess.Popen``, ``tempfile``, ``zipfile``/``tarfile``/``gzip``/
``bz2``/``lzma``, ``mmap``, ``os.fdopen``, ``urllib.request.urlopen``,
``Path(...).open()``) -- and ratchets them by identity.

Counted in the denominator, never flagged: ``with``/``async with``,
close (or ``wait``/``communicate`` for a child) in ``finally``,
returned / stored-on-attribute / handed-to-a-call ownership transfer,
and cross-method close of ``self._x``.  A ``close()`` on a receiver
that merely *looks* like a handle is counted unknown, never guessed;
a shadowed ``open`` is counted, never trusted.

Pure stdlib over path -> text mappings.  No wiring, no census.
"""

from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = [
    "scan_resource_close",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

# (module, attribute) -> resource kind
_CONSTRUCTORS = {
    ("io", "open"): "file",
    ("os", "fdopen"): "file",
    ("socket", "socket"): "socket",
    ("socket", "create_connection"): "socket",
    ("socket", "socketpair"): "socket",
    ("sqlite3", "connect"): "db",
    ("subprocess", "Popen"): "process",
    ("tempfile", "NamedTemporaryFile"): "file",
    ("tempfile", "TemporaryFile"): "file",
    ("tempfile", "SpooledTemporaryFile"): "file",
    ("zipfile", "ZipFile"): "archive",
    ("tarfile", "open"): "archive",
    ("gzip", "open"): "archive",
    ("bz2", "open"): "archive",
    ("lzma", "open"): "archive",
    ("mmap", "mmap"): "mmap",
    ("urllib.request", "urlopen"): "response",
    ("urllib", "urlopen"): "response",
}
_MODULES = {m for m, _ in _CONSTRUCTORS} | {"pathlib", "contextlib"}
_CLOSE_OPS = {"close"}
_PROCESS_OPS = {"wait", "communicate"}
_HINTS = ("conn", "cursor", "sock", "handle", "file", "stream", "proc", "db")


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
        self.module_alias: dict[str, str] = {}
        self.ctor_alias: dict[str, str] = {}  # local name -> kind
        self.path_alias: set[str] = set()  # local names for pathlib.Path
        self.shadowed: set[str] = set()
        self._imports()

    def _imports(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in _MODULES or a.name.split(".")[0] in _MODULES:
                        self.module_alias[a.asname or a.name.split(".")[0]] = a.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                for a in node.names:
                    kind = _CONSTRUCTORS.get((node.module, a.name))
                    if kind:
                        self.ctor_alias[a.asname or a.name] = kind
                    if node.module == "pathlib" and a.name == "Path":
                        self.path_alias.add(a.asname or a.name)
                    if node.module == "urllib" and a.name == "request":
                        self.module_alias[a.asname or a.name] = "urllib.request"
        for node in self.tree.body:
            targets: list[ast.AST] = []
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = list(node.targets) if isinstance(node, ast.Assign) else [node.target]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                targets = [ast.Name(id=node.name)]
            for t in targets:
                if isinstance(t, ast.Name) and (
                    t.id == "open"
                    or t.id in self.module_alias
                    or t.id in self.ctor_alias
                    or t.id in self.path_alias
                ):
                    self.shadowed.add(t.id)

    def ctor_kind(self, call: ast.Call) -> str | None:
        func = call.func
        # Path(...).open() / pathlib.Path(...).open()
        if isinstance(func, ast.Attribute) and func.attr == "open":
            inner = func.value
            if isinstance(inner, ast.Call):
                name = _dotted(inner.func)
                if name:
                    root = name.split(".")[0]
                    if name in self.path_alias or (
                        name.endswith(".Path")
                        and self.module_alias.get(root) == "pathlib"
                        and root not in self.shadowed
                    ):
                        return "file"
        if isinstance(func, ast.Name):
            if func.id in self.shadowed:
                return None
            if func.id == "open":
                return "file"
            return self.ctor_alias.get(func.id)
        dotted = _dotted(func)
        if not dotted:
            return None
        parts = dotted.split(".")
        root = parts[0]
        if root in self.shadowed:
            return None
        module = self.module_alias.get(root)
        if not module:
            return None
        # module may be 'urllib' with attr path 'request.urlopen'
        for cut in range(len(parts) - 1, 0, -1):
            cand_module = module + ("." + ".".join(parts[1:cut]) if cut > 1 else "")
            kind = _CONSTRUCTORS.get((cand_module, parts[-1]))
            if kind and cut == len(parts) - 1:
                return kind
        return None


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


def _contains(root: ast.AST, target: ast.AST) -> bool:
    return any(n is target for n in ast.walk(root))


def _in_finally(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    cur = node
    while id(cur) in parents:
        parent = parents[id(cur)]
        if isinstance(parent, ast.Try) and any(
            _contains(stmt, cur) for stmt in parent.finalbody
        ):
            return True
        cur = parent
    return False


def _conditional(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    cur = node
    while id(cur) in parents:
        parent = parents[id(cur)]
        if isinstance(parent, (ast.If, ast.IfExp, ast.While, ast.For, ast.AsyncFor)):
            test = getattr(parent, "test", None) or getattr(parent, "iter", None)
            if test is None or not _contains(test, node):
                return True
        cur = parent
    return False


def _bare_names(node: ast.AST) -> set[str]:
    """Names passed as values, not merely used as a method receiver.

    ``return fh.read()`` uses fh; ``return fh`` / ``sink(fh)`` /
    ``return (fh, x)`` transfer it.
    """
    out: set[str] = set()
    stack: list[ast.AST] = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            if isinstance(n.value, (ast.Call, ast.Subscript)):
                stack.append(n.value)
        elif isinstance(n, ast.Call):
            stack.extend(n.args)
            stack.extend(k.value for k in n.keywords)
            if isinstance(n.func, ast.Attribute) and isinstance(
                n.func.value, (ast.Call, ast.Subscript)
            ):
                stack.append(n.func.value)
        else:
            stack.extend(ast.iter_child_nodes(n))
    return out


def scan_resource_close(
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
        "with_resource": 0,
        "finally_close": 0,
        "returned": 0,
        "stored_attribute": 0,
        "cross_method_close": 0,
        "handed_off": 0,
        "unknown_receiver": 0,
        "shadowed": 0,
        "excluded_files": 0,
        "test_files_exempt": 0,
        "constructions": 0,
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
        counts["shadowed"] += len(info.shadowed)

        # File-level close receivers for cross-method pairing (self._x).
        file_closed: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in _CLOSE_OPS | _PROCESS_OPS:
                    recv = _dotted(node.func.value)
                    if recv:
                        file_closed.add(recv)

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
            # A parameter named open shadows the builtin in this function.
            params: set[str] = set()
            if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = func.args
                params = {
                    a.arg
                    for a in args.posonlyargs + args.args + args.kwonlyargs
                }
                if args.vararg:
                    params.add(args.vararg.arg)
                if args.kwarg:
                    params.add(args.kwarg.arg)

            # Unknown close receivers: hint-named, never proven.
            proven_names: set[str] = set()
            constructions: list[tuple[ast.Call, str]] = []
            for node in nodes:
                if isinstance(node, ast.Call):
                    kind = info.ctor_kind(node)
                    if kind and not (
                        isinstance(node.func, ast.Name)
                        and node.func.id == "open"
                        and "open" in params
                    ):
                        constructions.append((node, kind))
            counts["constructions"] += len(constructions)

            # Assignment target per construction + reassignments per name.
            assign_target: dict[int, str | None] = {}
            name_assign_lines: dict[str, list[int]] = {}
            for call, _kind in constructions:
                cur: ast.AST = call
                target: str | None = None
                while id(cur) in parents:
                    parent = parents[id(cur)]
                    if isinstance(parent, (ast.Assign, ast.AnnAssign)):
                        tgts = (
                            list(parent.targets)
                            if isinstance(parent, ast.Assign)
                            else [parent.target]
                        )
                        if len(tgts) == 1:
                            target = _dotted(tgts[0])
                        break
                    if isinstance(parent, (ast.With, ast.AsyncWith, ast.Return)):
                        break
                    cur = parent
                assign_target[id(call)] = target
                if target and "." not in target:
                    name_assign_lines.setdefault(target, []).append(call.lineno)
                    proven_names.add(target)

            for node in nodes:
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in _CLOSE_OPS:
                        recv = _dotted(node.func.value)
                        if (
                            recv
                            and recv not in proven_names
                            and not recv.startswith("self.")
                            and any(h in recv.lower() for h in _HINTS)
                        ):
                            counts["unknown_receiver"] += 1

            for call, kind in constructions:
                ops = _PROCESS_OPS if kind == "process" else _CLOSE_OPS
                parent = parents.get(id(call))
                # with / async with, possibly via closing(...)
                in_with = False
                cur: ast.AST = call
                while id(cur) in parents:
                    p = parents[id(cur)]
                    if isinstance(p, (ast.With, ast.AsyncWith)):
                        if any(_contains(item.context_expr, call) for item in p.items):
                            in_with = True
                        break
                    if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        break
                    cur = p
                if in_with:
                    counts["with_resource"] += 1
                    continue
                # Chained immediate use: open(p).read(), connect(db).cursor()
                if isinstance(parent, ast.Attribute) and isinstance(
                    parents.get(id(parent)), ast.Call
                ):
                    add(
                        qual,
                        "chained_unclosed",
                        kind,
                        f"{kind} handle unreachable after chained "
                        f".{parent.attr}() call; never closed",
                        call.lineno,
                    )
                    continue
                if isinstance(parent, ast.Expr):
                    add(
                        qual,
                        "discarded_resource",
                        kind,
                        f"{kind} constructed and discarded; never closed",
                        call.lineno,
                    )
                    continue
                if isinstance(parent, ast.Return) or isinstance(
                    parents.get(id(parent)) if parent else None, ast.Return
                ):
                    counts["returned"] += 1
                    continue
                target = assign_target.get(id(call))
                if target is None:
                    # Argument / keyword / container / yield: ownership moves.
                    counts["handed_off"] += 1
                    continue
                if "." in target:
                    if target in file_closed:
                        counts["cross_method_close"] += 1
                    else:
                        counts["stored_attribute"] += 1
                    continue
                # Local name: trace its fate in this function.
                closes: list[ast.Call] = []
                transferred = False
                for node in nodes:
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if (
                            node.func.attr in ops
                            and _dotted(node.func.value) == target
                            and node.lineno >= call.lineno
                        ):
                            closes.append(node)
                    if isinstance(node, ast.Return) and node.value is not None:
                        if target in _bare_names(node.value):
                            transferred = True
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        value = node.value
                        tgts = (
                            list(node.targets)
                            if isinstance(node, ast.Assign)
                            else [node.target]
                        )
                        if value is not None and target in _bare_names(value) and any(
                            isinstance(t, (ast.Attribute, ast.Subscript))
                            for t in tgts
                        ):
                            transferred = True
                    if isinstance(node, ast.Call) and node is not call:
                        arg_names = set()
                        for a in list(node.args) + [k.value for k in node.keywords]:
                            arg_names |= _bare_names(a)
                        # A method call on the handle itself is use, not transfer.
                        is_method = (
                            isinstance(node.func, ast.Attribute)
                            and _dotted(node.func.value) == target
                        )
                        if target in arg_names and not is_method:
                            transferred = True
                # Reassigned before any close orphans this handle.
                later = [
                    ln for ln in name_assign_lines.get(target, []) if ln > call.lineno
                ]
                if later and not any(c.lineno < min(later) for c in closes):
                    add(
                        qual,
                        "reassigned_before_close",
                        target,
                        f"{kind} handle overwritten by a later assignment "
                        "before any close",
                        call.lineno,
                    )
                    continue
                if closes:
                    if any(_in_finally(c, parents) for c in closes):
                        counts["finally_close"] += 1
                    elif all(_conditional(c, parents) for c in closes):
                        add(
                            qual,
                            "conditional_close",
                            target,
                            f"{kind} close only on a conditional path",
                            call.lineno,
                        )
                    elif kind == "process":
                        add(
                            qual,
                            "wait_not_in_finally",
                            target,
                            "child waited on happy path only; exception "
                            "orphans it / leaves a zombie",
                            call.lineno,
                        )
                    else:
                        add(
                            qual,
                            "close_not_in_finally",
                            target,
                            f"{kind} close on happy path only; exception "
                            "leaks the handle",
                            call.lineno,
                        )
                elif transferred:
                    counts["handed_off"] += 1
                elif kind == "process":
                    add(
                        qual,
                        "process_never_waited",
                        target,
                        "child never waited/communicated; zombie on exit",
                        call.lineno,
                    )
                else:
                    add(
                        qual,
                        "never_closed",
                        target,
                        f"{kind} opened, never closed, returned or handed off",
                        call.lineno,
                    )

    denominator = (
        counts["with_resource"]
        + counts["finally_close"]
        + counts["returned"]
        + counts["stored_attribute"]
        + counts["cross_method_close"]
        + counts["handed_off"]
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
    elif denominator == 0 and counts["constructions"] == 0:
        result["verdict"] = "no_resource_sites"
    elif sites:
        result["verdict"] = "resource_close_found"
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
