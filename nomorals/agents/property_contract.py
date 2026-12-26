"""Property-contract ratchet (Workshop 85, pure slice).

Statically judges the ``property`` contract inside a class body, in
definition order: an accessor decorator (``@x.setter`` / ``@x.deleter`` /
``@x.getter``) whose function name differs from ``x`` silently leaves
``x`` read-only and creates a second property under the wrong name; an
accessor on a name that is not a prior property in the same class body
is a class-creation ``NameError``/``AttributeError`` (a base class does
not put the name in the subclass namespace, and ``cached_property``
has no ``setter``); a second ``@property`` getter discards any setter
or deleter defined between the two; a repeated accessor role leaves
the earlier accessor dead; getter/deleter/setter arity that cannot
accept the call ``property`` makes (1 argument, 1, and 2) raises
``TypeError`` on access; an ``async`` accessor hands back a coroutine
nobody awaits; and a plain assignment or method reusing a property's
name overwrites the property entirely.  Complete getter+setter pairs,
read-only properties, write-only ``property(fset=...)`` and
``cached_property`` are counted safe beside the findings.

Pure stdlib over a path -> text mapping, parse only, never executes the
scanned source.  Only direct class-body statements are judged, in
order; conditional definitions, dynamic decorator shapes, shadowed
``property`` names, ``classmethod``/``staticmethod`` combinations and
accessors on dynamically-bound names are ``unknown``, never guessed.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("accessor_name_mismatch", "accessor_without_property",
         "duplicate_getter", "duplicate_accessor", "accessor_arity",
         "async_accessor", "property_overwritten")

_ACCESSORS = ("setter", "deleter", "getter")
_ROLE_ARITY = {"getter": 1, "deleter": 1, "setter": 2}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _arity_ok(args, want):
    """Can this signature accept a call with ``want`` positional args?"""
    positional = list(args.posonlyargs) + list(args.args)
    required = len(positional) - len(args.defaults)
    capacity = float("inf") if args.vararg else len(positional)
    if any(d is None for d in args.kw_defaults):
        return False  # required keyword-only: property never passes it
    return required <= want <= capacity


def _module_bindings(tree):
    """Top-level names bound, and whether ``property`` is shadowed."""
    bound, shadowed = set(), False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            bound.add(node.name)
            shadowed = shadowed or node.name == "property"
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) and \
                            isinstance(sub.ctx, ast.Store):
                        bound.add(sub.id)
                        shadowed = shadowed or sub.id == "property"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name
                bound.add(name)
                if name == "property" and node.module != "builtins":
                    shadowed = True
    return bound, shadowed


def _decorator_role(node, shadowed):
    """Classify a function definition's property shape.

    Returns (shape, info): shape is 'getter', 'accessor', 'cached',
    'plain' or 'unknown'.  ``info`` carries the accessor base/role.
    """
    roles = []
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "property":
            roles.append(("getter", None))
        elif isinstance(dec, ast.Attribute) and dec.attr in _ACCESSORS \
                and isinstance(dec.value, ast.Name):
            roles.append(("accessor", (dec.value.id, dec.attr)))
        elif isinstance(dec, ast.Name) and dec.id == "cached_property" \
                or isinstance(dec, ast.Attribute) \
                and dec.attr == "cached_property":
            roles.append(("cached", None))
        elif isinstance(dec, ast.Name) and dec.id in (
                "classmethod", "staticmethod"):
            roles.append(("combo", dec.id))
        elif isinstance(dec, ast.Attribute) and dec.attr in _ACCESSORS:
            roles.append(("unknown", "chained_accessor"))
        elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) \
                and "property" in dec.func.id:
            roles.append(("unknown", "property_factory"))
        elif isinstance(dec, ast.Name) and "property" in dec.id:
            roles.append(("unknown", "property_like_decorator"))
    if not roles:
        return "plain", None
    if shadowed and any(r[0] == "getter" for r in roles):
        return "unknown", "shadowed_property"
    if any(r[0] == "unknown" for r in roles):
        return "unknown", next(r[1] for r in roles if r[0] == "unknown")
    if any(r[0] == "combo" for r in roles):
        return "unknown", "descriptor_combo"
    if len(roles) > 1:
        return "unknown", "stacked_property_decorators"
    return roles[0]


def _call_roles(value, shadowed):
    """Roles for ``x = property(...)`` / ``cached_property(...)``.

    Returns (shape, roles): shape 'property', 'cached', 'plain',
    'dynamic' or 'unknown'."""
    if not isinstance(value, ast.Call):
        if isinstance(value, (ast.Constant, ast.List, ast.Dict,
                              ast.Tuple, ast.Set)):
            return "plain", None
        return "dynamic", None
    func = value.func
    is_property = isinstance(func, ast.Name) and func.id == "property"
    is_cached = (isinstance(func, ast.Name)
                 and func.id == "cached_property") or (
                     isinstance(func, ast.Attribute)
                     and func.attr == "cached_property")
    if is_cached:
        return "cached", None
    if not is_property:
        return "dynamic", None
    if shadowed:
        return "unknown", "shadowed_property"
    if any(isinstance(a, ast.Starred) for a in value.args) or \
            any(k.arg is None for k in value.keywords):
        return "unknown", "property_call_splat"
    roles = set()
    for role, arg in zip(("getter", "setter", "deleter"), value.args):
        if not (isinstance(arg, ast.Constant) and arg.value is None):
            roles.add(role)
    for kw in value.keywords:
        role = {"fget": "getter", "fset": "setter",
                "fdel": "deleter"}.get(kw.arg)
        if role and not (isinstance(kw.value, ast.Constant)
                         and kw.value.value is None):
            roles.add(role)
    return "property", roles


class _ClassJudge:
    def __init__(self, emit, unknown, counts, module_bound, shadowed):
        self.emit = emit
        self.unknown = unknown
        self.counts = counts
        self.module_bound = module_bound
        self.shadowed = shadowed
        self.bindings = {}  # name -> [kind, roles set]

    def _site(self, findings, unknown_reason=None):
        self.counts["sites"] += 1
        if unknown_reason:
            self.unknown(unknown_reason)
        else:
            self.counts["judged"] += 1
            if not findings:
                self.counts["safe"] += 1

    def _check_accessor_fn(self, node, role, prop_name, findings):
        if isinstance(node, ast.AsyncFunctionDef):
            findings.append(("async_accessor",
                             "property=%s role=%s" % (prop_name, role)))
        if not _arity_ok(node.args, _ROLE_ARITY[role]):
            findings.append(("accessor_arity",
                             "property=%s role=%s want=%d"
                             % (prop_name, role, _ROLE_ARITY[role])))

    def function(self, node, qual):
        shape, info = _decorator_role(node, self.shadowed
                                      or "property" in self.bindings
                                      and self.bindings["property"][0]
                                      != "property")
        name = node.name
        if shape == "unknown":
            self._site([], info)
            self.bindings[name] = ["dynamic", set()]
            return
        if shape == "plain":
            prior = self.bindings.get(name)
            if prior and prior[0] == "property":
                self.emit(qual, "property_overwritten",
                          "property=%s by=function" % name)
                self._site([1])
            self.bindings[name] = ["function", set()]
            return
        if shape == "cached":
            prior = self.bindings.get(name)
            findings = []
            if prior and prior[0] == "property":
                findings.append(("property_overwritten",
                                 "property=%s by=cached_property" % name))
            for kind, detail in findings:
                self.emit(qual, kind, detail)
            self.counts["cached"] += 1
            self._site(findings)
            self.bindings[name] = ["cached", set()]
            return
        if shape == "getter":
            findings = []
            prior = self.bindings.get(name)
            if prior and prior[0] == "property":
                lost = sorted(prior[1] - {"getter"})
                findings.append(("duplicate_getter",
                                 "property=%s lost=%s"
                                 % (name, ",".join(lost) or "none")))
            self._check_accessor_fn(node, "getter", name, findings)
            for kind, detail in findings:
                self.emit(qual, kind, detail)
            self.counts["properties"] += 1
            if not findings:
                self.counts["read_only"] += 1
            self._site(findings)
            self.bindings[name] = ["property", {"getter"}]
            return
        # accessor: @base.role def name
        base, role = info
        findings = []
        prior = self.bindings.get(base)
        if prior is None:
            if base in self.module_bound:
                self._site([], "accessor_on_module_name")
                self.bindings[name] = ["dynamic", set()]
                return
            findings.append(("accessor_without_property",
                             "property=%s role=%s prior=none"
                             % (base, role)))
            roles = {role}
        elif prior[0] == "dynamic":
            self._site([], "accessor_on_dynamic")
            self.bindings[name] = ["dynamic", set()]
            return
        elif prior[0] != "property":
            findings.append(("accessor_without_property",
                             "property=%s role=%s prior=%s"
                             % (base, role, prior[0])))
            roles = {role}
        else:
            roles = set(prior[1])
            if role in roles:
                findings.append(("duplicate_accessor",
                                 "property=%s role=%s" % (base, role)))
            roles.add(role)
        if name != base:
            findings.append(("accessor_name_mismatch",
                             "property=%s role=%s defined=%s"
                             % (base, role, name)))
        self._check_accessor_fn(node, role, base, findings)
        for kind, detail in findings:
            self.emit(qual, kind, detail)
        self.counts["accessors"] += 1
        if not findings and role == "setter" and "getter" in roles:
            self.counts["complete"] += 1
        self._site(findings)
        self.bindings[name] = ["property", roles]

    def assignment(self, targets, value, qual):
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if len(names) != len(targets) or len(names) != 1:
            if any(n in self.bindings
                   and self.bindings[n][0] == "property" for n in names):
                self._site([], "multi_target_overwrite")
            return
        name = names[0]
        shape, roles = _call_roles(value, self.shadowed)
        prior = self.bindings.get(name)
        if shape == "unknown":
            self._site([], roles)
            self.bindings[name] = ["dynamic", set()]
            return
        if shape == "property":
            findings = []
            if prior and prior[0] == "property":
                lost = sorted(prior[1] - roles)
                findings.append(("duplicate_getter",
                                 "property=%s lost=%s form=call"
                                 % (name, ",".join(lost) or "none")))
            # lambda accessor arity in the call form
            positional = list(value.args)
            for role, arg in zip(("getter", "setter", "deleter"),
                                 positional):
                if isinstance(arg, ast.Lambda) and not _arity_ok(
                        arg.args, _ROLE_ARITY[role]):
                    findings.append(("accessor_arity",
                                     "property=%s role=%s want=%d form=call"
                                     % (name, role, _ROLE_ARITY[role])))
            for kind, detail in findings:
                self.emit(qual, kind, detail)
            self.counts["properties"] += 1
            if not findings and "setter" not in roles:
                self.counts["read_only"] += 1
            if not findings and "getter" in roles and "setter" in roles:
                self.counts["complete"] += 1
            self._site(findings)
            self.bindings[name] = ["property", set(roles)]
            return
        if shape == "cached":
            findings = []
            if prior and prior[0] == "property":
                findings.append(("property_overwritten",
                                 "property=%s by=cached_property" % name))
                self.emit(qual, *findings[0])
            self.counts["cached"] += 1
            self._site(findings)
            self.bindings[name] = ["cached", set()]
            return
        # plain / dynamic assignment
        if prior and prior[0] == "property":
            self.emit(qual, "property_overwritten",
                      "property=%s by=assignment" % name)
            self._site([1])
        self.bindings[name] = [shape, set()]

    def class_body(self, node, qual):
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.function(stmt, qual)
            elif isinstance(stmt, ast.Assign):
                self.assignment(stmt.targets, stmt.value, qual)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                self.assignment([stmt.target], stmt.value, qual)
            elif isinstance(stmt, ast.ClassDef):
                prior = self.bindings.get(stmt.name)
                if prior and prior[0] == "property":
                    self.emit(qual, "property_overwritten",
                              "property=%s by=class" % stmt.name)
                    self._site([1])
                self.bindings[stmt.name] = ["class", set()]
            elif isinstance(stmt, (ast.If, ast.Try, ast.For, ast.While,
                                   ast.With)):
                if _mentions_property(stmt):
                    self.counts["dynamic_skipped"] += 1
                    self._site([], "conditional_definition")


def _mentions_property(node):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and "property" in sub.id:
            return True
        if isinstance(sub, ast.Attribute) and sub.attr in _ACCESSORS:
            return True
    return False


def _collect_classes(tree):
    out = []

    def visit(node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                child_qual = qual + "." + child.name if qual else child.name
                out.append((child_qual, child))
                visit(child, child_qual)
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                visit(child, qual + "." + child.name if qual
                      else child.name)
            else:
                visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "properties": 0,
              "accessors": 0, "read_only": 0, "complete": 0, "cached": 0,
              "dynamic_skipped": 0, "test_exempt": 0, "excluded": 0}
    used_exclusions = set()

    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used_exclusions.add(path)
            continue
        if exempt_tests and _is_test_path(path):
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown.append({"path": path, "qualname": None,
                            "reason": "parse_error"})
            continue
        module_bound, shadowed = _module_bindings(tree)
        seen = {}

        def emit(qual, kind, detail, path=path, seen=seen):
            occurrence = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occurrence + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occurrence}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity})

        for qual, class_node in _collect_classes(tree):
            def mark_unknown(reason, qual=qual, path=path):
                unknown.append({"path": path, "qualname": qual,
                                "reason": reason})

            judge = _ClassJudge(emit, mark_unknown, counts,
                                module_bound, shadowed)
            judge.class_body(class_node, qual)

    unused = [e for e in exclusions if e not in used_exclusions]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"  # nothing judged: never clean
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "counts": counts, "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a regression,
    even when the total falls.  An unknown scan can never pass."""
    if not isinstance(scan, dict) or "findings" not in scan \
            or not isinstance(baseline_identities, (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources", "no_sites"):
        return {"verdict": "unknown", "detail": scan.get("verdict")}
    baseline = set(baseline_identities)
    current = {f["identity"] for f in scan["findings"]}
    new = sorted(current - baseline)
    if new:
        return {"verdict": "regression", "new_identities": new,
                "current": len(current), "baseline": len(baseline)}
    return {"verdict": "ok", "current": len(current),
            "baseline": len(baseline),
            "removed": len(baseline - current)}
