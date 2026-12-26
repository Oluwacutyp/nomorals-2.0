"""Metaclass-contract ratchet (Workshop 94).

Pure stdlib, parse-only judge over path->text sources.  Finds module
level class definitions that break the metaclass contract in ways
CPython rejects at class-creation time or silently corrupts:

- ``metaclass=`` a provably non-callable literal, a builtin non-type
  (``object``/``int``/...), an async function, or a same-source class
  that is not a ``type`` subclass and defines no ``__init__``/``__new__``
  factory shape (``TypeError`` when the metaclass is called);
- a same-source function/lambda (or factory class) metaclass whose
  signature cannot accept ``(name, bases, namespace, **class_kwargs)``;
- a metaclass conflict: explicit/bases' metaclasses that are provably
  unrelated same-source ``type`` subclasses (neither a subclass of the
  other).  A less-derived explicit metaclass beside a more-derived
  base metaclass is legal and counted safe, never judged;
- ``__init_subclass__`` defined with no receiver (plain/classmethod
  form is called with the subclass), or async (the coroutine is never
  awaited, so the hook body silently never runs);
- class keywords that mismatch the nearest same-source
  ``__init_subclass__`` in the bases' lineage (unknown keyword, or a
  required parameter no keyword supplies), or any class keyword when
  the lineage provably ends at ``object`` (``takes no keyword
  arguments``).  ``**kwargs`` hooks accept any keyword, counted safe;
- ``__prepare__`` on a provable metaclass (``type`` subclass, or used
  as ``metaclass=`` in the same source) whose arity cannot accept the
  call (classmethod form receives ``(metaclass, name, bases)``;
  plain/staticmethod/assigned-lambda form receives ``(name, bases)``),
  or
  async ``__prepare__`` (``must return a mapping, not coroutine``);
- a hook (``__init_subclass__``/``__prepare__``) overwritten by a
  non-callable literal or a ``property``, or defined twice in one
  class body so the first definition is silently discarded.

Safe counterparts are counted beside findings: plain classes, classes
with a provable metaclass, well-shaped ``__init_subclass__`` /
``__prepare__`` hooks, and class keywords matching the resolved hook.
Anything unprovable -- foreign/attribute/subscript bases, foreign
metaclass names, decorated or nested/conditional class definitions,
ambiguous duplicate names, unknown decorators, ``**`` class keywords,
parse errors -- is counted unknown, never guessed, and blocks a clean
verdict.  Non-class bases and cross-module references are residuals,
outside the denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
BUILTIN_BASES = {
    "object", "BaseException", "Exception", "ValueError", "TypeError",
    "KeyError", "IndexError", "RuntimeError", "StopIteration",
    "StopAsyncIteration", "AttributeError", "ImportError", "OSError",
    "dict", "list", "set", "tuple", "str", "bytes", "int", "float",
    "type",
}
BUILTIN_NON_TYPE = {
    "object", "int", "str", "bytes", "list", "dict", "set", "tuple",
    "float", "bool",
}
HOOKS = ("__init_subclass__", "__prepare__")
KNOWN_DECORATORS = {"staticmethod", "classmethod", "property"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _decorator_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    return None


def _params(node):
    """(positional names, required positional, kwonly, required kwonly,
    has_vararg, has_kwargs) for a FunctionDef/Lambda."""
    args = node.args
    pos = [a.arg for a in list(args.posonlyargs) + list(args.args)]
    n_defaults = len(args.defaults)
    required_pos = pos[:len(pos) - n_defaults] if n_defaults else list(pos)
    kwonly = [a.arg for a in args.kwonlyargs]
    required_kwonly = [a.arg for a, d in zip(args.kwonlyargs,
                                             args.kw_defaults)
                       if d is None]
    return (pos, required_pos, kwonly, required_kwonly,
            args.vararg is not None, args.kwarg is not None)


def _call_mismatch(node, supplied_pos, supplied_kw, drop_receiver=False):
    """Detail string if calling ``node`` with that many positional
    arguments and those keyword names provably raises TypeError."""
    pos, required_pos, kwonly, required_kwonly, vararg, kwargs = \
        _params(node)
    if drop_receiver and pos:
        pos = pos[1:]
        required_pos = [p for p in required_pos if p in pos]
    supplied_kw = set(supplied_kw)
    if len(required_pos) > supplied_pos + len(
            [p for p in required_pos[supplied_pos:]
             if p in supplied_kw]):
        missing = [p for p in required_pos[supplied_pos:]
                   if p not in supplied_kw]
        if missing:
            return "missing:" + ",".join(sorted(missing))
    if not vararg and supplied_pos > len(pos):
        return "too_many_positional"
    missing_kw = [k for k in required_kwonly if k not in supplied_kw]
    if missing_kw:
        return "missing:" + ",".join(sorted(missing_kw))
    if not kwargs:
        unknown = supplied_kw - set(pos) - set(kwonly)
        if unknown:
            return "unknown:" + ",".join(sorted(unknown))
    return None


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge metaclass contracts in ``sources`` (path -> text).

    Denominator is module-level class definitions.  Returns a dict
    with verdict/findings/unknown/sites/safe/exempted and exclusion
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
                "exclusions_used": [], "exclusions_unused": list(exclusions)}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"plain_class": 0, "metaclass_class": 0,
            "init_subclass_hook": 0, "prepare_hook": 0,
            "class_keyword_match": 0}
    excluded_hits = set()
    seen = {}
    add_calls = [0]

    def add(path, qualname, kind, detail):
        add_calls[0] += 1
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

        classes = {}
        functions = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                classes.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                functions.setdefault(stmt.name, []).append(stmt)
        top_ids = {id(s) for s in tree.body
                   if isinstance(s, ast.ClassDef)}
        for cur in ast.walk(tree):
            if isinstance(cur, ast.ClassDef) and id(cur) not in top_ids:
                unknown += 1

        def unique_class(name):
            cands = classes.get(name, [])
            return cands[0] if len(cands) == 1 else None

        def unique_function(name):
            cands = functions.get(name, [])
            return cands[0] if len(cands) == 1 else None

        def base_kind(base):
            """('class', node) / ('builtin', name) / ('foreign', None)."""
            if isinstance(base, ast.Name):
                node = unique_class(base.id)
                if node is not None:
                    return "class", node
                if base.id in classes or base.id in functions:
                    return "foreign", None
                if base.id in BUILTIN_BASES:
                    return "builtin", base.id
            return "foreign", None

        def ancestors(node, seen_names=None):
            """Same-source ancestor class names + builtin base names,
            and whether the lineage is complete."""
            seen_names = seen_names or set()
            names = set()
            complete = True
            for base in node.bases:
                kind, target = base_kind(base)
                if kind == "class":
                    if target.name in seen_names:
                        continue
                    seen_names.add(target.name)
                    names.add(target.name)
                    sub, sub_complete = ancestors(target, seen_names)
                    names |= sub
                    complete = complete and sub_complete
                elif kind == "builtin":
                    names.add(target)
                elif isinstance(base, ast.Name) and base.id == "type" \
                        and "type" not in classes:
                    names.add("type")
                else:
                    complete = False
            return names, complete

        def is_type_subclass(node):
            names, _ = ancestors(node)
            return "type" in names

        def hook_entries(node, hook):
            entries = []
            for stmt in node.body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)) \
                        and stmt.name == hook:
                    entries.append(stmt)
                elif isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name) and t.id == hook:
                            entries.append(stmt)
                elif isinstance(stmt, ast.AnnAssign) \
                        and isinstance(stmt.target, ast.Name) \
                        and stmt.target.id == hook \
                        and stmt.value is not None:
                    entries.append(stmt)
            return entries

        def defines_in_lineage(node, name):
            if hook_entries(node, name):
                return True
            for base in node.bases:
                kind, target = base_kind(base)
                if kind == "class" and defines_in_lineage(target, name):
                    return True
            return False

        # Names used as metaclass= in this source.
        used_as_metaclass = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                for kw in stmt.keywords:
                    if kw.arg == "metaclass" and isinstance(
                            kw.value, ast.Name):
                        used_as_metaclass.add(kw.value.id)

        def explicit_metaclass(node):
            for kw in node.keywords:
                if kw.arg == "metaclass":
                    return kw.value
            return None

        def metaclass_of(node, depth=0):
            """('type'|'class'|'function'|'literal'|'unknown', name)."""
            if depth > 50:
                return "unknown", None
            value = explicit_metaclass(node)
            if value is not None:
                if isinstance(value, ast.Name):
                    if unique_class(value.id) is not None:
                        return "class", value.id
                    if unique_function(value.id) is not None:
                        return "function", value.id
                    if value.id == "type" and "type" not in classes \
                            and "type" not in functions:
                        return "type", "type"
                    if value.id in BUILTIN_NON_TYPE \
                            and value.id not in classes:
                        return "literal", value.id
                    return "unknown", None
                if isinstance(value, ast.Lambda):
                    return "function", "<lambda>"
                if isinstance(value, (ast.Constant, ast.List, ast.Dict,
                                      ast.Set, ast.Tuple)):
                    return "literal", type(value).__name__
                return "unknown", None
            if not node.bases:
                return "type", "type"
            metas = []
            for base in node.bases:
                kind, target = base_kind(base)
                if kind == "class":
                    metas.append(metaclass_of(target, depth + 1))
                elif kind == "builtin":
                    metas.append(("type", "type"))
                else:
                    metas.append(("unknown", None))
            if any(m[0] == "unknown" for m in metas):
                return "unknown", None
            if any(m[0] not in ("type", "class") for m in metas):
                return "unknown", None
            for cand in metas:
                if all(meta_subclass(cand, other) for other in metas):
                    return cand
            return "unknown", None

        def meta_subclass(a, b):
            """True if metaclass a is provably a (non-strict) subclass
            of metaclass b; both ('type'|'class', name)."""
            if a == b:
                return True
            if b[0] == "type":
                if a[0] == "type":
                    return True
                node = unique_class(a[1])
                return node is not None and is_type_subclass(node)
            if a[0] != "class":
                return False
            node = unique_class(a[1])
            if node is None:
                return False
            names, _ = ancestors(node)
            return b[1] in names

        for stmt in tree.body:
            if not isinstance(stmt, ast.ClassDef):
                continue
            sites += 1
            reasons = set()
            before = add_calls[0]
            if stmt.decorator_list:
                unknown += 1
                continue
            if len(classes.get(stmt.name, [])) > 1:
                reasons.add("ambiguous_class_name")
            keywords = [kw.arg for kw in stmt.keywords
                        if kw.arg != "metaclass"]
            if any(k is None for k in keywords):
                reasons.add("star_class_keywords")
                keywords = [k for k in keywords if k is not None]
            meta_value = explicit_metaclass(stmt)

            # --- explicit metaclass shape ---------------------------
            if meta_value is not None:
                if isinstance(meta_value, (ast.Constant, ast.List,
                                           ast.Dict, ast.Set,
                                           ast.Tuple)):
                    add(path, stmt.name, "metaclass_not_callable",
                        type(meta_value).__name__)
                elif isinstance(meta_value, ast.Lambda):
                    detail = _call_mismatch(meta_value, 3, keywords)
                    if detail:
                        add(path, stmt.name, "metaclass_arity", detail)
                elif isinstance(meta_value, ast.Name):
                    name = meta_value.id
                    cls_node = unique_class(name)
                    fn_node = unique_function(name)
                    if cls_node is not None:
                        if is_type_subclass(cls_node):
                            pass
                        elif defines_in_lineage(cls_node, "__init__") \
                                or defines_in_lineage(cls_node,
                                                      "__new__"):
                            hook = "__init__" if defines_in_lineage(
                                cls_node, "__init__") else "__new__"
                            entries = []
                            stack = [cls_node]
                            while stack and not entries:
                                cur = stack.pop(0)
                                entries = hook_entries(cur, hook)
                                for b in cur.bases:
                                    k, t = base_kind(b)
                                    if k == "class":
                                        stack.append(t)
                            entry = entries[-1] if entries else None
                            if isinstance(entry, (ast.FunctionDef,
                                                  ast.AsyncFunctionDef)):
                                detail = _call_mismatch(
                                    entry, 3, keywords,
                                    drop_receiver=True)
                                if detail:
                                    add(path, stmt.name,
                                        "metaclass_arity", detail)
                            else:
                                reasons.add("factory_metaclass_shape")
                        else:
                            _, complete = ancestors(cls_node)
                            if complete:
                                add(path, stmt.name,
                                    "metaclass_not_callable", name)
                            else:
                                reasons.add("foreign_metaclass_lineage")
                    elif fn_node is not None:
                        if isinstance(fn_node, ast.AsyncFunctionDef):
                            add(path, stmt.name,
                                "metaclass_not_callable",
                                "async:" + name)
                        elif fn_node.decorator_list:
                            reasons.add("decorated_metaclass_function")
                        else:
                            detail = _call_mismatch(fn_node, 3, keywords)
                            if detail:
                                add(path, stmt.name, "metaclass_arity",
                                    detail)
                    elif name == "type" and "type" not in classes \
                            and "type" not in functions:
                        pass
                    elif name in BUILTIN_NON_TYPE \
                            and name not in classes \
                            and name not in functions:
                        add(path, stmt.name, "metaclass_not_callable",
                            name)
                    else:
                        reasons.add("foreign_metaclass")
                else:
                    reasons.add("foreign_metaclass")

            # --- metaclass conflict ---------------------------------
            candidates = []
            conflict_unknown = False
            if meta_value is not None:
                kind, name = metaclass_of(stmt)
                if kind in ("type", "class"):
                    candidates.append((kind, name))
                elif kind == "unknown":
                    conflict_unknown = True
            for base in stmt.bases:
                kind, target = base_kind(base)
                if kind == "class":
                    meta = metaclass_of(target)
                    if meta[0] in ("type", "class"):
                        candidates.append(meta)
                    else:
                        conflict_unknown = True
                elif kind == "builtin":
                    candidates.append(("type", "type"))
                else:
                    conflict_unknown = True
            conflict = False
            for i, a in enumerate(candidates):
                for b in candidates[i + 1:]:
                    if not meta_subclass(a, b) \
                            and not meta_subclass(b, a):
                        conflict = True
            if conflict:
                add(path, stmt.name, "metaclass_conflict",
                    ",".join(sorted({c[1] for c in candidates})))
            elif conflict_unknown and len(stmt.bases) + (
                    1 if meta_value is not None else 0) > 1:
                reasons.add("unknown_metaclass_candidate")

            # --- hooks defined in this class ------------------------
            for hook in HOOKS:
                entries = hook_entries(stmt, hook)
                if not entries:
                    continue
                relevant = hook == "__init_subclass__" \
                    or is_type_subclass(stmt) \
                    or stmt.name in used_as_metaclass
                if not relevant:
                    continue
                for _extra in entries[1:]:
                    add(path, stmt.name, "hook_overwritten",
                        "duplicate:" + hook)
                entry = entries[-1]
                if isinstance(entry, (ast.Assign, ast.AnnAssign)):
                    value = entry.value
                    if isinstance(value, (ast.Constant, ast.List,
                                          ast.Dict, ast.Set,
                                          ast.Tuple)):
                        add(path, stmt.name, "hook_overwritten", hook)
                    elif isinstance(value, ast.Lambda):
                        if hook == "__prepare__":
                            detail = _call_mismatch(value, 2, ())
                            if detail:
                                add(path, stmt.name, "prepare_arity",
                                    detail)
                            else:
                                safe["prepare_hook"] += 1
                        else:
                            pos, _, _, _, vararg, _ = _params(value)
                            if not pos and not vararg:
                                add(path, stmt.name,
                                    "init_subclass_arity", hook)
                            else:
                                safe["init_subclass_hook"] += 1
                    else:
                        reasons.add("dynamic_hook_assignment")
                    continue
                decs = [_decorator_name(d)
                        for d in entry.decorator_list]
                if decs and not all(d in KNOWN_DECORATORS
                                    for d in decs):
                    reasons.add("unknown_hook_decorator")
                    continue
                if "property" in decs:
                    add(path, stmt.name, "hook_overwritten",
                        "property:" + hook)
                    continue
                if isinstance(entry, ast.AsyncFunctionDef):
                    add(path, stmt.name, "async_metaclass_hook", hook)
                    continue
                if hook == "__init_subclass__":
                    if "staticmethod" in decs:
                        safe["init_subclass_hook"] += 1
                    else:
                        pos, _, _, _, vararg, _ = _params(entry)
                        if not pos and not vararg:
                            add(path, stmt.name,
                                "init_subclass_arity", hook)
                        else:
                            safe["init_subclass_hook"] += 1
                else:
                    supplied = 3 if "classmethod" in decs else 2
                    detail = _call_mismatch(entry, supplied, (),
                                            drop_receiver=False)
                    if detail:
                        add(path, stmt.name, "prepare_arity", detail)
                    else:
                        safe["prepare_hook"] += 1

            # --- class keywords vs resolved __init_subclass__ -------
            if stmt.bases:
                hook_node = None
                hook_static = False
                lineage_complete = True
                queue = list(stmt.bases)
                visited = set()
                while queue and hook_node is None:
                    base = queue.pop(0)
                    kind, target = base_kind(base)
                    if kind == "builtin":
                        continue
                    if kind != "class":
                        lineage_complete = False
                        continue
                    if target.name in visited:
                        continue
                    visited.add(target.name)
                    entries = hook_entries(target, "__init_subclass__")
                    if entries:
                        hook_node = entries[-1]
                        if isinstance(hook_node, (ast.FunctionDef,
                                                  ast.AsyncFunctionDef)):
                            decs = [_decorator_name(d) for d in
                                    hook_node.decorator_list]
                            hook_static = "staticmethod" in decs
                        break
                    queue.extend(target.bases)
                if hook_node is not None and lineage_complete:
                    if isinstance(hook_node, (ast.FunctionDef,
                                              ast.AsyncFunctionDef)):
                        pos, required_pos, kwonly, req_kw, vararg, \
                            has_kwargs = _params(hook_node)
                        if not hook_static and pos:
                            pos = pos[1:]
                            required_pos = [p for p in required_pos
                                            if p in pos]
                        missing = [p for p in required_pos
                                   if p not in keywords]
                        missing += [k for k in req_kw
                                    if k not in keywords]
                        unknown_kw = [] if has_kwargs else [
                            k for k in keywords
                            if k not in pos and k not in kwonly]
                        if missing or unknown_kw:
                            parts = []
                            if missing:
                                parts.append("missing:" + ",".join(
                                    sorted(set(missing))))
                            if unknown_kw:
                                parts.append("unknown:" + ",".join(
                                    sorted(set(unknown_kw))))
                            add(path, stmt.name,
                                "class_keyword_mismatch",
                                ";".join(parts))
                        else:
                            safe["class_keyword_match"] += 1
                    elif isinstance(hook_node, (ast.Assign,
                                                ast.AnnAssign)) \
                            and isinstance(hook_node.value, ast.Lambda):
                        pos, required_pos, kwonly, req_kw, vararg, \
                            has_kwargs = _params(hook_node.value)
                        if pos:
                            pos = pos[1:]
                            required_pos = [p for p in required_pos
                                            if p in pos]
                        missing = [p for p in required_pos
                                   if p not in keywords]
                        missing += [k for k in req_kw
                                    if k not in keywords]
                        unknown_kw = [] if has_kwargs else [
                            k for k in keywords
                            if k not in pos and k not in kwonly]
                        if missing or unknown_kw:
                            add(path, stmt.name,
                                "class_keyword_mismatch",
                                "missing:" + ",".join(sorted(
                                    set(missing))) if missing else
                                "unknown:" + ",".join(sorted(
                                    set(unknown_kw))))
                        else:
                            safe["class_keyword_match"] += 1
                    # Overwritten/dynamic hooks already judged at the
                    # defining class; not double-counted here.
                elif hook_node is None and lineage_complete:
                    if keywords:
                        add(path, stmt.name, "class_keyword_mismatch",
                            "unknown:" + ",".join(sorted(keywords)))
                else:
                    reasons.add("foreign_base_lineage")
            elif keywords:
                add(path, stmt.name, "class_keyword_mismatch",
                    "unknown:" + ",".join(sorted(keywords)))

            unknown += len(reasons)
            if add_calls[0] == before and not reasons:
                if meta_value is not None:
                    safe["metaclass_class"] += 1
                else:
                    safe["plain_class"] += 1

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
            "current_total": len(current), "baseline_total": len(baseline)}
