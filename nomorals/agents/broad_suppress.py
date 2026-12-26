"""Broad-suppress ratchet: find ``contextlib.suppress`` sites that swallow
everything, or nothing, and ratchet them by identity.

Workshop 31 (pure slice, no wiring/census).

Why: ``tools/error_scan.py`` E101-E106 covers ``except`` shapes -- bare,
broad, swallowed, ignored -- and counts ``exc_info=True`` logging as
honest.  But the same swallow written as a context manager walks past
every gate::

    with suppress(Exception):
        save_state()          # failed? nobody will ever know

``suppress(BaseException)`` also eats ``KeyboardInterrupt`` and
``SystemExit``; ``suppress(KeyboardInterrupt)`` eats the operator's
stop; and ``suppress()`` with no exception types suppresses nothing at
all -- a guard the author believes in that does not exist.  Devon is
long-running and multi-audience: a silently swallowed save/send/close
reads exactly like success.

This organ statically finds suppress sites over path->text mappings,
classifies the exception types named, and ratchets flagged sites by
identity so a new one regresses even when the total falls.  Specific
exceptions (``suppress(FileNotFoundError)``) are counted safe, never
flagged; unknown shapes are named, never guessed and never clean.
"""

from __future__ import annotations

import ast
import fnmatch
from datetime import datetime, timezone

__all__ = ["scan_broad_suppress", "make_baseline", "check_ratchet",
           "validate_baseline_transition"]

_PROCESS_CONTROL = {"KeyboardInterrupt", "SystemExit", "GeneratorExit"}
_BROAD = {"Exception", "BaseException"}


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
        self.suppress_names: set[str] = set()   # local names = contextlib.suppress
        self.contextlib_names: set[str] = set()  # local names = contextlib module
        self.other_imports: set[str] = set()
        self.sites: list[dict] = []
        self.counts = {"specific_safe": 0, "unknown_type": 0,
                       "unknown_receiver": 0, "unknown_origin": 0,
                       "shadowed": 0}
        self._collect_imports()

    def _collect_imports(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    local = a.asname or a.name.split(".")[0]
                    if a.name == "contextlib" and not a.asname:
                        self.contextlib_names.add("contextlib")
                    elif a.name == "contextlib":
                        self.contextlib_names.add(local)
                    else:
                        self.other_imports.add(local)
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    local = a.asname or a.name
                    if node.module == "contextlib" and a.name == "suppress":
                        self.suppress_names.add(local)
                    else:
                        self.other_imports.add(local)

    @staticmethod
    def _bound_names(fn) -> set[str]:
        names: set[str] = set()
        if fn is None:
            return names
        args = fn.args
        for a in (list(args.posonlyargs) + list(args.args)
                  + list(args.kwonlyargs)):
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
        self._visit(self.tree, "<module>", [], None)

    def _visit(self, node, qualname, scopes, with_ctx):
        # with_ctx: (is_async, body_statements) when node is a With item value
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = node.name if qualname == "<module>" else f"{qualname}.{node.name}"
            scopes = scopes + [self._bound_names(node)]
            for child in node.body:
                self._visit(child, qual, scopes, None)
            for dec in node.decorator_list:
                self._visit(dec, qualname, scopes[:-1], None)
            return
        if isinstance(node, ast.ClassDef):
            qual = node.name if qualname == "<module>" else f"{qualname}.{node.name}"
            for child in node.body:
                self._visit(child, qual, scopes, None)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            is_async = isinstance(node, ast.AsyncWith)
            for item in node.items:
                self._visit(item.context_expr, qualname, scopes,
                            (is_async, len(node.body)))
            for child in node.body:
                self._visit(child, qualname, scopes, None)
            return
        if isinstance(node, ast.Call):
            self._maybe_site(node, qualname, scopes, with_ctx)
        for child in ast.iter_child_nodes(node):
            self._visit(child, qualname, scopes, None)

    def _shadowed(self, name, scopes) -> bool:
        return any(name in s for s in scopes)

    def _maybe_site(self, node: ast.Call, qualname, scopes, with_ctx) -> None:
        func = node.func
        origin = None
        if isinstance(func, ast.Name):
            if func.id in self.suppress_names:
                if self._shadowed(func.id, scopes):
                    self.counts["shadowed"] += 1
                    return
                origin = "from_import"
            elif func.id == "suppress":
                if self._shadowed(func.id, scopes):
                    self.counts["shadowed"] += 1
                    return
                self.counts["unknown_origin"] += 1
                return
            else:
                return
        elif isinstance(func, ast.Attribute) and func.attr == "suppress":
            recv = func.value
            if isinstance(recv, ast.Name) and recv.id in self.contextlib_names:
                if self._shadowed(recv.id, scopes):
                    self.counts["shadowed"] += 1
                    return
                origin = "module"
            else:
                self.counts["unknown_receiver"] += 1
                return
        else:
            return
        self._classify(node, qualname, origin, with_ctx)

    @staticmethod
    def _arg_name(arg):
        """Return (name, shape): shape in broad/process/specific/unknown."""
        if isinstance(arg, ast.Name):
            name = arg.id
        elif isinstance(arg, ast.Attribute):
            name = arg.attr
        else:
            return None, "unknown"
        if name in _BROAD:
            return name, "broad"
        if name in _PROCESS_CONTROL:
            return name, "process"
        if name[:1].isupper():
            return name, "specific"
        return name, "unknown"

    def _classify(self, node, qualname, origin, with_ctx) -> None:
        args: list = []
        for a in node.args:
            if isinstance(a, ast.Tuple):
                args.extend(a.elts)
            else:
                args.append(a)
        names, shapes = [], []
        for a in args:
            name, shape = self._arg_name(a)
            names.append(name if name else ast.dump(a)[:40])
            shapes.append(shape)
        if node.keywords:
            shapes.append("unknown")
            names.append("**kwargs")
        is_async = bool(with_ctx and with_ctx[0])
        body = with_ctx[1] if with_ctx else None
        kind = None
        if is_async:
            kind = "suppress_async_with"
        elif not args and not node.keywords:
            kind = "suppress_nothing"
        elif "broad" in shapes and "BaseException" in names:
            kind = "suppress_base_exception"
        elif "process" in shapes:
            kind = "suppress_process_control"
        elif "broad" in shapes and len(args) > 1:
            kind = "suppress_broad_tuple"
        elif "broad" in shapes:
            kind = "suppress_exception"
        if kind is None:
            if "unknown" in shapes:
                self.counts["unknown_type"] += 1
            else:
                self.counts["specific_safe"] += 1
            return
        self.sites.append({
            "path": self.path, "qualname": qualname, "kind": kind,
            "detail": ",".join(names) if names else "(none)",
            "origin": origin,
            "context": ("async_with" if is_async else
                        "with" if with_ctx else "created"),
            "body_statements": body,
            "line": getattr(node, "lineno", None),
        })


def scan_broad_suppress(sources, *, exclusions=(), include_tests=False) -> dict:
    """Scan path->text sources for broad/nothing suppress sites."""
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
    counts = {"specific_safe": 0, "unknown_type": 0, "unknown_receiver": 0,
              "unknown_origin": 0, "shadowed": 0}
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
    # Identity stable across line moves: ordinal per (path, qualname, kind, detail)
    seen: dict[tuple, int] = {}
    for s in sites:
        key = (s["path"], s["qualname"], s["kind"], s["detail"])
        seen[key] = seen.get(key, 0) + 1
        s["id"] = (f"{s['path']}:{s['qualname']}:{s['kind']}:"
                   f"{s['detail']}#{seen[key]}")
    by_kind: dict[str, int] = {}
    for s in sites:
        by_kind[s["kind"]] = by_kind.get(s["kind"], 0) + 1
    unknown = (counts["unknown_type"] + counts["unknown_receiver"]
               + counts["unknown_origin"] + len(parse_errors))
    total_sites = len(sites) + counts["specific_safe"] + unknown
    if scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "broad_suppress_found"
    elif parse_errors or unknown:
        verdict = "unknown"
    elif total_sites == 0:
        verdict = "no_suppress_sites"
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
                        "suppress_sites": total_sites,
                        "flagged": len(sites),
                        "specific_safe": counts["specific_safe"],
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
