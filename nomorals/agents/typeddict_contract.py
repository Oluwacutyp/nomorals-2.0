"""TypedDict-contract ratchet (Workshop 95).

Pure stdlib, parse-only judge over path->text sources.  Finds
same-source ``typing.TypedDict`` definitions and references that break
the TypedDict contract in ways CPython rejects at class-creation time,
silently ignores, or type checkers reject while the runtime pretends
nothing happened:

- a non-TypedDict base beside a TypedDict base (``class P(TypedDict,
  dict)`` / a same-source plain class): ``TypeError: cannot inherit
  from both a TypedDict type and a non-TypedDict base class``.
  ``Generic[...]`` and other TypedDict bases are legal, counted safe;
- class keywords other than ``total=`` (``TypeError`` from
  ``_TypedDictMeta``), and ``total=`` a provably non-bool literal
  (silently truthiness-coerced, so ``total=1``/``total="no"`` lie);
- methods defined in a TypedDict body and values assigned to keys
  (``x: int = 1``): neither is a key/default -- the runtime keeps them
  as plain class attributes and ``P()`` does not supply them;
- a key annotated twice in one body (the second silently overwrites
  the first in ``__annotations__``), and an inherited key redefined
  with a different annotation or flipped requiredness;
- ``Required``/``NotRequired`` nested inside each other, used bare
  without a subscript, or used in an annotation outside a TypedDict
  (plain class, function signature, module variable), where they have
  no meaning;
- functional syntax ``TypedDict('P', {...})`` with a non-string literal
  key, duplicate literal keys, a name that does not match the assigned
  target, bad arity, or the deprecated kwargs-fields form;
- ``isinstance``/``issubclass`` against a same-source TypedDict
  (``TypeError: TypedDict does not support instance and class
  checks``).

Safe counterparts are counted beside findings: plain and
``total=False`` TypedDict classes, functional TypedDicts, and
inherited keys redefined identically.  Anything unprovable -- foreign
or attribute bases, a ``TypedDict`` name not provably imported from
``typing``/``typing_extensions``, shadowed markers, decorated or
nested/conditional definitions, ambiguous duplicate names, non-literal
``total=``, version-dependent ``closed=``/``extra_items=`` keywords,
parse errors -- is counted unknown, never guessed, and blocks a clean
verdict.  Cross-module TypedDict references are residuals, outside the
denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
TYPING_MODULES = {"typing", "typing_extensions"}
MARKERS = {"TypedDict", "Required", "NotRequired", "Generic"}
BUILTIN_BASES = {
    "object", "dict", "list", "set", "tuple", "str", "bytes", "int",
    "float", "bool", "type", "BaseException", "Exception",
}
VERSION_KEYWORDS = {"closed", "extra_items"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _dump(node):
    return ast.dump(node, annotate_fields=False)


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge TypedDict contracts in ``sources`` (path -> text).

    Denominator is same-source TypedDict definitions (class and
    functional) plus judged same-source references (runtime checks,
    ``Required``/``NotRequired`` outside a TypedDict).  Returns a dict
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
                "exclusions_used": [],
                "exclusions_unused": list(exclusions or ())}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"typeddict_class": 0, "total_false_typeddict": 0,
            "functional_typeddict": 0, "inherited_key_match": 0}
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

        # --- marker imports -------------------------------------------
        # alias -> marker name, only when provably from typing*.
        marker_alias = {}
        module_alias = {}   # alias -> typing module
        foreign_marker = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom):
                for a in stmt.names:
                    if a.name in MARKERS:
                        if stmt.module in TYPING_MODULES \
                                and stmt.level == 0:
                            marker_alias[a.asname or a.name] = a.name
                        else:
                            foreign_marker.add(a.asname or a.name)
            elif isinstance(stmt, ast.Import):
                for a in stmt.names:
                    if a.name in TYPING_MODULES:
                        module_alias[a.asname or a.name] = a.name

        classes = {}
        functions = {}
        assignments = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                classes.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                functions.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    if isinstance(t, ast.Name):
                        assignments.setdefault(t.id, []).append(stmt)
            elif isinstance(stmt, ast.AnnAssign) \
                    and isinstance(stmt.target, ast.Name):
                assignments.setdefault(stmt.target.id, []).append(stmt)

        shadowed = {name for name in marker_alias
                    if name in classes or name in functions
                    or name in assignments}

        def marker_of(node):
            """Marker name if node provably denotes a typing marker."""
            if isinstance(node, ast.Name):
                if node.id in shadowed:
                    return None
                return marker_alias.get(node.id)
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in module_alias \
                    and node.value.id not in shadowed \
                    and node.attr in MARKERS:
                return node.attr
            return None

        def looks_like_marker(node):
            """Name/attribute spelling a marker, proven or not."""
            if isinstance(node, ast.Name):
                return node.id in MARKERS or node.id in marker_alias \
                    or node.id in foreign_marker
            if isinstance(node, ast.Attribute):
                return node.attr in MARKERS
            if isinstance(node, ast.Subscript):
                return looks_like_marker(node.value)
            return False

        def unique_class(name):
            cands = classes.get(name, [])
            return cands[0] if len(cands) == 1 else None

        # Functional TypedDict assignments: name -> Assign node.
        functional = {}
        for name, stmts in assignments.items():
            for stmt in stmts:
                value = stmt.value if isinstance(
                    stmt, (ast.Assign, ast.AnnAssign)) else None
                if isinstance(value, ast.Call) \
                        and marker_of(value.func) == "TypedDict":
                    functional.setdefault(name, []).append(stmt)

        td_memo = {}

        def is_typeddict_class(node, depth=0):
            """True/False/None(unknown) for a module-level class."""
            if id(node) in td_memo:
                return td_memo[id(node)]
            if depth > 50:
                return None
            result = False
            saw_unknown = False
            for base in node.bases:
                if marker_of(base) == "TypedDict":
                    result = True
                elif isinstance(base, ast.Subscript) \
                        and marker_of(base.value) == "Generic":
                    continue
                elif looks_like_marker(base):
                    saw_unknown = True
                elif isinstance(base, ast.Name) \
                        and unique_class(base.id) is not None:
                    sub = is_typeddict_class(unique_class(base.id),
                                             depth + 1)
                    if sub:
                        result = True
                    elif sub is None:
                        saw_unknown = True
                elif isinstance(base, ast.Name) \
                        and base.id in functional \
                        and len(functional[base.id]) == 1:
                    result = True
                elif looks_like_marker(base):
                    saw_unknown = True
                elif isinstance(base, ast.Name) \
                        and (base.id in BUILTIN_BASES
                             and base.id not in classes):
                    continue
                else:
                    saw_unknown = True
            if not result and saw_unknown:
                result = None
            td_memo[id(node)] = result
            return result

        td_names = set()
        for name in classes:
            node = unique_class(name)
            if node is not None and is_typeddict_class(node):
                td_names.add(name)
        td_names |= {n for n, v in functional.items() if len(v) == 1}

        # Nested/conditional potential TypedDict definitions: unknown.
        top_ids = {id(s) for s in tree.body}
        for cur in ast.walk(tree):
            if isinstance(cur, ast.ClassDef) and id(cur) not in top_ids:
                if any(looks_like_marker(b) or (
                        isinstance(b, ast.Name) and b.id in td_names)
                       for b in cur.bases):
                    unknown += 1

        def wrapper_of(annotation):
            """('Required'|'NotRequired'|None, inner node)."""
            if isinstance(annotation, ast.Subscript):
                marker = marker_of(annotation.value)
                if marker in ("Required", "NotRequired"):
                    return marker, annotation.slice
            return None, annotation

        def check_annotation(path, qualname, annotation, in_td,
                             reasons):
            """Judge Required/NotRequired shape; return wrapper."""
            if isinstance(annotation, ast.Constant) \
                    and isinstance(annotation.value, str):
                try:
                    annotation = ast.parse(
                        annotation.value, mode="eval").body
                except (SyntaxError, ValueError):
                    reasons.add("unparseable_string_annotation")
                    return None
            wrapper, inner = wrapper_of(annotation)
            for sub in ast.walk(annotation):
                if sub is annotation:
                    continue
                if isinstance(sub, ast.Subscript) \
                        and marker_of(sub.value) in (
                            "Required", "NotRequired") \
                        and not (wrapper and sub is inner):
                    # Required/NotRequired anywhere but the top of a
                    # TypedDict key annotation has no meaning; the
                    # immediate nested case is reported below.
                    if not (wrapper and isinstance(
                            inner, ast.Subscript) and sub is inner):
                        add(path, qualname, "required_shape",
                            marker_of(sub.value) + ":nested_deep")
                        break
            if wrapper:
                if isinstance(inner, ast.Tuple):
                    add(path, qualname, "required_shape",
                        wrapper + ":multiple_args")
                inner_wrapper, _ = wrapper_of(inner)
                if inner_wrapper:
                    add(path, qualname, "required_shape",
                        wrapper + "[" + inner_wrapper + "]")
                if not in_td:
                    add(path, qualname, "required_outside_typeddict",
                        wrapper)
                return wrapper
            if marker_of(annotation) in ("Required", "NotRequired"):
                add(path, qualname, "required_shape",
                    marker_of(annotation) + ":bare")
                return marker_of(annotation)
            if looks_like_marker(annotation) and isinstance(
                    annotation, (ast.Name, ast.Attribute, ast.Subscript)):
                # Spells Required/NotRequired/TypedDict but unproven.
                head = annotation
                while isinstance(head, ast.Subscript):
                    head = head.value
                name = head.id if isinstance(head, ast.Name) \
                    else getattr(head, "attr", None)
                if name in ("Required", "NotRequired"):
                    reasons.add("unproven_required_marker")
            return None

        def total_of(node, path, reasons, qualname=None):
            """True/False/None for a class/functional total= keyword."""
            total = True
            for kw in node.keywords:
                if kw.arg == "total":
                    if isinstance(kw.value, ast.Constant) \
                            and isinstance(kw.value.value, bool):
                        total = kw.value.value
                    elif isinstance(kw.value, ast.Constant):
                        add(path, qualname or getattr(node, "name", "<functional>"),
                            "total_not_bool",
                            type(kw.value.value).__name__)
                        total = None
                    else:
                        reasons.add("nonliteral_total")
                        total = None
                elif kw.arg is None:
                    reasons.add("star_keywords")
                elif kw.arg in VERSION_KEYWORDS:
                    reasons.add("version_keyword:" + kw.arg)
                elif isinstance(node, ast.ClassDef):
                    add(path, node.name, "typeddict_unknown_keyword",
                        kw.arg)
            return total

        def own_keys(node, path, reasons, total):
            """key -> (annotation dump, required True/False/None)."""
            keys = {}
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) \
                        and isinstance(stmt.target, ast.Name):
                    key = stmt.target.id
                    wrapper = check_annotation(path, node.name,
                                               stmt.annotation, True,
                                               reasons)
                    if stmt.value is not None:
                        add(path, node.name, "typeddict_value_assignment",
                            key)
                    if key in keys:
                        add(path, node.name, "duplicate_typeddict_key",
                            key)
                    _, inner = wrapper_of(stmt.annotation)
                    required = True if wrapper == "Required" else \
                        False if wrapper == "NotRequired" else total
                    keys[key] = (_dump(inner), required)
                elif isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name):
                            if t.id.startswith("__") \
                                    and t.id.endswith("__"):
                                reasons.add("dunder_assignment")
                            else:
                                add(path, node.name,
                                    "typeddict_value_assignment", t.id)
                        else:
                            reasons.add("complex_assignment")
                elif isinstance(stmt, (ast.FunctionDef,
                                       ast.AsyncFunctionDef)):
                    add(path, node.name, "typeddict_method_member",
                        stmt.name)
                elif isinstance(stmt, ast.Pass):
                    continue
                elif isinstance(stmt, ast.Expr) \
                        and isinstance(stmt.value, ast.Constant) \
                        and isinstance(stmt.value.value, str):
                    continue
                else:
                    reasons.add("conditional_or_nested_member")
            return keys

        def ancestor_keys(node, depth=0):
            """Inherited key map from same-source TypedDict bases."""
            inherited = {}
            if depth > 50:
                return inherited
            for base in node.bases:
                if isinstance(base, ast.Name) \
                        and base.id in functional \
                        and len(functional[base.id]) == 1:
                    call = functional[base.id][0].value
                    ftotal = True
                    for kw in call.keywords:
                        if kw.arg == "total" and isinstance(
                                kw.value, ast.Constant) \
                                and isinstance(kw.value.value, bool):
                            ftotal = kw.value.value
                        elif kw.arg == "total":
                            ftotal = None
                    if len(call.args) == 2 and isinstance(
                            call.args[1], ast.Dict):
                        for k, v in zip(call.args[1].keys,
                                        call.args[1].values):
                            if isinstance(k, ast.Constant) \
                                    and isinstance(k.value, str):
                                wrapper, inner = wrapper_of(v)
                                required = True if wrapper == "Required" \
                                    else False if wrapper == \
                                    "NotRequired" else ftotal
                                inherited[k.value] = (_dump(inner),
                                                      required)
                elif isinstance(base, ast.Name) \
                        and unique_class(base.id) is not None \
                        and is_typeddict_class(unique_class(base.id)):
                    parent = unique_class(base.id)
                    inherited.update(ancestor_keys(parent, depth + 1))
                    # Recompute parent total without re-reporting.
                    ptotal = True
                    for kw in parent.keywords:
                        if kw.arg == "total" and isinstance(
                                kw.value, ast.Constant) \
                                and isinstance(kw.value.value, bool):
                            ptotal = kw.value.value
                        elif kw.arg == "total":
                            ptotal = None
                    for stmt in parent.body:
                        if isinstance(stmt, ast.AnnAssign) \
                                and isinstance(stmt.target, ast.Name):
                            wrapper, inner = wrapper_of(stmt.annotation)
                            required = True if wrapper == "Required" \
                                else False if wrapper == "NotRequired" \
                                else ptotal
                            inherited[stmt.target.id] = (
                                _dump(inner), required)
            return inherited

        # --- class TypedDict definitions ------------------------------
        for stmt in tree.body:
            if not isinstance(stmt, ast.ClassDef):
                continue
            verdict_td = is_typeddict_class(stmt)
            if verdict_td is None and any(
                    looks_like_marker(b) for b in stmt.bases):
                sites += 1
                unknown += 1
                continue
            if not verdict_td:
                # Required/NotRequired in a plain class body.
                for member in stmt.body:
                    if isinstance(member, ast.AnnAssign):
                        before = add_calls[0]
                        reasons = set()
                        check_annotation(path, stmt.name,
                                         member.annotation, False,
                                         reasons)
                        if add_calls[0] > before:
                            sites += 1
                        unknown += len(reasons)
                continue
            sites += 1
            reasons = set()
            before = add_calls[0]
            if stmt.decorator_list:
                unknown += 1
                continue
            if len(classes.get(stmt.name, [])) > 1:
                reasons.add("ambiguous_class_name")
            for base in stmt.bases:
                if marker_of(base) == "TypedDict":
                    continue
                if isinstance(base, ast.Subscript) \
                        and marker_of(base.value) == "Generic":
                    continue
                if isinstance(base, ast.Name) \
                        and unique_class(base.id) is not None:
                    if is_typeddict_class(unique_class(base.id)):
                        continue
                    if is_typeddict_class(unique_class(base.id)) is None:
                        reasons.add("foreign_base_lineage")
                    else:
                        add(path, stmt.name,
                            "typeddict_non_typeddict_base", base.id)
                    continue
                if isinstance(base, ast.Name) \
                        and base.id in functional \
                        and len(functional[base.id]) == 1:
                    continue
                if isinstance(base, ast.Name) \
                        and base.id in BUILTIN_BASES \
                        and base.id not in classes:
                    add(path, stmt.name,
                        "typeddict_non_typeddict_base", base.id)
                    continue
                reasons.add("foreign_base")
            total = total_of(stmt, path, reasons)
            keys = own_keys(stmt, path, reasons, total)
            inherited = ancestor_keys(stmt)
            for key, (ann, required) in keys.items():
                if key not in inherited:
                    continue
                iann, irequired = inherited[key]
                if ann != iann:
                    add(path, stmt.name, "inherited_key_conflict",
                        key + ":annotation")
                elif required is not None and irequired is not None \
                        and required != irequired:
                    add(path, stmt.name, "inherited_key_conflict",
                        key + ":requiredness")
                else:
                    safe["inherited_key_match"] += 1
            unknown += len(reasons)
            if add_calls[0] == before and not reasons:
                if total is False:
                    safe["total_false_typeddict"] += 1
                else:
                    safe["typeddict_class"] += 1

        # --- functional TypedDict definitions -------------------------
        for name in sorted(functional):
            for stmt in functional[name]:
                sites += 1
                reasons = set()
                before = add_calls[0]
                call = stmt.value
                if len(functional[name]) > 1 \
                        or len(assignments.get(name, [])) > 1:
                    reasons.add("ambiguous_functional_name")
                if not call.args:
                    add(path, name, "typeddict_functional_shape",
                        "missing_name")
                elif len(call.args) > 2:
                    add(path, name, "typeddict_functional_shape",
                        "too_many_positional")
                if call.args:
                    first = call.args[0]
                    if isinstance(first, ast.Constant) \
                            and isinstance(first.value, str):
                        if first.value != name:
                            add(path, name,
                                "typeddict_functional_name_mismatch",
                                first.value)
                    else:
                        reasons.add("nonliteral_functional_name")
                field_kwargs = [kw for kw in call.keywords
                                if kw.arg not in ("total", None)]
                if any(kw.arg is None for kw in call.keywords):
                    reasons.add("star_keywords")
                if len(call.args) == 2:
                    fields = call.args[1]
                    if isinstance(fields, ast.Dict):
                        seen_keys = set()
                        for k, v in zip(fields.keys, fields.values):
                            if k is None:
                                reasons.add("dict_unpacking")
                                continue
                            if isinstance(k, ast.Constant) \
                                    and isinstance(k.value, str):
                                if k.value in seen_keys:
                                    add(path, name,
                                        "duplicate_typeddict_key",
                                        k.value)
                                seen_keys.add(k.value)
                                check_annotation(path, name, v, True,
                                                 reasons)
                            elif isinstance(k, ast.Constant):
                                add(path, name,
                                    "typeddict_functional_key",
                                    type(k.value).__name__)
                            else:
                                reasons.add("nonliteral_functional_key")
                    else:
                        reasons.add("nonliteral_fields")
                    for kw in field_kwargs:
                        add(path, name, "typeddict_unknown_keyword",
                            kw.arg)
                elif len(call.args) == 1 and field_kwargs:
                    add(path, name, "typeddict_functional_kwargs",
                        ",".join(sorted(kw.arg for kw in field_kwargs)))
                    for kw in field_kwargs:
                        check_annotation(path, name, kw.value, True,
                                         reasons)
                total_of(call, path, reasons, name)
                unknown += len(reasons)
                if add_calls[0] == before and not reasons:
                    safe["functional_typeddict"] += 1

        # --- references ------------------------------------------------
        td_method_ids = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef) \
                    and is_typeddict_class(stmt):
                for cur in ast.walk(stmt):
                    if isinstance(cur, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)):
                        td_method_ids.add(id(cur))
        for cur in ast.walk(tree):
            if isinstance(cur, ast.Call) \
                    and isinstance(cur.func, ast.Name) \
                    and cur.func.id in ("isinstance", "issubclass") \
                    and cur.func.id not in classes \
                    and cur.func.id not in functions \
                    and len(cur.args) >= 2:
                target = cur.args[1]
                elts = target.elts if isinstance(target, ast.Tuple) \
                    else [target]
                for elt in elts:
                    if isinstance(elt, ast.Name) and elt.id in td_names:
                        sites += 1
                        add(path, elt.id, "typeddict_runtime_check",
                            cur.func.id)
                    elif isinstance(elt, ast.Name) \
                            and elt.id in classes \
                            and len(classes[elt.id]) > 1:
                        unknown += 1
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and id(cur) not in td_method_ids:
                # Methods inside TypedDict classes already judged as
                # method members; judge other signatures.
                annotations = [a.annotation for a in
                               list(cur.args.posonlyargs)
                               + list(cur.args.args)
                               + list(cur.args.kwonlyargs)
                               if a.annotation is not None]
                if cur.args.vararg is not None \
                        and cur.args.vararg.annotation is not None:
                    annotations.append(cur.args.vararg.annotation)
                if cur.args.kwarg is not None \
                        and cur.args.kwarg.annotation is not None:
                    annotations.append(cur.args.kwarg.annotation)
                if cur.returns is not None:
                    annotations.append(cur.returns)
                for ann in annotations:
                    before = add_calls[0]
                    reasons = set()
                    check_annotation(path, cur.name, ann, False, reasons)
                    if add_calls[0] > before:
                        sites += 1
                    unknown += len(reasons)
        # Module-level variable annotations.
        for stmt in tree.body:
            if isinstance(stmt, ast.AnnAssign):
                before = add_calls[0]
                reasons = set()
                check_annotation(path, "<module>", stmt.annotation,
                                 False, reasons)
                if add_calls[0] > before:
                    sites += 1
                unknown += len(reasons)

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
