"""Weak-reference contract ratchet (Workshop 100).

Pure stdlib, parse-only judge over path->text sources.  Finds
``weakref`` uses that break the weak-reference contract in ways
CPython rejects at construction / call time, rejects later when
the referent dies, or that silently keep the referent alive:

- call shape: ``ref`` / ``proxy`` / ``WeakMethod`` take one or two
  positional arguments and no keywords; ``getweakrefcount`` /
  ``getweakrefs`` take exactly one positional argument and no
  keywords; ``finalize`` needs at least the object and the
  callable; the weak collections take at most one positional
  argument (``WeakSet`` also rejects keywords);
- a provably non-weak-referenceable target for ``ref`` /
  ``proxy`` / ``finalize``: a literal ``int`` / ``str`` /
  ``bytes`` / ``bool`` / ``float`` / ``complex`` / ``None`` /
  ``list`` / ``dict`` / ``tuple`` / ``bytearray``, a name bound
  to one, a call to a builtin constructor returning one
  (``object()`` included), or an instance of a same-source
  ``__slots__`` class with no ``__weakref__`` slot and no
  weak-referenceable base.  ``set`` / ``frozenset`` targets,
  functions, classes and ordinary instances are legal, counted
  safe;
- a callback that cannot run when the referent dies: a provably
  non-callable literal, a same-source ``async def`` (its
  coroutine is never awaited), or a same-source function /
  lambda that cannot accept the one positional argument a
  ``ref`` / ``proxy`` / ``WeakMethod`` callback is called with.
  For ``finalize`` the callable is judged against the arguments
  actually supplied;
- ``WeakMethod`` on a provably non-bound-method: a literal, a
  plain same-source function, a lambda, a class or an instance
  (``TypeError: argument should be a bound method``).  An
  attribute access may be a bound method and is not judged;
- weak-collection members that cannot be held: a
  ``WeakKeyDictionary`` key or ``WeakSet`` element that is
  provably non-weak-referenceable or unhashable (including an
  instance of a same-source class defining ``__eq__`` without
  ``__hash__``), a ``WeakValueDictionary`` value that is
  provably non-weak-referenceable, judged in literal
  constructions, subscript assignment, ``add`` / ``update`` /
  ``setdefault`` on provable receivers, and keyword members
  (a ``WeakKeyDictionary`` keyword key is a ``str`` and always
  rejected; ``WeakValueDictionary`` keyword values are judged
  like other values);
- ``finalize`` keeping its own object alive: the callable is a
  bound method of the object, the object is passed among the
  callable's arguments, or a lambda callable captures it, so
  the finalizer can never fire while the registration lives;
- subclassing ``ProxyType`` / ``CallableProxyType``:
  ``TypeError: type 'weakref.ProxyType' is not an acceptable
  base type``.

Safe counterparts are counted beside findings.  A dynamic
target, callback or member that cannot be proven either way is
counted ``dynamic_skipped``, never guessed and never counted
as proven safe for that aspect; the site is still judged for
shape and for every provable aspect.  Anything that makes the
site itself unjudgeable -- a shadowed marker name, starred or
``**`` arguments, an ambiguous same-source callback, a nested
proxy-type subclass, parse errors -- is counted unknown and
blocks a clean verdict.  Method calls on receivers that are
not provable same-source weak collections are residuals
outside the denominator, never counted safe.  Cross-module
targets, callbacks and classes are named residuals.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"ref", "proxy", "WeakMethod", "WeakKeyDictionary",
           "WeakValueDictionary", "WeakSet", "finalize",
           "getweakrefcount", "getweakrefs", "ProxyType",
           "CallableProxyType", "ReferenceType", "CallableRefType"}
COLLECTIONS = {"WeakKeyDictionary", "WeakValueDictionary", "WeakSet"}
PROXY_BASES = {"ProxyType", "CallableProxyType"}
BAD_LITERAL_TYPES = (bool, int, float, complex, str, bytes,
                     bytearray, list, dict, tuple, type(None))
BAD_CONSTRUCTORS = {"object", "list", "dict", "tuple", "str", "int",
                    "float", "bool", "bytes", "bytearray", "complex",
                    "range", "slice"}
OK_CONSTRUCTORS = {"set", "frozenset"}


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


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge weak-reference contracts in ``sources`` (path -> text).

    Denominator is judged ``weakref`` marker calls, module-level
    proxy-type subclass definitions, and member mutations on
    provable same-source weak collections.  Returns a dict with
    verdict/findings/unknown/dynamic_skipped/sites/safe/exempted
    and exclusion accounting.  Garbage input is ``bad_input``; an
    empty mapping is ``no_sources``; zero judged sites is
    ``no_sites``, never clean.
    """
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0,
                "dynamic_skipped": 0, "sites": 0, "safe": {},
                "exempted": 0, "exclusions_used": [],
                "exclusions_unused": []}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0,
                "dynamic_skipped": 0, "sites": 0, "safe": {},
                "exempted": 0, "exclusions_used": [],
                "exclusions_unused": list(exclusions or ())}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    dynamic_skipped = 0
    sites = 0
    exempted = 0
    safe = {"ref": 0, "proxy": 0, "weak_method": 0, "finalize": 0,
            "weak_key_dict": 0, "weak_value_dict": 0, "weak_set": 0,
            "getweakrefcount": 0, "getweakrefs": 0,
            "collection_mutation": 0}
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
        return False

    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            unknown += 1
            continue

        markers = {}
        module_alias = set()
        shadowed = set()
        defined = set()
        classes = {}          # name -> ClassDef (module level, unique)
        ambiguous_classes = set()
        functions = {}        # name -> FunctionDef (any level, unique)
        ambiguous_functions = set()

        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    if a.name == "weakref":
                        module_alias.add(a.asname or "weakref")
                    elif (a.asname or a.name.split(".")[0]) in MARKERS:
                        shadowed.add(a.asname or a.name.split(".")[0])
            elif isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    bound = a.asname or a.name
                    if stmt.module == "weakref" and a.name in MARKERS:
                        markers[bound] = a.name
                        shadowed.discard(bound)
                    elif bound in MARKERS:
                        shadowed.add(bound)
                        markers.pop(bound, None)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                defined.add(stmt.name)
                if stmt.name in markers or stmt.name in MARKERS:
                    shadowed.add(stmt.name)
                    markers.pop(stmt.name, None)
                if stmt.name in module_alias:
                    module_alias.discard(stmt.name)
                if isinstance(stmt, ast.ClassDef):
                    if stmt.name in classes:
                        ambiguous_classes.add(stmt.name)
                    classes[stmt.name] = stmt
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) \
                                and isinstance(n.ctx, ast.Store):
                            defined.add(n.id)
                            if n.id in markers or n.id in MARKERS:
                                shadowed.add(n.id)
                                markers.pop(n.id, None)
                            if n.id in module_alias:
                                module_alias.discard(n.id)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in functions:
                    ambiguous_functions.add(node.name)
                functions[node.name] = node

        def marker_of(node, shadowed_locals):
            if isinstance(node, ast.Name):
                if node.id in shadowed_locals:
                    return "shadowed" if node.id in markers \
                        or node.id in MARKERS else None
                if node.id in markers:
                    return markers[node.id]
                if node.id in shadowed:
                    return "shadowed"
                return None
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in module_alias \
                    and node.value.id not in shadowed_locals \
                    and node.attr in MARKERS:
                return node.attr
            return None

        # ---- same-source class facts --------------------------------
        def class_slots(cls):
            """Slot names, or None when no provable __slots__."""
            for stmt in cls.body:
                if isinstance(stmt, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "__slots__"
                        for t in stmt.targets):
                    ok, val = _literal(stmt.value)
                    if ok and isinstance(val, (tuple, list)) and all(
                            isinstance(v, str) for v in val):
                        return set(val)
                    if ok and isinstance(val, str):
                        return {val}
                    return set()  # present but unprovable contents
            return None

        def instance_weakrefable(name, depth=0):
            """True/False/None for instances of a same-source class."""
            if depth > 8 or name in ambiguous_classes \
                    or name not in classes:
                return None
            cls = classes[name]
            slots = class_slots(cls)
            if slots is None:
                return True
            if "__weakref__" in slots:
                return True
            base_states = []
            for base in cls.bases:
                if isinstance(base, ast.Name) and base.id == "object":
                    base_states.append(False)
                elif isinstance(base, ast.Name) \
                        and base.id in classes:
                    base_states.append(
                        instance_weakrefable(base.id, depth + 1))
                else:
                    base_states.append(None)
            if any(s is True for s in base_states):
                return True
            if base_states and all(s is False for s in base_states):
                return False
            if not base_states:
                return False
            return None

        def instance_hashable(name, depth=0):
            """True/False/None for instances of a same-source class."""
            if depth > 8 or name in ambiguous_classes \
                    or name not in classes:
                return None
            cls = classes[name]
            has_eq = False
            hash_state = None
            for stmt in cls.body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    if stmt.name == "__eq__":
                        has_eq = True
                    if stmt.name == "__hash__":
                        hash_state = True
                elif isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name) \
                                and t.id == "__hash__":
                            hash_state = not (
                                isinstance(stmt.value, ast.Constant)
                                and stmt.value.value is None)
            if hash_state is not None:
                return hash_state
            if has_eq:
                return False
            for base in cls.bases:
                if isinstance(base, ast.Name) and base.id in classes:
                    state = instance_hashable(base.id, depth + 1)
                    if state is not None:
                        return state
            return True

        # ---- provable value states ----------------------------------
        def target_state(node, env, shadowed_locals):
            """('bad', typename) / ('ok', '') / ('dynamic', '')."""
            ok, val = _literal(node)
            if ok:
                if isinstance(val, BAD_LITERAL_TYPES):
                    return "bad", type(val).__name__
                return "ok", ""
            if isinstance(node, (ast.List, ast.Dict, ast.Tuple,
                                 ast.ListComp, ast.DictComp,
                                 ast.JoinedStr)):
                kind = {ast.List: "list", ast.Dict: "dict",
                        ast.Tuple: "tuple", ast.ListComp: "list",
                        ast.DictComp: "dict",
                        ast.JoinedStr: "str"}[type(node)]
                return "bad", kind
            if isinstance(node, (ast.Set, ast.SetComp, ast.Lambda)):
                return "ok", ""
            if isinstance(node, ast.Name):
                state = env.get(node.id)
                if state is None:
                    if node.id in classes \
                            and node.id not in ambiguous_classes:
                        return "ok", ""
                    if node.id in functions:
                        return "ok", ""
                    return "dynamic", ""
                if state[0] == "literal":
                    if isinstance(state[1], BAD_LITERAL_TYPES):
                        return "bad", type(state[1]).__name__
                    return "ok", ""
                if state[0] == "bad_target":
                    return "bad", state[1]
                if state[0] == "instance":
                    weak = instance_weakrefable(state[1])
                    if weak is False:
                        return "bad", state[1]
                    if weak is True:
                        return "ok", ""
                    return "dynamic", ""
                if state[0] in ("ok_target", "collection", "class",
                                "func", "lambda"):
                    return "ok", ""
                return "dynamic", ""
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) \
                        and node.func.id not in defined \
                        and node.func.id not in shadowed_locals:
                    if node.func.id in BAD_CONSTRUCTORS:
                        return "bad", node.func.id
                    if node.func.id in OK_CONSTRUCTORS:
                        return "ok", ""
                if isinstance(node.func, ast.Name) \
                        and node.func.id in classes \
                        and node.func.id not in ambiguous_classes:
                    weak = instance_weakrefable(node.func.id)
                    if weak is False:
                        return "bad", node.func.id
                    if weak is True:
                        return "ok", ""
                    return "dynamic", ""
                if marker_of(node.func, shadowed_locals) in MARKERS:
                    return "ok", ""
                return "dynamic", ""
            return "dynamic", ""

        def member_state(node, env, shadowed_locals, need_hash):
            """('bad', detail) / ('ok', '') / ('dynamic', '')."""
            if need_hash:
                ok, val = _literal(node)
                if ok and isinstance(val, (list, dict, set, bytearray)):
                    return "bad", f"unhashable:{type(val).__name__}"
                if isinstance(node, (ast.List, ast.Dict, ast.Set,
                                     ast.ListComp, ast.DictComp,
                                     ast.SetComp)):
                    kind = {ast.List: "list", ast.Dict: "dict",
                            ast.Set: "set", ast.ListComp: "list",
                            ast.DictComp: "dict",
                            ast.SetComp: "set"}[type(node)]
                    return "bad", f"unhashable:{kind}"
                cls_name = None
                if isinstance(node, ast.Call) \
                        and isinstance(node.func, ast.Name) \
                        and node.func.id in classes:
                    cls_name = node.func.id
                elif isinstance(node, ast.Name):
                    state = env.get(node.id)
                    if state and state[0] == "instance":
                        cls_name = state[1]
                if cls_name and instance_hashable(cls_name) is False:
                    return "bad", f"unhashable:{cls_name}"
            state, detail = target_state(node, env, shadowed_locals)
            if state == "bad":
                return "bad", f"non_weakrefable:{detail}"
            return state, ""

        # ---- callback facts -----------------------------------------
        def accepts_positional(fn, count):
            args = fn.args
            pos = list(args.posonlyargs) + list(args.args)
            required = len(pos) - len(args.defaults)
            if count < required:
                return False
            if args.vararg is None and count > len(pos):
                return False
            return True

        def callback_state(node, env, shadowed_locals, supplied=None,
                           supplied_kwargs=()):
            """'bad:detail' / 'ok' / 'dynamic' / 'unknown'.

            supplied=None judges the one-argument callback form;
            otherwise the finalize form with that many positional
            arguments plus supplied_kwargs keyword names.
            """
            ok, val = _literal(node)
            if ok or isinstance(node, (ast.List, ast.Dict, ast.Set,
                                       ast.Tuple, ast.ListComp,
                                       ast.SetComp, ast.DictComp)):
                return "bad:non_callable"
            fn = None
            if isinstance(node, ast.Lambda):
                fn = node
            elif isinstance(node, ast.Name):
                state = env.get(node.id)
                if state and state[0] == "lambda":
                    fn = state[1]
                elif state and state[0] == "literal":
                    return "bad:non_callable"
                elif node.id in ambiguous_functions \
                        and node.id in functions:
                    return "unknown"
                elif node.id in functions:
                    fn = functions[node.id]
                elif node.id in classes:
                    return "dynamic"
                else:
                    return "dynamic"
            else:
                return "dynamic"
            if isinstance(fn, ast.AsyncFunctionDef):
                return "bad:async"
            count = 1 if supplied is None else supplied
            if not accepts_positional(fn, count):
                return "bad:arity"
            kwonly_required = [a.arg for a, d in zip(
                fn.args.kwonlyargs, fn.args.kw_defaults) if d is None]
            if supplied is None:
                if kwonly_required:
                    return "bad:arity"
            else:
                if any(k not in supplied_kwargs
                       for k in kwonly_required):
                    return "bad:arity"
                if fn.args.kwarg is None:
                    allowed = {a.arg for a in
                               list(fn.args.posonlyargs)
                               + list(fn.args.args)
                               + list(fn.args.kwonlyargs)}
                    if any(k not in allowed for k in supplied_kwargs):
                        return "bad:arity"
            return "ok"

        # ---- judges --------------------------------------------------
        def judge_member(node, env, shadowed_locals, qualname,
                         need_hash, where):
            nonlocal dynamic_skipped
            state, detail = member_state(
                node, env, shadowed_locals, need_hash)
            if state == "bad":
                add(path, qualname, "collection_member",
                    f"{where}:{detail}")
                return "finding"
            if state == "dynamic":
                dynamic_skipped += 1
            return "clean"

        def judge_members_from(node, env, shadowed_locals, qualname,
                               canonical):
            """Literal construction/update argument members."""
            result = "clean"
            pairs = []
            elements = []
            if isinstance(node, ast.Dict):
                pairs = [(k, v) for k, v in zip(node.keys, node.values)
                         if k is not None]
                if any(k is None for k in node.keys):
                    pairs = []
            elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
                if canonical == "WeakSet":
                    elements = list(node.elts)
                else:
                    for elt in node.elts:
                        if isinstance(elt, (ast.Tuple, ast.List)) \
                                and len(elt.elts) == 2:
                            pairs.append((elt.elts[0], elt.elts[1]))
            elif isinstance(node, ast.Name):
                state = env.get(node.id)
                if state and state[0] == "literal" \
                        and isinstance(state[1], dict):
                    for k, v in state[1].items():
                        for member, need_hash, where in (
                                (k, canonical == "WeakKeyDictionary",
                                 "key"),
                                (v, False, "value")):
                            if canonical == "WeakKeyDictionary" \
                                    and where == "value":
                                continue
                            if canonical == "WeakValueDictionary" \
                                    and where == "key":
                                continue
                            bad = isinstance(
                                member, BAD_LITERAL_TYPES) or (
                                need_hash and isinstance(
                                    member, (list, dict, set,
                                             bytearray)))
                            if bad:
                                add(path, qualname,
                                    "collection_member",
                                    f"{where}:non_weakrefable:"
                                    f"{type(member).__name__}")
                                result = "finding"
                    return result
                return result
            else:
                return result
            for key, value in pairs:
                if canonical == "WeakKeyDictionary":
                    if judge_member(key, env, shadowed_locals,
                                    qualname, True, "key") \
                            == "finding":
                        result = "finding"
                elif canonical == "WeakValueDictionary":
                    if judge_member(value, env, shadowed_locals,
                                    qualname, False, "value") \
                            == "finding":
                        result = "finding"
            for elt in elements:
                if judge_member(elt, env, shadowed_locals, qualname,
                                True, "element") == "finding":
                    result = "finding"
            return result

        def judge_call(node, qualname, env, shadowed_locals, canonical):
            nonlocal sites, dynamic_skipped
            sites += 1
            starred = any(isinstance(a, ast.Starred) for a in node.args)
            splat = any(kw.arg is None for kw in node.keywords)
            if starred or splat:
                return "unknown"
            result = "clean"

            def shape_bad(detail):
                add(path, qualname, "call_shape", detail)
                return "finding"

            def judge_target(target):
                nonlocal dynamic_skipped
                state, detail = target_state(
                    target, env, shadowed_locals)
                if state == "bad":
                    add(path, qualname, "non_weakrefable_target",
                        f"{canonical}:{detail}")
                    return "finding"
                if state == "dynamic":
                    dynamic_skipped += 1
                return "clean"

            def judge_callback(cb, supplied=None, kwargs=()):
                nonlocal dynamic_skipped
                state = callback_state(
                    cb, env, shadowed_locals, supplied, kwargs)
                if state.startswith("bad:"):
                    add(path, qualname, "callback_contract",
                        f"{canonical}:{state[4:]}")
                    return "finding"
                if state == "dynamic":
                    dynamic_skipped += 1
                    return "clean"
                if state == "unknown":
                    return "unknown"
                return "clean"

            if canonical in ("ref", "proxy", "WeakMethod"):
                if not 1 <= len(node.args) <= 2 or node.keywords:
                    return shape_bad(
                        f"{canonical}:args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                if canonical == "WeakMethod":
                    target = node.args[0]
                    ok, _val = _literal(target)
                    bad = ok or isinstance(
                        target, (ast.List, ast.Dict, ast.Set,
                                 ast.Tuple, ast.Lambda))
                    if isinstance(target, ast.Name):
                        state = env.get(target.id)
                        bad = target.id in functions or (
                            target.id in classes
                            and target.id not in ambiguous_classes) or (
                            state is not None and state[0] in (
                                "literal", "instance", "class",
                                "lambda", "collection"))
                    if bad:
                        add(path, qualname, "weak_method_target",
                            "WeakMethod")
                        result = "finding"
                    elif not isinstance(target, ast.Attribute):
                        dynamic_skipped += 1
                else:
                    if judge_target(node.args[0]) == "finding":
                        result = "finding"
                if len(node.args) == 2:
                    cb = judge_callback(node.args[1])
                    if cb == "finding":
                        result = "finding"
                    elif cb == "unknown" and result == "clean":
                        result = "unknown"
                if result == "clean":
                    safe[{"ref": "ref", "proxy": "proxy",
                          "WeakMethod": "weak_method"}[canonical]] += 1
                return result

            if canonical in ("getweakrefcount", "getweakrefs"):
                if len(node.args) != 1 or node.keywords:
                    return shape_bad(
                        f"{canonical}:args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                safe[canonical] += 1
                return "clean"

            if canonical == "finalize":
                if len(node.args) < 2:
                    return shape_bad(
                        f"finalize:args={len(node.args)}")
                if judge_target(node.args[0]) == "finding":
                    result = "finding"
                kwargs = tuple(kw.arg for kw in node.keywords)
                cb = judge_callback(node.args[1],
                                    supplied=len(node.args) - 2,
                                    kwargs=kwargs)
                if cb == "finding":
                    result = "finding"
                elif cb == "unknown" and result == "clean":
                    result = "unknown"
                target = node.args[0]
                if isinstance(target, ast.Name):
                    func = node.args[1]
                    references = False
                    if isinstance(func, ast.Attribute) \
                            and isinstance(func.value, ast.Name) \
                            and func.value.id == target.id:
                        references = True
                    if isinstance(func, ast.Lambda) and any(
                            isinstance(n, ast.Name)
                            and n.id == target.id
                            and isinstance(n.ctx, ast.Load)
                            for n in ast.walk(func.body)):
                        references = True
                    for extra in list(node.args[2:]) + [
                            kw.value for kw in node.keywords]:
                        if any(isinstance(n, ast.Name)
                               and n.id == target.id
                               and isinstance(n.ctx, ast.Load)
                               for n in ast.walk(extra)):
                            references = True
                    if references:
                        add(path, qualname,
                            "finalize_references_target", "finalize")
                        result = "finding"
                if result == "clean":
                    safe["finalize"] += 1
                return result

            if canonical in COLLECTIONS:
                if len(node.args) > 1 or (
                        canonical == "WeakSet" and node.keywords):
                    return shape_bad(
                        f"{canonical}:args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                if node.args:
                    if judge_members_from(
                            node.args[0], env, shadowed_locals,
                            qualname, canonical) == "finding":
                        result = "finding"
                for kw in node.keywords:
                    if canonical == "WeakKeyDictionary":
                        add(path, qualname, "collection_member",
                            "key:non_weakrefable:str")
                        result = "finding"
                    elif canonical == "WeakValueDictionary":
                        if judge_member(
                                kw.value, env, shadowed_locals,
                                qualname, False, "value") == "finding":
                            result = "finding"
                if result == "clean":
                    safe[{"WeakKeyDictionary": "weak_key_dict",
                          "WeakValueDictionary": "weak_value_dict",
                          "WeakSet": "weak_set"}[canonical]] += 1
                return result

            # ProxyType / CallableProxyType / ReferenceType /
            # CallableRefType construction is not judged.
            sites -= 1
            return "clean"

        def judge_mutation(node, qualname, env, shadowed_locals,
                           canonical, method):
            nonlocal sites
            sites += 1
            starred = any(isinstance(a, ast.Starred) for a in node.args)
            splat = any(kw.arg is None for kw in node.keywords)
            if starred or splat:
                return "unknown"
            result = "clean"
            if method == "add":
                if len(node.args) != 1 or node.keywords:
                    add(path, qualname, "call_shape",
                        f"add:args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                    return "finding"
                result = judge_member(node.args[0], env, shadowed_locals,
                                      qualname, True, "element")
            elif method == "update":
                if len(node.args) > 1:
                    add(path, qualname, "call_shape",
                        f"update:args={len(node.args)}")
                    return "finding"
                if node.args:
                    result = judge_members_from(
                        node.args[0], env, shadowed_locals, qualname,
                        canonical)
                for kw in node.keywords:
                    if canonical == "WeakKeyDictionary":
                        add(path, qualname, "collection_member",
                            "key:non_weakrefable:str")
                        result = "finding"
                    elif canonical == "WeakValueDictionary":
                        if judge_member(
                                kw.value, env, shadowed_locals,
                                qualname, False, "value") == "finding":
                            result = "finding"
            elif method == "setdefault":
                if not 1 <= len(node.args) <= 2 or node.keywords:
                    add(path, qualname, "call_shape",
                        f"setdefault:args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                    return "finding"
                if canonical == "WeakKeyDictionary":
                    result = judge_member(
                        node.args[0], env, shadowed_locals, qualname,
                        True, "key")
                elif canonical == "WeakValueDictionary" \
                        and len(node.args) == 2:
                    result = judge_member(
                        node.args[1], env, shadowed_locals, qualname,
                        False, "value")
            if result == "clean":
                safe["collection_mutation"] += 1
            return result

        # ---- walk -----------------------------------------------------
        def walk(node, qualname, env, shadowed_locals, top=False):
            nonlocal unknown, sites
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                q = f"{qualname}.{node.name}" if qualname else node.name
                for dec in getattr(node, "decorator_list", []):
                    walk(dec, qualname, env, shadowed_locals)
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        canonical = marker_of(base, shadowed_locals)
                        if canonical in PROXY_BASES:
                            if top:
                                sites += 1
                                add(path, qualname,
                                    "proxy_type_subclass", canonical)
                            else:
                                unknown += 1
                        elif canonical == "shadowed":
                            unknown += 1
                        else:
                            walk(base, qualname, env, shadowed_locals)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env, shadowed_locals)
                else:
                    for d in list(node.args.defaults) + \
                            [d for d in node.args.kw_defaults if d]:
                        walk(d, qualname, env, shadowed_locals)
                inner = dict(env)
                inner_shadow = set(shadowed_locals)
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    args = list(node.args.posonlyargs) \
                        + list(node.args.args) + list(node.args.kwonlyargs)
                    if node.args.vararg:
                        args.append(node.args.vararg)
                    if node.args.kwarg:
                        args.append(node.args.kwarg)
                    for a in args:
                        inner.pop(a.arg, None)
                        if a.arg in markers or a.arg in MARKERS \
                                or a.arg in module_alias:
                            inner_shadow.add(a.arg)
                for stmt in node.body:
                    walk(stmt, q, inner, inner_shadow)
                env[node.name] = ("class", node.name) \
                    if isinstance(node, ast.ClassDef) \
                    else ("func", node.name)
                return
            if isinstance(node, ast.If):
                walk(node.test, qualname, env, shadowed_locals)
                for branch in (node.body, node.orelse):
                    branch_env = dict(env)
                    for stmt in branch:
                        walk(stmt, qualname, branch_env,
                             set(shadowed_locals))
                return
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.expr) and not isinstance(
                            child, (ast.List, ast.Tuple)):
                        walk(child, qualname, env, shadowed_locals)
                inner = dict(env)
                if isinstance(node, (ast.For, ast.AsyncFor)):
                    for n in ast.walk(node.target):
                        if isinstance(n, ast.Name):
                            inner.pop(n.id, None)
                for stmt in node.body + node.orelse:
                    walk(stmt, qualname, inner, set(shadowed_locals))
                return
            if isinstance(node, ast.Try) or \
                    (hasattr(ast, "TryStar")
                     and isinstance(node, ast.TryStar)):
                body_env = dict(env)
                for stmt in node.body:
                    walk(stmt, qualname, body_env, set(shadowed_locals))
                for handler in node.handlers:
                    inner = dict(env)
                    if handler.name:
                        inner.pop(handler.name, None)
                    if handler.type is not None:
                        walk(handler.type, qualname, env, shadowed_locals)
                    for stmt in handler.body:
                        walk(stmt, qualname, inner, set(shadowed_locals))
                tail_env = dict(env)
                for stmt in node.orelse + node.finalbody:
                    walk(stmt, qualname, tail_env, set(shadowed_locals))
                return
            if isinstance(node, ast.Call):
                canonical = marker_of(node.func, shadowed_locals)
                if canonical == "shadowed":
                    sites += 1
                    unknown += 1
                    for a in node.args:
                        walk(a, qualname, env, shadowed_locals)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env, shadowed_locals)
                    return
                if canonical in MARKERS:
                    state = judge_call(node, qualname, env,
                                       shadowed_locals, canonical)
                    if state == "unknown":
                        unknown += 1
                    for a in node.args:
                        walk(a, qualname, env, shadowed_locals)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env, shadowed_locals)
                    return
                if isinstance(node.func, ast.Attribute) \
                        and node.func.attr in ("add", "update",
                                               "setdefault") \
                        and isinstance(node.func.value, ast.Name):
                    state_env = env.get(node.func.value.id)
                    if state_env and state_env[0] == "collection":
                        canonical = state_env[1]
                        method = node.func.attr
                        applicable = (
                            (method == "add"
                             and canonical == "WeakSet")
                            or (method == "update")
                            or (method == "setdefault"
                                and canonical != "WeakSet"))
                        if applicable:
                            state = judge_mutation(
                                node, qualname, env, shadowed_locals,
                                canonical, method)
                            if state == "unknown":
                                unknown += 1
                            for a in node.args:
                                walk(a, qualname, env, shadowed_locals)
                            for kw in node.keywords:
                                walk(kw.value, qualname, env,
                                     shadowed_locals)
                            return
            if isinstance(node, (ast.Assign, ast.AnnAssign,
                                 ast.AugAssign, ast.Delete)):
                targets = []
                if isinstance(node, ast.Assign):
                    targets = list(node.targets)
                    walk(node.value, qualname, env, shadowed_locals)
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                    if node.value is not None:
                        walk(node.value, qualname, env, shadowed_locals)
                elif isinstance(node, ast.AugAssign):
                    targets = [node.target]
                    walk(node.value, qualname, env, shadowed_locals)
                else:
                    targets = list(node.targets)
                # Subscript assignment into a provable weak dict.
                if isinstance(node, ast.Assign):
                    for t in targets:
                        if isinstance(t, ast.Subscript) \
                                and isinstance(t.value, ast.Name):
                            state_env = env.get(t.value.id)
                            if state_env \
                                    and state_env[0] == "collection" \
                                    and state_env[1] != "WeakSet":
                                sites += 1
                                if state_env[1] == "WeakKeyDictionary":
                                    result = judge_member(
                                        t.slice, env, shadowed_locals,
                                        qualname, True, "key")
                                else:
                                    result = judge_member(
                                        node.value, env,
                                        shadowed_locals, qualname,
                                        False, "value")
                                if result == "clean":
                                    safe["collection_mutation"] += 1
                simple = None
                if isinstance(node, ast.Assign) \
                        and len(node.targets) == 1 \
                        and isinstance(node.targets[0], ast.Name):
                    simple = node.targets[0].id
                elif isinstance(node, ast.AnnAssign) \
                        and isinstance(node.target, ast.Name) \
                        and node.value is not None:
                    simple = node.target.id
                if simple is not None:
                    value = node.value
                    canonical = marker_of(value.func, shadowed_locals) \
                        if isinstance(value, ast.Call) else None
                    if canonical in COLLECTIONS:
                        env[simple] = ("collection", canonical)
                    elif isinstance(value, ast.Call) \
                            and isinstance(value.func, ast.Name) \
                            and value.func.id in classes \
                            and value.func.id not in ambiguous_classes:
                        env[simple] = ("instance", value.func.id)
                    elif isinstance(value, ast.Call) \
                            and isinstance(value.func, ast.Name) \
                            and value.func.id in BAD_CONSTRUCTORS \
                            and value.func.id not in defined:
                        env[simple] = ("bad_target", value.func.id)
                    elif isinstance(value, ast.Lambda):
                        env[simple] = ("lambda", value)
                    elif isinstance(value, ast.Name) \
                            and value.id in env:
                        env[simple] = env[value.id]
                    elif isinstance(value, (ast.List, ast.Dict,
                                            ast.Tuple, ast.ListComp,
                                            ast.DictComp,
                                            ast.JoinedStr)):
                        kind = {ast.List: "list", ast.Dict: "dict",
                                ast.Tuple: "tuple",
                                ast.ListComp: "list",
                                ast.DictComp: "dict",
                                ast.JoinedStr: "str"}[type(value)]
                        env[simple] = ("bad_target", kind)
                    elif isinstance(value, (ast.Set, ast.SetComp)):
                        env[simple] = ("ok_target",)
                    else:
                        ok, val = _literal(value)
                        if ok:
                            env[simple] = ("literal", val)
                        else:
                            env.pop(simple, None)
                    if simple in markers or simple in MARKERS:
                        shadowed_locals.add(simple)
                else:
                    for t in targets:
                        for n in ast.walk(t):
                            if isinstance(n, ast.Name) \
                                    and isinstance(n.ctx, ast.Store):
                                env.pop(n.id, None)
                return
            for child in ast.iter_child_nodes(node):
                walk(child, qualname, env, shadowed_locals)

        module_env = {}
        module_shadow = set()
        for stmt in tree.body:
            walk(stmt, "", module_env, module_shadow, top=True)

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
            "dynamic_skipped": dynamic_skipped, "sites": sites,
            "safe": safe, "exempted": exempted,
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
