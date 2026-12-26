"""TypeAlias-contract ratchet (Workshop 109).

Pure stdlib, parse-only judge of same-source ``typing`` /
``typing_extensions`` ``TypeAlias`` uses.  It never imports or executes
the sources it scans: input is a mapping of path -> source text.

Scoped claim: no existing organ statically judges TypeAlias uses for a
provably non-type alias value, an alias definition with no value, a
function-local alias definition, a non-name alias target, a duplicate
alias definition in one scope, ``TypeAlias[...]`` subscripting, the
``TypeAlias()`` call form, subclassing it, isinstance/issubclass
against it, using it as a parameter/return annotation, or a bare
marker load -- ratcheted by identity with well-shaped module/class
alias definitions counted safe.  Subscript/call/base/isinstance forms
raise TypeError at runtime; a literal alias value is accepted silently.

Honesty rules: foreign markers (TypeAlias imported from another
module) are outside the denominator and never counted safe;
shadowed/unimported/star-imported/conditional/parse shapes are
unknown and block clean; unprovable alias values are
``dynamic_skipped``; ``no_sites`` is never clean; garbage input is
``bad_input`` and an empty mapping is ``no_sources``.  Identities are
line-move stable and carry no raw source.  The ratchet is tighten-only
and an unknown scan cannot pass.  Test files are exempt and counted
unless ``include_tests``; exclusions are counted and unused ones named.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "check_ratchet", "KINDS"]

KINDS = (
    "alias_non_type_value",
    "alias_no_value",
    "alias_in_function",
    "alias_target_shape",
    "duplicate_alias",
    "alias_subscript",
    "alias_call_form",
    "alias_as_base",
    "alias_isinstance",
    "alias_as_annotation",
    "bare_typealias",
)

_TYPING_MODULES = {"typing", "typing_extensions"}
_BUILTIN_TYPES = {
    "int", "str", "float", "bool", "bytes", "bytearray", "list", "dict",
    "set", "frozenset", "tuple", "object", "type", "complex", "memoryview",
    "range", "slice",
}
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
        self.classes = set()
        self.functions = set()
        self.assignments = {}
        self.params = set()
        self.bound = set()
        self.alias_of = {}
        self.star_typing = False
        self.violations = []
        self.unknown = []
        self.denominator = 0
        self.violation_sites = 0
        self.dynamic_skipped = 0
        self.foreign = 0
        self._consumed = set()
        self._alias_rhs = set()
        self.dynamic_sites = 0
        self._seen_alias = set()
        self._collect()

    def _collect(self):
        top_ids = {id(n) for n in self.tree.body}
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions.add(node.name)
                self.bound.add(node.name)
                for a in list(node.args.posonlyargs) + list(node.args.args) \
                        + list(node.args.kwonlyargs):
                    self.params.add(a.arg)
                    self.bound.add(a.arg)
                if node.args.vararg:
                    self.params.add(node.args.vararg.arg)
                    self.bound.add(node.args.vararg.arg)
                if node.args.kwarg:
                    self.params.add(node.args.kwarg.arg)
                    self.bound.add(node.args.kwarg.arg)
            elif isinstance(node, ast.ClassDef):
                self.classes.add(node.name)
                self.bound.add(node.name)
            elif isinstance(node, ast.arg):
                self.params.add(node.arg)
                self.bound.add(node.arg)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self.bound.add(node.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self._collect_import(node, trusted=id(node) in top_ids)
        for node in self.tree.body:
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                value = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets, value = [node.target.id], node.value
            if value is None:
                continue
            for name in targets:
                self.assignments[name] = value
                if isinstance(value, ast.Name) and value.id in self.markers:
                    self.alias_of[name] = value.id
                    self._alias_rhs.add(id(value))
        for name, state in list(self.markers.items()):
            if state != "trusted":
                continue
            if name in self.classes or name in self.functions \
                    or name in self.params \
                    or (name in self.assignments and name not in self.alias_of):
                self.markers[name] = "unknown"

    def _collect_import(self, node, trusted):
        if isinstance(node, ast.Import):
            for a in node.names:
                local = a.asname or a.name.split(".")[0]
                self.bound.add(local)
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
            self.bound.add(local)
            if a.name == "TypeAlias":
                if module in _TYPING_MODULES:
                    self.markers[local] = "trusted" if trusted else "unknown"
                elif node.level == 0:
                    self.markers[local] = "foreign"

    def _marker_state(self, node):
        if isinstance(node, ast.Name):
            seen, name = set(), node.id
            while name in self.alias_of and name not in seen:
                seen.add(name)
                name = self.alias_of[name]
            if name in self.markers:
                return self.markers[name]
            if node.id == "TypeAlias":
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == "TypeAlias":
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return "trusted"
            return "foreign"
        return None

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

    def _classify_value(self, node, depth=0):
        """safe | non_type | dynamic for an alias value."""
        if depth > 8:
            return "dynamic"
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "safe"
            if isinstance(node.value, str):
                return "dynamic"  # forward reference
            return "non_type"
        if isinstance(node, ast.Name):
            name = node.id
            if name in self.classes or name in _BUILTIN_TYPES:
                return "safe"
            if name in self.functions:
                return "non_type"
            if name in self.assignments and name not in self.alias_of:
                inner = self._classify_value(self.assignments[name], depth + 1)
                return inner if inner != "safe" else "dynamic"
            return "dynamic"
        if isinstance(node, ast.Subscript):
            if self._marker_state(node.value) == "trusted":
                return "non_type"
            return "safe"  # generic alias list[int], Annotated[...], ...
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            sides = [self._classify_value(node.left, depth + 1),
                     self._classify_value(node.right, depth + 1)]
            if "non_type" in sides:
                return "non_type"
            if "dynamic" in sides:
                return "dynamic"
            return "safe"
        if isinstance(node, (ast.Attribute, ast.Call, ast.IfExp)):
            return "dynamic"
        return "non_type"  # collections, tuple, lambda, arithmetic, ...

    def _site(self, node, kinds, dynamic=False):
        self.denominator += 1
        for kind in kinds:
            self._violation(kind, node)
        if kinds:
            self.violation_sites += 1
        elif dynamic:
            self.dynamic_skipped += 1
            self.dynamic_sites += 1

    def _judge_definition(self, node, scope_id, in_function):
        kinds = []
        if in_function:
            kinds.append("alias_in_function")
        if not isinstance(node.target, ast.Name):
            kinds.append("alias_target_shape")
        else:
            key = (scope_id, node.target.id)
            if key in self._seen_alias:
                kinds.append("duplicate_alias")
            self._seen_alias.add(key)
        dynamic = False
        if node.value is None:
            kinds.append("alias_no_value")
        else:
            cls = self._classify_value(node.value)
            if cls == "non_type":
                kinds.append("alias_non_type_value")
            elif cls == "dynamic":
                dynamic = True
        self._site(node, kinds, dynamic=dynamic)
        self._consumed.add(id(node.annotation))
        # value may still contain nested misuse sites; visit it, but a
        # marker subscript value is already the non-type finding.
        if node.value is not None:
            self._visit(node.value, scope_id, in_function)

    def _annotation_marker(self, ann):
        """Parsed annotation node if it is a marker, else None/other."""
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:
                return ast.parse(ann.value, mode="eval").body
            except SyntaxError:
                self._unknown("unparseable_annotation", ann)
                return None
        return ann

    def run(self):
        self._visit(self.tree, "module", False)
        return self

    def _visit(self, node, scope_id, in_function):
        if id(node) in self._consumed:
            return
        # alias definition / annotation contexts first
        if isinstance(node, ast.AnnAssign):
            ann = self._annotation_marker(node.annotation)
            state = self._marker_state(ann) if ann is not None else None
            if state == "trusted":
                self._judge_definition(node, scope_id, in_function)
                return
            if state == "unknown":
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                if node.value is not None:
                    self._visit(node.value, scope_id, in_function)
                return
            # ordinary annotated assignment: judge annotation + value
            if ann is not None and ann is not node.annotation:
                self._visit(ann, scope_id, in_function)
            else:
                self._visit(node.annotation, scope_id, in_function)
            if node.value is not None:
                self._visit(node.value, scope_id, in_function)
            return
        if isinstance(node, ast.arg) and node.annotation is not None:
            ann = self._annotation_marker(node.annotation)
            state = self._marker_state(ann) if ann is not None else None
            if state == "trusted":
                self._site(node, ["alias_as_annotation"])
                self._consumed.add(id(node.annotation))
                return
            if state == "unknown":
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
            self._visit(ann if ann is not None else node.annotation,
                        scope_id, in_function)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                self._visit(dec, scope_id, in_function)
            self._visit(node.args, scope_id, in_function)
            if node.returns is not None:
                ann = self._annotation_marker(node.returns)
                state = self._marker_state(ann) if ann is not None else None
                if state == "trusted":
                    self._site(node, ["alias_as_annotation"])
                elif state == "unknown":
                    self._unknown("unknown_marker", node)
                elif state == "foreign":
                    self.foreign += 1
                else:
                    self._visit(ann if ann is not None else node.returns,
                                scope_id, in_function)
            for stmt in node.body:
                self._visit(stmt, id(node), True)
            return
        if isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                self._visit(dec, scope_id, in_function)
            for base in node.bases:
                if self._marker_state(base) == "trusted" or (
                        isinstance(base, ast.Subscript)
                        and self._marker_state(base.value) == "trusted"):
                    self._site(base, ["alias_as_base"])
                    self._consumed.add(id(base))
                else:
                    self._visit(base, scope_id, in_function)
            for kw in node.keywords:
                self._visit(kw, scope_id, in_function)
            for stmt in node.body:
                self._visit(stmt, id(node), in_function)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("isinstance", "issubclass") \
                and len(node.args) >= 2:
            targets = node.args[1].elts if isinstance(node.args[1], ast.Tuple) \
                else [node.args[1]]
            hit = False
            for t in targets:
                if self._marker_state(t) == "trusted":
                    self._site(t, ["alias_isinstance"])
                    self._consumed.add(id(t))
                    hit = True
            if hit:
                self._visit(node.args[0], scope_id, in_function)
                return
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "trusted":
                self._site(node, ["alias_subscript"])
                self._consumed.add(id(node.value))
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
                self._site(node, ["alias_call_form"])
                self._consumed.add(id(node.func))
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
                self._site(node, ["bare_typealias"])
                return
            if state == "unknown" and (
                    (isinstance(node, ast.Name) and node.id == "TypeAlias")
                    or isinstance(node, ast.Attribute)):
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        for child in ast.iter_child_nodes(node):
            self._visit(child, scope_id, in_function)


def scan(sources, exclusions=(), include_tests=False):
    """Judge TypeAlias uses in ``sources`` (path -> text)."""
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "denominator": 0, "safe": 0,
                "violations": [], "unknown": [], "dynamic_skipped": 0,
                "foreign_markers": 0, "excluded": 0, "unused_exclusions": [],
                "test_exempt": 0}
    if isinstance(exclusions, (str, bytes)) or not all(
            isinstance(e, str) for e in exclusions):
        return {"verdict": "bad_input", "denominator": 0, "safe": 0,
                "violations": [], "unknown": [], "dynamic_skipped": 0,
                "foreign_markers": 0, "excluded": 0, "unused_exclusions": [],
                "test_exempt": 0}
    if not sources:
        return {"verdict": "no_sources", "denominator": 0, "safe": 0,
                "violations": [], "unknown": [], "dynamic_skipped": 0,
                "foreign_markers": 0, "excluded": 0,
                "unused_exclusions": list(exclusions), "test_exempt": 0}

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
        "unused_exclusions": [e for e in exclusions if e not in used_exclusions],
        "test_exempt": test_exempt,
    }


def check_ratchet(result, baseline_ids):
    """Tighten-only ratchet: new violation identities are a regression,
    an unknown scan cannot pass, stale baseline ids are named."""
    if not isinstance(result, dict) or "verdict" not in result \
            or isinstance(baseline_ids, (str, bytes)) \
            or not all(isinstance(b, str) for b in baseline_ids):
        return {"verdict": "bad_input", "regressions": [], "stale_baseline": []}
    if result["verdict"] in ("unknown", "bad_input", "no_sources", "no_sites"):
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
