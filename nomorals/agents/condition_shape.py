"""Condition-shape ratchet: provably dead or redundant conditions.

Pure stdlib over path->text, parse only. Finds conditions whose outcome
is fixed by their shape alone, or branches that can never be taken
because an identical pure condition already decided the chain:

- ``duplicate_branch_condition``  elif repeats an earlier pure test
- ``duplicate_bool_operand``      ``a and a`` / ``a or a`` (pure)
- ``contradictory_bool``          ``a and not a`` / ``a or not a`` (pure)
- ``constant_condition``          if/while/ternary test is a literal
  (``while True`` is the deliberate loop idiom: counted, never flagged)
- ``self_identity``               ``x is x`` / ``x is not x`` (bare name)
- ``literal_comparison``          ``1 == 1``, ``"a" != "b"`` foldable
- ``empty_membership``            ``x in []`` / ``x not in ()`` etc.

Deliberately NOT flagged: ``x == x`` / ``x != x`` (the NaN check),
``x <= x`` (also NaN-sensitive), impure duplicates (calls may change
state between evaluations), attribute self-identity (properties may
differ per access). Those are counted in the denominator, never guessed.

Unknowns (parse errors) block a clean verdict. No conditions at all is
``no_conditions``, never clean. Identity is stable across line moves.
Ratchet is tighten-only; a falling total with a new site is a regression.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "duplicate_branch_condition",
    "duplicate_bool_operand",
    "contradictory_bool",
    "constant_condition",
    "self_identity",
    "literal_comparison",
    "empty_membership",
)

_PURE = (ast.Name, ast.Constant, ast.Attribute, ast.Subscript, ast.Tuple,
         ast.List, ast.Set, ast.Dict, ast.UnaryOp, ast.BinOp, ast.BoolOp,
         ast.Compare, ast.IfExp, ast.Starred, ast.Slice, ast.Load,
         ast.USub, ast.UAdd, ast.Not, ast.Invert, ast.Add, ast.Sub,
         ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.BitOr,
         ast.BitAnd, ast.BitXor, ast.LShift, ast.RShift, ast.And, ast.Or,
         ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is,
         ast.IsNot, ast.In, ast.NotIn)


def _pure(node):
    return all(isinstance(n, _PURE) for n in ast.walk(node))


def _key(node):
    return ast.dump(node, annotate_fields=True, include_attributes=False)


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    base = parts[-1]
    return ("tests" in parts or base.startswith("test_")
            or base.endswith("_test.py") or base == "conftest.py")


class _Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.qual = []
        self.findings = []
        self.counts = {"conditions": 0, "comparisons": 0, "bool_ops": 0,
                       "safe": 0, "unknown": 0, "while_true_idiom": 0,
                       "nan_self_compare": 0, "impure_duplicate": 0}

    def _add(self, kind, node, detail):
        qual = ".".join(self.qual) or "<module>"
        ident = f"{self.path}:{qual}:{kind}:{_digest(_key(node))}"
        self.findings.append({"kind": kind, "path": self.path,
                              "qualname": qual, "line": node.lineno,
                              "identity": ident, "detail": detail})

    # -- scope tracking -------------------------------------------------
    def _scoped(self, node):
        self.qual.append(node.name)
        self.generic_visit(node)
        self.qual.pop()

    visit_FunctionDef = _scoped
    visit_AsyncFunctionDef = _scoped
    visit_ClassDef = _scoped

    # -- conditions -----------------------------------------------------
    def _check_constant(self, test, where):
        self.counts["conditions"] += 1
        if isinstance(test, ast.Constant):
            if where == "while" and test.value is True:
                self.counts["while_true_idiom"] += 1
                self.counts["safe"] += 1
                return
            self._add("constant_condition", test,
                      f"{where} test is literal {test.value!r}")
        elif isinstance(test, (ast.List, ast.Tuple, ast.Set, ast.Dict)) \
                and not getattr(test, "elts", getattr(test, "keys", [])):
            self._add("constant_condition", test,
                      f"{where} test is an empty literal")
        else:
            self.counts["safe"] += 1

    def visit_If(self, node):
        # Walk the if/elif chain once; generic_visit would revisit elifs.
        seen = {}
        cur = node
        while True:
            self._check_constant(cur.test, "if")
            k = _key(cur.test)
            if k in seen:
                if _pure(cur.test):
                    self._add("duplicate_branch_condition", cur.test,
                              "elif repeats an earlier pure condition; "
                              "branch is unreachable")
                else:
                    self.counts["impure_duplicate"] += 1
                    self.counts["unknown"] += 1
            else:
                seen[k] = cur
            self.visit(cur.test)
            for stmt in cur.body:
                self.visit(stmt)
            if len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If):
                cur = cur.orelse[0]
                continue
            for stmt in cur.orelse:
                self.visit(stmt)
            break

    def visit_While(self, node):
        self._check_constant(node.test, "while")
        self.generic_visit(node)

    def visit_IfExp(self, node):
        self._check_constant(node.test, "ternary")
        self.generic_visit(node)

    # -- bool operands --------------------------------------------------
    def visit_BoolOp(self, node):
        self.counts["bool_ops"] += 1
        seen = {}
        for value in node.values:
            neg = isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.Not)
            core = value.operand if neg else value
            k = _key(core)
            if k in seen:
                prev_neg = seen[k]
                if not _pure(core):
                    self.counts["impure_duplicate"] += 1
                    self.counts["unknown"] += 1
                elif prev_neg != neg:
                    self._add("contradictory_bool", node,
                              "operand and its negation in one bool op")
                else:
                    self._add("duplicate_bool_operand", node,
                              "identical pure operand repeated in bool op")
            else:
                seen[k] = neg
                self.counts["safe"] += 1
        self.generic_visit(node)

    # -- comparisons ----------------------------------------------------
    def visit_Compare(self, node):
        self.counts["comparisons"] += 1
        operands = [node.left] + list(node.comparators)
        for op, left, right in zip(node.ops, operands, operands[1:]):
            if isinstance(op, (ast.Is, ast.IsNot)) \
                    and isinstance(left, ast.Name) \
                    and isinstance(right, ast.Name) \
                    and left.id == right.id:
                self._add("self_identity", node,
                          f"{left.id} is{'' if isinstance(op, ast.Is) else ' not'} itself")
            elif isinstance(op, (ast.Eq, ast.NotEq, ast.LtE, ast.GtE)) \
                    and _key(left) == _key(right) \
                    and not isinstance(left, ast.Constant):
                # NaN-sensitive: deliberate check, counted never flagged.
                self.counts["nan_self_compare"] += 1
                self.counts["safe"] += 1
            elif isinstance(op, (ast.In, ast.NotIn)) \
                    and isinstance(right, (ast.List, ast.Tuple, ast.Set)) \
                    and not right.elts:
                self._add("empty_membership", node,
                          "membership test against an empty literal")
            elif isinstance(left, ast.Constant) \
                    and isinstance(right, ast.Constant) \
                    and isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE,
                                        ast.Gt, ast.GtE)):
                try:
                    foldable = _fold(op, left.value, right.value)
                except TypeError:
                    foldable = None
                if foldable is None:
                    self.counts["unknown"] += 1
                else:
                    self._add("literal_comparison", node,
                              f"literal comparison folds to {foldable}")
            else:
                self.counts["safe"] += 1
        self.generic_visit(node)


def _fold(op, a, b):
    if isinstance(op, ast.Eq):
        return a == b
    if isinstance(op, ast.NotEq):
        return a != b
    if isinstance(op, ast.Lt):
        return a < b
    if isinstance(op, ast.LtE):
        return a <= b
    if isinstance(op, ast.Gt):
        return a > b
    return a >= b


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [], "counts": {},
                "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "exclusions must be an iterable of identities"}
    excluded = set(exclusions)
    findings, counts = [], {"conditions": 0, "comparisons": 0,
                            "bool_ops": 0, "safe": 0, "unknown": 0,
                            "while_true_idiom": 0, "nan_self_compare": 0,
                            "impure_duplicate": 0, "exempt_tests": 0,
                            "excluded": 0, "files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            counts["unknown"] += 1
            continue
        scanner = _Scanner(path)
        scanner.visit(tree)
        for key, value in scanner.counts.items():
            counts[key] += value
        for finding in scanner.findings:
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for finding in findings:
        by_kind[finding["kind"]] = by_kind.get(finding["kind"], 0) + 1
    examined = counts["conditions"] + counts["comparisons"] + counts["bool_ops"]
    if counts["files"] == 0:
        status = "unknown"
    elif examined == 0 and counts["unknown"] == 0:
        status = "no_conditions"
    elif findings:
        status = "findings"
    elif counts["unknown"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings, "by_kind": by_kind,
            "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_conditions"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
