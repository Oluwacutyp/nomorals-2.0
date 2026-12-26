"""Final contract ratchet (Workshop 102).

Pure stdlib, parse-only judge over path->text sources.  Finds
``typing.final`` / ``typing.Final`` (and ``typing_extensions``) uses
that break the final contract -- most are silent at runtime, which is
exactly why a static ratchet has to name them:

- reassignment of a ``Final`` name (plain, augmented, tuple, loop,
  ``with`` / ``except`` / walrus binding, import, ``def`` / ``class``
  rebinding, ``del``), or a second ``Final`` declaration of it.  A
  bare declaration (``x: Final[int]``) may be assigned exactly once
  afterwards in the same suite; that first assignment counts safe;
- a malformed ``Final`` annotation: more than one type argument
  (``Final[int, str]`` raises ``TypeError`` at runtime) or a nested
  ``Final[Final[int]]`` (also a runtime ``TypeError``);
- ``Final`` in a position the contract forbids: parameter or return
  annotation, nested inside another annotation (``list[Final[int]]``,
  ``Optional[Final[int]]``, ``ClassVar[Final[int]]`` -- ``Final``
  cannot combine with ``ClassVar``), a type-alias assignment
  (``X = Final[int]``), or an annotated assignment to a tuple /
  foreign attribute target;
- the call form ``@final()`` / ``@final(x)`` (``final`` takes the
  function itself; the call form raises or misapplies), and manual
  ``final(...)`` calls with the wrong arity or a literal argument;
  a well-shaped manual ``final(f)`` counts safe;
- ``@final`` combined with ``@abstractmethod``, and a ``@final``
  class that still declares abstract methods;
- subclassing a same-source ``@final`` class, overriding a
  same-source ``@final`` method (inherited through same-source
  bases), or overriding an inherited ``Final`` class attribute;
- assigning a ``Final`` instance attribute anywhere but its one
  allowed place: declared with a value in the class body it may
  never be assigned via ``self``; declared bare in the class body it
  may be assigned exactly once, straight-line, in ``__init__`` (or
  declared-and-assigned there); assignment in another method, a
  second assignment, augmented assignment and ``del`` are findings,
  a conditional first assignment in ``__init__`` is unknown;
- ``Final`` used as a base class, and ``isinstance`` / ``issubclass``
  against ``Final`` (both raise ``TypeError`` at runtime).

Safe counterparts are counted beside findings: well-shaped ``Final``
declarations, ``@final`` classes and methods, the one allowed first
assignment, and well-shaped manual ``final(f)`` calls.  Anything that
makes a site unjudgeable -- a shadowed or unimported ``final`` /
``Final`` name, a conditional ``Final`` declaration or ``@final``
definition, a conditional first ``__init__`` assignment, an ambiguous
same-source class name, parse errors -- is counted unknown and blocks
a clean verdict, never guessed.  A foreign ``final`` / ``Final``
imported from another module is outside the denominator, never
counted safe; cross-module bases, deliberate-marker and generated
code residuals are named, not judged.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"final", "Final"}
MODULES = {"typing", "typing_extensions"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge final contracts in ``sources`` (path -> text).

    Denominator is judged ``Final`` declarations, ``@final``
    definitions, override definitions, assignments to ``Final``
    names/attributes, ``Final`` annotations in forbidden positions,
    ``Final`` bases, ``isinstance``/``issubclass`` against ``Final``
    and manual ``final(...)`` calls.  Returns a dict with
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
    sites = 0
    exempted = 0
    safe = {"final_declaration": 0, "final_class": 0,
            "final_method": 0, "first_assignment": 0,
            "manual_final": 0}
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
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module in MODULES:
                for alias in stmt.names:
                    if alias.name in MARKERS:
                        markers[alias.asname or alias.name] = alias.name
            elif isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    if alias.name in MARKERS:
                        foreign.add(alias.asname or alias.name)
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name in MODULES:
                        module_alias.add(alias.asname or alias.name)

        shadowed = set()
        for node in ast.walk(tree):
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, ast.Name) and isinstance(
                    node.ctx, ast.Store):
                bound = [node.id]
            elif isinstance(node, ast.arg):
                bound = [node.arg]
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                bound = [(a.asname or a.name).split(".")[0]
                         for a in node.names
                         if not (isinstance(node, ast.ImportFrom)
                                 and node.module in MODULES
                                 and a.name in MARKERS)
                         and not (isinstance(node, ast.Import)
                                  and a.name in MODULES)]
            for name in bound:
                if name in markers or name in module_alias:
                    shadowed.add(name)

        def marker_of(node):
            """Canonical marker, "unknown", "foreign" or None."""
            if isinstance(node, ast.Name):
                if node.id in markers:
                    return "unknown" if node.id in shadowed \
                        else markers[node.id]
                if node.id in foreign:
                    return "foreign"
                if node.id in MARKERS:
                    return "unknown"
                return None
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.attr in MARKERS:
                if node.value.id in module_alias:
                    return "unknown" if node.value.id in shadowed \
                        else node.attr
                if node.value.id in MODULES:
                    return "unknown"
            return None

        def parse_annotation(node):
            if isinstance(node, ast.Constant) \
                    and isinstance(node.value, str):
                try:
                    return ast.parse(node.value, mode="eval").body
                except (SyntaxError, ValueError, MemoryError,
                        RecursionError):
                    return node
            return node

        def contains_final(node):
            """Marker status of any Final inside an annotation."""
            node = parse_annotation(node)
            status = None
            for sub in ast.walk(node):
                m = marker_of(sub) if isinstance(
                    sub, (ast.Name, ast.Attribute)) else None
                if m == "Final":
                    return "Final"
                if m in ("unknown", "foreign") and status is None:
                    # Only a Final-shaped name counts; a shadowed
                    # `final` in an annotation is not this contract.
                    name = sub.id if isinstance(sub, ast.Name) \
                        else sub.attr
                    if name == "Final" or markers.get(name) == "Final":
                        status = m
            return status

        def annotation_info(node):
            """None / ok / shape / position / unknown / foreign."""
            node = parse_annotation(node)
            status = contains_final(node)
            if status is None:
                return None
            if status in ("unknown", "foreign"):
                return status
            # Top-level Final or Final[...]
            target = node.value if isinstance(node, ast.Subscript) \
                else node
            if marker_of(target) == "Final":
                if isinstance(node, ast.Name) or isinstance(
                        node, ast.Attribute):
                    return "ok"
                arg = node.slice
                if isinstance(arg, ast.Tuple):
                    return "shape"
                if contains_final(arg) == "Final":
                    return "shape"
                return "ok"
            return "position"

        def decorators(node):
            """(is_final, call_form, abstract, unknown_final, foreign)"""
            is_final = call_form = abstract = False
            unknown_final = foreign_dec = False
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                marker = marker_of(target)
                if marker == "final":
                    is_final = True
                    if isinstance(dec, ast.Call):
                        call_form = True
                elif marker == "unknown":
                    name = target.id if isinstance(target, ast.Name) \
                        else getattr(target, "attr", "")
                    if name == "final" or markers.get(name) == "final":
                        unknown_final = True
                elif marker == "foreign":
                    name = target.id if isinstance(target, ast.Name) \
                        else getattr(target, "attr", "")
                    if name == "final":
                        foreign_dec = True
                elif (isinstance(dec, ast.Name)
                      and dec.id == "abstractmethod") or (
                        isinstance(dec, ast.Attribute)
                        and dec.attr == "abstractmethod"):
                    abstract = True
            return is_final, call_form, abstract, unknown_final, \
                foreign_dec

        # Same-source module-level class registry for inheritance.
        registry = {}
        ambiguous = set()

        def class_info(node):
            is_final, _, _, _, _ = decorators(node)
            methods = set()
            attrs = {}
            abstract_methods = False
            for stmt in node.body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    f, _, ab, _, _ = decorators(stmt)
                    if f:
                        methods.add(stmt.name)
                    if ab:
                        abstract_methods = True
                elif isinstance(stmt, ast.AnnAssign) and isinstance(
                        stmt.target, ast.Name):
                    if annotation_info(stmt.annotation) in ("ok",
                                                            "shape"):
                        attrs[stmt.target.id] = stmt.value is not None
                elif isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) \
                                and target.id in attrs:
                            attrs[target.id] = True
            bases = [b.id for b in node.bases
                     if isinstance(b, ast.Name)]
            return {"final_class": is_final, "final_methods": methods,
                    "final_attrs": attrs, "bases": bases,
                    "abstract_methods": abstract_methods}

        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                if stmt.name in registry:
                    ambiguous.add(stmt.name)
                registry[stmt.name] = class_info(stmt)

        def inherited(info, key):
            out = set() if key == "final_methods" else {}
            stack = list(info["bases"])
            visited = set()
            while stack:
                name = stack.pop()
                if name in visited or name in ambiguous:
                    continue
                visited.add(name)
                base = registry.get(name)
                if base is None:
                    continue
                if key == "final_methods":
                    out |= base["final_methods"]
                else:
                    for k, v in base["final_attrs"].items():
                        out.setdefault(k, v)
                stack.extend(base["bases"])
            return out

        decorator_call_ids = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                for dec in node.decorator_list:
                    if isinstance(dec, ast.Call):
                        decorator_call_ids.add(id(dec))

        def target_names(target):
            if isinstance(target, ast.Name):
                return [target.id]
            if isinstance(target, (ast.Tuple, ast.List)):
                names = []
                for elt in target.elts:
                    names.extend(target_names(elt))
                return names
            if isinstance(target, ast.Starred):
                return target_names(target.value)
            return []

        def judge_rebind(qualname, name, final_names, detail):
            """Assignment-like binding of a possibly-Final name."""
            nonlocal sites
            if name not in final_names:
                return False
            sites += 1
            state = final_names[name]
            if detail == "assign" and not state["assigned"]:
                state["assigned"] = True
                safe["first_assignment"] += 1
                return True
            add(path, qualname, "final_reassignment",
                f"{name}:{detail}")
            state["assigned"] = True
            return True

        def process_suite(stmts, prefix, context, class_ctx=None,
                          method_ctx=None, conditional=False):
            """context: module / class / function."""
            nonlocal unknown, sites
            final_names = {}
            if context == "class" and class_ctx is not None:
                # Own Final attrs are registered as declarations are
                # met; inherited ones are overrides, handled inline.
                pass
            inherited_attrs = {}
            inherited_methods = set()
            if context == "class" and class_ctx is not None:
                inherited_attrs = inherited(class_ctx["info"],
                                            "final_attrs")
                inherited_methods = inherited(class_ctx["info"],
                                              "final_methods")

            def qual(name):
                return prefix + name

            for stmt in stmts:
                if isinstance(stmt, ast.AnnAssign):
                    info = annotation_info(stmt.annotation)
                    if isinstance(stmt.target, ast.Name):
                        name = stmt.target.id
                        if info is None:
                            judge_rebind(qual(name), name, final_names,
                                         "assign" if stmt.value
                                         is not None else "redeclare")
                            continue
                        if info == "foreign":
                            continue
                        sites += 1
                        if info == "unknown" or conditional:
                            unknown += 1
                            continue
                        if context == "class" \
                                and name in inherited_attrs:
                            add(path, qual(name), "final_attr_override",
                                name)
                            continue
                        if name in final_names:
                            add(path, qual(name), "final_redeclaration",
                                name)
                            continue
                        if info == "position":
                            add(path, qual(name),
                                "final_annotation_position", name)
                            continue
                        if info == "shape":
                            add(path, qual(name),
                                "final_annotation_shape", name)
                        else:
                            safe["final_declaration"] += 1
                        final_names[name] = {
                            "assigned": stmt.value is not None}
                    elif isinstance(stmt.target, ast.Attribute) \
                            and method_ctx is not None \
                            and isinstance(stmt.target.value, ast.Name) \
                            and stmt.target.value.id == \
                            method_ctx["receiver"]:
                        judge_self_assign(stmt, stmt.target.attr,
                                          prefix, method_ctx,
                                          conditional,
                                          declaration=info)
                    elif info is not None and info != "foreign":
                        sites += 1
                        if info == "unknown":
                            unknown += 1
                        else:
                            add(path, prefix.rstrip(".") or "<module>",
                                "final_annotation_position",
                                "target_shape")
                    continue

                if isinstance(stmt, (ast.Assign, ast.AugAssign)):
                    targets = stmt.targets if isinstance(
                        stmt, ast.Assign) else [stmt.target]
                    detail = "assign" if isinstance(
                        stmt, ast.Assign) else "augassign"
                    for target in targets:
                        if isinstance(target, ast.Attribute) \
                                and method_ctx is not None \
                                and isinstance(target.value, ast.Name) \
                                and target.value.id == \
                                method_ctx["receiver"]:
                            judge_self_assign(stmt, target.attr, prefix,
                                              method_ctx, conditional,
                                              aug=detail == "augassign")
                            continue
                        for name in target_names(target):
                            if context == "class" \
                                    and name in inherited_attrs \
                                    and name not in final_names:
                                sites += 1
                                add(path, qual(name),
                                    "final_attr_override", name)
                            else:
                                judge_rebind(qual(name), name,
                                             final_names, detail)
                    # Type alias: X = Final[int]
                    if isinstance(stmt, ast.Assign) and isinstance(
                            stmt.value, ast.Subscript) and marker_of(
                            stmt.value.value) == "Final":
                        sites += 1
                        add(path, prefix.rstrip(".") or "<module>",
                            "final_annotation_position", "alias")
                    scan_walrus(stmt, prefix, final_names)
                    continue

                if isinstance(stmt, ast.Delete):
                    for target in stmt.targets:
                        if isinstance(target, ast.Attribute) \
                                and method_ctx is not None \
                                and isinstance(target.value, ast.Name) \
                                and target.value.id == \
                                method_ctx["receiver"]:
                            judge_self_assign(stmt, target.attr, prefix,
                                              method_ctx, conditional,
                                              delete=True)
                            continue
                        for name in target_names(target):
                            judge_rebind(qual(name), name, final_names,
                                         "delete")
                    continue

                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    name = stmt.name
                    judge_rebind(qual(name), name, final_names, "def")
                    is_final, call_form, abstract, unk, foreign_dec = \
                        decorators(stmt)
                    override = context == "class" \
                        and name in inherited_methods
                    if foreign_dec and not is_final and not override:
                        pass
                    elif is_final or unk or override:
                        sites += 1
                        dirty = False
                        if unk or conditional and is_final:
                            unknown += 1
                            dirty = True
                        if call_form:
                            add(path, qual(name), "final_call_form",
                                name)
                            dirty = True
                        if is_final and abstract:
                            add(path, qual(name),
                                "final_abstract_conflict", name)
                            dirty = True
                        if override:
                            add(path, qual(name),
                                "final_method_override", name)
                            dirty = True
                        if is_final and not dirty:
                            safe["final_method"] += 1
                    # Parameter / return Final annotations.
                    args = stmt.args
                    all_args = (args.posonlyargs + args.args
                                + args.kwonlyargs
                                + ([args.vararg] if args.vararg else [])
                                + ([args.kwarg] if args.kwarg else []))
                    for arg in all_args:
                        if arg.annotation is not None:
                            info = annotation_info(arg.annotation)
                            if info is not None and info != "foreign":
                                sites += 1
                                if info == "unknown":
                                    unknown += 1
                                else:
                                    add(path, qual(name),
                                        "final_annotation_position",
                                        f"param:{arg.arg}")
                    if stmt.returns is not None:
                        info = annotation_info(stmt.returns)
                        if info is not None and info != "foreign":
                            sites += 1
                            if info == "unknown":
                                unknown += 1
                            else:
                                add(path, qual(name),
                                    "final_annotation_position",
                                    "return")
                    receiver = None
                    pos = args.posonlyargs + args.args
                    if context == "class" and pos:
                        receiver = pos[0].arg
                    sub_method = None
                    if context == "class" and class_ctx is not None:
                        sub_method = {
                            "name": name, "receiver": receiver,
                            "class_info": class_ctx["info"],
                            "inherited_attrs": inherited_attrs,
                            "state": {}}
                    process_suite(stmt.body, qual(name) + ".",
                                  "function", method_ctx=sub_method)
                    continue

                if isinstance(stmt, ast.ClassDef):
                    name = stmt.name
                    judge_rebind(qual(name), name, final_names, "class")
                    is_final, call_form, abstract, unk, foreign_dec = \
                        decorators(stmt)
                    info = class_info(stmt)
                    if is_final or unk:
                        sites += 1
                        dirty = False
                        if unk or conditional and is_final:
                            unknown += 1
                            dirty = True
                        if call_form:
                            add(path, qual(name), "final_call_form",
                                name)
                            dirty = True
                        if is_final and info["abstract_methods"]:
                            add(path, qual(name),
                                "final_abstract_conflict",
                                "abstract_method")
                            dirty = True
                        if is_final and not dirty:
                            safe["final_class"] += 1
                    for base in stmt.bases:
                        target = base.value if isinstance(
                            base, ast.Subscript) else base
                        if marker_of(target) == "Final":
                            sites += 1
                            add(path, qual(name), "final_as_base", name)
                        elif isinstance(base, ast.Name) \
                                and base.id in registry:
                            if base.id in ambiguous:
                                sites += 1
                                unknown += 1
                            elif registry[base.id]["final_class"]:
                                sites += 1
                                add(path, qual(name),
                                    "final_class_subclassed", base.id)
                    process_suite(stmt.body, qual(name) + ".", "class",
                                  class_ctx={"info": info,
                                             "name": name})
                    continue

                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    for alias in stmt.names:
                        bound = (alias.asname or alias.name).split(".")[0]
                        judge_rebind(qual(bound), bound, final_names,
                                     "import")
                    continue

                # Compound statements: bindings still rebind Final
                # names; declarations/definitions inside are
                # conditional and therefore unknown when Final.
                for node in ast.walk(stmt):
                    if isinstance(node, ast.NamedExpr) and isinstance(
                            node.target, ast.Name):
                        judge_rebind(qual(node.target.id),
                                     node.target.id, final_names,
                                     "walrus")
                child_suites = []
                if isinstance(stmt, (ast.For, ast.AsyncFor)):
                    for name in target_names(stmt.target):
                        judge_rebind(qual(name), name, final_names,
                                     "for")
                    child_suites = [stmt.body, stmt.orelse]
                elif isinstance(stmt, ast.While):
                    child_suites = [stmt.body, stmt.orelse]
                elif isinstance(stmt, ast.If):
                    child_suites = [stmt.body, stmt.orelse]
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    for item in stmt.items:
                        if item.optional_vars is not None:
                            for name in target_names(item.optional_vars):
                                judge_rebind(qual(name), name,
                                             final_names, "with")
                    child_suites = [stmt.body]
                elif isinstance(stmt, ast.Try) or (
                        hasattr(ast, "TryStar")
                        and isinstance(stmt, ast.TryStar)):
                    child_suites = [stmt.body, stmt.orelse,
                                    stmt.finalbody]
                    for handler in stmt.handlers:
                        if handler.name:
                            judge_rebind(qual(handler.name),
                                         handler.name, final_names,
                                         "except")
                        child_suites.append(handler.body)
                elif isinstance(stmt, ast.Match):
                    child_suites = [case.body for case in stmt.cases]
                for suite in child_suites:
                    # Share the suite's Final registry across branches
                    # by processing with a merged view: simplest is to
                    # process in-place via a nested call that reuses
                    # final_names through closure replacement.
                    process_conditional(suite, prefix, context,
                                        class_ctx, method_ctx,
                                        final_names, inherited_attrs,
                                        inherited_methods)
                scan_walrus(stmt, prefix, final_names, skip_compound=True)

            return final_names

        def process_conditional(suite, prefix, context, class_ctx,
                                method_ctx, final_names,
                                inherited_attrs, inherited_methods):
            # Conditional suite: Final declarations / @final defs are
            # unknown; reassignments and self-assignments still judge.
            # Reuse process_suite but seed its registry by temporarily
            # processing statement-by-statement is overkill; instead
            # mark conditional and merge registries afterwards.
            before = {k: dict(v) for k, v in final_names.items()}
            # process_suite creates its own registry; to judge rebinds
            # against the outer registry we pre-scan simple bindings.
            for stmt in suite:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        for name in target_names(target):
                            if name in before:
                                judge_rebind(prefix + name, name,
                                             final_names, "assign")
                elif isinstance(stmt, ast.AugAssign):
                    for name in target_names(stmt.target):
                        if name in before:
                            judge_rebind(prefix + name, name,
                                         final_names, "augassign")
            process_suite(suite, prefix, context, class_ctx=class_ctx,
                          method_ctx=method_ctx, conditional=True)

        def scan_walrus(stmt, prefix, final_names, skip_compound=False):
            # Walrus bindings in plain statements (compound handled
            # by the walk above; nested scopes pruned).
            if skip_compound:
                return
            stack = [stmt]
            while stack:
                node = stack.pop()
                if node is not stmt and isinstance(
                        node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef, ast.Lambda)):
                    continue
                if isinstance(node, ast.NamedExpr) and isinstance(
                        node.target, ast.Name):
                    judge_rebind(prefix + node.target.id,
                                 node.target.id, final_names, "walrus")
                stack.extend(ast.iter_child_nodes(node))

        def judge_self_assign(stmt, attr, prefix, method_ctx,
                              conditional, aug=False, delete=False,
                              declaration=None):
            nonlocal unknown, sites
            info = method_ctx["class_info"]
            own = info["final_attrs"]
            inherited_attrs = method_ctx["inherited_attrs"]
            is_final_attr = attr in own or attr in inherited_attrs
            if declaration is not None and declaration != "foreign" \
                    and not is_final_attr:
                # Declaring a Final attr in __init__ is the allowed
                # place; elsewhere it is a position finding.
                sites += 1
                if declaration == "unknown":
                    unknown += 1
                elif method_ctx["name"] != "__init__":
                    add(path, prefix + attr,
                        "final_annotation_position",
                        f"attr_decl:{method_ctx['name']}")
                elif declaration == "position":
                    add(path, prefix + attr,
                        "final_annotation_position", attr)
                elif declaration == "shape":
                    add(path, prefix + attr,
                        "final_annotation_shape", attr)
                    method_ctx["state"][attr] = 1
                else:
                    if method_ctx["state"].get(attr):
                        add(path, prefix + attr,
                            "final_attr_reassignment", attr)
                    else:
                        method_ctx["state"][attr] = 1
                        safe["final_declaration"] += 1
                return
            if not is_final_attr:
                return
            sites += 1
            qualname = prefix + attr
            if attr in inherited_attrs and attr not in own:
                add(path, qualname, "final_attr_override", attr)
                return
            has_value = own.get(attr, False)
            count = method_ctx["state"].get(attr, 0)
            if delete:
                add(path, qualname, "final_attr_reassignment",
                    f"{attr}:delete")
            elif aug:
                add(path, qualname, "final_attr_reassignment",
                    f"{attr}:augassign")
            elif has_value:
                add(path, qualname, "final_attr_reassignment", attr)
            elif method_ctx["name"] != "__init__":
                add(path, qualname, "final_attr_reassignment",
                    f"{attr}:{method_ctx['name']}")
            elif count:
                add(path, qualname, "final_attr_reassignment",
                    f"{attr}:second")
            elif conditional:
                unknown += 1
                method_ctx["state"][attr] = count + 1
                return
            else:
                safe["first_assignment"] += 1
            method_ctx["state"][attr] = count + 1

        process_suite(tree.body, "", "module")

        # isinstance / issubclass against Final, manual final(...)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in (
                    "isinstance", "issubclass") and len(node.args) >= 2:
                for sub in ast.walk(node.args[1]):
                    if marker_of(sub) == "Final":
                        sites += 1
                        add(path, node.func.id, "final_isinstance",
                            node.func.id)
                        break
                continue
            if id(node) in decorator_call_ids:
                continue
            if marker_of(node.func) == "final":
                sites += 1
                if len(node.args) != 1 or node.keywords or isinstance(
                        node.args[0] if node.args else None,
                        ast.Constant):
                    add(path, "final", "final_call_form",
                        f"manual:{len(node.args)}")
                else:
                    safe["manual_final"] += 1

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
            "dynamic_skipped": 0, "sites": sites, "safe": safe,
            "exempted": exempted,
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
