"""Missing-await ratchet (workshop 30).

Pure stdlib over a path->text mapping. Finds calls to functions
*known* to be ``async def`` in the same file whose coroutine object
is discarded, truthiness-checked, stringified, or assigned to a
local nobody reads. A coroutine that is never awaited does nothing
at all: the save/send/close the author believed happened silently
never ran, with at most a RuntimeWarning in a log nobody reads.
Workshop 19 (orphan tasks) covers ``create_task`` results nobody
holds and workshop 13 covers blocking calls on the loop; neither
finds the coroutine that was never even scheduled.

Only same-file knowledge is used: module functions, nested
functions, and class methods (``self.``/``cls.``/``ClassName.``,
following in-file bases). Imported names, unknown receivers,
decorated async defs (the decorator may return a sync wrapper),
async generators, and names defined both async and sync are counted
as unknown/shadowed, never guessed. Awaited, returned, yielded,
handed to another call (``create_task``/``gather``/...), stored, or
assigned-and-read coroutines are counted safe. No I/O, no wiring,
no census.
"""
from __future__ import annotations

import ast
import fnmatch
import re
from collections import Counter

_TEST_RE = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$)")
_SAFE_DECORATORS = {"staticmethod", "classmethod"}
_STRINGIFY = {"str", "repr", "print", "format", "len"}


def _is_test(path):
    return bool(_TEST_RE.search(path))


def _decorator_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    return None


def _has_own_yield(node):
    stack = list(node.body)
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef,
                            ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(cur))
    return False


def _def_status(node):
    """async / sync / async_generator / decorated_unknown."""
    if not isinstance(node, ast.AsyncFunctionDef):
        return "sync"
    if any(_decorator_name(d) not in _SAFE_DECORATORS
           for d in node.decorator_list):
        return "decorated_unknown"
    if _has_own_yield(node):
        return "async_generator"
    return "async"


def _merge_status(old, new):
    if old is None or old == new:
        return new
    if "async" in (old, new) and "sync" in (old, new):
        return "ambiguous"
    return "ambiguous"


class _File:
    """Same-file async knowledge + call-fate classification."""

    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.sites = []
        self.counts = Counter()
        self.ordinal = Counter()
        self.module_funcs = {}      # name -> status
        self.nested_funcs = {}      # (parent qual, name) -> status
        self.class_methods = {}     # (class qual, name) -> status
        self.class_bases = {}       # class qual -> [base names]
        self.classes = set()
        self.module_assigned = set()
        self.parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self._collect(tree, [])
        # a module-level assignment rebinding a function name makes
        # later calls unknowable statically
        for name in self.module_assigned & set(self.module_funcs):
            self.module_funcs[name] = "ambiguous"

    # ---------------------------------------------------------- collect
    def _collect(self, node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                cq = qual + [child.name]
                self.classes.add(".".join(cq))
                self.class_bases[".".join(cq)] = [
                    b.id for b in child.bases if isinstance(b, ast.Name)]
                for stmt in child.body:
                    if isinstance(stmt, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                        key = (".".join(cq), stmt.name)
                        self.class_methods[key] = _merge_status(
                            self.class_methods.get(key), _def_status(stmt))
                self._collect(child, cq)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not qual:
                    self.module_funcs[child.name] = _merge_status(
                        self.module_funcs.get(child.name),
                        _def_status(child))
                elif not (isinstance(node, ast.ClassDef)):
                    key = (".".join(qual), child.name)
                    self.nested_funcs[key] = _merge_status(
                        self.nested_funcs.get(key), _def_status(child))
                self._collect(child, qual + [child.name])
            else:
                if not qual and isinstance(child, (ast.Assign, ast.AnnAssign)):
                    targets = (child.targets if isinstance(child, ast.Assign)
                               else [child.target])
                    for t in targets:
                        for n in ast.walk(t):
                            if isinstance(n, ast.Name) and isinstance(
                                    n.ctx, ast.Store):
                                self.module_assigned.add(n.id)
                self._collect(child, qual)

    def _method_status(self, class_qual, name, seen=None):
        seen = seen or set()
        if class_qual in seen:
            return None
        seen.add(class_qual)
        status = self.class_methods.get((class_qual, name))
        if status:
            return status
        for base in self.class_bases.get(class_qual, []):
            for cand in self.classes:
                if cand == base or cand.endswith("." + base):
                    status = self._method_status(cand, name, seen)
                    if status:
                        return status
        return None

    # ---------------------------------------------------------- resolve
    def _resolve(self, call, qual, locals_):
        """(status, callee_display) or (None, reason-count-key)."""
        func = call.func
        if isinstance(func, ast.Name):
            name = func.id
            # nested defs of enclosing scopes, innermost first
            for i in range(len(qual), 0, -1):
                status = self.nested_funcs.get((".".join(qual[:i]), name))
                if status:
                    return status, name
            if name in locals_:
                return None, "shadowed_calls"
            status = self.module_funcs.get(name)
            if status:
                return status, name
            return None, None
        if isinstance(func, ast.Attribute):
            recv, name = func.value, func.attr
            if isinstance(recv, ast.Name) and recv.id in ("self", "cls"):
                # innermost enclosing class = longest qual prefix that
                # is a known class
                for i in range(len(qual), 0, -1):
                    cq = ".".join(qual[:i])
                    if cq in self.classes:
                        status = self._method_status(cq, name)
                        if status:
                            return status, f"{cq}.{name}"
                        return None, "unknown_receiver_potential"
                return None, "unknown_receiver_potential"
            if isinstance(recv, ast.Name):
                for cand in self.classes:
                    if cand == recv.id or cand.endswith("." + recv.id):
                        status = self._method_status(cand, name)
                        if status:
                            return status, f"{cand}.{name}"
                        return None, "unknown_receiver_potential"
            if any(m == name for _, m in self.class_methods):
                return None, "unknown_receiver_potential"
            return None, None
        return None, None

    # ------------------------------------------------------------- fate
    def _fate(self, call, qual, scope_node):
        """(fate, kind_or_None): fate counted; kind set when flagged."""
        node = call
        while True:
            parent = self.parents.get(node)
            if parent is None:
                return "stored", None
            if isinstance(parent, ast.Await):
                return "awaited", None
            if isinstance(parent, ast.Expr):
                return "discarded", "discarded_coroutine"
            if isinstance(parent, ast.Return):
                return "returned", None
            if isinstance(parent, (ast.Yield, ast.YieldFrom)):
                return "handed_off", None
            if isinstance(parent, (ast.List, ast.Tuple, ast.Set,
                                   ast.Dict, ast.Starred, ast.IfExp)):
                if isinstance(parent, ast.IfExp) and node is parent.test:
                    return "truthiness", "coroutine_truthiness"
                node = parent
                continue
            if isinstance(parent, ast.BoolOp):
                return "truthiness", "coroutine_truthiness"
            if isinstance(parent, ast.UnaryOp) and isinstance(
                    parent.op, ast.Not):
                return "truthiness", "coroutine_truthiness"
            if isinstance(parent, (ast.If, ast.While)) and node is parent.test:
                return "truthiness", "coroutine_truthiness"
            if isinstance(parent, ast.FormattedValue):
                return "stringified", "coroutine_stringified"
            if isinstance(parent, ast.Call):
                fname = (parent.func.id if isinstance(parent.func, ast.Name)
                         else None)
                if fname == "bool":
                    return "truthiness", "coroutine_truthiness"
                if fname in _STRINGIFY:
                    return "stringified", "coroutine_stringified"
                return "handed_off", None
            if isinstance(parent, ast.keyword):
                grand = self.parents.get(parent)
                if isinstance(grand, ast.Call):
                    fname = (grand.func.id
                             if isinstance(grand.func, ast.Name) else None)
                    if fname in _STRINGIFY or fname == "bool":
                        return "stringified", "coroutine_stringified"
                return "handed_off", None
            if isinstance(parent, (ast.Assign, ast.AnnAssign)):
                targets = (parent.targets if isinstance(parent, ast.Assign)
                           else [parent.target])
                names = [t.id for t in targets if isinstance(t, ast.Name)]
                if names and scope_node is not None:
                    if self._local_is_read(scope_node, names[0], parent):
                        return "held_assigned", None
                    return "dropped", "dropped_assigned_coroutine"
                return "stored", None
            if isinstance(parent, ast.AugAssign):
                return "stored", None
            if isinstance(parent, ast.Attribute):
                # coro.close() / .throw() / .send(): handled, not dropped
                return "handed_off", None
            if isinstance(parent, ast.Subscript):
                node = parent
                continue
            return "stored", None

    def _local_is_read(self, scope_node, name, assign_node):
        for node in ast.walk(scope_node):
            if (isinstance(node, ast.Name) and node.id == name
                    and isinstance(node.ctx, ast.Load)):
                # a bare `coro` expression statement reads nothing
                parent = self.parents.get(node)
                if isinstance(parent, ast.Expr):
                    continue
                return True
        return False

    # ------------------------------------------------------------- scan
    def scan(self):
        self._visit(self.tree, [], None, set())
        return self

    def _locals_of(self, node):
        names = set()
        args = node.args
        for a in (list(args.posonlyargs) + list(args.args)
                  + list(args.kwonlyargs)):
            names.add(a.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                names.add(sub.id)
            elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                for alias in sub.names:
                    names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(sub, ast.ExceptHandler) and sub.name:
                names.add(sub.name)
        # nested def names are resolved through nested_funcs, and the
        # function's own name is not a local shadow
        return names

    def _visit(self, node, qual, scope_node, locals_):
        for child in ast.iter_child_nodes(node):
            self._visit_node(child, qual, scope_node, locals_)

    def _visit_node(self, child, qual, scope_node, locals_):
        if isinstance(child, ast.ClassDef):
            # class-body assignments are class attributes, not locals
            self._visit(child, qual + [child.name], None, locals_)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # defaults/decorators evaluate in the enclosing scope
            for expr in list(child.decorator_list) + [
                    d for d in child.args.defaults if d] + [
                    d for d in child.args.kw_defaults if d]:
                self._visit_expr(expr, qual, scope_node, locals_)
            self._visit(child, qual + [child.name], child,
                        self._locals_of(child))
        else:
            self._visit_expr(child, qual, scope_node, locals_)

    def _visit_expr(self, node, qual, scope_node, locals_):
        if isinstance(node, ast.Call):
            self._check_call(node, qual, scope_node, locals_)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Lambda):
                lam_locals = set(locals_) | {
                    a.arg for a in list(child.args.posonlyargs)
                    + list(child.args.args) + list(child.args.kwonlyargs)}
                self._visit_expr(child.body, qual, scope_node, lam_locals)
            else:
                self._visit_node(child, qual, scope_node, locals_)

    def _check_call(self, call, qual, scope_node, locals_):
        status, info = self._resolve(call, qual, locals_)
        if status is None:
            if info:
                self.counts[info] += 1
            return
        if status == "sync":
            self.counts["sync_calls"] += 1
            return
        if status == "async_generator":
            self.counts["async_generator_calls"] += 1
            return
        if status in ("decorated_unknown", "ambiguous"):
            self.counts[f"{status}_calls"] += 1
            return
        self.counts["known_async_calls"] += 1
        fate, kind = self._fate(call, qual, scope_node)
        self.counts[fate] += 1
        if kind:
            qualname = ".".join(qual) if qual else "<module>"
            key = (qualname, kind, info)
            self.ordinal[key] += 1
            ident = (f"{self.path}:{qualname}:{kind}:{info}"
                     f"#{self.ordinal[key]}")
            self.sites.append({
                "id": ident, "path": self.path, "qualname": qualname,
                "kind": kind, "callee": info,
                "detail": f"coroutine from {info}() {fate}; never awaited"})


def _bad(field, msg):
    return {"verdict": "bad_input", "field": field, "detail": msg,
            "sites": [], "counts": {}}


def scan_missing_awaits(sources, exclusions=(), include_tests=False):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return _bad("sources", "sources must be a path->text mapping")
    if not isinstance(exclusions, (list, tuple)) or not all(
            isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "exclusions must be strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests", "include_tests must be bool")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "detail": "empty mapping is never clean"}
    sites, parse_errors = [], []
    excluded, test_exempt, scanned = [], [], 0
    totals = Counter()
    used_exclusions = set()
    for path in sorted(sources):
        if _is_test(path) and not include_tests:
            test_exempt.append(path)
            continue
        matched = [e for e in exclusions
                   if fnmatch.fnmatch(path, e)
                   or path.startswith(e.rstrip("/") + "/")]
        if matched:
            used_exclusions.update(matched)
            excluded.append(path)
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scanned += 1
        f = _File(path, tree).scan()
        sites.extend(f.sites)
        totals.update(f.counts)
    unused = [e for e in exclusions if e not in used_exclusions]
    counts = {
        "files_scanned": scanned, "files_excluded": len(excluded),
        "test_files_exempt": len(test_exempt),
        "known_async_calls": totals["known_async_calls"],
        "awaited": totals["awaited"], "returned": totals["returned"],
        "handed_off": totals["handed_off"], "stored": totals["stored"],
        "held_assigned": totals["held_assigned"],
        "sync_calls": totals["sync_calls"],
        "async_generator_calls": totals["async_generator_calls"],
        "decorated_unknown_calls": totals["decorated_unknown_calls"],
        "ambiguous_calls": totals["ambiguous_calls"],
        "shadowed_calls": totals["shadowed_calls"],
        "unknown_receiver_potential": totals["unknown_receiver_potential"],
        "sites": len(sites),
        "by_kind": dict(Counter(s["kind"] for s in sites)),
    }
    base = {"sites": sites, "counts": counts, "excluded": excluded,
            "test_exempt": test_exempt, "unused_exclusions": unused,
            "parse_errors": parse_errors,
            "denominator": scanned + len(excluded) + len(test_exempt)}
    if parse_errors:
        return {**base, "verdict": "unknown",
                "detail": "parse error; unscanned file never clean"}
    if scanned == 0:
        return {**base, "verdict": "unknown",
                "detail": "nothing scanned (all excluded/exempt)"}
    if not sites and counts["known_async_calls"] == 0:
        return {**base, "verdict": "no_coroutine_sites",
                "detail": "no known-async calls found; not a clean bill"}
    return {**base, "verdict": "findings" if sites else "clean"}


def make_baseline(scan, recorded_at):
    if not isinstance(recorded_at, (int, float)) or isinstance(
            recorded_at, bool):
        raise ValueError("recorded_at must be a number")
    return {"site_ids": sorted(s["id"] for s in scan.get("sites", [])),
            "exclusions": sorted(scan.get("excluded", [])),
            "recorded_at": recorded_at}


def check_ratchet(scan, baseline, now=None, max_age_s=None):
    if not isinstance(scan, dict) or not isinstance(baseline, dict):
        return {"verdict": "bad_input", "detail": "scan/baseline mappings"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown_scan",
                "detail": "unknown scan cannot pass a ratchet"}
    known = set(baseline.get("site_ids", []))
    current = {s["id"] for s in scan.get("sites", [])}
    new = sorted(current - known)
    problems = []
    if new:
        problems.append({"kind": "new_sites", "sites": new})
    widened = sorted(set(scan.get("excluded", []))
                     - set(baseline.get("exclusions", [])))
    if widened:
        problems.append({"kind": "exclusion_widening", "paths": widened})
    recorded = baseline.get("recorded_at")
    if now is not None and isinstance(recorded, (int, float)):
        if recorded > now:
            problems.append({"kind": "future_baseline"})
        elif max_age_s is not None and now - recorded > max_age_s:
            problems.append({"kind": "stale_baseline",
                             "age_s": now - recorded})
    return {"verdict": "regression" if problems else "ratchet_ok",
            "problems": problems,
            "removed_sites": sorted(known - current),
            "total": len(current), "baseline_total": len(known)}


def validate_baseline_transition(old, new):
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"verdict": "bad_input"}
    problems = []
    blessed = sorted(set(new.get("site_ids", []))
                     - set(old.get("site_ids", [])))
    if blessed:
        problems.append({"kind": "blessed_new_sites", "sites": blessed})
    widened = sorted(set(new.get("exclusions", []))
                     - set(old.get("exclusions", [])))
    if widened:
        problems.append({"kind": "exclusion_widening", "paths": widened})
    return {"verdict": "regression" if problems else "tighten_only_ok",
            "problems": problems}
