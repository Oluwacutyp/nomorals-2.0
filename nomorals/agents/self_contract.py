"""Self-contract ratchet (Workshop 110).

Pure stdlib, parse-only judge of same-source ``typing`` /
``typing_extensions`` ``Self`` uses.  It never imports or executes the
sources it scans: input is a mapping of path -> source text.

Scoped claim: no existing organ statically judges Self uses for an
annotation outside a class (module function/variable, function-local
outside a method), an annotation in a ``@staticmethod`` or in a
function nested inside a method, annotating the receiver itself
(``self: Self`` / ``cls: Self``), a ``Self`` return annotation on
``__init__``, ``Self[...]`` subscripting, the ``Self()`` call form,
subclassing it, isinstance/issubclass against it, or a bare value
load -- ratcheted by identity with well-shaped uses counted safe
(method parameter/return annotations including nested generics and
unions, class-attribute annotations, ``type[Self]`` receiver-adjacent
forms, ``__new__`` returns, alias/attribute markers, parsed string
annotations).  Subscript/call/base/isinstance forms raise TypeError
at runtime; the placement rules are the PEP 673 contract (the
staticmethod/nested-function/receiver/__init__ placements are named
modelling choices for second-seat falsification).

Honesty rules: foreign markers (Self imported from another module, or
``other.Self``) are outside the denominator and never counted safe;
shadowed/unimported/star-imported/conditional/parse shapes are
unknown and block clean; ``no_sites`` is never clean; garbage input
is ``bad_input`` and an empty mapping is ``no_sources``.  Identities
are line-move stable and carry no raw source.  The ratchet is
tighten-only and an unknown scan cannot pass.  Test files are exempt
and counted unless ``include_tests``; exclusions are counted and
unused ones named.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "check_ratchet", "KINDS"]

KINDS = (
    "self_outside_class",
    "self_in_staticmethod",
    "self_in_nested_function",
    "self_receiver_annotation",
    "self_init_return",
    "self_subscript",
    "self_call_form",
    "self_as_base",
    "self_isinstance",
    "bare_self",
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


def _ctx(scope="module", class_depth=0, func_depth=0, method_kind=None):
    return {"scope": scope, "class_depth": class_depth,
            "func_depth": func_depth, "method_kind": method_kind}


class _File:
    def __init__(self, path, text):
        self.path = path
        self.tree = ast.parse(text)
        self.markers = {}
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
            if a.name == "Self":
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
            if node.id == "Self":
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == "Self":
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

    def _site(self, node, kinds):
        self.denominator += 1
        for kind in kinds:
            self._violation(kind, node)
        if kinds:
            self.violation_sites += 1

    def _placement_kinds(self, ctx, receiver=False, init_return=False):
        if ctx["class_depth"] == 0:
            return ["self_outside_class"]
        if ctx["func_depth"] >= 2:
            return ["self_in_nested_function"]
        if ctx["method_kind"] == "static":
            return ["self_in_staticmethod"]
        if receiver:
            return ["self_receiver_annotation"]
        if init_return:
            return ["self_init_return"]
        return []

    def _judge_annotation(self, node, ctx, receiver_exact=False,
                          init_return=False):
        """Judge every marker occurrence inside an annotation."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                parsed = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                self._unknown("unparseable_annotation", node)
                return
            self._judge_annotation(parsed, ctx, receiver_exact, init_return)
            return
        state = self._marker_state(node)
        if state == "trusted":
            self._site(node, self._placement_kinds(
                ctx, receiver=receiver_exact, init_return=init_return))
            return
        if state == "unknown":
            self._unknown("unknown_marker", node)
            return
        if state == "foreign":
            self.foreign += 1
            return
        if isinstance(node, ast.Subscript) \
                and self._marker_state(node.value) == "trusted":
            self._site(node, ["self_subscript"])
            self._judge_annotation(node.slice, ctx)
            return
        if isinstance(node, ast.Call) \
                and self._marker_state(node.func) == "trusted":
            self._site(node, ["self_call_form"])
            for a in node.args:
                self._judge_annotation(a, ctx)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                # receiver/init flags apply only to the exact marker,
                # already handled above; nested forms are ordinary.
                self._judge_annotation(child, ctx)

    def run(self):
        for stmt in self.tree.body:
            self._visit(stmt, _ctx())
        return self

    def _visit_function(self, node, ctx):
        is_method = ctx["scope"] == "class"
        dec_names = []
        for dec in node.decorator_list:
            self._visit(dec, ctx)
            target = dec.func if isinstance(dec, ast.Call) else dec
            if isinstance(target, ast.Name):
                dec_names.append(target.id)
            elif isinstance(target, ast.Attribute):
                dec_names.append(target.attr)
        if is_method and "staticmethod" in dec_names:
            method_kind = "static"
        elif is_method and "classmethod" in dec_names:
            method_kind = "class"
        elif is_method:
            method_kind = "instance"
        else:
            method_kind = ctx["method_kind"] if ctx["class_depth"] else None
        fctx = _ctx(scope="function", class_depth=ctx["class_depth"],
                    func_depth=ctx["func_depth"] + 1,
                    method_kind=method_kind)
        positional = list(node.args.posonlyargs) + list(node.args.args)
        receiver = positional[0] if is_method and positional \
            and method_kind != "static" else None
        all_args = positional + list(node.args.kwonlyargs)
        if node.args.vararg:
            all_args.append(node.args.vararg)
        if node.args.kwarg:
            all_args.append(node.args.kwarg)
        for a in all_args:
            if a.annotation is not None:
                self._judge_annotation(a.annotation, fctx,
                                       receiver_exact=a is receiver)
        for default in list(node.args.defaults) + \
                [d for d in node.args.kw_defaults if d is not None]:
            self._visit(default, fctx)
        if node.returns is not None:
            self._judge_annotation(
                node.returns, fctx,
                init_return=is_method and node.name == "__init__")
        for stmt in node.body:
            self._visit(stmt, fctx)

    def _visit_class(self, node, ctx):
        for dec in node.decorator_list:
            self._visit(dec, ctx)
        for base in node.bases:
            if self._marker_state(base) == "trusted" or (
                    isinstance(base, ast.Subscript)
                    and self._marker_state(base.value) == "trusted"):
                self._site(base, ["self_as_base"])
            elif self._contains_trusted(base):
                self._site(base, ["self_as_base"])
            else:
                self._visit(base, ctx)
        for kw in node.keywords:
            self._visit(kw.value, ctx)
        cctx = _ctx(scope="class", class_depth=ctx["class_depth"] + 1,
                    func_depth=0, method_kind=None)
        for stmt in node.body:
            self._visit(stmt, cctx)

    def _contains_trusted(self, node):
        return any(self._marker_state(n) == "trusted"
                   for n in ast.walk(node))

    def _visit(self, node, ctx):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._visit_function(node, ctx)
            return
        if isinstance(node, ast.ClassDef):
            self._visit_class(node, ctx)
            return
        if isinstance(node, ast.AnnAssign):
            self._judge_annotation(node.annotation, ctx)
            if not isinstance(node.target, ast.Name):
                self._visit(node.target, ctx)
            if node.value is not None:
                self._visit(node.value, ctx)
            return
        if isinstance(node, ast.Lambda):
            lctx = _ctx(scope="function", class_depth=ctx["class_depth"],
                        func_depth=ctx["func_depth"] + 1,
                        method_kind=ctx["method_kind"])
            for default in list(node.args.defaults) + \
                    [d for d in node.args.kw_defaults if d is not None]:
                self._visit(default, ctx)
            self._visit(node.body, lctx)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("isinstance", "issubclass") \
                and len(node.args) >= 2:
            targets = node.args[1].elts \
                if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
            hit = False
            for t in targets:
                if self._marker_state(t) == "trusted":
                    self._site(t, ["self_isinstance"])
                    hit = True
            if hit:
                self._visit(node.args[0], ctx)
                for extra in node.args[2:]:
                    self._visit(extra, ctx)
                return
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "trusted":
                self._site(node, ["self_subscript"])
                self._visit(node.slice, ctx)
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
                self._site(node, ["self_call_form"])
                for a in node.args:
                    self._visit(a, ctx)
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
                self._site(node, ["bare_self"])
                return
            if state == "unknown" and (
                    (isinstance(node, ast.Name) and node.id == "Self")
                    or isinstance(node, ast.Attribute)):
                self._unknown("unknown_marker", node)
                return
            if state == "foreign":
                self.foreign += 1
                return
        for child in ast.iter_child_nodes(node):
            self._visit(child, ctx)


def scan(sources, exclusions=(), include_tests=False):
    """Judge Self uses in ``sources`` (path -> text)."""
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
