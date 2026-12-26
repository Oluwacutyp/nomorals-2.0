"""Annotated-contract ratchet (Workshop 108).

Pure stdlib, parse-only judge of same-source ``typing`` /
``typing_extensions`` ``Annotated`` uses.  It never imports or executes
the sources it scans: input is a mapping of path -> source text.

Scoped claim: no existing organ statically judges Annotated uses for
too-few arguments, bare/call forms, a provably non-type first argument,
duplicate literal metadata (including across nested Annotated, which
CPython flattens), unhashable literal metadata, subclassing
``Annotated[...]``, or isinstance/issubclass against it -- ratcheted by
identity with well-shaped uses counted safe.  ``Annotated[int]`` and
``Annotated[()]`` raise TypeError at runtime; ``Annotated[1, "x"]`` is
accepted silently; list/dict/set metadata makes the alias unhashable;
isinstance against ``Annotated[...]`` raises TypeError.

Honesty rules: foreign markers (Annotated imported from another
module) are outside the denominator and never counted safe;
shadowed/unimported/star-imported/conditional/parse shapes are
unknown and block clean; unprovable first arguments are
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
    "too_few_arguments",
    "bare_annotated",
    "annotated_call_form",
    "non_type_argument",
    "duplicate_metadata",
    "unhashable_metadata",
    "annotated_as_base",
    "annotated_isinstance",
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
    """Per-file marker resolution and site judging."""

    def __init__(self, path, text):
        self.path = path
        self.tree = ast.parse(text)
        self.markers = {}          # local name -> "trusted"|"unknown"|"foreign"
        self.module_aliases = {}   # local name -> typing module name
        self.classes = set()
        self.functions = set()
        self.assignments = {}      # name -> value node (module level, last wins)
        self.final_names = set()
        self.params = set()
        self.bound = set()         # every bound name (for shadowing)
        self.alias_of = {}         # name -> marker name (simple alias chain)
        self.star_typing = False
        self.violations = []
        self.unknown = []
        self.denominator = 0
        self.violation_sites = 0
        self.dynamic_skipped = 0
        self.foreign = 0
        self._consumed = set()     # id(node) already judged in a parent site
        self._alias_rhs = set()    # id(Name) that is a simple alias RHS
        self.dynamic_sites = 0     # dynamic sites with no violation
        self._collect()

    # ---- collection -------------------------------------------------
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
        # module-level assignments / Final / aliases (last wins)
        for node in self.tree.body:
            targets, value, annotation = [], None, None
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                value = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets, value, annotation = [node.target.id], node.value, node.annotation
            if value is None:
                continue
            for name in targets:
                self.assignments[name] = value
                if annotation is not None and self._is_final(annotation):
                    self.final_names.add(name)
                if isinstance(value, ast.Name) and value.id in self.markers:
                    self.alias_of[name] = value.id
                    self._alias_rhs.add(id(value))
        # shadowing: a trusted marker name bound by anything else
        for name, state in list(self.markers.items()):
            if state != "trusted":
                continue
            shadowed = (
                name in self.classes or name in self.functions
                or name in self.params
                or (name in self.assignments and name not in self.alias_of)
            )
            if shadowed:
                self.markers[name] = "unknown"

    def _is_final(self, node):
        if isinstance(node, ast.Name):
            return node.id == "Final"
        if isinstance(node, ast.Subscript):
            return self._is_final(node.value)
        if isinstance(node, ast.Attribute):
            return node.attr == "Final"
        return False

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
            if a.name == "Annotated":
                if module in _TYPING_MODULES:
                    self.markers[local] = "trusted" if trusted else "unknown"
                elif node.level == 0:
                    self.markers[local] = "foreign"

    # ---- marker recognition -----------------------------------------
    def _marker_state(self, node):
        """Return trusted/unknown/foreign/None for a marker expression."""
        if isinstance(node, ast.Name):
            seen = set()
            name = node.id
            while name in self.alias_of and name not in seen:
                seen.add(name)
                name = self.alias_of[name]
            if name in self.markers:
                return self.markers[name]
            if node.id == "Annotated":
                return "unknown"  # unimported or star-imported: unprovable
            return None
        if isinstance(node, ast.Attribute) and node.attr == "Annotated":
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return "trusted"
            return "foreign"
        return None

    # ---- judging ------------------------------------------------------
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

    def _classify_first(self, node):
        """safe | non_type | dynamic for the Annotated first argument."""
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "safe"          # becomes NoneType
            if isinstance(node.value, str):
                return "dynamic"       # forward reference, unprovable
            return "non_type"
        if isinstance(node, ast.Name):
            name = node.id
            if name in self.classes or name in _BUILTIN_TYPES:
                return "safe"
            if name in self.functions:
                return "non_type"
            if name in self.assignments:
                value = self.assignments[name]
                if isinstance(value, ast.Name) and (
                        value.id in self.classes or value.id in _BUILTIN_TYPES):
                    return "safe"
                inner = self._classify_first(value) \
                    if not isinstance(value, ast.Name) else "dynamic"
                return inner if inner != "safe" else "dynamic"
            return "dynamic"           # imported / param / unknown name
        if isinstance(node, ast.Subscript):
            if self._marker_state(node.value) == "trusted":
                return "nested"
            return "safe"              # generic alias, e.g. list[int]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            left = self._classify_first(node.left)
            right = self._classify_first(node.right)
            if "non_type" in (left, right):
                return "non_type"
            if "dynamic" in (left, right, "nested" if "nested" in (left, right) else ""):
                return "dynamic"
            return "safe"
        if isinstance(node, (ast.Attribute, ast.Call)):
            return "dynamic"
        return "non_type"              # collections, lambda, IfExp, ...

    def _literal_key(self, node):
        """Hashable literal metadata key, or None if not a literal."""
        if isinstance(node, ast.Constant) and isinstance(
                node.value, (str, bytes, int, float, bool, type(None))):
            return ("const", node.value)   # 1 == True == 1.0 collapse here
        if isinstance(node, ast.Constant) and node.value is Ellipsis:
            return ("ellipsis",)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)) \
                and isinstance(node.operand, ast.Constant) \
                and isinstance(node.operand.value, (int, float)):
            return ("const", -node.operand.value if isinstance(node.op, ast.USub)
                    else node.operand.value)
        if isinstance(node, ast.Tuple):
            keys = [self._literal_key(e) for e in node.elts]
            if all(k is not None for k in keys):
                return ("tuple", tuple(keys))
        return None

    def _is_unhashable_literal(self, node):
        if isinstance(node, (ast.List, ast.Dict, ast.Set)):
            return True
        if isinstance(node, ast.Tuple):
            return any(self._is_unhashable_literal(e) for e in node.elts)
        return False

    def _judge_subscript(self, node, inherited_meta_keys=(), depth=0):
        """Judge one trusted Annotated[...] site; return metadata keys."""
        if depth == 0:
            self.denominator += 1
        before_v = len(self.violations)
        before_d = self.dynamic_skipped
        sl = node.slice
        args = list(sl.elts) if isinstance(sl, ast.Tuple) else [sl]
        meta_keys = list(inherited_meta_keys)
        if any(isinstance(a, ast.Starred) for a in args):
            self.dynamic_skipped += 1
        elif len(args) < 2:
            self._violation("too_few_arguments", node)
        else:
            first, meta = args[0], args[1:]
            cls = self._classify_first(first)
            if cls == "nested":
                # CPython flattens nested Annotated; judge inner as
                # part of this one site and merge its metadata.
                meta_keys = list(self._judge_subscript(first, meta_keys, depth + 1))
                self._consumed.add(id(first))
                self._consumed.add(id(first.value))
            elif cls == "non_type":
                self._violation("non_type_argument", node)
            elif cls == "dynamic":
                self.dynamic_skipped += 1
            for m in meta:
                if self._is_unhashable_literal(m):
                    self._violation("unhashable_metadata", node)
                key = self._literal_key(m)
                if key is not None:
                    if key in meta_keys:
                        self._violation("duplicate_metadata", node)
                    else:
                        meta_keys.append(key)
        if depth == 0:
            if len(self.violations) > before_v:
                self.violation_sites += 1
            elif self.dynamic_skipped > before_d:
                self.dynamic_sites += 1
        return meta_keys

    def run(self):
        # string annotations: parse and judge inside them too
        extra = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                pass  # handled via annotation contexts below
        for node in ast.walk(self.tree):
            ann = None
            if isinstance(node, ast.AnnAssign):
                ann = node.annotation
            elif isinstance(node, ast.arg):
                ann = node.annotation
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ann = node.returns
            if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
                try:
                    extra.append(ast.parse(ann.value, mode="eval").body)
                except SyntaxError:
                    self._unknown("unparseable_annotation", ann)
        roots = [self.tree] + extra
        for root in roots:
            for node in ast.walk(root):
                if id(node) in self._consumed:
                    continue
                self._visit(node)
        return self

    def _visit(self, node):
        # class bases
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                if isinstance(base, ast.Subscript) \
                        and self._marker_state(base.value) == "trusted":
                    self.denominator += 1
                    self._violation("annotated_as_base", base)
                    self.violation_sites += 1
                    self._consumed.add(id(base))
                    self._consumed.add(id(base.value))
            return
        # isinstance / issubclass
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("isinstance", "issubclass") \
                and len(node.args) >= 2:
            targets = node.args[1].elts if isinstance(node.args[1], ast.Tuple) \
                else [node.args[1]]
            for t in targets:
                if isinstance(t, ast.Subscript) \
                        and self._marker_state(t.value) == "trusted":
                    self.denominator += 1
                    self._violation("annotated_isinstance", t)
                    self.violation_sites += 1
                    self._consumed.add(id(t))
                    self._consumed.add(id(t.value))
            return
        # subscript site
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "trusted":
                self._judge_subscript(node)
                self._consumed.add(id(node))
                self._consumed.add(id(node.value))
            elif state == "unknown":
                self._unknown("unknown_marker", node)
                self._consumed.add(id(node))
                self._consumed.add(id(node.value))
            elif state == "foreign":
                self.foreign += 1
                self._consumed.add(id(node))
                self._consumed.add(id(node.value))
            return
        # call form
        if isinstance(node, ast.Call):
            state = self._marker_state(node.func)
            if state == "trusted":
                self.denominator += 1
                self._violation("annotated_call_form", node)
                self.violation_sites += 1
                self._consumed.add(id(node.func))
            elif state == "unknown":
                self._unknown("unknown_marker", node)
                self._consumed.add(id(node.func))
            elif state == "foreign":
                self.foreign += 1
                self._consumed.add(id(node.func))
            return
        # bare marker load
        if isinstance(node, (ast.Name, ast.Attribute)) \
                and isinstance(getattr(node, "ctx", None), ast.Load):
            if id(node) in self._consumed:
                return
            state = self._marker_state(node)
            if state == "trusted":
                # simple alias assignment RHS is resolved, not bare misuse
                if id(node) in self._alias_rhs:
                    return
                self.denominator += 1
                self._violation("bare_annotated", node)
                self.violation_sites += 1
            elif state == "unknown" and (
                    (isinstance(node, ast.Name) and node.id == "Annotated")
                    or isinstance(node, ast.Attribute)):
                self._unknown("unknown_marker", node)
            elif state == "foreign":
                self.foreign += 1


def scan(sources, exclusions=(), include_tests=False):
    """Judge Annotated uses in ``sources`` (path -> text)."""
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
