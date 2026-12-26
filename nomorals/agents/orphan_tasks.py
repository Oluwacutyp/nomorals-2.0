"""Orphan-task ratchet: scheduled work nobody holds a reference to.

The event loop keeps only a weak reference to a task. A bare
``asyncio.create_task(coro())`` whose result is discarded can be
garbage-collected mid-flight, and its exception is never retrieved:
the work silently vanishes and the failure surfaces, if at all, as
a "Task was destroyed but it is pending" warning far from the cause.
``task.add_done_callback(...)`` chained on a discarded task does not
fix it either -- the callback is held by the task, not the reverse.

Nothing in the tree measures this. Ruff's selected families
(E/F/W/I/B/UP/SIM in pyproject) include neither RUF (RUF006 is the
create-task-without-reference rule) nor ASYNC; the async-blocking
ratchet finds sync calls on the loop, not unheld tasks; the typing
fire-and-forget tests pin chat indicators, not task references.

This module is the pure measurement slice. Over path -> text
mappings it finds task-creation sites (``asyncio.create_task`` /
``ensure_future`` / ``Task(...)``, from-imports and aliases, and
``loop.create_task`` on loop-named receivers) and classifies each
site's reference fate:

* ``discarded`` -- bare expression statement, result dropped;
* ``discarded_name`` -- assigned to ``_``;
* ``assigned_never_read`` -- bound to a local name nothing loads;
* ``callback_only_no_reference`` -- only ``add_done_callback``
  chained on the result, still unheld;
* referenced (counted, not flagged) -- awaited, returned, stored
  on an attribute/subscript/collection, passed as an argument
  (the registry idiom ``tasks.add(create_task(...))``), bound to a
  name that is read, or immediately cancelled by name of method.

Unknown receivers (``scheduler.create_task``) are counted, never
guessed. A shadowed ``asyncio`` root is skipped and counted. The
ratchet regresses on any new orphan site even when the total
falls, refuses exclusion widening, and names stale/future
baselines. Baseline transitions are tighten-only: blessing a new
orphan is refused.

Pure stdlib, no I/O, no wiring. Slice 2 is the repo door, a
baseline file and the CI gate; wrapper helpers that schedule
internally (``self.spawn(...)``) and ``run_coroutine_threadsafe``
fates are named residuals.
"""

from __future__ import annotations

import ast
import fnmatch
from collections.abc import Mapping

__all__ = [
    "scan_orphan_tasks",
    "check_ratchet",
    "validate_baseline_transition",
    "make_baseline",
]

_TASK_FUNCS = ("create_task", "ensure_future", "Task")
_LOOP_NAMES = ("loop", "_loop", "event_loop", "_event_loop")
_LOOP_GETTERS = ("get_event_loop", "get_running_loop")
_DEFAULT_MAX_AGE_S = 90 * 24 * 3600


def _bad(field: str, detail: str) -> dict:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "orphans": [], "counts": {}}


def _excluded(path: str, exclusions: tuple[str, ...]) -> str | None:
    for pat in exclusions:
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if path == pat or fnmatch.fnmatch(path, pat):
            return pat
    return None


class _Scope:
    def __init__(self, qualname: str) -> None:
        self.qualname = qualname
        self.shadowed: set[str] = set()
        self.loads: dict[str, int] = {}


def _collect_loads(node: ast.AST, scope: _Scope) -> None:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
            scope.loads[child.id] = scope.loads.get(child.id, 0) + 1


def _imports(tree: ast.Module) -> tuple[set[str], dict[str, str]]:
    """Return (asyncio module aliases, bare name -> task func)."""
    modules: set[str] = set()
    bare: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "asyncio":
                    modules.add(alias.asname or "asyncio")
        elif isinstance(node, ast.ImportFrom) and node.module == "asyncio":
            for alias in node.names:
                if alias.name in _TASK_FUNCS:
                    bare[alias.asname or alias.name] = alias.name
    return modules, bare


def _shadow_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        args = node.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            names.add(arg.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
    return names


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str, modules: set[str],
                 bare: dict[str, str]) -> None:
        self.path = path
        self.modules = modules
        self.bare = bare
        self.parents: dict[int, ast.AST] = {}
        self.scopes: list[_Scope] = [_Scope("<module>")]
        self.sites: list[dict] = []
        self.counts = {
            "task_sites": 0, "referenced": 0, "orphans": 0,
            "unknown_receivers": 0, "shadowed_skipped": 0,
            "immediate_cancel": 0,
        }
        self._ordinals: dict[tuple[str, str], int] = {}

    # -- scope tracking -------------------------------------------------
    def _visit_scoped(self, node: ast.AST, qualname: str) -> None:
        scope = _Scope(qualname)
        scope.shadowed = _shadow_names(node) & (self.modules | set(self.bare))
        _collect_loads(node, scope)
        self.scopes.append(scope)
        self.generic_visit(node)
        self.scopes.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        parent = self.scopes[-1].qualname
        qual = node.name if parent == "<module>" else f"{parent}.{node.name}"
        self._visit_scoped(node, qual)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        parent = self.scopes[-1].qualname
        qual = node.name if parent == "<module>" else f"{parent}.{node.name}"
        self._visit_scoped(node, qual)

    def generic_visit(self, node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            self.parents[id(child)] = node
        super().generic_visit(node)

    # -- call classification --------------------------------------------
    def _classify_call(self, node: ast.Call) -> tuple[str, str] | None:
        """Return (kind, resolution) or None if not a task site."""
        func = node.func
        scope = self.scopes[-1]
        if isinstance(func, ast.Name):
            if func.id in self.bare:
                if func.id in scope.shadowed:
                    self.counts["shadowed_skipped"] += 1
                    return None
                return self.bare[func.id], "from_import"
            return None
        if not isinstance(func, ast.Attribute) or func.attr not in _TASK_FUNCS:
            return None
        recv = func.value
        if isinstance(recv, ast.Name) and recv.id in self.modules:
            if recv.id in scope.shadowed:
                self.counts["shadowed_skipped"] += 1
                return None
            return func.attr, "asyncio_module"
        if func.attr in ("create_task", "ensure_future"):
            if isinstance(recv, ast.Attribute) and recv.attr in _LOOP_NAMES:
                return func.attr, "loop_receiver_name"
            if isinstance(recv, ast.Name) and recv.id in _LOOP_NAMES:
                return func.attr, "loop_receiver_name"
            if isinstance(recv, ast.Call) and isinstance(
                    recv.func, ast.Attribute) \
                    and recv.func.attr in _LOOP_GETTERS:
                return func.attr, "loop_getter"
            self.counts["unknown_receivers"] += 1
        return None

    def _fate(self, node: ast.Call) -> str | None:
        """Orphan reason, or None when the task is referenced."""
        parent = self.parents.get(id(node))
        scope = self.scopes[-1]
        # Chained method on the result: callback-only is still
        # unheld; immediate cancel is deliberate.
        if isinstance(parent, ast.Attribute) and parent.value is node:
            grand = self.parents.get(id(parent))
            if isinstance(grand, ast.Call) and grand.func is parent:
                if parent.attr == "add_done_callback":
                    return "callback_only_no_reference"
                if parent.attr == "cancel":
                    self.counts["immediate_cancel"] += 1
                    return None
            return None  # stored/compared via attribute: referenced
        if isinstance(parent, ast.Expr):
            return "discarded"
        if isinstance(parent, (ast.IfExp, ast.BoolOp)):
            grand = self.parents.get(id(parent))
            if isinstance(grand, ast.Expr):
                return "discarded"
            return None
        if isinstance(parent, ast.Assign) and parent.value is node:
            targets = parent.targets
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                name = targets[0].id
                if name == "_":
                    return "discarded_name"
                if scope.loads.get(name, 0) == 0:
                    return "assigned_never_read"
            return None
        if isinstance(parent, ast.AnnAssign) and parent.value is node:
            if isinstance(parent.target, ast.Name):
                name = parent.target.id
                if name == "_":
                    return "discarded_name"
                if scope.loads.get(name, 0) == 0:
                    return "assigned_never_read"
            return None
        if isinstance(parent, ast.NamedExpr) and parent.value is node:
            name = parent.target.id
            if name == "_":
                return "discarded_name"
            if scope.loads.get(name, 0) == 0:
                return "assigned_never_read"
            return None
        # Awaited, returned, yielded, argument, collection member,
        # subscript/attribute store, comparison: referenced.
        return None

    def visit_Call(self, node: ast.Call) -> None:
        classified = self._classify_call(node)
        if classified is not None:
            kind, resolution = classified
            self.counts["task_sites"] += 1
            reason = self._fate(node)
            if reason is None:
                self.counts["referenced"] += 1
            else:
                self.counts["orphans"] += 1
                qual = self.scopes[-1].qualname
                key = (qual, kind)
                ordinal = self._ordinals.get(key, 0)
                self._ordinals[key] = ordinal + 1
                self.sites.append({
                    "id": f"{self.path}:{qual}:{kind}#{ordinal}",
                    "path": self.path,
                    "qualname": qual,
                    "kind": kind,
                    "reason": reason,
                    "resolution": resolution,
                    "line": node.lineno,
                })
        self.generic_visit(node)


def scan_orphan_tasks(sources, exclusions=()) -> dict:
    """Scan path -> text sources for unreferenced task sites."""
    if isinstance(sources, (str, bytes)) or not isinstance(sources, Mapping):
        return _bad("sources", "sources must be a path->text mapping")
    if isinstance(exclusions, (str, bytes)) or not isinstance(
            exclusions, (list, tuple)):
        return _bad("exclusions", "exclusions must be a list of patterns")
    for pat in exclusions:
        if not isinstance(pat, str) or not pat:
            return _bad("exclusions", "exclusion patterns must be text")
    exclusions = tuple(exclusions)
    if not sources:
        return {"verdict": "no_sources", "orphans": [], "counts": {},
                "excluded": [], "unused_exclusions": list(exclusions)}
    orphans: list[dict] = []
    excluded: list[str] = []
    used: set[str] = set()
    totals = {"task_sites": 0, "referenced": 0, "orphans": 0,
              "unknown_receivers": 0, "shadowed_skipped": 0,
              "immediate_cancel": 0, "files_scanned": 0,
              "files_excluded": 0}
    parse_errors: list[str] = []
    for path in sorted(sources):
        text = sources[path]
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("sources", "paths and texts must be strings")
        hit = _excluded(path, exclusions)
        if hit is not None:
            excluded.append(path)
            used.add(hit)
            totals["files_excluded"] += 1
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            parse_errors.append(path)
            continue
        modules, bare = _imports(tree)
        scanner = _Scanner(path, modules, bare)
        _collect_loads(tree, scanner.scopes[0])
        scanner.visit(tree)
        totals["files_scanned"] += 1
        for key in totals:
            if key in scanner.counts:
                totals[key] += scanner.counts[key]
        orphans.extend(scanner.sites)
    unused = [p for p in exclusions if p not in used]
    if parse_errors:
        verdict = "unknown"
    elif totals["files_scanned"] == 0:
        verdict = "unknown"  # everything excluded: nothing measured
    elif totals["task_sites"] == 0:
        verdict = "no_task_sites"
    elif orphans:
        verdict = "orphan_found"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "orphans": orphans,
        "counts": totals,
        "excluded": excluded,
        "unused_exclusions": unused,
        "parse_errors": parse_errors,
        "denominator": (
            f"{totals['task_sites']} task sites in "
            f"{totals['files_scanned']} files "
            f"({totals['files_excluded']} excluded)"),
    }


def make_baseline(scan: dict, recorded_at: float) -> dict:
    if isinstance(recorded_at, bool) or not isinstance(
            recorded_at, (int, float)):
        return _bad("recorded_at", "recorded_at must be epoch seconds")
    return {
        "sites": sorted(o["id"] for o in scan.get("orphans", [])),
        "exclusions": sorted(scan.get("excluded", [])),
        "recorded_at": recorded_at,
    }


def _baseline_sites(baseline) -> list[str] | None:
    if not isinstance(baseline, Mapping):
        return None
    sites = baseline.get("sites")
    if not isinstance(sites, list) or not all(
            isinstance(s, str) for s in sites):
        return None
    return sites


def check_ratchet(scan: dict, baseline, now_s: float,
                  max_age_s: float = _DEFAULT_MAX_AGE_S) -> dict:
    """New orphan sites regress even when the total falls."""
    if isinstance(now_s, bool) or not isinstance(now_s, (int, float)):
        return _bad("now_s", "now_s must be epoch seconds")
    sites = _baseline_sites(baseline)
    if sites is None:
        return _bad("baseline", "baseline needs a sites list")
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown_scan",
                "detail": "an unmeasured scan cannot ratchet",
                "new_sites": []}
    recorded = baseline.get("recorded_at")
    if isinstance(recorded, bool) or not isinstance(recorded, (int, float)):
        return _bad("baseline.recorded_at", "recorded_at must be epoch")
    if recorded > now_s:
        return {"verdict": "stale_baseline", "detail": "future baseline",
                "new_sites": []}
    if now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline", "detail": "baseline too old",
                "new_sites": []}
    base_excl = baseline.get("exclusions", [])
    scan_excl = scan.get("excluded", [])
    widened = sorted(set(scan_excl) - set(base_excl))
    if widened:
        return {"verdict": "regression",
                "detail": "exclusion widening refused",
                "widened_exclusions": widened, "new_sites": []}
    current = sorted(o["id"] for o in scan.get("orphans", []))
    new_sites = sorted(set(current) - set(sites))
    if new_sites:
        return {"verdict": "regression", "new_sites": new_sites,
                "detail": "new orphan task site(s) despite total "
                          f"{len(sites)} -> {len(current)}"}
    return {"verdict": "ok", "new_sites": [],
            "detail": f"orphans {len(sites)} -> {len(current)}"}


def validate_baseline_transition(old, new) -> dict:
    """Tighten-only: blessing a new orphan or exclusion is refused."""
    old_sites = _baseline_sites(old)
    new_sites = _baseline_sites(new)
    if old_sites is None or new_sites is None:
        return _bad("baseline", "both baselines need sites lists")
    blessed = sorted(set(new_sites) - set(old_sites))
    if blessed:
        return {"verdict": "refused", "blessed_sites": blessed,
                "detail": "baseline transition may not bless new orphans"}
    old_excl = old.get("exclusions", [])
    new_excl = new.get("exclusions", [])
    added = sorted(set(new_excl) - set(old_excl))
    if added:
        return {"verdict": "refused", "added_exclusions": added,
                "detail": "baseline transition may not add exclusions"}
    return {"verdict": "ok",
            "detail": f"sites {len(old_sites)} -> {len(new_sites)}"}
