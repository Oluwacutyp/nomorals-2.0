"""NamedTuple-contract ratchet (Workshop 96).

Pure stdlib, parse-only judge over path->text sources.  Finds
same-source ``typing.NamedTuple`` / ``collections.namedtuple``
definitions that break the NamedTuple contract in ways CPython
rejects at class-creation time or silently ignores:

- a non-NamedTuple base beside a NamedTuple base (``class
  P(NamedTuple, dict)``, ``class P(NamedTuple, tuple)``, a concrete
  NamedTuple beside ``NamedTuple`` itself): ``TypeError: can only
  inherit from a NamedTuple type and Generic``.  ``Generic[...]``
  beside ``NamedTuple`` is legal, counted safe;
- class keywords on a NamedTuple class (``TypeError`` from
  ``NamedTupleMeta``);
- a non-default field after a default field in one body
  (``TypeError: Non-default namedtuple field ... cannot follow
  default field``), a field annotated twice (the second silently
  overwrites the first annotation, one field), and underscore field
  names (``ValueError: Field names cannot start with an
  underscore``);
- annotated "fields" added in a subclass of a concrete same-source
  NamedTuple (``class B(A): y: int``): silently NOT fields --
  ``B._fields`` stays ``A``'s and ``B(x=..., y=...)`` raises.
  Methods, properties and plain class attributes in a NamedTuple
  body or subclass are legal, counted safe (unlike TypedDict);
- functional syntax (``NamedTuple('P', [('x', int)])`` /
  ``namedtuple('P', ['x'])``) with an invalid or keyword typename,
  duplicate / non-identifier / keyword / underscore field names
  (``rename=True`` on the collections form legalises them, counted
  safe; a provably non-bool ``rename=`` is silently coerced), a
  typename that does not match the assigned target, more literal
  ``defaults`` than fields, a provably non-iterable literal
  ``defaults=``, unknown keywords, or a malformed field list
  (bad arity, non-pair entries, non-string literal field names).

Safe counterparts are counted beside findings: plain NamedTuple
classes, ``Generic`` NamedTuples, functional and collections forms,
``rename=True`` forms, and method/property/attribute members.
Anything unprovable -- foreign or attribute bases, a
``NamedTuple``/``namedtuple`` name not provably imported from
``typing``/``typing_extensions``/``collections``, shadowed markers,
decorated or nested/conditional definitions, ambiguous duplicate
names, dynamic field lists / defaults / rename values, parse
errors -- is counted unknown, never guessed, and blocks a clean
verdict.  Cross-module NamedTuple references are residuals, outside
the denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib
import keyword

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
TYPING_MODULES = {"typing", "typing_extensions"}
MARKERS = {"NamedTuple", "Generic"}
COLLECTIONS_KWARGS = {"rename", "defaults", "module"}
BUILTIN_BASES = {
    "object", "dict", "list", "set", "tuple", "str", "bytes", "int",
    "float", "bool", "type", "BaseException", "Exception",
}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _literal(node):
    """(True, value) for provable literals, else (False, None)."""
    try:
        return True, ast.literal_eval(node)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return False, None


def _valid_name(name):
    return name.isidentifier() and not keyword.iskeyword(name)


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge NamedTuple contracts in ``sources`` (path -> text).

    Denominator is same-source NamedTuple definitions (class,
    concrete-subclass, functional and collections forms).  Returns a
    dict with verdict/findings/unknown/sites/safe/exempted and
    exclusion accounting.  Garbage input is ``bad_input``; an empty
    mapping is ``no_sources``; zero judged sites is ``no_sites``,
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
                "exclusions_used": [],
                "exclusions_unused": list(exclusions or ())}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"namedtuple_class": 0, "generic_namedtuple": 0,
            "functional_namedtuple": 0, "collections_namedtuple": 0,
            "rename_namedtuple": 0, "member": 0,
            "concrete_subclass": 0}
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

        # --- marker imports -------------------------------------------
        marker_alias = {}    # local name -> NamedTuple/Generic
        func_alias = {}      # local name -> "typing"/"collections"
        module_alias = {}    # local name -> typing/collections module
        foreign = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.level == 0:
                for a in stmt.names:
                    local = a.asname or a.name
                    if a.name in MARKERS:
                        if stmt.module in TYPING_MODULES:
                            marker_alias[local] = a.name
                            if a.name == "NamedTuple":
                                func_alias[local] = "typing"
                        else:
                            foreign.add(local)
                    elif a.name == "namedtuple":
                        if stmt.module == "collections":
                            func_alias[local] = "collections"
                        else:
                            foreign.add(local)
            elif isinstance(stmt, ast.Import):
                for a in stmt.names:
                    if a.name in TYPING_MODULES or a.name == "collections":
                        module_alias[a.asname or a.name] = a.name
        # Shadowed markers: rebound at module level.
        rebound = set()
        for stmt in tree.body:
            targets = []
            if isinstance(stmt, ast.Assign):
                targets = stmt.targets
            elif isinstance(stmt, ast.AnnAssign):
                targets = [stmt.target]
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if stmt.name in marker_alias or stmt.name in func_alias:
                    rebound.add(stmt.name)
            for t in targets:
                for cur in ast.walk(t):
                    if isinstance(cur, ast.Name) and (
                            cur.id in marker_alias
                            or cur.id in func_alias):
                        rebound.add(cur.id)
        # A class named like a marker shadows it for bases; a plain
        # assignment that IS a functional NamedTuple does not (it is
        # judged below), so only drop non-call rebinds there.
        shadowed = set()
        for name in rebound:
            shadowed.add(name)

        classes = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                classes.setdefault(stmt.name, []).append(stmt)
        functions = {s.name for s in tree.body
                     if isinstance(s, (ast.FunctionDef,
                                       ast.AsyncFunctionDef))}

        def marker_of(node):
            """'NamedTuple'/'Generic'/None/'' (unprovable)."""
            if isinstance(node, ast.Name):
                if node.id in shadowed:
                    return ""
                return marker_alias.get(node.id)
            if isinstance(node, ast.Attribute) and isinstance(
                    node.value, ast.Name) \
                    and node.value.id in module_alias \
                    and node.attr in MARKERS:
                if module_alias[node.value.id] in TYPING_MODULES:
                    return node.attr
                return ""
            if isinstance(node, ast.Subscript):
                inner = marker_of(node.value)
                return inner
            return None

        def func_of(node):
            """'typing'/'collections'/None/'' for a call func."""
            if isinstance(node, ast.Name):
                if node.id in shadowed and node.id not in classes:
                    # Rebound by assignment: still judge only if the
                    # rebind is not itself the functional call; the
                    # caller checks assignment shape.  Treat a name
                    # rebound to a non-call as unprovable.
                    return ""
                return func_alias.get(node.id)
            if isinstance(node, ast.Attribute) and isinstance(
                    node.value, ast.Name) \
                    and node.value.id in module_alias:
                mod = module_alias[node.value.id]
                if node.attr == "NamedTuple" and mod in TYPING_MODULES:
                    return "typing"
                if node.attr == "namedtuple" and mod == "collections":
                    return "collections"
                if node.attr in ("NamedTuple", "namedtuple"):
                    return ""
            return None

        def unique_class(name):
            lst = classes.get(name) or []
            return lst[0] if len(lst) == 1 else None

        def class_kind(node, depth=0):
            """'namedtuple' (direct), 'concrete' (subclass of a
            concrete NT), 'plain', or None (unprovable)."""
            if depth > 8:
                return None
            markers = [marker_of(b) for b in node.bases]
            if "NamedTuple" in markers:
                return "namedtuple"
            result = "plain"
            for base in node.bases:
                if isinstance(base, ast.Name):
                    if base.id in functional_targets:
                        result = "concrete"
                        continue
                    target = unique_class(base.id)
                    if target is not None and target is not node:
                        sub = class_kind(target, depth + 1)
                        if sub in ("namedtuple", "concrete"):
                            result = "concrete"
                        elif sub is None and result == "plain":
                            result = None
                    elif base.id in classes and len(classes[base.id]) > 1:
                        if result == "plain":
                            result = None
                    elif base.id in foreign or marker_of(base) == "":
                        if result == "plain":
                            result = None
                elif marker_of(base) == "":
                    if result == "plain":
                        result = None
            return result

        # Functional definitions assigned at module level make their
        # target a concrete NamedTuple for subclass purposes.
        functional_targets = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 \
                    and isinstance(stmt.targets[0], ast.Name) \
                    and isinstance(stmt.value, ast.Call) \
                    and func_of(stmt.value.func) in ("typing",
                                                      "collections"):
                functional_targets[stmt.targets[0].id] = stmt

        def judge_field_names(path, qualname, names, rename):
            seen_names = set()
            for name in names:
                if name in seen_names and not rename:
                    add(path, qualname, "duplicate_field", name)
                seen_names.add(name)
                if rename:
                    continue
                if name.startswith("_"):
                    add(path, qualname, "invalid_field_name", name)
                elif not _valid_name(name):
                    add(path, qualname, "invalid_field_name", name)

        def judge_class(stmt):
            nonlocal sites, unknown
            kind = class_kind(stmt)
            markers = [marker_of(b) for b in stmt.bases]
            if kind is None:
                if "NamedTuple" in markers or any(
                        isinstance(b, ast.Name)
                        and (b.id in foreign or b.id in shadowed)
                        for b in stmt.bases):
                    unknown += 1
                return
            if kind == "plain":
                # A plain class using a foreign/shadowed marker name
                # as a base is unprovable, not safe.
                if any(isinstance(b, ast.Name)
                       and b.id in foreign for b in stmt.bases):
                    unknown += 1
                return
            if stmt.decorator_list:
                unknown += 1
                return
            sites += 1
            qualname = stmt.name
            if kind == "namedtuple":
                generic = "Generic" in markers
                for base, marker in zip(stmt.bases, markers):
                    if marker in ("NamedTuple", "Generic"):
                        continue
                    if isinstance(base, ast.Name) and (
                            base.id in BUILTIN_BASES
                            or unique_class(base.id) is not None
                            or base.id in functional_targets):
                        add(path, qualname,
                            "namedtuple_non_namedtuple_base", base.id)
                    else:
                        unknown += 1
                for kw in stmt.keywords:
                    add(path, qualname, "namedtuple_unknown_keyword",
                        kw.arg or "**")
                fields = []
                seen_default = False
                for item in stmt.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(
                            item.target, ast.Name):
                        name = item.target.id
                        if name in fields:
                            add(path, qualname, "duplicate_field", name)
                        fields.append(name)
                        if name.startswith("_"):
                            add(path, qualname, "invalid_field_name",
                                name)
                        if item.value is not None:
                            seen_default = True
                        elif seen_default:
                            add(path, qualname, "field_ordering", name)
                    elif isinstance(item, (ast.FunctionDef,
                                           ast.AsyncFunctionDef,
                                           ast.Assign)):
                        safe["member"] += 1
                safe["generic_namedtuple" if generic
                     else "namedtuple_class"] += 1
            else:  # concrete subclass: annotations are not fields
                for item in stmt.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(
                            item.target, ast.Name):
                        add(path, qualname, "subclass_field_ignored",
                            item.target.id)
                    elif isinstance(item, (ast.FunctionDef,
                                           ast.AsyncFunctionDef,
                                           ast.Assign)):
                        safe["member"] += 1
                safe["concrete_subclass"] += 1

        def judge_functional(call, target_name):
            nonlocal sites, unknown
            form = func_of(call.func)
            if form is None:
                return
            if form == "":
                unknown += 1
                return
            sites += 1
            qualname = target_name or "<functional>"
            args = call.args
            kwargs = {kw.arg: kw.value for kw in call.keywords
                      if kw.arg is not None}
            if any(kw.arg is None for kw in call.keywords):
                unknown += 1
            if form == "collections":
                for key in kwargs:
                    if key not in COLLECTIONS_KWARGS:
                        add(path, qualname, "functional_unknown_keyword",
                            key)
            rename = False
            if "rename" in kwargs:
                ok, val = _literal(kwargs["rename"])
                if not ok:
                    unknown += 1
                elif not isinstance(val, bool):
                    add(path, qualname, "rename_not_bool",
                        type(val).__name__)
                    rename = bool(val)
                else:
                    rename = val
            # Typename.
            typename = None
            if args:
                ok, val = _literal(args[0])
                if ok and isinstance(val, str):
                    typename = val
                    if not _valid_name(val):
                        add(path, qualname, "invalid_typename", val)
                    elif target_name is not None and val != target_name:
                        add(path, qualname, "functional_name_mismatch",
                            val)
                elif ok:
                    add(path, qualname, "functional_shape", "typename")
                else:
                    unknown += 1
            # Fields.
            names = None
            if form == "typing":
                if len(args) > 2:
                    add(path, qualname, "functional_shape", "arity")
                if len(args) == 2 and kwargs:
                    add(path, qualname, "functional_shape",
                        "fields_and_kwargs")
                if len(args) == 2:
                    fields_node = args[1]
                    if isinstance(fields_node, (ast.List, ast.Tuple)):
                        names = []
                        for elt in fields_node.elts:
                            if isinstance(elt, (ast.List, ast.Tuple)) \
                                    and len(elt.elts) == 2:
                                ok, val = _literal(elt.elts[0])
                                if ok and isinstance(val, str):
                                    names.append(val)
                                elif ok:
                                    add(path, qualname,
                                        "functional_shape", "field_name")
                                else:
                                    unknown += 1
                            else:
                                add(path, qualname, "functional_shape",
                                    "field_pair")
                    else:
                        ok, val = _literal(fields_node)
                        if ok:
                            add(path, qualname, "functional_shape",
                                "fields")
                        else:
                            unknown += 1
                elif kwargs:
                    names = list(kwargs)
                elif len(args) < 2:
                    add(path, qualname, "functional_shape", "arity")
            else:  # collections
                if len(args) != 2:
                    add(path, qualname, "functional_shape", "arity")
                else:
                    fields_node = args[1]
                    ok, val = _literal(fields_node)
                    if ok and isinstance(val, str):
                        names = val.replace(",", " ").split()
                    elif ok and isinstance(val, (list, tuple)) and all(
                            isinstance(v, str) for v in val):
                        names = list(val)
                    elif ok:
                        add(path, qualname, "functional_shape", "fields")
                    else:
                        unknown += 1
            if names is not None:
                judge_field_names(path, qualname, names, rename)
            # Defaults (collections form).
            if "defaults" in kwargs:
                ok, val = _literal(kwargs["defaults"])
                if not ok:
                    unknown += 1
                elif not isinstance(val, (list, tuple)):
                    add(path, qualname, "defaults_not_iterable",
                        type(val).__name__)
                elif names is not None and len(val) > len(names):
                    add(path, qualname, "defaults_overflow",
                        f"{len(val)}>{len(names)}")
            if rename:
                safe["rename_namedtuple"] += 1
            safe["functional_namedtuple" if form == "typing"
                 else "collections_namedtuple"] += 1

        # Nested/conditional definitions are unprovable.
        top_ids = {id(s) for s in tree.body}
        for cur in ast.walk(tree):
            if isinstance(cur, ast.ClassDef) and id(cur) not in top_ids:
                if any(marker_of(b) == "NamedTuple" for b in cur.bases):
                    unknown += 1

        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                if len(classes[stmt.name]) > 1 and class_kind(stmt) \
                        in ("namedtuple", "concrete"):
                    unknown += 1
                    continue
                judge_class(stmt)
            elif isinstance(stmt, ast.Assign) \
                    and isinstance(stmt.value, ast.Call):
                target = stmt.targets[0].id if len(stmt.targets) == 1 \
                    and isinstance(stmt.targets[0], ast.Name) else None
                if func_of(stmt.value.func) is not None:
                    judge_functional(stmt.value, target)
            elif isinstance(stmt, ast.AnnAssign) \
                    and isinstance(stmt.value, ast.Call) \
                    and func_of(stmt.value.func) is not None:
                target = stmt.target.id if isinstance(
                    stmt.target, ast.Name) else None
                judge_functional(stmt.value, target)
            elif isinstance(stmt, ast.Expr) \
                    and isinstance(stmt.value, ast.Call) \
                    and func_of(stmt.value.func) is not None:
                judge_functional(stmt.value, None)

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
