"""Decorator-contract ratchet (Workshop 92).

Pure stdlib, parse-only judge over path->text sources.  Finds same-source
decorator definitions and applications that break the decorator contract
in ways CPython makes observable at decoration or call time:

- a returned wrapper that calls the wrapped callable but carries no
  ``functools.wraps``/``update_wrapper`` metadata (``__name__``,
  ``__doc__``, ``__wrapped__`` and signature introspection then describe
  the wrapper, not the decorated function), or ``wraps`` pointed at a
  different callable than the one the wrapper calls;
- a same-source decorator applied with ``@dec`` whose every path returns
  ``None``/falls through (the decorated name becomes ``None``), or a
  factory applied with ``@dec(...)`` returning ``None`` (``None(func)``
  raises ``TypeError`` at decoration);
- provable arity mismatch at application: a plain decorator requiring
  zero or two-plus positional arguments, a factory called with too
  few/many positional arguments or an unknown keyword, or a
  decorator-factory (returns a decorator) applied bare without the call;
- async mismatch: an ``async def`` decorator (the decorated name becomes
  a coroutine object) or an async wrapper returned around a provably
  synchronous same-source target (calls return coroutines);
- a returned wrapper that calls the wrapped callable, discards its
  result, and returns ``None`` on every path (for an async target the
  coroutine is also never awaited);
- duplicate wrapper definitions in one decorator body, where the last
  silently discards the first.

Safe counterparts are counted beside findings: wraps present (decorator,
``update_wrapper`` or manual ``__wrapped__``), decorators returning a
callable, arity-correct applications, async-matched wrappers, and
wrappers returning the wrapped result.  Anything unprovable -- shadowed
``wraps``/``update_wrapper`` names, conditional definitions, ambiguous
duplicate decorator names, conditional wrapper returns, manual partial
metadata, parse errors -- is counted unknown, never guessed, and blocks
a clean verdict.  Decorators not defined in the same source are outside
the denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _own_nodes(node):
    """Nodes in node's own body, excluding nested function/class bodies."""
    stack = list(node.body)
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef,
                            ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(cur))


def _returns(node):
    return [n for n in _own_nodes(node) if isinstance(n, ast.Return)]


def _returns_value(node):
    return any(r.value is not None and not (
        isinstance(r.value, ast.Constant) and r.value.value is None)
        for r in _returns(node))


def _raises(node):
    return any(isinstance(n, ast.Raise) for n in _own_nodes(node))


def _params(node):
    args = node.args
    positional = list(getattr(args, "posonlyargs", [])) + list(args.args)
    required = len(positional) - len(args.defaults)
    capacity = None if args.vararg else len(positional)
    kwonly_required = [a.arg for a, d in zip(args.kwonlyargs,
                                             args.kw_defaults) if d is None]
    return positional, required, capacity, kwonly_required


def _calls_name(node, name):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
               and n.func.id == name for n in _own_nodes(node))


def _discards_call(node, name):
    return any(isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
               and isinstance(n.value.func, ast.Name)
               and n.value.func.id == name for n in _own_nodes(node))


def _returns_call(node, name):
    return any(r.value is not None and isinstance(r.value, ast.Call)
               and isinstance(r.value.func, ast.Name)
               and r.value.func.id == name for r in _returns(node))


class _FuncInfo:
    def __init__(self, node, qualname):
        self.node = node
        self.qualname = qualname
        self.is_async = isinstance(node, ast.AsyncFunctionDef)
        self.positional, self.required, self.capacity, \
            self.kwonly_required = _params(node)
        self.param_names = [a.arg for a in self.positional]
        # Directly defined inner functions and direct return-of-name.
        self.inners = {}
        self.inner_counts = {}
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.inners[stmt.name] = stmt
                self.inner_counts[stmt.name] = \
                    self.inner_counts.get(stmt.name, 0) + 1
        self.returned = []
        self.conditional_return = False
        for stmt in node.body:
            if isinstance(stmt, ast.Return) and isinstance(stmt.value,
                                                           ast.Name):
                self.returned.append(stmt.value.id)
        for n in _own_nodes(node):
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Name) \
                    and n.value.id in self.inners \
                    and n.value.id not in self.returned:
                self.conditional_return = True
        self.returned_inners = [self.inners[n] for n in self.returned
                                if n in self.inners]
        self.returns_none = not _returns_value(node) and not _raises(node)
        self.returns_param = any(
            r.value is not None and isinstance(r.value, ast.Name)
            and r.value.id in self.param_names for r in _returns(node))

    def wrapper_for(self):
        """(inner_node, wrapped_param) if this returns a wrapper."""
        for inner in self.returned_inners:
            for param in self.param_names:
                if _calls_name(inner, param):
                    return inner, param
        return None, None

    def is_factory(self):
        """Returns an inner decorator (which itself returns a wrapper)."""
        for inner in self.returned_inners:
            inner_info = _FuncInfo(inner, inner.name)
            found, _ = inner_info.wrapper_for()
            if found is not None:
                return True
        return False


def _module_bindings(tree):
    """functools wraps/update_wrapper aliases and shadowed names."""
    aliases, shadowed = {}, set()
    watched = {"wraps", "update_wrapper"}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                bound = alias.asname or alias.name
                if stmt.module == "functools" and alias.name in watched:
                    aliases[bound] = alias.name
                elif bound in watched:
                    shadowed.add(bound)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound in watched:
                    shadowed.add(bound)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            if stmt.name in watched:
                shadowed.add(stmt.name)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) \
                else [stmt.target]
            for target in targets:
                for node in ast.walk(target):
                    if isinstance(node, ast.Name) and node.id in watched:
                        shadowed.add(node.id)
    return aliases, shadowed


def scan(sources, exempt_tests=False, exclusions=()):
    """Judge decorator contracts in {path: text}. Returns a verdict dict."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}}
    exclusions = tuple(exclusions or ())
    findings, unknown, sites = [], 0, 0
    safe = {"wraps_present": 0, "decorator_returns_callable": 0,
            "arity_correct_application": 0, "async_matched": 0,
            "result_returned": 0}
    exempted, excluded_hits, seen = 0, set(), {}

    def add(path, qual, kind, detail):
        key = (path, qual, kind, detail)
        occ = seen.get(key, 0)
        seen[key] = occ + 1
        ident = _identity(path, qual, kind, detail, occ)
        label = f"{path}:{qual}:{kind}"
        if ident in exclusions or label in exclusions:
            excluded_hits.add(ident if ident in exclusions else label)
            return
        findings.append({"id": ident, "path": path, "function": qual,
                         "kind": kind, "detail": detail})

    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown += 1
            continue
        aliases, shadowed = _module_bindings(tree)
        wraps_names = {n for n, c in aliases.items() if c == "wraps"}
        wraps_names.add("wraps")
        wraps_names -= shadowed
        update_names = {n for n, c in aliases.items()
                        if c == "update_wrapper"}
        update_names.add("update_wrapper")
        update_names -= shadowed

        # Collect every function with qualname; module-level defs by name.
        all_funcs = []
        module_defs = {}
        conditional_defs = set()

        def collect(node, prefix, conditional):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef,
                                      ast.AsyncFunctionDef)):
                    qual = f"{prefix}{child.name}"
                    info = _FuncInfo(child, qual)
                    all_funcs.append(info)
                    if prefix == "":
                        module_defs.setdefault(child.name, []).append(info)
                        if conditional:
                            conditional_defs.add(child.name)
                    collect(child, qual + ".", conditional)
                elif isinstance(child, ast.ClassDef):
                    collect(child, prefix + child.name + ".", conditional)
                elif isinstance(child, (ast.If, ast.Try)) or (
                        hasattr(ast, "TryStar")
                        and isinstance(child, ast.TryStar)):
                    collect(child, prefix, True)
                else:
                    collect(child, prefix, conditional)

        collect(tree, "", False)

        # Definition sites: wrapper-returning functions.
        for info in all_funcs:
            inner, wrapped = info.wrapper_for()
            if inner is None:
                if info.conditional_return:
                    unknown += 1
                continue
            sites += 1
            if info.inner_counts.get(inner.name, 0) > 1:
                add(path, info.qualname, "duplicate_wrapper_definition",
                    inner.name)
            # Metadata: wraps decorator / update_wrapper / manual.
            metadata = None  # "ok" | "wrong" | "partial" | "shadowed"
            for dec in inner.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func,
                                                            ast.Name):
                    if dec.func.id in wraps_names:
                        if dec.args and isinstance(dec.args[0], ast.Name) \
                                and dec.args[0].id == wrapped:
                            metadata = "ok"
                        elif dec.args:
                            metadata = "wrong"
                        else:
                            metadata = "wrong"
                    elif dec.func.id in shadowed:
                        metadata = "shadowed"
                elif isinstance(dec, ast.Attribute) \
                        and dec.attr == "wraps":
                    metadata = "unknown_attr"
            for n in _own_nodes(info.node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) \
                        and n.func.id in update_names and len(n.args) >= 2 \
                        and isinstance(n.args[0], ast.Name) \
                        and n.args[0].id == inner.name:
                    if isinstance(n.args[1], ast.Name) \
                            and n.args[1].id == wrapped:
                        metadata = "ok"
                    else:
                        metadata = "wrong"
                if isinstance(n, ast.Assign):
                    for target in n.targets:
                        if isinstance(target, ast.Attribute) \
                                and isinstance(target.value, ast.Name) \
                                and target.value.id == inner.name:
                            if target.attr == "__wrapped__" \
                                    and isinstance(n.value, ast.Name) \
                                    and n.value.id == wrapped:
                                metadata = "ok"
                            elif target.attr in ("__name__", "__doc__",
                                                 "__wrapped__",
                                                 "__module__"):
                                metadata = metadata or "partial"
            if metadata == "ok":
                safe["wraps_present"] += 1
            elif metadata == "wrong":
                add(path, info.qualname, "wraps_wrong_target", wrapped)
            elif metadata in ("partial", "shadowed", "unknown_attr"):
                unknown += 1
            else:
                add(path, info.qualname, "missing_wraps", wrapped)
            # Result fate.
            if _returns_call(inner, wrapped):
                safe["result_returned"] += 1
            elif _discards_call(inner, wrapped) \
                    and not _returns_value(inner) \
                    and not _raises(inner):
                add(path, info.qualname, "wrapper_drops_result", wrapped)

        # Application sites: same-source decorator on a def/class.
        def resolve(name):
            candidates = module_defs.get(name, [])
            if len(candidates) != 1 or name in conditional_defs:
                return None, bool(candidates)
            return candidates[0], False

        targets = []

        def collect_targets(node, prefix):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef,
                                      ast.AsyncFunctionDef,
                                      ast.ClassDef)):
                    targets.append((child, f"{prefix}{child.name}"))
                    collect_targets(child, f"{prefix}{child.name}.")
                else:
                    collect_targets(child, prefix)

        collect_targets(tree, "")

        for target, qual in targets:
            for dec in target.decorator_list:
                factory = isinstance(dec, ast.Call)
                name_node = dec.func if factory else dec
                if not isinstance(name_node, ast.Name):
                    continue  # foreign/attribute: outside denominator
                info, ambiguous = resolve(name_node.id)
                if info is None:
                    if ambiguous:
                        unknown += 1
                    continue
                sites += 1
                if info.is_async:
                    add(path, qual, "async_decorator_mismatch",
                        name_node.id)
                    continue
                if not factory:
                    if info.required > 1 or info.capacity == 0 \
                            or info.kwonly_required:
                        add(path, qual, "decorator_arity", name_node.id)
                        continue
                    if info.is_factory():
                        add(path, qual, "decorator_arity",
                            f"{name_node.id}:factory_without_call")
                        continue
                    safe["arity_correct_application"] += 1
                    if info.returns_none:
                        add(path, qual, "decorator_returns_none",
                            name_node.id)
                    elif info.returned_inners or info.returns_param:
                        safe["decorator_returns_callable"] += 1
                else:
                    supplied = len(dec.args)
                    starred = any(isinstance(a, ast.Starred)
                                  for a in dec.args)
                    kw_names = [k.arg for k in dec.keywords]
                    if starred or None in kw_names:
                        unknown += 1
                        continue
                    param_names = set(info.param_names)
                    bad_kw = [k for k in kw_names
                              if k not in param_names
                              and info.node.args.kwarg is None]
                    covered = supplied + len(
                        [k for k in kw_names if k in param_names])
                    if bad_kw or covered < info.required \
                            or (info.capacity is not None
                                and supplied > info.capacity):
                        add(path, qual, "decorator_arity", name_node.id)
                        continue
                    safe["arity_correct_application"] += 1
                    if info.returns_none:
                        add(path, qual, "decorator_returns_none",
                            f"{name_node.id}:factory")
                        continue
                    if info.returned_inners or info.returns_param:
                        safe["decorator_returns_callable"] += 1
                # Async wrapper around a provably sync function target.
                inner, wrapped = info.wrapper_for()
                if inner is not None and isinstance(
                        target, ast.FunctionDef):
                    if isinstance(inner, ast.AsyncFunctionDef):
                        add(path, qual, "async_decorator_mismatch",
                            name_node.id)
                    elif isinstance(target, ast.FunctionDef):
                        safe["async_matched"] += 1
                elif inner is not None and isinstance(
                        target, ast.AsyncFunctionDef):
                    if isinstance(inner, ast.AsyncFunctionDef) \
                            or _returns_call(inner, wrapped):
                        safe["async_matched"] += 1

    unused = [e for e in exclusions if e not in excluded_hits]
    if sites == 0 and not findings:
        verdict = "unknown" if unknown else "no_sites"
    elif findings:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "sites": sites, "safe": safe, "exempted": exempted,
            "exclusions_used": sorted(excluded_hits),
            "exclusions_unused": unused}


def check_ratchet(baseline_ids, result):
    """Tighten-only: current finding ids must be a subset of the baseline."""
    if not isinstance(baseline_ids, (list, tuple, set)) \
            or not isinstance(result, dict):
        return {"verdict": "bad_input"}
    if result.get("verdict") in ("bad_input", "no_sources", "unknown",
                                 "no_sites"):
        return {"verdict": "unknown_scan", "passed": False}
    current = {f["id"] for f in result.get("findings", [])}
    baseline = set(baseline_ids)
    new = sorted(current - baseline)
    return {"verdict": "regression" if new else "ok", "passed": not new,
            "new": new, "fixed": sorted(baseline - current),
            "current_total": len(current), "baseline_total": len(baseline)}
