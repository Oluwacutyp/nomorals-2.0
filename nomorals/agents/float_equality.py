"""Float-equality ratchet (Workshop 54, pure slice).

Statically finds equality/membership comparisons against provably-float
values -- float literals, ``float(...)`` calls, division/math results,
float-annotated or float-bound names, NaN -- where exact ``==`` is almost
never the intended semantics, and ratchets those sites by identity.

Counted safe, never flagged: ``math.isclose``/``approx`` calls,
``abs(a - b) < eps`` tolerance shapes, ordering comparisons, ``== 0.0``
zero checks, ``== inf`` sentinel checks, ``x != x`` NaN checks, and
comparisons against int/str/None/bool/Decimal/Fraction literals.
Unknown, counted and never guessed: name==name with no float provenance,
shadowed ``float``/``math`` names, unproven receivers.  Parse only.
"""
from __future__ import annotations

import ast
import math as _math
from collections import Counter

KINDS = (
    "float_literal_equality", "float_call_equality", "computed_float_equality",
    "annotated_float_equality", "bound_float_equality", "nan_equality",
    "float_membership",
)
_MATH_FUNCS = {"sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
               "exp", "log", "log2", "log10", "hypot", "floor", "ceil",
               "fabs", "fmod", "pow", "degrees", "radians", "sinh", "cosh",
               "tanh", "gamma", "lgamma", "erf", "dist"}
_SAFE_CALLS = {"isclose", "approx", "Decimal", "Fraction"}


def _is_test(path):
    base = path.rsplit("/", 1)[-1]
    return base.startswith("test_") or base.endswith("_test.py") or "/tests/" in path


class _Scope:
    def __init__(self, qual):
        self.qual = qual
        self.float_names = {}   # name -> kind provenance
        self.shadowed = set()
        self.math_aliases = set()
        self.math_funcs = set()
        self.safe_funcs = set()


class _Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.findings = []
        self.comparisons = 0
        self.safe = 0
        self.unknown = 0
        self.scopes = [_Scope("<module>")]

    # -- provenance helpers -------------------------------------------------
    def _lookup(self, name):
        for s in reversed(self.scopes):
            if name in s.shadowed:
                return "shadowed"
            if name in s.float_names:
                return s.float_names[name]
        return None

    def _shadowed(self, name):
        return any(name in s.shadowed for s in self.scopes)

    def _classify(self, node):
        """Return (state, kind): state in float/safe/unknown/nan/zero/inf."""
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, bool) or v is None or isinstance(v, (int, str, bytes)):
                return ("safe", None)
            if isinstance(v, float):
                if _math.isnan(v):
                    return ("nan", "nan_equality")
                if _math.isinf(v):
                    return ("inf", None)
                if v == 0.0:
                    return ("zero", None)
                return ("float", "float_literal_equality")
            return ("unknown", None)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return self._classify(node.operand)
        if isinstance(node, ast.Name):
            if node.id in ("inf", "nan") and self._from_math(node.id):
                return ("inf", None) if node.id == "inf" else ("nan", "nan_equality")
            prov = self._lookup(node.id)
            if prov == "shadowed":
                return ("unknown", None)
            if prov:
                return ("float", prov)
            return ("unknown", None)
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                if f.id == "float" and not self._shadowed("float"):
                    if node.args and isinstance(node.args[0], ast.Constant) \
                            and isinstance(node.args[0].value, str):
                        s = node.args[0].value.strip().lower()
                        if s in ("nan", "+nan", "-nan"):
                            return ("nan", "nan_equality")
                        if s in ("inf", "+inf", "-inf", "infinity"):
                            return ("inf", None)
                    return ("float", "float_call_equality")
                if f.id in _SAFE_CALLS or f.id in self.scopes[-1].safe_funcs:
                    return ("safe", None)
                if f.id in self.scopes[-1].math_funcs and not self._shadowed(f.id):
                    return ("float", "computed_float_equality")
                if f.id in ("int", "str", "bool", "len", "round") \
                        and not self._shadowed(f.id):
                    return ("safe", None) if f.id != "round" else ("unknown", None)
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                if f.value.id in self.scopes[-1].math_aliases \
                        and not self._shadowed(f.value.id):
                    if f.attr == "isclose":
                        return ("safe", None)
                    if f.attr in _MATH_FUNCS:
                        return ("float", "computed_float_equality")
            return ("unknown", None)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                ls, _ = self._classify(node.left)
                rs, _ = self._classify(node.right)
                if "safe" in (ls, rs) or "float" in (ls, rs) or ls == rs == "unknown":
                    # a/b is float in py3 unless both operands are Decimal-like;
                    # Decimal/Fraction classify safe via call, names unknown.
                    if ls == "safe" and isinstance(node.left, ast.Call):
                        return ("unknown", None)
                    return ("float", "computed_float_equality")
                return ("unknown", None)
            if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Mod, ast.Pow)):
                for side in (node.left, node.right):
                    st, _ = self._classify(side)
                    if st == "float":
                        return ("float", "computed_float_equality")
                    if st == "nan":
                        return ("nan", "nan_equality")
                return ("unknown", None)
            return ("unknown", None)
        if isinstance(node, ast.Attribute):
            if node.attr in ("inf", "nan") and isinstance(node.value, ast.Name) \
                    and node.value.id in self.scopes[-1].math_aliases:
                return ("inf", None) if node.attr == "inf" else ("nan", "nan_equality")
            return ("unknown", None)
        return ("unknown", None)

    def _from_math(self, name):
        return any(name in s.math_funcs or name in ("inf", "nan")
                   and getattr(s, "math_consts", None) and name in s.math_consts
                   for s in self.scopes)

    def _add(self, kind, node, detail):
        qual = self.scopes[-1].qual
        ident = f"{self.path}:{qual}:{kind}:{detail}"
        self.findings.append({"identity": ident, "kind": kind, "path": self.path,
                              "line": getattr(node, "lineno", 0), "detail": detail})

    # -- comparisons --------------------------------------------------------
    def visit_Compare(self, node):
        operands = [node.left] + list(node.comparators)
        for op, left, right in zip(node.ops, operands, operands[1:]):
            self.comparisons += 1
            if isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                self.safe += 1
                continue
            if isinstance(op, (ast.Is, ast.IsNot)):
                self.safe += 1
                continue
            if isinstance(op, (ast.In, ast.NotIn)):
                self._membership(node, left, right)
                continue
            # Eq / NotEq
            if isinstance(left, ast.Name) and isinstance(right, ast.Name) \
                    and left.id == right.id and isinstance(op, ast.NotEq):
                self.safe += 1  # x != x NaN check
                continue
            ls, lk = self._classify(left)
            rs, rk = self._classify(right)
            states = {ls, rs}
            if "nan" in states:
                self._add("nan_equality", node, ast.dump(node)[:60])
            elif "float" in states:
                kind = lk if ls == "float" else rk
                # literal vs literal folds exactly; still a smell only if
                # one side is not a literal
                if ls == rs == "float" and lk == rk == "float_literal_equality":
                    self.safe += 1
                else:
                    self._add(kind, node, ast.dump(node)[:60])
            elif states <= {"safe", "zero", "inf"}:
                self.safe += 1
            elif "zero" in states or "inf" in states:
                self.safe += 1  # zero/inf sentinel check against unknown
            elif "safe" in states and "unknown" in states:
                # e.g. name == 1 / name == "x": provenance unknown, but the
                # literal side proves intended type is not float-literal
                self.safe += 1
            else:
                self.unknown += 1
        self.generic_visit(node)

    def _membership(self, node, left, right):
        if isinstance(right, (ast.List, ast.Tuple, ast.Set)):
            kinds = [self._classify(e) for e in right.elts]
            if any(st == "float" for st, _ in kinds):
                self._add("float_membership", node, ast.dump(node)[:60])
            elif any(st == "nan" for st, _ in kinds):
                self._add("nan_equality", node, ast.dump(node)[:60])
            elif kinds and all(st in ("safe", "zero", "inf") for st, _ in kinds):
                self.safe += 1
            else:
                self.unknown += 1
        elif isinstance(right, ast.Dict):
            kinds = [self._classify(k) for k in right.keys if k is not None]
            if any(st == "float" for st, _ in kinds):
                self._add("float_membership", node, ast.dump(node)[:60])
            else:
                self.unknown += 1
        else:
            st, _ = self._classify(left)
            if st == "float":
                self.unknown += 1  # container provenance unproven
            else:
                self.unknown += 1

    # -- scope / bindings ---------------------------------------------------
    def _bind(self, name, value_node, annotation=None):
        scope = self.scopes[-1]
        if name in ("float", "math"):
            scope.shadowed.add(name)
            scope.float_names.pop(name, None)
            return
        if annotation is not None and isinstance(annotation, ast.Name) \
                and annotation.id == "float" and not self._shadowed("float"):
            scope.float_names[name] = "annotated_float_equality"
            return
        if value_node is not None:
            st, _ = self._classify(value_node)
            if st == "float":
                scope.float_names[name] = "bound_float_equality"
                return
        scope.float_names.pop(name, None)

    def visit_Import(self, node):
        for a in node.names:
            if a.name == "math":
                self.scopes[-1].math_aliases.add(a.asname or "math")
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.module == "math":
            for a in node.names:
                name = a.asname or a.name
                if a.name in ("inf", "nan"):
                    s = self.scopes[-1]
                    if not hasattr(s, "math_consts"):
                        s.math_consts = set()
                    s.math_consts.add(name)
                elif a.name == "isclose":
                    self.scopes[-1].safe_funcs.add(name)
                else:
                    self.scopes[-1].math_funcs.add(name)
        self.generic_visit(node)

    def _function(self, node):
        parent = self.scopes[-1].qual
        qual = node.name if parent == "<module>" else f"{parent}.{node.name}"
        scope = _Scope(qual)
        scope.math_aliases = set(self.scopes[-1].math_aliases)
        scope.math_funcs = set(self.scopes[-1].math_funcs)
        scope.safe_funcs = set(self.scopes[-1].safe_funcs)
        if hasattr(self.scopes[-1], "math_consts"):
            scope.math_consts = set(self.scopes[-1].math_consts)
        self.scopes.append(scope)
        args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        if node.args.vararg:
            args.append(node.args.vararg)
        if node.args.kwarg:
            args.append(node.args.kwarg)
        for a in args:
            if a.arg in ("float", "math"):
                scope.shadowed.add(a.arg)
            elif a.annotation is not None:
                self._bind(a.arg, None, a.annotation)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_Lambda(self, node):
        scope = _Scope(self.scopes[-1].qual + ".<lambda>")
        scope.math_aliases = set(self.scopes[-1].math_aliases)
        scope.math_funcs = set(self.scopes[-1].math_funcs)
        scope.safe_funcs = set(self.scopes[-1].safe_funcs)
        self.scopes.append(scope)
        self.visit(node.body)
        self.scopes.pop()

    def visit_ClassDef(self, node):
        parent = self.scopes[-1].qual
        qual = node.name if parent == "<module>" else f"{parent}.{node.name}"
        scope = _Scope(qual)
        scope.math_aliases = set(self.scopes[-1].math_aliases)
        scope.math_funcs = set(self.scopes[-1].math_funcs)
        scope.safe_funcs = set(self.scopes[-1].safe_funcs)
        self.scopes.append(scope)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    def visit_Assign(self, node):
        self.visit(node.value)
        for t in node.targets:
            for n in ast.walk(t):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                    self._bind(n.id, node.value)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit(node.value)
        if isinstance(node.target, ast.Name):
            self._bind(node.target.id, node.value, node.annotation)

    def visit_AugAssign(self, node):
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            st, _ = self._classify(node.value)
            if st == "float" or isinstance(node.op, ast.Div):
                self.scopes[-1].float_names[node.target.id] = "bound_float_equality"


def scan_sources(sources, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "counts": {}}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "counts": {}}
    findings, comparisons, safe, unknown, exempt, parse_errors = [], 0, 0, 0, 0, 0
    for path in sorted(sources):
        if exempt_tests and _is_test(path):
            exempt += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_errors += 1
            unknown += 1
            continue
        sc = _Scanner(path)
        sc.visit(tree)
        findings += sc.findings
        comparisons += sc.comparisons
        safe += sc.safe
        unknown += sc.unknown
    # stable identity, occurrence suffix for duplicates
    seen = Counter()
    for f in findings:
        seen[f["identity"]] += 1
        if seen[f["identity"]] > 1:
            f["identity"] = f"{f['identity']}#{seen[f['identity']]}"
    excl = set(exclusions or ())
    kept = [f for f in findings if f["identity"] not in excl]
    unused = sorted(excl - {f["identity"] for f in findings})
    counts = {"comparisons": comparisons, "safe": safe, "unknown": unknown,
              "findings": len(kept), "exempt_files": exempt,
              "parse_errors": parse_errors, "excluded": len(findings) - len(kept),
              "unused_exclusions": unused,
              "by_kind": dict(Counter(f["kind"] for f in kept))}
    if comparisons == 0 and not kept:
        verdict = "no_comparisons"
    elif kept:
        verdict = "findings"
    elif unknown or exempt or parse_errors:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": kept, "counts": counts}


def compare_ratchet(baseline, scan):
    if not isinstance(baseline, (list, tuple, set)) or not all(
            isinstance(b, str) for b in baseline) or not isinstance(scan, dict) \
            or "findings" not in scan:
        return {"verdict": "bad_input", "new": [], "stale": []}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources", "no_comparisons"):
        return {"verdict": "unknown", "new": [], "stale": []}
    current = {f["identity"] for f in scan["findings"]}
    base = set(baseline)
    new = sorted(current - base)
    stale = sorted(base - current)
    return {"verdict": "regression" if new else "pass", "new": new, "stale": stale}
