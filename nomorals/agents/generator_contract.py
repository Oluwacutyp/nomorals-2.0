"""Generator-contract ratchet (Workshop 93).

Pure stdlib, parse-only judge over path->text sources.  Finds generator
and async-generator definitions and same-source call sites that break
the generator contract in ways CPython rejects or silently corrupts:

- ``raise StopIteration`` (or a same-source subclass, or a bare ``raise``
  inside ``except StopIteration``) inside a generator -- PEP 479 turns
  it into ``RuntimeError: generator raised StopIteration``; likewise
  ``raise StopAsyncIteration`` inside an async generator;
- ``yield from`` a provably non-iterable literal (``1``, ``None``,
  ``True`` ...) or from a call to a same-source async-generator
  function (``'async_generator' object is not iterable``);
- a ``yield`` in a dunder whose caller contract forbids a generator
  return (``__init__``/``__new__``/``__str__``/``__repr__``/``__bool__``/
  ``__len__``/``__hash__``/comparisons/``__next__``/``__anext__`` ...),
  where instantiation or the dunder call raises ``TypeError`` or a
  truthy generator silently stands in for the real result.  ``__iter__``
  and ``__aiter__`` generators are the legitimate shape and are counted
  safe, never judged;
- ``gen().send(non_none)`` on a just-started same-source generator
  (``TypeError: can't send non-None value to a just-started
  generator``; ``send(None)`` is counted safe);
- ``for`` over a call to a same-source async-generator function and
  ``async for`` over a call to a same-source sync-generator function.

Safe counterparts are counted beside findings: plain generators, async
generators, ``yield from`` an iterable literal or a same-source sync
generator, ``__iter__``/``__aiter__`` generators, and ``send(None)``.
Anything unprovable -- shadowed ``StopIteration``/``StopAsyncIteration``
names, decorated generator definitions (a decorator may transform the
return), conditional definitions, ambiguous duplicate generator names,
parse errors -- is counted unknown, never guessed, and blocks a clean
verdict.  Call sites naming functions not defined in the same source are
outside the denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
# Dunders whose caller contract forbids returning a generator object.
FORBIDDEN_DUNDERS = {
    "__init__", "__new__", "__str__", "__repr__", "__bytes__",
    "__bool__", "__len__", "__hash__", "__eq__", "__ne__", "__lt__",
    "__le__", "__gt__", "__ge__", "__int__", "__float__", "__index__",
    "__contains__", "__next__", "__anext__", "__aenter__", "__aexit__",
}
LEGIT_DUNDERS = {"__iter__", "__aiter__"}
KNOWN_DECORATORS = {"staticmethod", "classmethod", "property",
                    "cached_property", "abstractmethod", "overload"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _own_nodes(node):
    """Yield nodes in a function body without entering nested scopes."""
    stack = list(node.body)
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef,
                            ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(cur))


def _is_generator(node):
    return any(isinstance(n, (ast.Yield, ast.YieldFrom))
               for n in _own_nodes(node))


def _decorator_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    return None


def _exc_names(node):
    if node is None:
        return []
    if isinstance(node, ast.Tuple):
        out = []
        for elt in node.elts:
            out.extend(_exc_names(elt))
        return out
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    return []


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge generator contracts in ``sources`` (path -> text).

    Returns a dict with verdict/findings/unknown/sites/safe/exempted and
    exclusion accounting.  Garbage input is ``bad_input``; an empty
    mapping is ``no_sources``; zero judged sites is ``no_sites`` and is
    never clean.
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
                "exclusions_used": [], "exclusions_unused": list(exclusions)}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"plain_generator": 0, "async_generator": 0,
            "yield_from_iterable": 0, "iter_dunder_generator": 0,
            "send_none_first": 0, "iteration_match": 0}
    excluded_hits = set()
    seen = {}

    def add(path, qualname, kind, detail):
        key = (path, qualname, kind, detail)
        occurrence = seen.get(key, 0)
        seen[key] = occurrence + 1
        fid = _identity(path, qualname, kind, detail, occurrence)
        if fid in exclusions:
            excluded_hits.add(fid)
            return
        findings.append({"id": fid, "path": path, "qualname": qualname,
                         "kind": kind, "detail": detail})

    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown += 1
            continue

        # Shadowed stop names and import aliases.
        aliases = {}
        shadowed = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    if a.name in ("StopIteration", "StopAsyncIteration"):
                        aliases[a.asname or a.name] = a.name
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for t in targets:
                    if isinstance(t, ast.Name) and t.id in (
                            "StopIteration", "StopAsyncIteration"):
                        shadowed.add(t.id)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if stmt.name in ("StopIteration", "StopAsyncIteration"):
                    shadowed.add(stmt.name)

        # Same-source StopIteration subclasses.
        stop_subclasses = {"StopIteration": "StopIteration",
                           "StopAsyncIteration": "StopAsyncIteration"}
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                for base in stmt.bases:
                    bname = base.id if isinstance(base, ast.Name) else \
                        base.attr if isinstance(base, ast.Attribute) else None
                    root = aliases.get(bname, bname)
                    if root in stop_subclasses and root not in shadowed:
                        stop_subclasses[stmt.name] = root

        # Collect definitions: (node, qualname, in_class, conditional).
        defs = []

        def collect(body, prefix, in_class, conditional):
            for stmt in body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    defs.append((stmt, prefix + stmt.name, in_class,
                                 conditional))
                    collect(stmt.body, prefix + stmt.name + ".", False,
                            conditional)
                elif isinstance(stmt, ast.ClassDef):
                    collect(stmt.body, prefix + stmt.name + ".", True,
                            conditional)
                elif isinstance(stmt, (ast.If, ast.Try, ast.TryStar,
                                       ast.For, ast.AsyncFor, ast.While,
                                       ast.With, ast.AsyncWith)):
                    for field in ("body", "orelse", "finalbody"):
                        collect(getattr(stmt, field, []), prefix,
                                in_class, True)
                    for handler in getattr(stmt, "handlers", []):
                        collect(handler.body, prefix, in_class, True)

        collect(tree.body, "", False, False)

        # Same-source generator functions by bare name (module level).
        gen_by_name = {}
        for node, qual, in_class, conditional in defs:
            if "." not in qual and _is_generator(node):
                gen_by_name.setdefault(node.name, []).append(
                    (node, conditional))

        def resolve_gen(name):
            cands = gen_by_name.get(name, [])
            if len(cands) != 1:
                return None, bool(cands)
            node, conditional = cands[0]
            if conditional or node.decorator_list:
                return None, True
            return node, False

        for node, qual, in_class, conditional in defs:
            if not _is_generator(node):
                continue
            decs = [_decorator_name(d) for d in node.decorator_list]
            if conditional:
                unknown += 1
                continue
            if decs and not all(d in KNOWN_DECORATORS for d in decs):
                unknown += 1
                continue
            sites += 1
            is_async = isinstance(node, ast.AsyncFunctionDef)
            if in_class and node.name in LEGIT_DUNDERS:
                safe["iter_dunder_generator"] += 1
            elif in_class and node.name in FORBIDDEN_DUNDERS:
                add(path, qual, "generator_dunder", node.name)
            elif is_async:
                safe["async_generator"] += 1
            else:
                safe["plain_generator"] += 1

            stop_root = "StopAsyncIteration" if is_async else "StopIteration"
            # Bare raise whose innermost enclosing handler is
            # except <stop> in own body (an inner handler rebinds it).
            def walk_bare(stmts, handler_is_stop):
                for stmt in stmts:
                    if isinstance(stmt, ast.Raise) and stmt.exc is None \
                            and handler_is_stop:
                        add(path, qual,
                            "stopiteration_in_generator" if not is_async
                            else "stopasynciteration_in_generator",
                            "bare_raise")
                    elif isinstance(stmt, (ast.Try, ast.TryStar)):
                        walk_bare(stmt.body, handler_is_stop)
                        for handler in stmt.handlers:
                            names = [aliases.get(n, n)
                                     for n in _exc_names(handler.type)]
                            roots = [stop_subclasses.get(n) for n in names]
                            walk_bare(handler.body,
                                      stop_root in roots
                                      and stop_root not in shadowed)
                        walk_bare(stmt.orelse, handler_is_stop)
                        walk_bare(stmt.finalbody, handler_is_stop)
                    elif isinstance(stmt, (ast.FunctionDef,
                                           ast.AsyncFunctionDef,
                                           ast.ClassDef)):
                        continue
                    else:
                        for child in ast.iter_child_nodes(stmt):
                            if isinstance(child, ast.stmt):
                                walk_bare([child], handler_is_stop)

            walk_bare(node.body, False)
            for cur in _own_nodes(node):
                if isinstance(cur, ast.Raise) and cur.exc is not None:
                    exc = cur.exc
                    target = exc.func if isinstance(exc, ast.Call) else exc
                    name = target.id if isinstance(target, ast.Name) else \
                        target.attr if isinstance(target, ast.Attribute) \
                        else None
                    root = stop_subclasses.get(aliases.get(name, name))
                    if root == stop_root:
                        if stop_root in shadowed:
                            unknown += 1
                        else:
                            add(path, qual,
                                "stopiteration_in_generator" if not is_async
                                else "stopasynciteration_in_generator",
                                name)
                    elif root is not None:
                        # Wrong stop type for this flavour: propagates
                        # as-is, not a PEP 479 break.  Not judged.
                        pass
                if isinstance(cur, ast.YieldFrom):
                    value = cur.value
                    if isinstance(value, ast.Constant):
                        if isinstance(value.value, (str, bytes)):
                            safe["yield_from_iterable"] += 1
                        else:
                            add(path, qual, "yield_from_non_iterable",
                                type(value.value).__name__)
                    elif isinstance(value, (ast.List, ast.Tuple, ast.Set,
                                            ast.Dict, ast.ListComp,
                                            ast.SetComp, ast.DictComp,
                                            ast.GeneratorExp)):
                        safe["yield_from_iterable"] += 1
                    elif isinstance(value, ast.Call) and isinstance(
                            value.func, ast.Name):
                        target, ambiguous = resolve_gen(value.func.id)
                        if ambiguous:
                            unknown += 1
                        elif target is not None:
                            if isinstance(target, ast.AsyncFunctionDef):
                                add(path, qual,
                                    "yield_from_async_generator",
                                    value.func.id)
                            else:
                                safe["yield_from_iterable"] += 1
                    # Other shapes: unprovable, outside denominator.

        # Same-source call sites anywhere in the module (not in defs of
        # the generator itself is fine -- a recursive send is still a
        # just-started generator).
        for cur in ast.walk(tree):
            # for / async for over a generator call.
            if isinstance(cur, (ast.For, ast.AsyncFor)) and isinstance(
                    cur.iter, ast.Call) and isinstance(
                    cur.iter.func, ast.Name):
                target, ambiguous = resolve_gen(cur.iter.func.id)
                if ambiguous:
                    unknown += 1
                elif target is not None:
                    sites += 1
                    target_async = isinstance(target, ast.AsyncFunctionDef)
                    loop_async = isinstance(cur, ast.AsyncFor)
                    if target_async != loop_async:
                        add(path, cur.iter.func.id, "iteration_mismatch",
                            "async_for_over_sync" if loop_async
                            else "for_over_async")
                    else:
                        safe["iteration_match"] += 1
            # gen().send(x)
            if isinstance(cur, ast.Call) and isinstance(
                    cur.func, ast.Attribute) and cur.func.attr == "send" \
                    and isinstance(cur.func.value, ast.Call) and \
                    isinstance(cur.func.value.func, ast.Name):
                target, ambiguous = resolve_gen(cur.func.value.func.id)
                if ambiguous:
                    unknown += 1
                elif target is not None and \
                        not isinstance(target, ast.AsyncFunctionDef):
                    sites += 1
                    if cur.args and isinstance(cur.args[0], ast.Constant):
                        if cur.args[0].value is None:
                            safe["send_none_first"] += 1
                        else:
                            add(path, cur.func.value.func.id,
                                "send_before_start",
                                type(cur.args[0].value).__name__)
                    elif cur.args:
                        unknown += 1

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
