"""Context-variable contract ratchet (Workshop 99).

Pure stdlib, parse-only judge over path->text sources.  Finds
``contextvars`` uses that break the context-variable contract in
ways CPython rejects at construction / call time or that silently
do something other than what the author wrote:

- construction shape: ``ContextVar`` takes exactly one positional
  argument (the name) plus an optional ``default=`` keyword;
  ``ContextVar()``, ``ContextVar("x", 1)``, ``ContextVar(name="x")``
  and unknown keywords are ``TypeError``;
- a provably non-``str`` name (``ContextVar(1)``): ``TypeError:
  context variable name must be a str``;
- a mutable default (``default=[]``, ``default={}``,
  ``default=set()``, a name bound to a mutable literal): the same
  object is shared by every context that reads the default, so a
  mutation in one context leaks into all of them;
- ``get()`` with no argument on a variable provably constructed
  without a default: ``LookupError`` whenever the variable is
  unset in the current context.  ``get(fallback)`` and variables
  with a default are legal, counted safe;
- method shape: ``get`` takes at most one positional argument,
  ``set`` / ``reset`` exactly one, and none of them takes keyword
  arguments;
- ``reset`` with a provably non-token argument (a literal, the
  variable itself, a fresh construction): ``TypeError: expected
  an instance of Token``;
- ``reset`` with a token provably minted by a different
  ``ContextVar``: ``ValueError: ... was created by a different
  ContextVar``;
- ``reset`` with the same token twice in straight-line code:
  ``RuntimeError: ... has already been used once``;
- subclassing ``ContextVar`` / ``Context`` / ``Token``:
  ``TypeError: type '_contextvars.ContextVar' is not an
  acceptable base type`` (likewise for the other two);
- constructing ``Token`` directly: ``RuntimeError: Tokens can
  only be created by ContextVars``;
- ``Context(...)`` with arguments (``TypeError: Context() does
  not accept any arguments``) and ``copy_context(...)`` with
  arguments (``TypeError: ... takes no arguments``);
- assigning to or deleting ``var.name`` on a provable variable:
  ``AttributeError: readonly attribute``.

Safe counterparts are counted beside findings: constructions
(with and without defaults), ``get`` / ``set`` / ``reset`` calls
on provable receivers, ``Context()`` and ``copy_context()``.
Anything unprovable -- a marker name shadowed by a local
definition, assignment or foreign import, a dynamic name, starred
or ``**`` arguments, an unprovable reset argument, nested or
conditional subclass definitions, parse errors -- is counted
unknown, never guessed, and blocks a clean verdict.  Method calls
on receivers that are not provable same-source variables
(cross-module variables, foreign ``.get`` / ``.set`` / ``.reset``)
are residuals outside the denominator, never counted safe.
Definition-order is a residual: a function defined before the
module-level variable it closes over is not judged for that
variable.  Tokens minted in a different ``Context`` cannot be
proven statically and are a named residual.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"ContextVar", "Context", "Token", "copy_context"}
SUBCLASSABLE_NEVER = {"ContextVar", "Context", "Token"}
METHODS = {"get", "set", "reset"}
MUTABLE_CALLS = {"list", "dict", "set", "bytearray"}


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
    """Judge context-variable contracts in ``sources`` (path -> text).

    Denominator is judged ``ContextVar`` / ``Context`` / ``Token`` /
    ``copy_context`` constructions and calls, module-level subclass
    definitions, ``get`` / ``set`` / ``reset`` calls on provable
    same-source variables, and ``var.name`` assignments on provable
    variables.  Returns a dict with
    verdict/findings/unknown/sites/safe/exempted and exclusion
    accounting.  Garbage input is ``bad_input``; an empty mapping
    is ``no_sources``; zero judged sites is ``no_sites``, never
    clean.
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
    safe = {"var_construction": 0, "get": 0, "set": 0, "reset": 0,
            "context": 0, "copy_context": 0}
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

        # ---- module-level marker table -------------------------------
        # markers: local name -> canonical contextvars name
        # module_alias: local names bound to the contextvars module
        # shadowed: local names that look like markers but are rebound
        markers = {}
        module_alias = set()
        shadowed = set()
        defined = set()
        var_counter = [0]

        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    if a.name == "contextvars":
                        module_alias.add(a.asname or "contextvars")
                    elif (a.asname or a.name.split(".")[0]) in MARKERS:
                        shadowed.add(a.asname or a.name.split(".")[0])
            elif isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    bound = a.asname or a.name
                    if stmt.module == "contextvars" \
                            and a.name in MARKERS:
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
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) \
                                and isinstance(n.ctx, ast.Store):
                            defined.add(n.id)
                            if n.id in markers or n.id in MARKERS:
                                # Rebinding a marker name at module
                                # level shadows it for the whole file
                                # (conservative: order is not judged).
                                if not (isinstance(stmt, ast.Assign)
                                        and isinstance(stmt.value,
                                                       ast.Call)):
                                    shadowed.add(n.id)
                                    markers.pop(n.id, None)
                            if n.id in module_alias:
                                module_alias.discard(n.id)

        def marker_of(node, shadowed_locals):
            """Canonical marker name for a callable expr, or None.

            Returns "shadowed" for a rebound marker-looking name.
            """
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

        def construction_default(node):
            """True/False/None: provable default presence."""
            has = False
            for kw in node.keywords:
                if kw.arg is None:
                    return None
                if kw.arg == "default":
                    has = True
            return has

        def receiver_var(node, env, shadowed_locals):
            """(has_default, var_id) for a provable variable receiver.

            var_id is None for an anonymous direct construction.
            Returns None when the receiver is not provable.
            """
            if isinstance(node, ast.Name):
                state = env.get(node.id)
                if state and state[0] == "var":
                    return state[1], state[2]
                return None
            if isinstance(node, ast.Call) \
                    and marker_of(node.func, shadowed_locals) \
                    == "ContextVar":
                return construction_default(node), None
            return None

        def name_state(node, env):
            """'str' / 'non_str' / 'unknown' for a ContextVar name."""
            ok, val = _literal(node)
            if ok:
                return "str" if isinstance(val, str) else "non_str"
            if isinstance(node, ast.JoinedStr):
                return "str"
            if isinstance(node, ast.BinOp) \
                    and isinstance(node.op, ast.Add):
                left = name_state(node.left, env)
                right = name_state(node.right, env)
                if left == right == "str":
                    return "str"
                if "non_str" in (left, right):
                    return "non_str"
                return "unknown"
            if isinstance(node, ast.Name):
                state = env.get(node.id)
                if state and state[0] == "literal":
                    return "str" if isinstance(state[1], str) \
                        else "non_str"
            return "unknown"

        def mutable_state(node, env):
            """'mutable' / 'immutable' / 'unknown' for a default."""
            if isinstance(node, (ast.List, ast.Dict, ast.Set,
                                 ast.ListComp, ast.SetComp,
                                 ast.DictComp)):
                return "mutable"
            if isinstance(node, ast.Tuple):
                states = [mutable_state(e, env) for e in node.elts]
                if "mutable" in states:
                    return "mutable"
                return "unknown" if "unknown" in states \
                    else "immutable"
            ok, val = _literal(node)
            if ok:
                return "mutable" if isinstance(
                    val, (list, dict, set, bytearray)) else "immutable"
            if isinstance(node, ast.Call) \
                    and isinstance(node.func, ast.Name):
                if node.func.id in MUTABLE_CALLS \
                        and node.func.id not in defined:
                    return "mutable"
                if node.func.id in ("tuple", "frozenset", "str",
                                    "int", "float", "bool", "bytes"):
                    return "immutable"
                return "unknown"
            if isinstance(node, ast.Name):
                state = env.get(node.id)
                if state and state[0] == "mutable":
                    return "mutable"
                if state and state[0] == "literal":
                    return "mutable" if isinstance(
                        state[1], (list, dict, set, bytearray)) \
                        else "immutable"
            return "unknown"

        def judge_construction(node, qualname, env, canonical):
            """Judge a marker call; returns clean/finding/unknown."""
            nonlocal sites
            sites += 1
            starred = any(isinstance(a, ast.Starred)
                          for a in node.args)
            splat = any(kw.arg is None for kw in node.keywords)
            if canonical == "Token":
                add(path, qualname, "token_construction", "Token")
                return "finding"
            if starred or splat:
                return "unknown"
            if canonical == "Context":
                if node.args or node.keywords:
                    add(path, qualname, "context_shape",
                        f"args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                    return "finding"
                safe["context"] += 1
                return "clean"
            if canonical == "copy_context":
                if node.args or node.keywords:
                    add(path, qualname, "copy_context_shape",
                        f"args={len(node.args)}"
                        f",kwargs={len(node.keywords)}")
                    return "finding"
                safe["copy_context"] += 1
                return "clean"
            # ContextVar
            bad_kw = [kw.arg for kw in node.keywords
                      if kw.arg != "default"]
            if len(node.args) != 1 or bad_kw:
                add(path, qualname, "construction_shape",
                    f"args={len(node.args)}"
                    f",kwargs={','.join(sorted(bad_kw)) or '-'}")
                return "finding"
            state = name_state(node.args[0], env)
            result = "clean"
            if state == "non_str":
                ok, val = _literal(node.args[0])
                detail = type(val).__name__ if ok else "non_str"
                add(path, qualname, "name_not_str", detail)
                result = "finding"
            elif state == "unknown":
                result = "unknown"
            for kw in node.keywords:
                if kw.arg == "default":
                    m = mutable_state(kw.value, env)
                    if m == "mutable":
                        add(path, qualname, "mutable_default",
                            "default")
                        result = "finding"
                    elif m == "unknown" and result == "clean":
                        # An unprovable default is not unknown for
                        # the whole construction: most defaults are
                        # dynamic values.  Only the name and shape
                        # gate cleanliness here.
                        pass
            if result == "clean":
                safe["var_construction"] += 1
            return result

        def token_arg_state(node, env, shadowed_locals, var_id):
            """'ok'/'non_token'/'wrong_var'/'reused'/'unknown'.

            Marks a named token used on a judged reset.
            """
            ok, _val = _literal(node)
            if ok or isinstance(node, (ast.List, ast.Dict, ast.Set,
                                       ast.Tuple, ast.ListComp,
                                       ast.SetComp, ast.DictComp,
                                       ast.GeneratorExp, ast.Lambda)):
                return "non_token"
            if isinstance(node, ast.Name):
                state = env.get(node.id)
                if state is None:
                    if node.id in defined or node.id in markers:
                        return "non_token"
                    return "unknown"
                if state[0] == "token":
                    if state[2]:
                        return "reused"
                    env[node.id] = ("token", state[1], True)
                    if var_id is not None and state[1] is not None \
                            and state[1] != var_id:
                        return "wrong_var"
                    return "ok"
                return "non_token"
            if isinstance(node, ast.Call):
                canonical = marker_of(node.func, shadowed_locals)
                if canonical in MARKERS:
                    return "non_token"
                if isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "set":
                    recv = receiver_var(node.func.value, env,
                                        shadowed_locals)
                    if recv is not None:
                        if var_id is not None and recv[1] is not None \
                                and recv[1] != var_id:
                            return "wrong_var"
                        return "ok"
                return "unknown"
            return "unknown"

        def judge_method(node, qualname, env, shadowed_locals):
            """Judge get/set/reset on a provable receiver."""
            nonlocal sites
            sites += 1
            method = node.func.attr
            has_default, var_id = receiver_var(
                node.func.value, env, shadowed_locals)
            starred = any(isinstance(a, ast.Starred)
                           for a in node.args)
            splat = any(kw.arg is None for kw in node.keywords)
            if starred or splat:
                return "unknown"
            shape_ok = (len(node.args) <= 1 if method == "get"
                        else len(node.args) == 1)
            if not shape_ok or node.keywords:
                add(path, qualname, "method_shape",
                    f"{method}:args={len(node.args)}"
                    f",kwargs={len(node.keywords)}")
                return "finding"
            if method == "get":
                if not node.args:
                    if has_default is False:
                        add(path, qualname, "get_without_default",
                            "get")
                        return "finding"
                    if has_default is None:
                        return "unknown"
                safe["get"] += 1
                return "clean"
            if method == "set":
                safe["set"] += 1
                return "clean"
            # reset
            state = token_arg_state(node.args[0], env,
                                    shadowed_locals, var_id)
            if state == "ok":
                safe["reset"] += 1
                return "clean"
            if state == "unknown":
                return "unknown"
            kind = {"non_token": "reset_non_token",
                    "wrong_var": "reset_wrong_var",
                    "reused": "reset_token_reused"}[state]
            add(path, qualname, kind, "reset")
            return "finding"

        # ---- walk with scope / environment ---------------------------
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
                        if canonical in SUBCLASSABLE_NEVER:
                            if top:
                                sites += 1
                                add(path, qualname,
                                    "contextvar_subclass", canonical)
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
                return
            if isinstance(node, ast.If):
                walk(node.test, qualname, env, shadowed_locals)
                body_env, body_shadow = dict(env), set(shadowed_locals)
                for stmt in node.body:
                    walk(stmt, qualname, body_env, body_shadow)
                else_env, else_shadow = dict(env), set(shadowed_locals)
                for stmt in node.orelse:
                    walk(stmt, qualname, else_env, else_shadow)
                return
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.expr) \
                            and not isinstance(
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
                body_env, body_shadow = dict(env), set(shadowed_locals)
                for stmt in node.body:
                    walk(stmt, qualname, body_env, body_shadow)
                for handler in node.handlers:
                    inner = dict(env)
                    if handler.name:
                        inner.pop(handler.name, None)
                    if handler.type is not None:
                        walk(handler.type, qualname, env,
                             shadowed_locals)
                    for stmt in handler.body:
                        walk(stmt, qualname, inner,
                             set(shadowed_locals))
                tail_env, tail_shadow = dict(env), set(shadowed_locals)
                for stmt in node.orelse + node.finalbody:
                    walk(stmt, qualname, tail_env, tail_shadow)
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
                    state = judge_construction(
                        node, qualname, env, canonical)
                    if state == "unknown":
                        unknown += 1
                    for a in node.args:
                        walk(a, qualname, env, shadowed_locals)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env, shadowed_locals)
                    return
                if isinstance(node.func, ast.Attribute) \
                        and node.func.attr in METHODS \
                        and receiver_var(node.func.value, env,
                                         shadowed_locals) is not None:
                    state = judge_method(node, qualname, env,
                                         shadowed_locals)
                    if state == "unknown":
                        unknown += 1
                    walk(node.func.value, qualname, env,
                         shadowed_locals)
                    for a in node.args:
                        # A nested set() minting the reset token is
                        # walked (and counted) here.
                        walk(a, qualname, env, shadowed_locals)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env, shadowed_locals)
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
                        walk(node.value, qualname, env,
                             shadowed_locals)
                elif isinstance(node, ast.AugAssign):
                    targets = [node.target]
                    walk(node.value, qualname, env, shadowed_locals)
                else:
                    targets = list(node.targets)
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Attribute) \
                                and n.attr == "name" \
                                and isinstance(n.value, ast.Name):
                            state = env.get(n.value.id)
                            if state and state[0] == "var":
                                sites += 1
                                add(path, qualname,
                                    "readonly_name_assign",
                                    "delete" if isinstance(
                                        node, ast.Delete)
                                    else "assign")
                # Environment update for a simple name target.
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
                    if isinstance(value, ast.Call) \
                            and marker_of(value.func,
                                          shadowed_locals) \
                            == "ContextVar":
                        var_counter[0] += 1
                        env[simple] = (
                            "var", construction_default(value),
                            var_counter[0])
                    elif isinstance(value, ast.Call) \
                            and isinstance(value.func, ast.Attribute) \
                            and value.func.attr == "set" \
                            and receiver_var(value.func.value, env,
                                             shadowed_locals) \
                            is not None:
                        recv = receiver_var(value.func.value, env,
                                            shadowed_locals)
                        env[simple] = ("token", recv[1], False)
                    elif isinstance(value, ast.Name) \
                            and value.id in env:
                        env[simple] = env[value.id]
                    elif isinstance(value, (ast.List, ast.Dict,
                                            ast.Set, ast.ListComp,
                                            ast.SetComp, ast.DictComp)):
                        env[simple] = ("mutable",)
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
