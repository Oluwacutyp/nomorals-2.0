"""assert_type-contract ratchet (Workshop 115).

Pure stdlib, parse-only judge of same-source ``typing`` /
``typing_extensions`` ``assert_type`` uses.  It never imports or
executes the sources it scans: input is a mapping of path -> text.

Scoped claim: no existing organ statically judges assert_type
uses for wrong argument shape (not exactly two positional
arguments, or any keyword -- ``val``/``typ`` are positional-only),
a provably non-type second argument (non-None literal including
string, collection, lambda, operator expression other than ``|``
union, same-source function or literal-bound variable), use as a
decorator, use in annotation position, ``assert_type[...]``
subscripting, subclassing it, isinstance/issubclass against it, or
a bare value load -- ratcheted by identity with well-shaped calls
counted safe (builtin/same-source class/typing name/None/generic/
union second arguments; alias and attribute markers included).
Arity/keyword/subscript/isinstance forms raise TypeError at
runtime (CPython 3.12 verified); non-type second argument,
decorator/annotation/base/bare-load placement is the typing
contract, named for second-seat falsification.  Distinct from
cast W111 (returns value, keyword form legal, string type legal)
and assert_never W112 (one positional argument).

Honesty rules: foreign markers (assert_type imported from another
module, or ``other.assert_type``) are outside the denominator and
never counted safe; shadowed/unimported/star-imported/conditional/
parse shapes are unknown and block clean; unprovable second
arguments and starred shapes are ``dynamic_skipped``, not safe;
``no_sites`` is never clean; garbage input is ``bad_input`` and an
empty mapping is ``no_sources``.  Identities are line-move stable
and carry no raw source.  The ratchet is tighten-only and an
unknown scan cannot pass.  Test files are exempt and counted
unless ``include_tests``; exclusions are counted and unused ones
named.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "check_ratchet", "KINDS"]

KINDS = (
    "assert_type_arity",
    "assert_type_non_type",
    "assert_type_as_decorator",
    "assert_type_annotation",
    "assert_type_subscript",
    "assert_type_as_base",
    "assert_type_isinstance",
    "bare_assert_type",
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
        self.callable_markers = set()
        self.typing_names = set()
        self.module_aliases = {}
        self.classes = set()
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
                self.classes.add(node.name)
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
        self.callable_markers = {
            n for n in self.callable_markers
            if n not in self.classes and n not in self.functions
            and n not in self.params and n not in self.assignments}
        for name, state in list(self.markers.items()):
            if state != "trusted":
                continue
            if name in self.classes or name in self.functions \
                    or name in self.params \
                    or (name in self.assignments
                        and name not in self.alias_of):
                self.markers[name] = "unknown"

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
            if trusted and node.level == 0 and module in _TYPING_MODULES:
                self.typing_names.add(local)
            if a.name == "Callable" and trusted and node.level == 0 \
                    and module in _TYPING_MODULES | {"collections.abc"}:
                self.callable_markers.add(local)
            if a.name == "assert_type":
                if module in _TYPING_MODULES and node.level == 0:
                    self.markers[local] = "trusted" if trusted else "unknown"
                elif node.level == 0:
                    self.markers[local] = "foreign"

    def _marker_state(self, node):
        if isinstance(node, ast.Name):
            if node.id in self.alias_of:
                return "trusted"
            if node.id in self.markers:
                return self.markers[node.id]
            if node.id == "assert_type":
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == "assert_type":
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

    def _site(self, node, kinds, dynamic=False):
        self.denominator += 1
        for kind in kinds:
            self._violation(kind, node)
        if kinds:
            self.violation_sites += 1
        elif dynamic:
            self.dynamic_skipped += 1
            self.dynamic_sites += 1

    _BUILTIN_TYPES = {"int", "str", "float", "bool", "bytes", "bytearray",
                      "list", "dict", "set", "frozenset", "tuple", "object",
                      "type", "complex", "range", "slice", "memoryview"}

    def _type_state(self, node):
        """safe / non_type / dynamic for the second argument."""
        if isinstance(node, ast.Constant):
            return "safe" if node.value is None else "non_type"
        if isinstance(node, ast.Name):
            if self._marker_state(node) == "trusted":
                return "non_type"
            if node.id in self.classes or node.id in self.typing_names \
                    or node.id in self._BUILTIN_TYPES:
                return "safe"
            if node.id in self.functions:
                return "non_type"
            if node.id in self.assignments:
                bound = self.assignments[node.id]
                if isinstance(bound, (ast.Constant, ast.List, ast.Set,
                                      ast.Dict, ast.Tuple, ast.Lambda)):
                    return "non_type"
                return "dynamic"
            return "dynamic"
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return "non_type" if node.attr == "assert_type" else "safe"
            return "dynamic"
        if isinstance(node, ast.Subscript):
            if self._marker_state(node.value) == "trusted":
                return "non_type"
            return "safe" if isinstance(node.value, (ast.Name, ast.Attribute)) \
                else "dynamic"
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            states = {self._type_state(node.left), self._type_state(node.right)}
            if "non_type" in states:
                return "non_type"
            return "dynamic" if "dynamic" in states else "safe"
        if isinstance(node, (ast.List, ast.Set, ast.Dict, ast.Tuple,
                             ast.Lambda, ast.ListComp, ast.SetComp,
                             ast.DictComp, ast.GeneratorExp, ast.JoinedStr,
                             ast.BoolOp, ast.UnaryOp, ast.IfExp, ast.Await,
                             ast.Yield, ast.YieldFrom, ast.Compare,
                             ast.BinOp)):
            return "non_type"
        return "dynamic"

    def _judge_call(self, node):
        starred = any(isinstance(a, ast.Starred) for a in node.args) \
            or any(k.arg is None for k in node.keywords)
        if starred:
            self._site(node, [], dynamic=True)
        elif len(node.args) != 2 or node.keywords:
            self._site(node, ["assert_type_arity"])
        else:
            state = self._type_state(node.args[1])
            if state == "non_type":
                self._site(node, ["assert_type_non_type"])
            elif state == "dynamic":
                self._site(node, [], dynamic=True)
            else:
                self._site(node, [])
        if node.args:
            self._visit(node.args[0])
        for a in node.args[1:]:
            # second argument is a type expression: only nested
            # assert_type markers inside it are judged, as bare loads
            for sub in ast.walk(a):
                if sub is not a and self._marker_state(sub) == "trusted":
                    self._site(sub, ["bare_assert_type"])
        for k in node.keywords:
            self._visit(k.value)

    def _is_callable(self, node):
        if isinstance(node, ast.Name):
            return node.id in self.callable_markers
        return isinstance(node, ast.Attribute) \
            and node.attr == "Callable" \
            and isinstance(node.value, ast.Name) \
            and node.value.id in self.module_aliases

    def _judge_annotation(self, node, allow_exact=False):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                parsed = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                self._unknown("unparseable_annotation", node)
                return
            self._judge_annotation(parsed, allow_exact)
            return
        state = self._marker_state(node)
        if state == "trusted":
            self._site(node, ["assert_type_annotation"])
            return
        if state == "unknown":
            self._unknown("unknown_marker", node)
            return
        if state == "foreign":
            self.foreign += 1
            return
        if isinstance(node, ast.Subscript) \
                and self._marker_state(node.value) == "trusted":
            self._site(node, ["assert_type_subscript"])
            self._judge_annotation(node.slice)
            return
        if isinstance(node, ast.Subscript) \
                and self._is_callable(node.value):
            sl = node.slice
            if isinstance(sl, ast.Tuple) and len(sl.elts) == 2:
                self._judge_annotation(sl.elts[0])
                self._judge_annotation(sl.elts[1], allow_exact=True)
            else:
                self._judge_annotation(sl)
            return
        if isinstance(node, ast.Call) \
                and self._marker_state(node.func) == "trusted":
            self._site(node, ["assert_type_annotation"])
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._judge_annotation(child)

    def run(self):
        for stmt in self.tree.body:
            self._visit(stmt)
        return self

    def _visit_decorators(self, node):
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            state = self._marker_state(target)
            if state == "trusted":
                self._site(dec, ["assert_type_as_decorator"])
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
            self._judge_annotation(node.returns, allow_exact=True)
        for stmt in node.body:
            self._visit(stmt)

    def _contains_trusted(self, node):
        return any(self._marker_state(n) == "trusted"
                   for n in ast.walk(node))

    def _visit_class(self, node):
        self._visit_decorators(node)
        for base in node.bases:
            if self._contains_trusted(base):
                self._site(base, ["assert_type_as_base"])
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
                    self._site(t, ["assert_type_isinstance"])
                    hit = True
            if hit:
                self._visit(node.args[0])
                for extra in node.args[2:]:
                    self._visit(extra)
                return
        if isinstance(node, ast.Subscript) \
                and self._is_callable(node.value):
            self._judge_annotation(node)
            return
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "trusted":
                self._site(node, ["assert_type_subscript"])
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
                self._judge_call(node)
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
                self._site(node, ["bare_assert_type"])
                return
            if state == "unknown" and (
                    (isinstance(node, ast.Name) and node.id == "assert_type")
                    or isinstance(node, ast.Attribute)):
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        for child in ast.iter_child_nodes(node):
            self._visit(child)


def scan(sources, exclusions=(), include_tests=False):
    """Judge assert_type uses in ``sources`` (path -> text)."""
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
