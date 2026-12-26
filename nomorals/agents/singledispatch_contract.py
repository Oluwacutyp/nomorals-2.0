"""Singledispatch-contract ratchet (Workshop 97).

Pure stdlib, parse-only judge over path->text sources.  Finds
same-source ``functools.singledispatch`` / ``singledispatchmethod``
definitions and their ``register`` sites that break the dispatch
contract in ways CPython rejects at decoration time, silently
overwrites, or dispatches somewhere the author did not intend:

- ``register`` with a provably non-type first argument
  (``@f.register(1)``, ``@f.register("int")``, ``@f.register(list[int])``,
  a tuple of types, a same-source function): ``TypeError: Invalid
  first argument to register()``.  A union of types
  (``int | str``, ``Union[int, str]``, ``Optional[int]``) is legal
  since 3.11, counted safe;
- bare ``@f.register`` on an implementation whose dispatch parameter
  has no annotation, or an annotation that is provably not a class
  (``x: 1``, ``x: list[int]``, ``x: "list[int]"``): ``TypeError`` at
  decoration.  ``x: "int"`` and ``x: int | str`` are legal, counted
  safe;
- registering the same dispatch type twice (including a union
  component re-registered later): the second implementation silently
  replaces the first in the registry;
- plain ``@singledispatch`` inside a class body: the wrapper is a
  plain function, so it binds ``self`` and dispatches on the
  *instance* type -- implementations registered for argument types
  are unreachable.  ``@singledispatchmethod`` is the method form,
  counted safe; conversely ``singledispatchmethod`` at module level
  produces an object that is not callable;
- async mismatch: an async generic with a sync implementation
  (``ValueError: a coroutine was expected``) or a sync generic with
  an async implementation (callers get a coroutine they never
  awaited);
- an implementation that cannot accept the generic's required
  positional arguments (``def f(x, y)`` with ``@f.register(int)``
  ``def _(x)``): dispatch passes every argument through;
- malformed shapes: ``singledispatch()`` / extra or keyword
  arguments, a generic with no positional parameter to dispatch on,
  ``register()`` with no / too many / keyword arguments, a provably
  non-callable implementation in ``register(T, impl)``;
- a generic name redefined later in the same scope (plain or
  generic): the first registry is silently discarded.

Safe counterparts are counted beside findings: plain generics,
method generics, explicit and bare-annotation registers, union
registers, and matched async pairs.  Anything unprovable -- a
``singledispatch`` name not provably imported from ``functools``,
shadowed markers, stacked decorators, nested/conditional
definitions, ambiguous duplicate implementation names, foreign
annotation names in strings, parse errors -- is counted unknown,
never guessed, and blocks a clean verdict.  ``register`` sites on
names that are not same-source generics (``atexit.register``,
cross-module generics) are residuals outside the denominator, never
counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"singledispatch", "singledispatchmethod"}
UNION_HEADS = {"Union", "Optional", "Annotated"}
BUILTIN_TYPES = {
    "object", "dict", "list", "set", "frozenset", "tuple", "str",
    "bytes", "bytearray", "int", "float", "bool", "complex", "type",
    "BaseException", "Exception", "type(None)",
}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _literal(node):
    try:
        return True, ast.literal_eval(node)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return False, None


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _positional(fn):
    return list(fn.args.posonlyargs) + list(fn.args.args)



def scan(sources, *, include_tests=False, exclusions=()):
    """Judge singledispatch contracts in ``sources`` (path -> text).

    Denominator is same-source generic definitions plus judged
    register sites on them.  Returns a dict with
    verdict/findings/unknown/sites/safe/exempted and exclusion
    accounting.  Garbage input is ``bad_input``; an empty mapping is
    ``no_sources``; zero judged sites is ``no_sites``, never clean.
    """
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}, "exempted": 0,
                "exclusions_used": [], "exclusions_unused": []}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}, "exempted": 0,
                "exclusions_used": [],
                "exclusions_unused": list(exclusions or ())}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"generic": 0, "method_generic": 0, "register": 0,
            "bare_register": 0, "union_register": 0,
            "async_generic": 0}
    excluded_hits = set()
    seen = {}

    def add(path, qualname, kind, detail):
        key = (path, qualname, kind, detail)
        occurrence = seen.get(key, 0)
        seen[key] = occurrence + 1
        fid = _identity(path, qualname, kind, detail, occurrence)
        if fid in exclusions:
            excluded_hits.add(fid)
            return True
        findings.append({"id": fid, "path": path, "qualname": qualname,
                         "kind": kind, "detail": detail})
        return True

    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown += 1
            continue

        # --- imports / shadowing -------------------------------------
        marker_alias = {}      # local name -> marker
        functools_alias = set()
        imported = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module == "functools":
                for a in stmt.names:
                    if a.name in MARKERS:
                        marker_alias[a.asname or a.name] = a.name
                    imported.add(a.asname or a.name)
            elif isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    if a.name != "*":
                        imported.add(a.asname or a.name)
            elif isinstance(stmt, ast.Import):
                for a in stmt.names:
                    local = a.asname or a.name.split(".")[0]
                    imported.add(local)
                    if a.name == "functools":
                        functools_alias.add(local)
        shadowed = set()
        for stmt in tree.body:
            names = []
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                names = [stmt.name]
            elif isinstance(stmt, ast.Assign):
                names = [t.id for t in stmt.targets
                         if isinstance(t, ast.Name)]
            for n in names:
                if n in marker_alias or n in functools_alias:
                    shadowed.add(n)
        for n in shadowed:
            marker_alias.pop(n, None)
            functools_alias.discard(n)

        module_classes = {s.name for s in tree.body
                          if isinstance(s, ast.ClassDef)}
        module_funcs = {}
        for s in tree.body:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                module_funcs.setdefault(s.name, []).append(s)
        module_vars = set()
        for s in tree.body:
            if isinstance(s, ast.Assign):
                for t in s.targets:
                    if isinstance(t, ast.Name):
                        module_vars.add(t.id)

        def marker_of(node):
            """Marker name for a decorator/call func, else None."""
            if isinstance(node, ast.Name):
                return marker_alias.get(node.id)
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in functools_alias \
                    and node.attr in MARKERS:
                return node.attr
            return None

        def marker_like(node):
            """Unproven singledispatch-looking name/attribute."""
            if isinstance(node, ast.Name) and node.id in MARKERS:
                return True
            if isinstance(node, ast.Attribute) and node.attr in MARKERS:
                return True
            return False

        # --- type-expression judging ---------------------------------
        # Returns (status, keys): status in ok/finding/unknown;
        # keys are dispatch-type names (union expanded).
        def judge_type(node, *, annotation=False):
            if isinstance(node, ast.BinOp) \
                    and isinstance(node.op, ast.BitOr):
                keys = []
                for side in (node.left, node.right):
                    st, ks = judge_type(side, annotation=annotation)
                    if st != "ok":
                        return st, []
                    keys.extend(ks)
                return "ok", keys
            if isinstance(node, ast.Subscript):
                head = _dotted(node.value)
                head_name = head.rsplit(".", 1)[-1] if head else None
                if head_name in UNION_HEADS:
                    if head_name == "Annotated":
                        return judge_type(node.slice,
                                          annotation=annotation) \
                            if not isinstance(node.slice, ast.Tuple) \
                            else judge_type(node.slice.elts[0],
                                            annotation=annotation)
                    elts = node.slice.elts \
                        if isinstance(node.slice, ast.Tuple) \
                        else [node.slice]
                    keys = []
                    for e in elts:
                        st, ks = judge_type(e, annotation=annotation)
                        if st != "ok":
                            return st, []
                        keys.extend(ks)
                    if head_name == "Optional":
                        keys.append("type(None)")
                    return "ok", keys
                # list[int] and friends are not classes.
                if head_name in BUILTIN_TYPES or head in module_classes:
                    return "finding", []
                return "unknown", []
            if isinstance(node, ast.Name):
                if node.id in module_funcs or (
                        node.id in module_vars
                        and node.id not in module_classes
                        and node.id not in imported):
                    return "finding", []
                return "ok", [node.id]
            if isinstance(node, ast.Attribute):
                dotted = _dotted(node)
                return ("ok", [dotted]) if dotted else ("unknown", [])
            if isinstance(node, ast.Constant) \
                    and isinstance(node.value, str) and annotation:
                try:
                    inner = ast.parse(node.value, mode="eval").body
                except SyntaxError:
                    return "unknown", []
                # A bare unknown name in a string annotation may be a
                # forward reference we cannot resolve: unknown, unless
                # builtin / same-source / imported.
                names = [n.id for n in ast.walk(inner)
                         if isinstance(n, ast.Name)]
                for n in names:
                    if n not in BUILTIN_TYPES and n not in module_classes \
                            and n not in imported and n not in UNION_HEADS:
                        return "unknown", []
                return judge_type(inner, annotation=True)
            ok, _val = _literal(node)
            if ok:
                return "finding", []
            if isinstance(node, (ast.Tuple, ast.List, ast.Set, ast.Dict,
                                 ast.Lambda)):
                return "finding", []
            return "unknown", []

        # --- scope processing ----------------------------------------
        def process_scope(body, scope_qual, in_class, class_funcs):
            nonlocal unknown, sites
            generics = {}   # name -> record

            def func_lookup(name):
                cands = class_funcs.get(name) or module_funcs.get(name) \
                    or []
                return cands[0] if len(cands) == 1 else None

            def judge_impl(record, impl_node, qualname):
                """Async/arity checks; returns finding count."""
                bad = 0
                fn = None
                if isinstance(impl_node, (ast.FunctionDef,
                                          ast.AsyncFunctionDef)):
                    fn = impl_node
                elif isinstance(impl_node, ast.Name):
                    fn = func_lookup(impl_node.id)
                    if fn is None and impl_node.id not in imported:
                        unknown_inc()
                        return 0
                elif isinstance(impl_node, ast.Lambda):
                    fn = impl_node
                if fn is None:
                    return 0
                impl_async = isinstance(fn, ast.AsyncFunctionDef)
                if record["async"] is not None \
                        and impl_async != record["async"]:
                    add(path, qualname, "async_mismatch",
                        "async_generic_sync_impl" if record["async"]
                        else "sync_generic_async_impl")
                    bad += 1
                if record["required"] is not None \
                        and fn.args.vararg is None:
                    capacity = len(_positional(fn)) \
                        if not isinstance(fn, ast.Lambda) \
                        else len(fn.args.posonlyargs) + len(fn.args.args)
                    if capacity < record["required"]:
                        add(path, qualname, "impl_arity_mismatch",
                            f"{capacity}<{record['required']}")
                        bad += 1
                return bad

            def unknown_inc():
                nonlocal unknown
                unknown += 1

            def judge_register(record, qualname, explicit, impl_node,
                               bare_impl_fn=None):
                """One register site. explicit=None means bare form."""
                nonlocal sites
                sites += 1
                bad = 0
                keys = None
                union = False
                if explicit is not None:
                    if isinstance(explicit, ast.Lambda):
                        add(path, qualname, "register_no_annotation",
                            "lambda")
                        bad += 1
                    elif isinstance(explicit, ast.Name) \
                            and explicit.id in module_funcs \
                            and impl_node is None:
                        # f.register(impl_fn): bare form by name.
                        return judge_bare(record, qualname,
                                          func_lookup(explicit.id),
                                          explicit.id)
                    else:
                        st, keys = judge_type(explicit)
                        if st == "finding":
                            add(path, qualname, "register_non_type",
                                ast.unparse(explicit)[:40])
                            bad += 1
                            keys = None
                        elif st == "unknown":
                            unknown_inc()
                            keys = None
                        union = bool(keys) and len(keys) > 1
                else:
                    return judge_bare(record, qualname, bare_impl_fn,
                                      qualname, already_counted=True)
                if impl_node is not None:
                    ok, _ = _literal(impl_node)
                    if ok or isinstance(impl_node, (ast.List, ast.Tuple,
                                                    ast.Dict, ast.Set)):
                        add(path, qualname, "register_non_callable_impl",
                            type(_).__name__ if ok else "literal")
                        bad += 1
                    else:
                        bad += judge_impl(record, impl_node, qualname)
                if keys:
                    for k in keys:
                        if k in record["registry"]:
                            add(path, qualname, "duplicate_register", k)
                            bad += 1
                        record["registry"].add(k)
                if not bad:
                    safe["register"] += 1
                    if union:
                        safe["union_register"] += 1
                return bad

            def judge_bare(record, qualname, fn, detail,
                           already_counted=False):
                nonlocal sites
                if not already_counted:
                    sites += 1
                bad = 0
                if fn is None:
                    unknown_inc()
                    return 0
                pos = _positional(fn)
                idx = 1 if record["method"] else 0
                if len(pos) <= idx and fn.args.vararg is None:
                    add(path, qualname, "register_no_annotation",
                        "no_dispatch_param")
                    bad += 1
                    keys = None
                else:
                    param = pos[idx] if len(pos) > idx else None
                    ann = param.annotation if param is not None else None
                    if ann is None:
                        add(path, qualname, "register_no_annotation",
                            param.arg if param else "vararg")
                        bad += 1
                        keys = None
                    else:
                        st, keys = judge_type(ann, annotation=True)
                        if st == "finding":
                            add(path, qualname,
                                "register_annotation_non_type",
                                ast.unparse(ann)[:40])
                            bad += 1
                            keys = None
                        elif st == "unknown":
                            unknown_inc()
                            keys = None
                bad += judge_impl(record, fn, qualname)
                if keys:
                    for k in keys:
                        if k in record["registry"]:
                            add(path, qualname, "duplicate_register", k)
                            bad += 1
                        record["registry"].add(k)
                if not bad:
                    safe["register"] += 1
                    safe["bare_register"] += 1
                    if keys and len(keys) > 1:
                        safe["union_register"] += 1
                return bad

            def make_generic(name, marker, fn, qualname):
                nonlocal sites
                sites += 1
                bad = 0
                method = marker == "singledispatchmethod"
                if method and not in_class:
                    add(path, qualname,
                        "singledispatchmethod_outside_class", name)
                    bad += 1
                if not method and in_class:
                    add(path, qualname, "singledispatch_in_class", name)
                    bad += 1
                required = None
                is_async = None
                if fn is not None:
                    is_async = isinstance(fn, ast.AsyncFunctionDef)
                    pos = _positional(fn) \
                        if not isinstance(fn, ast.Lambda) \
                        else list(fn.args.posonlyargs) + list(fn.args.args)
                    need = 2 if method and in_class else 1
                    if len(pos) < need and fn.args.vararg is None:
                        add(path, qualname, "singledispatch_shape",
                            "no_dispatch_param")
                        bad += 1
                    required = (len(pos) - len(fn.args.defaults)) \
                        if not isinstance(fn, ast.Lambda) \
                        else len(pos) - len(fn.args.defaults)
                if name in generics:
                    add(path, qualname, "generic_overwritten", name)
                    bad += 1
                generics[name] = {"method": method, "async": is_async,
                                  "required": required, "registry": set()}
                if not bad:
                    safe["method_generic" if method else "generic"] += 1
                    if is_async:
                        safe["async_generic"] += 1
                return generics[name]

            def overwrite_check(name, qualname):
                if name in generics:
                    add(path, qualname, "generic_overwritten", name)
                    del generics[name]

            def judge_call_register(call, scope_qual, generics,
                                    judge_register):
                nonlocal sites
                rec = generics[call.func.value.id]
                qualname = f"{scope_qual}.{call.func.value.id}" \
                    if scope_qual else call.func.value.id
                if call.keywords or not (1 <= len(call.args) <= 2):
                    sites += 1
                    add(path, qualname, "register_shape",
                        f"args={len(call.args)}")
                    return
                if len(call.args) == 1:
                    judge_register(rec, qualname, call.args[0], None)
                else:
                    judge_register(rec, qualname, call.args[0],
                                   call.args[1])


            for stmt in body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    qualname = f"{scope_qual}.{stmt.name}" \
                        if scope_qual else stmt.name
                    decs = stmt.decorator_list
                    generic_decs = [d for d in decs if marker_of(d)]
                    register_decs = []
                    other_decs = []
                    for d in decs:
                        if marker_of(d):
                            continue
                        target = d.func if isinstance(d, ast.Call) else d
                        if isinstance(target, ast.Attribute) \
                                and target.attr == "register" \
                                and isinstance(target.value, ast.Name) \
                                and target.value.id in generics:
                            register_decs.append(d)
                        elif isinstance(d, ast.Call) and marker_of(d.func):
                            generic_decs.append(d)  # call form, judged below
                        else:
                            other_decs.append(d)
                    if generic_decs:
                        if len(decs) > 1 or len(generic_decs) > 1:
                            unknown_inc()
                            overwrite_check(stmt.name, qualname)
                            continue
                        d = generic_decs[0]
                        if isinstance(d, ast.Call):
                            sites += 1
                            add(path, qualname, "singledispatch_shape",
                                "decorator_call_form")
                            overwrite_check(stmt.name, qualname)
                            continue
                        make_generic(stmt.name, marker_of(d), stmt,
                                     qualname)
                        continue
                    if register_decs:
                        if other_decs:
                            unknown_inc()
                        for d in register_decs:
                            rec = generics[d.func.value.id] \
                                if isinstance(d, ast.Call) \
                                else generics[d.value.id]
                            if isinstance(d, ast.Call):
                                if len(d.args) != 1 or d.keywords:
                                    sites += 1
                                    add(path, qualname, "register_shape",
                                        f"args={len(d.args)}")
                                    continue
                                judge_register(rec, qualname, d.args[0],
                                               stmt)
                            else:
                                judge_register(rec, qualname, None, None,
                                               bare_impl_fn=stmt)
                        continue
                    if any(marker_like(d) or (isinstance(d, ast.Call)
                                              and marker_like(d.func))
                           for d in decs):
                        unknown_inc()
                    overwrite_check(stmt.name, qualname)
                    for node in ast.walk(stmt):
                        if node is not stmt and isinstance(
                                node, (ast.FunctionDef,
                                       ast.AsyncFunctionDef)) and any(
                                marker_of(d) or marker_like(d)
                                for d in node.decorator_list):
                            unknown_inc()
                elif isinstance(stmt, ast.ClassDef) and not in_class:
                    overwrite_check(stmt.name, stmt.name)
                    cfuncs = {}
                    for s in stmt.body:
                        if isinstance(s, (ast.FunctionDef,
                                          ast.AsyncFunctionDef)):
                            cfuncs.setdefault(s.name, []).append(s)
                    process_scope(stmt.body, stmt.name, True, cfuncs)
                elif isinstance(stmt, ast.ClassDef) and in_class:
                    # Nested class: generics inside are unprovable.
                    for node in ast.walk(stmt):
                        if isinstance(node, (ast.FunctionDef,
                                             ast.AsyncFunctionDef)) \
                                and any(marker_of(d) or marker_like(d)
                                        for d in node.decorator_list):
                            unknown_inc()
                elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    value = stmt.value
                    targets = stmt.targets if isinstance(stmt, ast.Assign) \
                        else [stmt.target]
                    tnames = [t.id for t in targets
                              if isinstance(t, ast.Name)]
                    if isinstance(value, ast.Call) and marker_of(value.func):
                        marker = marker_of(value.func)
                        qualname = f"{scope_qual}.{tnames[0]}" \
                            if scope_qual and tnames else \
                            (tnames[0] if tnames else "?")
                        if len(value.args) != 1 or value.keywords \
                                or not tnames:
                            sites += 1
                            add(path, qualname, "singledispatch_shape",
                                f"args={len(value.args)}")
                            continue
                        arg = value.args[0]
                        fn = None
                        if isinstance(arg, ast.Lambda):
                            fn = arg
                        elif isinstance(arg, ast.Name):
                            fn = func_lookup(arg.id)
                            if fn is None and arg.id not in imported:
                                unknown_inc()
                        else:
                            unknown_inc()
                        make_generic(tnames[0], marker, fn, qualname)
                    elif isinstance(value, ast.Call) \
                            and isinstance(value.func, ast.Attribute) \
                            and value.func.attr == "register" \
                            and isinstance(value.func.value, ast.Name) \
                            and value.func.value.id in generics:
                        judge_call_register(value, scope_qual, generics,
                                            judge_register)
                    else:
                        for n in tnames:
                            q = f"{scope_qual}.{n}" if scope_qual else n
                            overwrite_check(n, q)
                elif isinstance(stmt, ast.Expr) \
                        and isinstance(stmt.value, ast.Call) \
                        and isinstance(stmt.value.func, ast.Attribute) \
                        and stmt.value.func.attr == "register" \
                        and isinstance(stmt.value.func.value, ast.Name) \
                        and stmt.value.func.value.id in generics:
                    judge_call_register(stmt.value, scope_qual, generics,
                                        judge_register)
                else:
                    # Conditional/nested generic or register definitions.
                    for node in ast.walk(stmt):
                        if isinstance(node, (ast.FunctionDef,
                                             ast.AsyncFunctionDef)) \
                                and any(marker_of(d) or marker_like(d)
                                        or (isinstance(d, ast.Call)
                                            and marker_of(d.func))
                                        for d in node.decorator_list):
                            unknown_inc()

        process_scope(tree.body, "", False, {})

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
    """Tighten-only: current finding ids must be a subset of baseline."""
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
            "current_total": len(current),
            "baseline_total": len(baseline)}
