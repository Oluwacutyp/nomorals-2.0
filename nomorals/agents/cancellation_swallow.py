"""Cancellation-swallow ratchet: find handlers that eat ``CancelledError``
without re-raising, and ratchet them by identity.

Workshop 32 (pure slice, no wiring/census).

Why: ``tools/error_scan.py`` E101-E106 gates broad ``except`` shapes and
``except KeyboardInterrupt``; workshop 31 gates ``suppress(Exception)``.
But the specific shape walks past both::

    try:
        await save_state()
    except asyncio.CancelledError:
        return None            # timeout/shutdown just became "success"

    with suppress(asyncio.CancelledError):
        await send()           # same swallow, context-manager spelling

Cancellation is how timeouts, shutdown, and ``wait_for`` stop work in a
long-running Devon.  A handler that returns a sentinel, breaks a loop, or
falls through converts "stop now" into a normal result: the caller cannot
tell cancelled from done, cleanup contracts break, and a wedged turn can
outlive every deadline meant to kill it.  Converting cancellation into a
different exception breaks the same contract less silently, and a
conditional re-raise swallows on the paths that do not raise.

This organ statically finds known-``CancelledError`` handlers and
``suppress(CancelledError)`` sites over path->text mappings and ratchets
flagged sites by identity so a new one regresses even when the total
falls.  Cleanup-then-re-raise is counted safe, never flagged; broad
handlers are classified for the denominator (error_scan / workshop 31 own
them); unknown origins/receivers and shadowed names are named, never
guessed and never clean.
"""

from __future__ import annotations

import ast
import fnmatch
from datetime import datetime, timezone

__all__ = ["scan_cancellation_swallow", "make_baseline", "check_ratchet",
           "validate_baseline_transition"]

_BROAD = {"Exception", "BaseException"}
_KNOWN_MODULES = {"asyncio", "builtins"}


def _is_test_path(path: str) -> bool:
    base = path.rsplit("/", 1)[-1]
    return ("/tests/" in path or path.startswith("tests/")
            or base.startswith("test_") or base.endswith("_test.py")
            or base == "conftest.py")


def _bad(field: str, detail: str) -> dict:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "sites": [], "counts": {}}


class _FileScan:
    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path = path
        self.tree = tree
        # local names known to be CancelledError (builtin name included)
        self.cancel_names: set[str] = {"CancelledError"}
        self.unknown_cancel_names: set[str] = set()
        self.module_names: dict[str, str] = {}   # local -> asyncio/builtins/contextlib
        self.suppress_names: set[str] = set()
        self.sites: list[dict] = []
        self.counts = {"reraise_safe": 0, "broad_classified": 0,
                       "non_cancel_handlers": 0, "unknown_origin": 0,
                       "unknown_receiver": 0, "shadowed": 0}
        self._collect_imports()

    def _collect_imports(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    local = a.asname or a.name.split(".")[0]
                    if a.name in _KNOWN_MODULES or a.name == "contextlib":
                        self.module_names[local] = a.name
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    local = a.asname or a.name
                    if a.name == "CancelledError":
                        if node.module in _KNOWN_MODULES:
                            self.cancel_names.add(local)
                        else:
                            self.unknown_cancel_names.add(local)
                            self.cancel_names.discard(local)
                    elif node.module == "contextlib" and a.name == "suppress":
                        self.suppress_names.add(local)

    @staticmethod
    def _bound_names(fn) -> set[str]:
        names: set[str] = set()
        if fn is None:
            return names
        args = fn.args
        for a in (list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)):
            names.add(a.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)) and node is not fn:
                names.add(node.name)
        return names

    def run(self) -> None:
        self._visit(self.tree, "<module>", [])

    def _visit(self, node, qualname, scopes):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = node.name if qualname == "<module>" else f"{qualname}.{node.name}"
            inner = scopes + [self._bound_names(node)]
            for child in node.body:
                self._visit(child, qual, inner)
            for dec in node.decorator_list:
                self._visit(dec, qualname, scopes)
            return
        if isinstance(node, ast.ClassDef):
            qual = node.name if qualname == "<module>" else f"{qualname}.{node.name}"
            for child in node.body:
                self._visit(child, qual, scopes)
            return
        if isinstance(node, ast.ExceptHandler):
            self._handler(node, qualname, scopes)
        if isinstance(node, ast.Call):
            self._maybe_suppress(node, qualname, scopes)
        for child in ast.iter_child_nodes(node):
            self._visit(child, qualname, scopes)

    def _shadowed(self, name, scopes) -> bool:
        return any(name in s for s in scopes)

    def _type_shape(self, node, scopes) -> str:
        """cancel / broad / other / unknown for one exception-type expr."""
        if isinstance(node, ast.Name):
            if node.id in self.unknown_cancel_names:
                return "unknown"
            if node.id in self.cancel_names:
                if self._shadowed(node.id, scopes):
                    self.counts["shadowed"] += 1
                    return "unknown"
                return "cancel"
            if node.id in _BROAD:
                return "broad"
            return "other"
        if isinstance(node, ast.Attribute) and node.attr == "CancelledError":
            recv = node.value
            if isinstance(recv, ast.Name) and self.module_names.get(recv.id) in _KNOWN_MODULES:
                if self._shadowed(recv.id, scopes):
                    self.counts["shadowed"] += 1
                    return "unknown"
                return "cancel"
            self.counts["unknown_receiver"] += 1
            return "unknown"
        if isinstance(node, ast.Attribute) and node.attr in _BROAD:
            return "broad"
        return "other"

    def _handler(self, node: ast.ExceptHandler, qualname, scopes) -> None:
        if node.type is None:
            self.counts["broad_classified"] += 1
            return
        elts = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
        shapes = [self._type_shape(e, scopes) for e in elts]
        if "cancel" not in shapes:
            if "broad" in shapes:
                self.counts["broad_classified"] += 1
            elif "unknown" in shapes:
                self.counts["unknown_origin"] += 1
            else:
                self.counts["non_cancel_handlers"] += 1
            return
        kind, detail = self._body_verdict(node)
        if kind is None:
            self.counts["reraise_safe"] += 1
            return
        names = []
        for e in elts:
            names.append(e.id if isinstance(e, ast.Name)
                         else e.attr if isinstance(e, ast.Attribute)
                         else ast.dump(e)[:40])
        self.sites.append({
            "path": self.path, "qualname": qualname, "kind": kind,
            "detail": detail, "handler": ",".join(names),
            "bound_name": node.name,
            "line": getattr(node, "lineno", None),
        })

    def _body_verdict(self, node: ast.ExceptHandler):
        """(kind, detail) or (None, detail) when re-raise is guaranteed."""
        bound = node.name
        # own-scope nodes in source order, nested def/class/lambda excluded
        own: list[ast.AST] = []

        def walk(n):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                              ast.ClassDef, ast.Lambda)):
                return
            for child in ast.iter_child_nodes(n):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                      ast.ClassDef, ast.Lambda)):
                    continue
                own.append(child)
                walk(child)

        for stmt in node.body:
            own.append(stmt)
            walk(stmt)

        def raise_shape(r: ast.Raise) -> str:
            if r.exc is None:
                return "reraise"
            exc = r.exc
            if isinstance(exc, ast.Name) and bound and exc.id == bound:
                return "reraise"
            target = exc.func if isinstance(exc, ast.Call) else exc
            if isinstance(target, ast.Name) and target.id in self.cancel_names:
                return "reraise"
            if (isinstance(target, ast.Attribute)
                    and target.attr == "CancelledError"):
                return "reraise"
            if isinstance(target, ast.Name):
                return f"converted:{target.id}"
            if isinstance(target, ast.Attribute):
                return f"converted:{target.attr}"
            return "converted:unknown"

        top_raises = [s for s in node.body if isinstance(s, ast.Raise)]
        exits = [n for n in own
                 if isinstance(n, (ast.Return, ast.Break, ast.Continue))]
        all_raises = [n for n in own if isinstance(n, ast.Raise)]
        if top_raises:
            first = top_raises[0]
            shape = raise_shape(first)
            earlier_exit = any(
                getattr(e, "lineno", 0) < getattr(first, "lineno", 0)
                for e in exits)
            if not earlier_exit:
                if shape == "reraise":
                    return None, "reraise"
                return "cancelled_converted", shape
            return "cancelled_conditional_reraise", "exit_before_reraise"
        if all_raises:
            return "cancelled_conditional_reraise", "nested_raise_only"
        if exits:
            e = exits[0]
            shape = {ast.Return: "return", ast.Break: "break",
                     ast.Continue: "continue"}[type(e)]
            return "cancelled_swallowed", shape
        if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            return "cancelled_swallowed", "pass"
        return "cancelled_swallowed", "fallthrough"

    def _maybe_suppress(self, node: ast.Call, qualname, scopes) -> None:
        func = node.func
        origin = None
        if isinstance(func, ast.Name) and func.id in self.suppress_names:
            if self._shadowed(func.id, scopes):
                return
            origin = "from_import"
        elif (isinstance(func, ast.Attribute) and func.attr == "suppress"
              and isinstance(func.value, ast.Name)
              and self.module_names.get(func.value.id) == "contextlib"):
            if self._shadowed(func.value.id, scopes):
                return
            origin = "module"
        else:
            return
        args: list = []
        for a in node.args:
            if isinstance(a, ast.Tuple):
                args.extend(a.elts)
            else:
                args.append(a)
        shapes = [self._type_shape(a, scopes) for a in args]
        if "cancel" in shapes:
            self.sites.append({
                "path": self.path, "qualname": qualname,
                "kind": "suppress_cancelled", "detail": origin,
                "handler": "suppress", "bound_name": None,
                "line": getattr(node, "lineno", None),
            })


def scan_cancellation_swallow(sources, *, exclusions=(),
                              include_tests=False) -> dict:
    """Scan path->text sources for cancellation-swallow sites."""
    if not isinstance(sources, dict):
        return _bad("sources", "expected a path->text mapping")
    if not isinstance(exclusions, (list, tuple)) or not all(
            isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "expected a list of path patterns")
    if not isinstance(include_tests, bool):
        return _bad("include_tests", "expected a bool")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "denominator": {"files_scanned": 0}}
    sites: list[dict] = []
    counts = {"reraise_safe": 0, "broad_classified": 0,
              "non_cancel_handlers": 0, "unknown_origin": 0,
              "unknown_receiver": 0, "shadowed": 0}
    parse_errors, excluded, test_exempt, scanned = [], [], [], 0
    used_exclusions: set[str] = set()
    for path in sorted(sources):
        text = sources[path]
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("sources", f"non-text entry at {path!r}")
        hit = [e for e in exclusions if fnmatch.fnmatch(path, e)]
        if hit:
            used_exclusions.update(hit)
            excluded.append(path)
            continue
        if _is_test_path(path) and not include_tests:
            test_exempt.append(path)
            continue
        scanned += 1
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        fs = _FileScan(path, tree)
        fs.run()
        sites.extend(fs.sites)
        for k in counts:
            counts[k] += fs.counts[k]
    seen: dict[tuple, int] = {}
    for s in sites:
        key = (s["path"], s["qualname"], s["kind"], s["detail"])
        seen[key] = seen.get(key, 0) + 1
        s["id"] = (f"{s['path']}:{s['qualname']}:{s['kind']}:"
                   f"{s['detail']}#{seen[key]}")
    by_kind: dict[str, int] = {}
    for s in sites:
        by_kind[s["kind"]] = by_kind.get(s["kind"], 0) + 1
    unknown = (counts["unknown_origin"] + counts["unknown_receiver"]
               + len(parse_errors))
    known_sites = len(sites) + counts["reraise_safe"]
    if scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "cancellation_swallow_found"
    elif parse_errors or unknown:
        verdict = "unknown"
    elif known_sites == 0:
        verdict = "no_cancellation_sites"
    else:
        verdict = "clean"
    return {
        "verdict": verdict, "sites": sites, "by_kind": by_kind,
        "counts": counts, "parse_errors": parse_errors,
        "excluded": excluded, "test_exempt": test_exempt,
        "exclusion_patterns": list(exclusions),
        "unused_exclusions": [e for e in exclusions
                              if e not in used_exclusions],
        "denominator": {"files_scanned": scanned,
                        "known_cancellation_sites": known_sites,
                        "flagged": len(sites),
                        "reraise_safe": counts["reraise_safe"],
                        "broad_classified": counts["broad_classified"],
                        "non_cancel_handlers": counts["non_cancel_handlers"],
                        "unknown": unknown},
    }


def make_baseline(scan: dict, *, recorded_at: str,
                  exclusions=()) -> dict:
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("scan", "expected a scan result")
    return {"sites": sorted(s["id"] for s in scan["sites"]),
            "exclusions": sorted(exclusions),
            "recorded_at": recorded_at}


def _parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_ratchet(scan: dict, baseline: dict, *, now: str,
                  max_age_days: int = 90) -> dict:
    """New flagged site regresses even when the total falls."""
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("scan", "expected a scan result")
    if not isinstance(baseline, dict) or "sites" not in baseline:
        return _bad("baseline", "expected a baseline from make_baseline")
    reasons: list[str] = []
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        reasons.append(f"unknown_scan:{scan.get('verdict')}")
    recorded = _parse_time(baseline.get("recorded_at"))
    now_dt = _parse_time(now)
    if recorded is None or now_dt is None:
        reasons.append("stale_baseline:unparseable_time")
    elif recorded > now_dt:
        reasons.append("stale_baseline:future")
    elif (now_dt - recorded).days > max_age_days:
        reasons.append("stale_baseline:too_old")
    base_excl = set(baseline.get("exclusions", []))
    widened = set(scan.get("exclusion_patterns", [])) - base_excl
    if widened:
        reasons.append(f"exclusion_widening:{sorted(widened)}")
    known = set(baseline["sites"])
    new = [s["id"] for s in scan["sites"] if s["id"] not in known]
    if new:
        reasons.append(f"new_sites:{new}")
    return {"verdict": "regression" if reasons else "ok",
            "reasons": reasons, "new_sites": new,
            "flagged": len(scan["sites"]), "baseline_flagged": len(known)}


def validate_baseline_transition(old: dict, new: dict) -> dict:
    """Tighten-only: no blessed new sites, no added exclusions."""
    for label, b in (("old", old), ("new", new)):
        if not isinstance(b, dict) or "sites" not in b:
            return _bad(label, "expected a baseline")
    reasons = []
    blessed = sorted(set(new["sites"]) - set(old["sites"]))
    if blessed:
        reasons.append(f"blessed_new_sites:{blessed}")
    added_excl = sorted(set(new.get("exclusions", []))
                        - set(old.get("exclusions", [])))
    if added_excl:
        reasons.append(f"added_exclusions:{added_excl}")
    return {"verdict": "regression" if reasons else "ok",
            "reasons": reasons}
