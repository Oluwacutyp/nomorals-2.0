"""Exception-group contract ratchet (Workshop 98).

Pure stdlib, parse-only judge over path->text sources.  Finds
``ExceptionGroup`` / ``BaseExceptionGroup`` constructions (including
same-source subclasses), ``except*`` handlers, and
``split`` / ``subgroup`` / ``derive`` calls on provable group
instances that break the exception-group contract in ways CPython
rejects at construction / match time or that silently do something
other than what the author wrote:

- construction arity: groups take exactly two positional arguments
  ``(message, exceptions)``; keywords are rejected
  (``ExceptionGroup(message="x", exceptions=[...])`` is a
  ``TypeError``);
- a provably non-``str`` message (``1``, ``b"x"``, ``None``):
  ``TypeError: argument 1 must be str``;
- an empty exceptions sequence (``[]``, ``()``, ``""``):
  ``ValueError: second argument must be a non-empty sequence``;
- a provably non-sequence exceptions argument (an exception
  instance, a set, a dict, a generator expression):
  ``TypeError: second argument must be a sequence``;
- a provably non-exception item (``[1]``, ``[ValueError]`` -- the
  class, not an instance -- ``["boom"]``, a same-source function):
  ``ValueError: Item N ... is not an exception``;
- a base exception nested in an ``ExceptionGroup``
  (``[KeyboardInterrupt()]``, ``[SystemExit()]``, a same-source
  ``BaseException`` subclass instance, a ``BaseExceptionGroup``
  provably holding one): ``TypeError: Cannot nest BaseExceptions
  in an ExceptionGroup``.  The same items in a
  ``BaseExceptionGroup`` are legal, counted safe;
- ``except*`` catching a group type itself
  (``except* ExceptionGroup``, a same-source group subclass, or a
  tuple containing one): ``TypeError: catching ExceptionGroup with
  except* is not allowed. Use except instead.``  Plain ``except
  ExceptionGroup`` is legal and outside this denominator;
- ``except*`` with a provably non-exception type (``except* 1``,
  ``except* list[int]``, ``except* ValueError | TypeError``, a
  same-source non-exception class, a tuple containing one):
  ``TypeError: catching classes that do not inherit from
  BaseException is not allowed``;
- ``split`` / ``subgroup`` with a provably invalid condition
  (``1``, ``"ValueError"``, ``[ValueError]``, ``list[int]``, a
  tuple containing a non-type): ``TypeError: expected a function,
  exception type or tuple of exception types``.  An exception type,
  a tuple of exception types (group types included), and a callable
  (lambda / same-source function) are legal, counted safe;
- ``split`` / ``subgroup`` / ``derive`` shape: exactly one
  positional argument, no keywords;
- ``derive`` with an empty / non-sequence / non-exception-item
  exceptions argument, judged like the construction argument.

Safe counterparts are counted beside findings: plain and subclass
constructions, nested groups, ``except*`` handlers, and
``split`` / ``subgroup`` / ``derive`` calls.  Anything unprovable --
a group name shadowed by a local definition, assignment or foreign
import, a subclass defining ``__new__`` / ``__init__``, an
unprovable message / exceptions / item / handler name, starred
arguments, nested or conditional group-subclass definitions, parse
errors -- is counted unknown, never guessed, and blocks a clean
verdict.  ``split``-family calls on receivers that are not provable
group instances (cross-module groups, foreign ``.split``) are
residuals outside the denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
GROUP_NAMES = {"ExceptionGroup": "exception",
               "BaseExceptionGroup": "base"}
# Builtin exception classes whose instances are Exception (not merely
# BaseException) instances.
BUILTIN_EXCEPTIONS = {
    "Exception", "ArithmeticError", "AssertionError", "AttributeError",
    "BufferError", "EOFError", "FloatingPointError", "ImportError",
    "ModuleNotFoundError", "IndexError", "KeyError", "LookupError",
    "MemoryError", "NameError", "UnboundLocalError", "OSError",
    "BlockingIOError", "ChildProcessError", "ConnectionError",
    "BrokenPipeError", "ConnectionAbortedError",
    "ConnectionRefusedError", "ConnectionResetError", "FileExistsError",
    "FileNotFoundError", "InterruptedError", "IsADirectoryError",
    "NotADirectoryError", "PermissionError", "ProcessLookupError",
    "TimeoutError", "ReferenceError", "RuntimeError",
    "NotImplementedError", "RecursionError", "StopIteration",
    "StopAsyncIteration", "SyntaxError", "IndentationError", "TabError",
    "SystemError", "TypeError", "ValueError", "UnicodeError",
    "UnicodeDecodeError", "UnicodeEncodeError", "UnicodeTranslateError",
    "ZeroDivisionError", "EnvironmentError", "IOError", "VMSError",
    "WindowsError",
}
# Builtin BaseException subclasses that are not Exception subclasses.
BUILTIN_BASE_ONLY = {"BaseException", "KeyboardInterrupt", "SystemExit",
                     "GeneratorExit"}
SPLIT_METHODS = {"split", "subgroup", "derive"}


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
    """Judge exception-group contracts in ``sources`` (path -> text).

    Denominator is judged group constructions plus ``except*``
    handlers plus ``split``-family calls on provable group
    instances.  Returns a dict with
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
    safe = {"construction": 0, "subclass_construction": 0,
            "nested_group": 0, "except_star": 0, "split": 0,
            "subgroup": 0, "derive": 0}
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

        # ---- module-level symbol tables -------------------------------
        # group_classes: name -> "exception" | "base" | "custom"
        # exc_classes: name -> "exception" | "base" (same-source)
        # plain_classes / functions: same-source non-exception names
        # shadowed: builtin group names rebound at module level
        group_classes = {}
        exc_classes = {}
        plain_classes = set()
        functions = set()
        shadowed = set()
        builtins_alias = set()
        ambiguous = set()

        def note_name(name):
            if name in group_classes or name in exc_classes \
                    or name in plain_classes or name in functions:
                ambiguous.add(name)

        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    if a.name == "builtins":
                        builtins_alias.add(a.asname or "builtins")
                    elif (a.asname or a.name.split(".")[0]) \
                            in GROUP_NAMES:
                        shadowed.add(a.asname or a.name.split(".")[0])
            elif isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    bound = a.asname or a.name
                    if bound in GROUP_NAMES and not (
                            stmt.module == "builtins"
                            and a.name == bound):
                        shadowed.add(bound)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                note_name(stmt.name)
                functions.add(stmt.name)
                if stmt.name in GROUP_NAMES:
                    shadowed.add(stmt.name)
            elif isinstance(stmt, ast.ClassDef):
                note_name(stmt.name)
                base_kinds = []
                for base in stmt.bases:
                    if isinstance(base, ast.Name):
                        if base.id in GROUP_NAMES \
                                and base.id not in shadowed:
                            base_kinds.append(("group",
                                               GROUP_NAMES[base.id]))
                        elif base.id in group_classes:
                            base_kinds.append(
                                ("group", group_classes[base.id]))
                        elif base.id in BUILTIN_EXCEPTIONS:
                            base_kinds.append(("exc", "exception"))
                        elif base.id in BUILTIN_BASE_ONLY:
                            base_kinds.append(("exc", "base"))
                        elif base.id in exc_classes:
                            base_kinds.append(("exc",
                                               exc_classes[base.id]))
                        elif base.id == "object":
                            base_kinds.append(("plain", None))
                        else:
                            base_kinds.append(("unknown", None))
                    else:
                        base_kinds.append(("unknown", None))
                custom = any(
                    isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name in ("__new__", "__init__")
                    for n in stmt.body)
                groups = [k for t, k in base_kinds if t == "group"]
                excs = [k for t, k in base_kinds if t == "exc"]
                if groups and all(t == "group" for t, _ in base_kinds):
                    kind = "exception" if "exception" in groups \
                        else "base"
                    group_classes[stmt.name] = "custom" if custom \
                        else kind
                elif excs and all(t in ("exc", "plain")
                                  for t, _ in base_kinds):
                    exc_classes[stmt.name] = "base" if "base" in excs \
                        and "exception" not in excs else "exception"
                    if "base" in excs and "exception" in excs:
                        exc_classes[stmt.name] = "exception"
                elif base_kinds and all(t == "plain"
                                        for t, _ in base_kinds) \
                        or not base_kinds:
                    plain_classes.add(stmt.name)
                else:
                    # Unprovable lineage: neither judged nor safe.
                    ambiguous.add(stmt.name)
                if stmt.name in GROUP_NAMES:
                    shadowed.add(stmt.name)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) \
                                and isinstance(n.ctx, ast.Store):
                            if n.id in GROUP_NAMES:
                                shadowed.add(n.id)
                            note_name(n.id)
        # Nested / conditional group-subclass definitions: unknown.
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node not in tree.body:
                if any(isinstance(b, ast.Name) and b.id in GROUP_NAMES
                       for b in node.bases):
                    unknown += 1

        # ---- helpers ---------------------------------------------------
        def group_call_kind(node):
            """'exception'/'base'/'custom'/'shadowed'/None for a Call."""
            if not isinstance(node, ast.Call):
                return None
            func = node.func
            if isinstance(func, ast.Name):
                if func.id in GROUP_NAMES:
                    return "shadowed" if func.id in shadowed \
                        else GROUP_NAMES[func.id]
                if func.id in group_classes:
                    return group_classes[func.id]
                return None
            if isinstance(func, ast.Attribute) \
                    and isinstance(func.value, ast.Name) \
                    and func.value.id in builtins_alias \
                    and func.attr in GROUP_NAMES:
                return GROUP_NAMES[func.attr]
            return None

        def exc_instance_kind(node, env):
            """'exception'/'base'/'group_exception'/'group_base'/
            'not_exception'/'unknown' for an item expression."""
            ok, val = _literal(node)
            if ok:
                return "not_exception"
            if isinstance(node, ast.Call):
                gk = group_call_kind(node)
                if gk in ("exception", "base"):
                    # A nested group provably holding a base
                    # exception is itself base-only.
                    if gk == "base" and len(node.args) == 2:
                        inner = exceptions_state(node.args[1], env)
                        if inner == "has_base":
                            return "group_base"
                        if inner == "clean":
                            return "group_exception"
                    return "group_" + gk
                if gk in ("custom", "shadowed"):
                    return "unknown"
                func = node.func
                if isinstance(func, ast.Name):
                    if func.id in BUILTIN_EXCEPTIONS:
                        return "exception"
                    if func.id in BUILTIN_BASE_ONLY:
                        return "base"
                    if func.id in exc_classes:
                        return exc_classes[func.id]
                    if func.id in plain_classes \
                            or func.id in functions:
                        return "not_exception"
                    return "unknown"
                return "unknown"
            if isinstance(node, ast.Name):
                if node.id in env:
                    return env[node.id]
                if node.id in BUILTIN_EXCEPTIONS \
                        or node.id in BUILTIN_BASE_ONLY \
                        or node.id in exc_classes \
                        or node.id in plain_classes \
                        or node.id in functions \
                        or node.id in GROUP_NAMES \
                        or node.id in group_classes:
                    # The class / function itself, not an instance.
                    return "not_exception"
                return "unknown"
            if isinstance(node, ast.Lambda):
                return "not_exception"
            return "unknown"

        def exceptions_state(node, env):
            """'clean'/'has_base'/'unknown' plus findings are the
            caller's job; here only provable content is summarised
            for nested-group classification."""
            if isinstance(node, ast.Name) and node.id in env:
                return env[node.id]
            if isinstance(node, (ast.List, ast.Tuple)):
                state = "clean"
                for elt in node.elts:
                    if isinstance(elt, ast.Starred):
                        return "unknown"
                    k = exc_instance_kind(elt, env)
                    if k in ("base", "group_base"):
                        return "has_base"
                    if k == "unknown":
                        state = "unknown"
                return state
            return "unknown"

        def judge_exceptions(path_, qualname, node, env, group_kind,
                             detail_prefix):
            """Judge an exceptions-sequence argument.  Returns
            'clean' / 'finding' / 'unknown'."""
            if isinstance(node, ast.Name) and node.id in env \
                    and isinstance(env[node.id], ast.expr):
                node = env[node.id]
            if isinstance(node, ast.Starred):
                return "unknown"
            ok, val = _literal(node)
            if ok:
                if isinstance(val, (list, tuple)):
                    if not val:
                        add(path_, qualname, "group_exceptions_empty",
                            detail_prefix)
                        return "finding"
                    add(path_, qualname, "group_item_not_exception",
                        detail_prefix + ":literal")
                    return "finding"
                if isinstance(val, (str, bytes)):
                    if not val:
                        add(path_, qualname, "group_exceptions_empty",
                            detail_prefix)
                    else:
                        add(path_, qualname,
                            "group_item_not_exception",
                            detail_prefix + ":literal")
                    return "finding"
                add(path_, qualname, "group_exceptions_not_sequence",
                    detail_prefix + ":literal")
                return "finding"
            if isinstance(node, (ast.Set, ast.Dict, ast.GeneratorExp,
                                 ast.ListComp, ast.SetComp,
                                 ast.DictComp)):
                add(path_, qualname, "group_exceptions_not_sequence",
                    detail_prefix + ":" + type(node).__name__)
                return "finding"
            if isinstance(node, (ast.List, ast.Tuple)):
                if not node.elts:
                    add(path_, qualname, "group_exceptions_empty",
                        detail_prefix)
                    return "finding"
                state = "clean"
                for elt in node.elts:
                    if isinstance(elt, ast.Starred):
                        state = "unknown"
                        continue
                    k = exc_instance_kind(elt, env)
                    if k == "not_exception":
                        add(path_, qualname,
                            "group_item_not_exception", detail_prefix)
                        state = "finding"
                    elif k in ("base", "group_base") \
                            and group_kind == "exception":
                        add(path_, qualname,
                            "group_base_exception_nested",
                            detail_prefix)
                        state = "finding"
                    elif k == "unknown" and state == "clean":
                        state = "unknown"
                return state
            if isinstance(node, ast.Call):
                k = exc_instance_kind(node, env)
                if k in ("exception", "base", "group_exception",
                         "group_base", "not_exception"):
                    # A single instance / value, not a sequence.
                    add(path_, qualname,
                        "group_exceptions_not_sequence",
                        detail_prefix + ":instance")
                    return "finding"
                return "unknown"
            return "unknown"

        def judge_message(path_, qualname, node, env):
            if isinstance(node, ast.Name) and node.id in env \
                    and isinstance(env[node.id], ast.expr):
                node = env[node.id]
            if isinstance(node, ast.JoinedStr):
                return "clean"
            ok, val = _literal(node)
            if ok:
                if isinstance(val, str):
                    return "clean"
                add(path_, qualname, "group_message_not_str",
                    type(val).__name__)
                return "finding"
            if isinstance(node, ast.BinOp) \
                    and isinstance(node.op, (ast.Add, ast.Mod)):
                ok_l, val_l = _literal(node.left)
                if ok_l and isinstance(val_l, str):
                    return "clean"
            return "unknown"

        def judge_construction(node, qualname, env):
            """Returns 'clean'/'finding'/'unknown'."""
            nonlocal sites
            gk = group_call_kind(node)
            sites += 1
            if gk in ("shadowed", "custom"):
                return "unknown"
            if any(isinstance(a, ast.Starred) for a in node.args):
                return "unknown"
            if len(node.args) != 2 or node.keywords:
                add(path, qualname, "group_arity",
                    f"args={len(node.args)}"
                    f",kwargs={len(node.keywords)}")
                return "finding"
            states = [judge_message(path, qualname, node.args[0], env),
                      judge_exceptions(path, qualname, node.args[1],
                                       env, gk, "exceptions")]
            if "finding" in states:
                return "finding"
            if "unknown" in states:
                return "unknown"
            if isinstance(node.func, ast.Name) \
                    and node.func.id in group_classes:
                safe["subclass_construction"] += 1
            else:
                safe["construction"] += 1
            return "clean"

        def handler_state(node):
            """'clean'/'group'/'non_exception'/'unknown'."""
            if isinstance(node, ast.Tuple):
                state = "clean"
                for elt in node.elts:
                    s = handler_state(elt)
                    if s in ("group", "non_exception"):
                        return s
                    if s == "unknown":
                        state = "unknown"
                return state
            ok, _ = _literal(node)
            if ok or isinstance(node, (ast.Subscript, ast.BinOp,
                                       ast.List, ast.Set, ast.Dict,
                                       ast.Lambda)):
                return "non_exception"
            if isinstance(node, ast.Name):
                if node.id in GROUP_NAMES:
                    return "shadowed" if node.id in shadowed \
                        else "group"
                if node.id in group_classes:
                    return "group"
                if node.id in BUILTIN_EXCEPTIONS \
                        or node.id in BUILTIN_BASE_ONLY \
                        or node.id in exc_classes:
                    return "clean"
                if node.id in plain_classes or node.id in functions:
                    return "non_exception"
                return "unknown"
            return "unknown"

        def condition_state(node):
            """split/subgroup condition: 'clean'/'invalid'/'unknown'."""
            if isinstance(node, ast.Tuple):
                state = "clean"
                for elt in node.elts:
                    s = condition_state(elt)
                    if s == "invalid":
                        return "invalid"
                    if s == "unknown":
                        state = "unknown"
                return state
            if isinstance(node, ast.Lambda):
                return "clean"
            ok, _ = _literal(node)
            if ok or isinstance(node, (ast.List, ast.Set, ast.Dict,
                                       ast.Subscript, ast.BinOp)):
                return "invalid"
            if isinstance(node, ast.Name):
                if node.id in BUILTIN_EXCEPTIONS \
                        or node.id in BUILTIN_BASE_ONLY \
                        or node.id in exc_classes \
                        or node.id in GROUP_NAMES \
                        or node.id in group_classes \
                        or node.id in functions:
                    return "clean"
                if node.id in plain_classes:
                    return "invalid"
                return "unknown"
            return "unknown"

        # ---- walk with scope / environment ----------------------------
        def walk(node, qualname, env):
            nonlocal unknown, sites
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                q = f"{qualname}.{node.name}" if qualname else node.name
                for dec in getattr(node, "decorator_list", []):
                    walk(dec, qualname, env)
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        walk(base, qualname, env)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env)
                else:
                    for d in list(node.args.defaults) + \
                            [d for d in node.args.kw_defaults if d]:
                        walk(d, qualname, env)
                inner = dict(env)
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    args = list(node.args.posonlyargs) \
                        + list(node.args.args) + list(node.args.kwonlyargs)
                    for a in args:
                        inner.pop(a.arg, None)
                for stmt in node.body:
                    walk(stmt, q, inner)
                return
            if isinstance(node, ast.Try) or \
                    (hasattr(ast, "TryStar")
                     and isinstance(node, ast.TryStar)):
                is_star = type(node).__name__ == "TryStar"
                for stmt in node.body:
                    walk(stmt, qualname, env)
                for handler in node.handlers:
                    if is_star:
                        sites += 1
                        if handler.type is None:
                            unknown += 1
                        else:
                            s = handler_state(handler.type)
                            if s == "group":
                                add(path, qualname,
                                    "except_star_group_type",
                                    "handler")
                            elif s == "non_exception":
                                add(path, qualname,
                                    "except_star_non_exception",
                                    "handler")
                            elif s == "unknown" or s == "shadowed":
                                unknown += 1
                            else:
                                safe["except_star"] += 1
                    inner = dict(env)
                    if handler.name:
                        if is_star:
                            inner[handler.name] = "group_exception"
                        else:
                            inner.pop(handler.name, None)
                    for stmt in handler.body:
                        walk(stmt, qualname, inner)
                for stmt in node.orelse + node.finalbody:
                    walk(stmt, qualname, env)
                return
            if isinstance(node, ast.Call):
                gk = group_call_kind(node)
                if gk is not None:
                    state = judge_construction(node, qualname, env)
                    if state == "unknown":
                        unknown += 1
                    # Still walk arguments for nested constructions.
                    for a in node.args:
                        if isinstance(a, (ast.List, ast.Tuple)):
                            for elt in a.elts:
                                if isinstance(elt, ast.Call) \
                                        and group_call_kind(elt):
                                    safe["nested_group"] += 1
                        walk(a, qualname, env)
                    for kw in node.keywords:
                        walk(kw.value, qualname, env)
                    return
                if isinstance(node.func, ast.Attribute) \
                        and node.func.attr in SPLIT_METHODS:
                    recv = node.func.value
                    recv_kind = None
                    if isinstance(recv, ast.Call) \
                            and group_call_kind(recv) in ("exception",
                                                          "base"):
                        recv_kind = group_call_kind(recv)
                    elif isinstance(recv, ast.Name) \
                            and env.get(recv.id) in ("group_exception",
                                                     "group_base"):
                        recv_kind = "exception" \
                            if env[recv.id] == "group_exception" \
                            else "base"
                    if recv_kind is not None:
                        sites += 1
                        method = node.func.attr
                        if any(isinstance(a, ast.Starred)
                               for a in node.args):
                            unknown += 1
                        elif len(node.args) != 1 or node.keywords:
                            add(path, qualname, "split_shape",
                                f"{method}:args={len(node.args)}"
                                f",kwargs={len(node.keywords)}")
                        elif method == "derive":
                            s = judge_exceptions(
                                path, qualname, node.args[0], env,
                                "base", "derive")
                            if s == "unknown":
                                unknown += 1
                            elif s == "clean":
                                safe["derive"] += 1
                        else:
                            s = condition_state(node.args[0])
                            if s == "invalid":
                                add(path, qualname,
                                    "split_condition_invalid", method)
                            elif s == "unknown":
                                unknown += 1
                            else:
                                safe[method] += 1
                        walk(recv, qualname, env)
                        for a in node.args:
                            walk(a, qualname, env)
                        return
            if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                    and isinstance(node.targets[0], ast.Name):
                walk(node.value, qualname, env)
                name = node.targets[0].id
                value = node.value
                if isinstance(value, ast.Call) \
                        and group_call_kind(value) in ("exception",
                                                       "base"):
                    env[name] = "group_" + group_call_kind(value)
                elif isinstance(value, ast.Call):
                    k = exc_instance_kind(value, env)
                    if k in ("exception", "base", "group_exception",
                             "group_base"):
                        env[name] = k
                    else:
                        env.pop(name, None)
                elif isinstance(value, (ast.List, ast.Tuple)) \
                        or _literal(value)[0]:
                    env[name] = value
                else:
                    env.pop(name, None)
                return
            for child in ast.iter_child_nodes(node):
                walk(child, qualname, env)

        walk(tree, "", {})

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
