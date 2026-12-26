"""TypeVar contract ratchet (Workshop 103).

Pure stdlib, parse-only judge over path->text sources.  Finds
``typing`` / ``typing_extensions`` ``TypeVar`` / ``ParamSpec`` /
``TypeVarTuple`` uses that break the type-variable contract -- some
raise at runtime, the rest are silent, which is exactly why a static
ratchet has to name them:

- construction shape: no name argument, an unknown keyword,
  positional constraints on ``ParamSpec`` / ``TypeVarTuple`` (both
  take exactly one positional argument), or a keyword
  ``TypeVarTuple`` does not accept;
- a provably non-string (or empty) name, and a literal name that
  does not match the variable it is assigned to (``X = TypeVar("Y")``
  silently breaks every tool that keys on the name);
- exactly one constraint (``TypeError`` at runtime), constraints
  combined with ``bound=`` (also ``TypeError``), duplicate
  constraints, and a bound / constraint that is provably not a type
  (a non-string literal, a list/dict/set literal, a lambda);
- variance conflicts: ``covariant`` and ``contravariant`` both
  true (bivariance, ``ValueError``), ``infer_variance`` combined
  with a true variance flag (``ValueError``), and a variance flag
  given a provably non-bool literal;
- defining a type variable anywhere but module level (inside a
  function or class body), and redefining the same module-level
  name with a second construction in straight-line code (the two
  objects are distinct, so identity silently splits);
- ``Generic[...]`` class bases whose parameter list is empty,
  repeats a parameter, contains a provably non-type-variable
  (a literal or a builtin type such as ``int``), contains a plain
  ``TypeVarTuple`` (it must be unpacked, ``Generic[*Ts]``), or
  unpacks a plain ``TypeVar`` / ``ParamSpec``;
- a same-source type variable used as a base class, or inside
  ``isinstance`` / ``issubclass`` (both raise ``TypeError``).

Safe counterparts are counted beside findings: well-shaped
constructions assigned to a matching name, and well-shaped
``Generic[...]`` parameter lists.  Anything that makes a site
unjudgeable -- a shadowed or unimported marker name, starred or
``**`` arguments, a conditional module-level definition, an
ambiguous assignment target, parse errors -- is counted unknown
and blocks a clean verdict, never guessed.  A dynamic (non-literal)
name is ``dynamic_skipped``, never guessed.  A foreign
``TypeVar`` imported from another module is outside the
denominator, never counted safe; cross-module type variables,
deliberate-marker and generated code residuals are named, not
judged.  ``default=`` is accepted for every marker because
``typing_extensions`` (and newer ``typing``) support it; judging
it by import source and interpreter version is a named residual.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"TypeVar", "ParamSpec", "TypeVarTuple", "Generic"}
MODULES = {"typing", "typing_extensions"}
ALLOWED_KWARGS = {
    "TypeVar": {"bound", "covariant", "contravariant",
                "infer_variance", "default"},
    "ParamSpec": {"bound", "covariant", "contravariant",
                  "infer_variance", "default"},
    "TypeVarTuple": {"default"},
}
VARIANCE_KWARGS = ("covariant", "contravariant", "infer_variance")
BUILTIN_TYPES = {
    "bool", "bytearray", "bytes", "complex", "dict", "float",
    "frozenset", "int", "list", "object", "set", "str", "tuple",
    "type",
}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge type-variable contracts in ``sources`` (path -> text).

    Denominator is judged ``TypeVar``/``ParamSpec``/``TypeVarTuple``
    constructions, ``Generic[...]`` class-base parameter lists, and
    same-source type variables used as bases or inside
    ``isinstance``/``issubclass``.  Returns a dict with
    verdict/findings/unknown/dynamic_skipped/sites/safe/exempted and
    exclusion accounting.  Garbage input is ``bad_input``; an empty
    mapping is ``no_sources``; zero judged sites is ``no_sites``,
    never clean.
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
    safe = {"construction": 0, "generic_params": 0}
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

        markers = {}        # local name -> canonical marker
        module_alias = set()
        foreign = set()
        shadowed = set()
        defined_names = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    local = alias.asname or alias.name
                    if stmt.module in MODULES and alias.name in MARKERS:
                        markers[local] = alias.name
                    elif alias.name in MARKERS:
                        foreign.add(local)
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name in MODULES:
                        module_alias.add(alias.asname or alias.name)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                defined_names.add(stmt.name)
                if stmt.name in markers or stmt.name in MARKERS:
                    shadowed.add(stmt.name)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(
                    stmt, ast.Assign) else [stmt.target]
                for target in targets:
                    for node in ast.walk(target):
                        if isinstance(node, ast.Name) and isinstance(
                                node.ctx, ast.Store):
                            defined_names.add(node.id)
                            if node.id in markers:
                                shadowed.add(node.id)

        def marker_of(node):
            """Canonical marker for a name/attribute, else None.

            Returns "foreign" for a same-named import from another
            module, "unknown" for a shadowed or unimported marker
            name, and None for anything else.
            """
            if isinstance(node, ast.Name):
                if node.id in shadowed:
                    return "unknown"
                if node.id in markers:
                    return markers[node.id]
                if node.id in foreign:
                    return "foreign"
                if node.id in MARKERS:
                    return "unknown"
                return None
            if isinstance(node, ast.Attribute) and isinstance(
                    node.value, ast.Name) \
                    and node.value.id in module_alias \
                    and node.attr in MARKERS:
                if node.value.id in shadowed:
                    return "unknown"
                return node.attr
            return None

        # Module-level straight-line assignments: name -> marker kind
        # for type-variable instances, plus redefinition tracking.
        instances = {}
        construction_ids = {}   # id(call node) -> (target name|None, pos)
        conditional_ids = set()

        def collect(suite, conditional):
            for stmt in suite:
                value = None
                targets = []
                if isinstance(stmt, ast.Assign):
                    value, targets = stmt.value, stmt.targets
                elif isinstance(stmt, ast.AnnAssign) and stmt.value:
                    value, targets = stmt.value, [stmt.target]
                if isinstance(value, ast.Call) and marker_of(
                        value.func) in ("TypeVar", "ParamSpec",
                                        "TypeVarTuple"):
                    target = None
                    if len(targets) == 1 and isinstance(
                            targets[0], ast.Name):
                        target = targets[0].id
                    construction_ids[id(value)] = (target, "module")
                    if conditional:
                        conditional_ids.add(id(value))
                    elif target:
                        instances[target] = marker_of(value.func)
                if isinstance(stmt, (ast.If, ast.Try, ast.TryStar)):
                    for sub in (getattr(stmt, "body", []),
                                getattr(stmt, "orelse", []),
                                getattr(stmt, "finalbody", [])):
                        collect(sub, True)
                    for handler in getattr(stmt, "handlers", []):
                        collect(handler.body, True)

        collect(tree.body, False)

        def provably_not_type(node):
            if isinstance(node, ast.Constant):
                # str is a forward reference; None means type(None).
                return not isinstance(node.value, (str, type(None)))
            return isinstance(node, (ast.List, ast.Dict, ast.Set,
                                     ast.Lambda, ast.ListComp,
                                     ast.DictComp, ast.SetComp,
                                     ast.GeneratorExp))

        def judge_construction(call, marker, target, position):
            nonlocal unknown, dynamic_skipped, sites
            sites += 1
            qualname = target or marker
            bad = False

            def finding(kind, detail):
                nonlocal bad
                bad = True
                add(path, qualname, kind, detail)

            if position != "module":
                finding("definition_position", position)
            if any(isinstance(a, ast.Starred) for a in call.args) or \
                    any(k.arg is None for k in call.keywords):
                unknown += 1
                return
            kwargs = {k.arg: k.value for k in call.keywords}
            for name in kwargs:
                if name not in ALLOWED_KWARGS[marker]:
                    finding("construction_shape", f"kwarg:{name}")
            if not call.args:
                finding("construction_shape", "no_name")
                return
            name_node = call.args[0]
            literal_name = None
            if isinstance(name_node, ast.Constant):
                if not isinstance(name_node.value, str) \
                        or not name_node.value:
                    finding("name_not_str",
                            type(name_node.value).__name__)
                else:
                    literal_name = name_node.value
            else:
                dynamic_skipped += 1
            if literal_name is not None and target is not None \
                    and literal_name != target:
                finding("name_mismatch", literal_name)
            constraints = call.args[1:]
            if marker in ("ParamSpec", "TypeVarTuple") and constraints:
                finding("construction_shape",
                        f"positional:{len(constraints)}")
                constraints = ()
            if marker == "TypeVar":
                if len(constraints) == 1:
                    finding("single_constraint", "1")
                if constraints and "bound" in kwargs:
                    finding("bound_with_constraints",
                            str(len(constraints)))
                dumps = [ast.dump(c) for c in constraints]
                if len(set(dumps)) != len(dumps):
                    finding("duplicate_constraint", "duplicate")
                for constraint in constraints:
                    if provably_not_type(constraint):
                        finding("constraint_not_type",
                                type(constraint).__name__)
            if "bound" in kwargs and provably_not_type(kwargs["bound"]):
                finding("bound_not_type",
                        type(kwargs["bound"]).__name__)
            flags = {}
            for flag in VARIANCE_KWARGS:
                if flag in kwargs:
                    value = kwargs[flag]
                    if isinstance(value, ast.Constant):
                        if not isinstance(value.value, bool):
                            finding("variance_not_bool", flag)
                        flags[flag] = bool(value.value)
            if flags.get("covariant") and flags.get("contravariant"):
                finding("variance_conflict", "bivariant")
            if flags.get("infer_variance") and (
                    flags.get("covariant")
                    or flags.get("contravariant")):
                finding("variance_conflict", "infer_variance")
            if not bad:
                safe["construction"] += 1

        # Walk with position context; judge every marker construction.
        def walk(node, position):
            nonlocal unknown, sites
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in node.decorator_list:
                    walk(child, position)
                for child in ast.iter_child_nodes(node.args):
                    walk(child, position)
                if node.returns:
                    walk(node.returns, position)
                for child in node.body:
                    walk(child, "function")
                return
            if isinstance(node, ast.ClassDef):
                for child in node.decorator_list + node.bases:
                    walk(child, position)
                for child in node.keywords:
                    walk(child, position)
                for child in node.body:
                    walk(child, "class")
                return
            if isinstance(node, ast.Call):
                marker = marker_of(node.func)
                if marker in ("TypeVar", "ParamSpec", "TypeVarTuple"):
                    if id(node) in conditional_ids:
                        sites += 1
                        unknown += 1
                        return
                    target, _ = construction_ids.get(
                        id(node), (None, position))
                    if id(node) not in construction_ids \
                            and position == "module":
                        # Bare / nested expression construction: no
                        # assignment target to match the name against.
                        target = None
                    judge_construction(node, marker, target, position)
                    return
                if marker == "unknown":
                    sites += 1
                    unknown += 1
                    return
                # foreign / non-marker call: still walk arguments
                # for nested constructions.
            for child in ast.iter_child_nodes(node):
                walk(child, position)

        walk(tree, "module")

        # Redefinition: same module-level name, second straight-line
        # construction (distinct object, identity splits).
        assigned = {}
        for stmt in tree.body:
            value = targets = None
            if isinstance(stmt, ast.Assign):
                value, targets = stmt.value, stmt.targets
            elif isinstance(stmt, ast.AnnAssign) and stmt.value:
                value, targets = stmt.value, [stmt.target]
            if isinstance(value, ast.Call) and marker_of(value.func) in (
                    "TypeVar", "ParamSpec", "TypeVarTuple") \
                    and len(targets) == 1 and isinstance(
                        targets[0], ast.Name):
                name = targets[0].id
                if name in assigned:
                    sites += 1
                    add(path, name, "typevar_redefinition", name)
                assigned[name] = True

        # Generic[...] bases, type variables as bases, isinstance.
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Subscript) and marker_of(
                            base.value) == "Generic":
                        sites += 1
                        params = base.slice.elts if isinstance(
                            base.slice, ast.Tuple) else [base.slice]
                        if isinstance(base.slice, ast.Tuple) \
                                and not base.slice.elts:
                            add(path, node.name, "generic_params",
                                "empty")
                            continue
                        bad = False
                        seen_params = set()
                        for param in params:
                            unpacked = isinstance(param, ast.Starred)
                            inner = param.value if unpacked else param
                            dump = ast.dump(inner)
                            if dump in seen_params:
                                bad = True
                                add(path, node.name, "generic_params",
                                    "duplicate")
                            seen_params.add(dump)
                            if isinstance(inner, ast.Name) \
                                    and inner.id in instances:
                                kind = instances[inner.id]
                                if kind == "TypeVarTuple" \
                                        and not unpacked:
                                    bad = True
                                    add(path, node.name,
                                        "generic_params",
                                        "typevartuple_not_unpacked")
                                elif kind != "TypeVarTuple" and unpacked:
                                    bad = True
                                    add(path, node.name,
                                        "generic_params",
                                        "unpacked_not_typevartuple")
                            elif isinstance(inner, ast.Name) \
                                    and inner.id in BUILTIN_TYPES \
                                    and inner.id not in defined_names:
                                bad = True
                                add(path, node.name, "generic_params",
                                    f"builtin:{inner.id}")
                            elif isinstance(inner, ast.Constant):
                                bad = True
                                add(path, node.name, "generic_params",
                                    "literal")
                        if not bad:
                            safe["generic_params"] += 1
                    elif isinstance(base, ast.Name) \
                            and base.id in instances:
                        sites += 1
                        add(path, node.name, "typevar_as_base",
                            base.id)
                    elif isinstance(base, ast.Call) and marker_of(
                            base.func) in ("TypeVar", "ParamSpec",
                                           "TypeVarTuple"):
                        sites += 1
                        add(path, node.name, "typevar_as_base",
                            marker_of(base.func))
            if isinstance(node, ast.Call) and isinstance(
                    node.func, ast.Name) and node.func.id in (
                    "isinstance", "issubclass") and len(node.args) >= 2:
                hit = None
                for sub in ast.walk(node.args[1]):
                    if isinstance(sub, ast.Name) \
                            and sub.id in instances:
                        hit = sub.id
                        break
                    if isinstance(sub, ast.Call) and marker_of(
                            sub.func) in ("TypeVar", "ParamSpec",
                                          "TypeVarTuple"):
                        hit = marker_of(sub.func)
                        break
                if hit:
                    sites += 1
                    add(path, node.func.id, "typevar_isinstance",
                        f"{node.func.id}:{hit}")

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
