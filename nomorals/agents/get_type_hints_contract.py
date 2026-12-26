"""Get-type-hints-contract ratchet (Workshop 127).

Pure stdlib, parse-only judge of same-source ``typing`` /
``typing_extensions`` ``get_type_hints`` uses.  It never imports or
executes the sources it scans: input is a mapping path -> text.

Scoped claim: no existing organ statically judges
``get_type_hints`` placement/shape -- only a call
``get_type_hints(obj[, globalns[, localns[, include_extras]]])``
(or the same by keyword ``obj``/``globalns``/``localns``/
``include_extras``) with no provably wrong shape is well-placed and
counted safe.  Provably wrong shapes: ``obj`` a literal
(constant/dict/list/set/tuple), ``globalns``/``localns`` a provably
non-mapping literal other than ``None``, ``include_extras`` a
provably non-bool literal.  Wrong arity (0 or >4 positional),
unknown keyword, or a keyword duplicating a positional argument,
decoration (bare or call-form), subscripting, annotation use,
subclassing, isinstance/issubclass, or bare load are judged --
ratcheted by identity.  Starred / ``**`` calls are
``dynamic_skipped``, never counted safe.  Runtime TypeErrors
verified on CPython 3.12: missing/extra positional, unknown or
duplicate keyword, literal ``obj``, non-mapping namespace with a
string annotation, subscript, isinstance; ``include_extras``
non-bool is the documented bool contract (runtime accepts truthy).
Distinct from get_type_hints W126, no_type_check W125 and
deprecated W124.

Honesty rules: foreign markers are outside the denominator and
never counted safe; shadowed/unimported/star-imported/conditional/
parse shapes are unknown and block clean; ``no_sites`` is never
clean; garbage input is ``bad_input`` and an empty mapping is
``no_sources``.  Identities are line-move stable and carry no raw
source.  The ratchet is tighten-only and an unknown scan cannot
pass.  Test files are exempt and counted unless ``include_tests``;
exclusions are counted and unused ones named.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "check_ratchet", "KINDS"]

KINDS = (
    "get_type_hints_call",
    "get_type_hints_as_decorator",
    "get_type_hints_shape",
    "get_type_hints_subscript",
    "get_type_hints_annotation",
    "get_type_hints_as_base",
    "get_type_hints_isinstance",
    "bare_get_type_hints",
)

_TYPING_MODULES = {"typing", "typing_extensions"}
_TEST_SEGMENTS = {"tests", "test", "testing"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        any(p in _TEST_SEGMENTS for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _identity(path, kind, node):
    dump = ast.dump(node, annotate_fields=True, include_attributes=False)
    digest = hashlib.sha256(dump.encode("utf-8")).hexdigest()[:12]
    return f"{path}:{kind}:{digest}"


class _File:
    def __init__(self, path, text):
        self.path = path
        self.tree = ast.parse(text)
        self.markers = {}
        self.module_aliases = {}
        self.class_defs = {}
        self.functions = set()
        self.params = set()
        self.assignments = {}
        self.alias_of = {}
        self.star_typing = False
        self.violations = []
        self.unknown = []
        self.denominator = 0
        self.violation_sites = 0
        self.dynamic_skipped = 0
        self.dynamic_sites = 0
        self.foreign = 0
        self._alias_rhs = set()
        self._collect()

    def _collect(self):
        top_ids = {id(n) for n in self.tree.body}
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions.add(node.name)
                for a in list(node.args.posonlyargs) + list(node.args.args) \
                        + list(node.args.kwonlyargs):
                    self.params.add(a.arg)
                if node.args.vararg:
                    self.params.add(node.args.vararg.arg)
                if node.args.kwarg:
                    self.params.add(node.args.kwarg.arg)
            elif isinstance(node, ast.ClassDef):
                self.class_defs.setdefault(node.name, node)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self._collect_import(node, trusted=id(node) in top_ids)
        for node in self.tree.body:
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets
                           if isinstance(t, ast.Name)]
                value = node.value
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                targets, value = [node.target.id], node.value
            if value is None:
                continue
            for name in targets:
                self.assignments[name] = value
                if self._marker_state(value) == "trusted":
                    self.alias_of[name] = name
                    self._alias_rhs.add(id(value))
        for markers, aliases in ((self.markers, self.alias_of),):
            for name, state in list(markers.items()):
                if state != "trusted":
                    continue
                if name in self.class_defs or name in self.functions \
                        or name in self.params \
                        or (name in self.assignments
                            and name not in aliases):
                    markers[name] = "unknown"

    def _collect_import(self, node, trusted):
        if isinstance(node, ast.Import):
            for a in node.names:
                local = a.asname or a.name.split(".")[0]
                if a.name in _TYPING_MODULES:
                    self.module_aliases[local] = a.name
            return
        module = node.module or ""
        for a in node.names:
            if a.name == "*":
                if module in _TYPING_MODULES:
                    self.star_typing = True
                continue
            local = a.asname or a.name
            for wanted, markers in (
                    ("get_type_hints", self.markers),):
                if a.name == wanted:
                    if module in _TYPING_MODULES and node.level == 0:
                        markers[local] = "trusted" if trusted else "unknown"
                    elif node.level == 0:
                        markers[local] = "foreign"

    def _state(self, node, wanted, markers, aliases):
        if isinstance(node, ast.Name):
            if node.id in aliases:
                return "trusted"
            if node.id in markers:
                return markers[node.id]
            if node.id == wanted:
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == wanted:
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return "trusted"
            return "foreign"
        return None

    def _marker_state(self, node):
        return self._state(node, "get_type_hints", self.markers,
                           self.alias_of)

    def _violation(self, kind, node):
        self.violations.append({
            "path": self.path, "kind": kind,
            "identity": _identity(self.path, kind, node),
            "line": getattr(node, "lineno", None),
        })

    def _unknown(self, reason, node):
        self.unknown.append({
            "path": self.path, "kind": reason,
            "identity": _identity(self.path, reason, node),
            "line": getattr(node, "lineno", None),
        })

    def _site(self, node, kinds, dynamic=False):
        self.denominator += 1
        for kind in kinds:
            self._violation(kind, node)
        if kinds:
            self.violation_sites += 1
        elif dynamic:
            self.dynamic_skipped += 1
            self.dynamic_sites += 1

    def _judge_annotation(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                parsed = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                self._unknown("unparseable_annotation", node)
                return
            self._judge_annotation(parsed)
            return
        state = self._marker_state(node)
        if state == "trusted":
            self._site(node, ["get_type_hints_annotation"])
            return
        if state == "unknown":
            self._unknown("unknown_marker", node)
            return
        if state == "foreign":
            self.foreign += 1
            return
        if isinstance(node, (ast.Subscript, ast.Call)) and \
                self._marker_state(
                    node.value if isinstance(node, ast.Subscript)
                    else node.func) == "trusted":
            self._site(node, ["get_type_hints_annotation"])
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._judge_annotation(child)

    _PARAMS = ("obj", "globalns", "localns", "include_extras")

    def _judge_call(self, node):
        if any(isinstance(a, ast.Starred) for a in node.args) or \
                any(k.arg is None for k in node.keywords):
            return [], True
        kw = {k.arg: k.value for k in node.keywords}
        if len(node.args) > 4 or (not node.args and "obj" not in kw) \
                or any(name not in self._PARAMS for name in kw) \
                or any(name in kw for name in self._PARAMS[:len(node.args)]):
            return ["get_type_hints_call"], False
        bound = dict(zip(self._PARAMS, node.args)); bound.update(kw)
        def literal(v):
            return isinstance(v, (ast.Constant, ast.Dict, ast.List,
                                  ast.Set, ast.Tuple, ast.JoinedStr))
        shape = False
        if "obj" in bound and literal(bound["obj"]):
            shape = True
        for name in ("globalns", "localns"):
            v = bound.get(name)
            if v is not None and not isinstance(v, ast.Dict) and \
                    not (isinstance(v, ast.Constant) and v.value is None) \
                    and literal(v):
                shape = True
        v = bound.get("include_extras")
        if v is not None and isinstance(v, ast.Constant) \
                and not isinstance(v.value, bool):
            shape = True
        if v is not None and isinstance(v, (ast.Dict, ast.List,
                                            ast.Set, ast.Tuple)):
            shape = True
        return (["get_type_hints_shape"] if shape else []), False

    def run(self):
        for stmt in self.tree.body:
            self._visit(stmt)
        return self

    def _visit_decorators(self, node):
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            state = self._marker_state(target)
            if state == "trusted":
                self._site(dec, ["get_type_hints_as_decorator"])
                if isinstance(dec, ast.Call):
                    for a in dec.args:
                        self._visit(a)
                    for k in dec.keywords:
                        self._visit(k.value)
            elif state == "unknown":
                self._unknown("unknown_marker", dec)
            elif state == "foreign":
                self.foreign += 1
            else:
                self._visit(dec)

    def _visit_function(self, node):
        self._visit_decorators(node)
        all_args = list(node.args.posonlyargs) + list(node.args.args) \
            + list(node.args.kwonlyargs)
        if node.args.vararg:
            all_args.append(node.args.vararg)
        if node.args.kwarg:
            all_args.append(node.args.kwarg)
        for a in all_args:
            if a.annotation is not None:
                self._judge_annotation(a.annotation)
        for default in list(node.args.defaults) + \
                [d for d in node.args.kw_defaults if d is not None]:
            self._visit(default)
        if node.returns is not None:
            self._judge_annotation(node.returns)
        for stmt in node.body:
            self._visit(stmt)

    def _contains_trusted(self, node):
        return any(self._marker_state(n) == "trusted"
                   for n in ast.walk(node))

    def _visit_class(self, node):
        self._visit_decorators(node)
        for base in node.bases:
            if self._contains_trusted(base):
                self._site(base, ["get_type_hints_as_base"])
            else:
                self._visit(base)
        for kw in node.keywords:
            self._visit(kw.value)
        for stmt in node.body:
            self._visit(stmt)

    def _visit(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._visit_function(node)
            return
        if isinstance(node, ast.ClassDef):
            self._visit_class(node)
            return
        if isinstance(node, ast.AnnAssign):
            self._judge_annotation(node.annotation)
            if not isinstance(node.target, ast.Name):
                self._visit(node.target)
            if node.value is not None:
                self._visit(node.value)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("isinstance", "issubclass") \
                and len(node.args) >= 2:
            targets = node.args[1].elts \
                if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
            hit = False
            for t in targets:
                if self._marker_state(t) == "trusted":
                    self._site(t, ["get_type_hints_isinstance"])
                    hit = True
            if hit:
                self._visit(node.args[0])
                for extra in node.args[2:]:
                    self._visit(extra)
                return
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "trusted":
                self._site(node, ["get_type_hints_subscript"])
                self._visit(node.slice)
                return
            if state == "unknown":
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        if isinstance(node, ast.Call):
            state = self._marker_state(node.func)
            if state == "trusted":
                kinds, dynamic = self._judge_call(node)
                self._site(node, kinds, dynamic=dynamic)
                for a in node.args:
                    self._visit(a)
                for k in node.keywords:
                    self._visit(k.value)
                return
            if state == "unknown":
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        if isinstance(node, (ast.Name, ast.Attribute)) \
                and isinstance(getattr(node, "ctx", None), ast.Load):
            state = self._marker_state(node)
            if state == "trusted":
                if id(node) in self._alias_rhs:
                    return
                self._site(node, ["bare_get_type_hints"])
                return
            if state == "unknown" and (
                    (isinstance(node, ast.Name)
                     and node.id == "get_type_hints")
                    or isinstance(node, ast.Attribute)):
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        for child in ast.iter_child_nodes(node):
            self._visit(child)


def scan(sources, exclusions=(), include_tests=False):
    """Judge get_type_hints uses in ``sources`` (path -> text)."""
    empty = {"denominator": 0, "safe": 0, "violations": [], "unknown": [],
             "dynamic_skipped": 0, "foreign_markers": 0, "excluded": 0,
             "unused_exclusions": [], "test_exempt": 0}
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", **empty}
    if isinstance(exclusions, (str, bytes)) or not all(
            isinstance(e, str) for e in exclusions):
        return {"verdict": "bad_input", **empty}
    if not sources:
        return {"verdict": "no_sources", **empty,
                "unused_exclusions": list(exclusions)}

    used_exclusions = set()
    violations, unknown = [], []
    denominator = violation_sites = dynamic = foreign = dynamic_sites = 0
    excluded = test_exempt = 0
    for path in sorted(sources):
        hit = [e for e in exclusions
               if path == e or path.startswith(e.rstrip("/") + "/")]
        if hit:
            excluded += 1
            used_exclusions.update(hit)
            continue
        if _is_test_path(path) and not include_tests:
            test_exempt += 1
            continue
        try:
            f = _File(path, sources[path]).run()
        except SyntaxError:
            unknown.append({"path": path, "kind": "parse_error",
                            "identity": f"{path}:parse_error", "line": None})
            continue
        violations += f.violations
        unknown += f.unknown
        denominator += f.denominator
        violation_sites += f.violation_sites
        dynamic += f.dynamic_skipped
        dynamic_sites += f.dynamic_sites
        foreign += f.foreign

    if violations:
        verdict = "violations"
    elif unknown:
        verdict = "unknown"
    elif denominator == 0:
        verdict = "no_sites"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "denominator": denominator,
        "safe": denominator - violation_sites - dynamic_sites,
        "violations": violations,
        "unknown": unknown,
        "dynamic_skipped": dynamic,
        "foreign_markers": foreign,
        "excluded": excluded,
        "unused_exclusions": [e for e in exclusions
                              if e not in used_exclusions],
        "test_exempt": test_exempt,
    }


def check_ratchet(result, baseline_ids):
    """Tighten-only ratchet: new violation identities are a regression,
    an unknown scan cannot pass, stale baseline ids are named."""
    if not isinstance(result, dict) or "verdict" not in result \
            or isinstance(baseline_ids, (str, bytes)) \
            or not all(isinstance(b, str) for b in baseline_ids):
        return {"verdict": "bad_input", "regressions": [],
                "stale_baseline": []}
    if result["verdict"] in ("unknown", "bad_input", "no_sources",
                             "no_sites"):
        return {"verdict": "unknown", "regressions": [],
                "stale_baseline": sorted(set(baseline_ids))}
    current = {v["identity"] for v in result.get("violations", [])}
    baseline = set(baseline_ids)
    regressions = sorted(current - baseline)
    return {
        "verdict": "regression" if regressions else "ok",
        "regressions": regressions,
        "stale_baseline": sorted(baseline - current),
    }
