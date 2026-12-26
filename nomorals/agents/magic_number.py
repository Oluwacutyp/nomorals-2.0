"""Magic-number ratchet: unnamed thresholds in comparisons.

Pure stdlib over path->text, parse only. Nothing in the tree
judges numeric literals used as thresholds (ruff select
E/F/W/I/B/UP/SIM carries no PLR magic-value family;
error_scan E101-E106, audit_repo INSECURE_RULES, audit
patterns and the auditor judge other shapes; the
condition-shape organ judges duplicate/constant tests, the
float-money organ judges float money, the bool-trap organ
judges boolean parameters):

- ``magic_comparison``  a comparison (``==``/``!=``/``<``/
  ``<=``/``>``/``>=``, each pair of a chain judged) between
  a non-literal expression and a provable numeric constant
  whose value is not -1, 0 or 1: ``retries > 3``,
  ``status == 200``, ``ratio < 0.5``, ``age >= 18``,
  ``elapsed > 60 * 60`` (folded literal arithmetic counts;
  the threshold is still unnamed). The named counterpart,
  comparison against an ``UPPER_CASE`` name or attribute
  (``retries > MAX_RETRIES``, ``status == HTTP_OK``), is
  the safe shape, counted beside it; -1/0/1 comparisons
  (emptiness, parity, sign, first/last) are safe too.
- ``magic_membership``  ``x in (200, 201, 204)`` /
  ``x not in {400, 404}``: a membership test against a
  literal tuple/list/set/frozenset collection carrying a
  numeric member outside -1/0/1. A collection of only
  allowed values or named constants is safe; a named
  collection (``x in OK_STATUSES``) is safe; a computed
  collection is ``dynamic_skipped``, never guessed safe.

Recognised sites (the denominator, named as such): every
comparison pair with a provable numeric-constant side or
an UPPER_CASE named side, and every membership pair.
Literal-vs-literal comparisons are not sites (the
condition-shape organ owns foldable literal tests);
tuple/version comparisons, modulo divisors, bit masks,
slice bounds, defaults and call arguments are residuals,
not judged here. Unknown counted, never guessed: complex
literals in a comparison, constant expressions that cannot
be folded safely (division by zero, oversized powers),
parse errors; unknowns block clean. ``no_sites`` is never
clean; garbage is ``bad_input``, empty is ``no_sources``.
Identity is line-move stable, duplicates distinct, detail
carries operator and value only, no raw source. The
ratchet is tighten-only: any identity outside the baseline
is a regression even when the total falls, and an unknown
scan cannot pass. Test files are exempt only on opt-in
and counted; exclusions are counted and unused ones named.
Deliberate thresholds (HTTP codes, ports, ages) are
baselined by identity, not blessed by this organ.
"""

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = ("magic_comparison", "magic_membership")

_ALLOWED = (-1, 0, 1)
_OPS = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<",
        ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
        ast.In: "in", ast.NotIn: "not in"}
_MAX_ABS = 10 ** 18


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _is_named(node):
    """UPPER_CASE name or attribute: a named threshold."""
    if isinstance(node, ast.Name):
        name = node.id
    elif isinstance(node, ast.Attribute):
        name = node.attr
    else:
        return False
    return len(name) > 1 and name.upper() == name \
        and any(c.isalpha() for c in name)


def _const_number(node):
    """Provable numeric constant value, or None.

    Returns ("ok", value), ("unknown", reason) for a
    constant-shaped expression that cannot be folded
    safely, or None when not constant-shaped. Booleans are
    not numbers here; complex is unknown, never guessed.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return None
        if isinstance(node.value, (int, float)):
            return ("ok", node.value)
        if isinstance(node.value, complex):
            return ("unknown", "complex")
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.USub, ast.UAdd)):
        inner = _const_number(node.operand)
        if inner is None or inner[0] != "ok":
            return inner
        return ("ok", -inner[1] if isinstance(
            node.op, ast.USub) else inner[1])
    if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div,
                      ast.FloorDiv, ast.Mod, ast.Pow)):
        left = _const_number(node.left)
        right = _const_number(node.right)
        if left is None or right is None:
            return None
        if left[0] != "ok":
            return left
        if right[0] != "ok":
            return right
        a, b = left[1], right[1]
        try:
            if isinstance(node.op, ast.Add):
                value = a + b
            elif isinstance(node.op, ast.Sub):
                value = a - b
            elif isinstance(node.op, ast.Mult):
                value = a * b
            elif isinstance(node.op, ast.Div):
                value = a / b
            elif isinstance(node.op, ast.FloorDiv):
                value = a // b
            elif isinstance(node.op, ast.Mod):
                value = a % b
            else:
                if abs(b) > 64 or abs(a) > 10 ** 6:
                    return ("unknown", "oversized_power")
                value = a ** b
        except (ZeroDivisionError, OverflowError):
            return ("unknown", "unfoldable")
        if isinstance(value, complex) or abs(value) > _MAX_ABS:
            return ("unknown", "oversized")
        return ("ok", value)
    return None


def _is_magic(value):
    return value not in _ALLOWED


def _value_token(value):
    if isinstance(value, float) and value == int(value) \
            and abs(value) < _MAX_ABS:
        return repr(value)
    return repr(value)


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self._seen = {}

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._walk(tree, "<module>")
        return self

    def _add(self, kind, qual, detail):
        key = (qual, kind, detail)
        index = self._seen.get(key, 0)
        self._seen[key] = index + 1
        identity = _digest(
            f"{self.path}|{qual}|{kind}|{detail}|{index}")
        self.findings.append({
            "identity": identity, "kind": kind,
            "path": self.path, "qualname": qual,
            "detail": detail})

    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef)):
                inner = child.name if qual == "<module>" \
                    else f"{qual}.{child.name}"
                for deco in child.decorator_list:
                    self._walk_expr(deco, qual)
                self._walk(child, inner)
            elif isinstance(child, ast.ClassDef):
                inner = child.name if qual == "<module>" \
                    else f"{qual}.{child.name}"
                for deco in child.decorator_list:
                    self._walk_expr(deco, qual)
                self._walk(child, inner)
            elif isinstance(child, ast.Compare):
                self._judge_compare(child, qual)
                # operands may hold nested comparisons
                self._walk_expr(child.left, qual)
                for comp in child.comparators:
                    self._walk_expr(comp, qual)
            else:
                self._walk(child, qual)

    def _walk_expr(self, node, qual):
        if isinstance(node, ast.Compare):
            self._judge_compare(node, qual)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Compare):
                self._judge_compare(child, qual)
                self._walk_expr(child.left, qual)
                for comp in child.comparators:
                    self._walk_expr(comp, qual)
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef,
                                    ast.ClassDef)):
                self._walk(node, qual)
                return
            else:
                self._walk_expr(child, qual)

    def _judge_compare(self, node, qual):
        operands = [node.left] + list(node.comparators)
        for op, left, right in zip(node.ops, operands,
                                   operands[1:]):
            if isinstance(op, (ast.In, ast.NotIn)):
                self._judge_membership(op, left, right, qual)
            elif type(op) in _OPS:
                self._judge_pair(op, left, right, qual)
            # Is/IsNot identity tests are not threshold sites

    def _judge_pair(self, op, left, right, qual):
        lc = _const_number(left)
        rc = _const_number(right)
        for const, other in ((lc, right), (rc, left)):
            if const is not None and const[0] == "unknown":
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
                return
        if lc is not None and rc is not None:
            return  # literal-vs-literal: condition-shape owns
        const = lc if lc is not None else rc
        if const is not None:
            self.counts["sites"] += 1
            value = const[1]
            if _is_magic(value):
                self._add("magic_comparison", qual,
                          f"{_OPS[type(op)]}:"
                          f"{_value_token(value)}")
            else:
                self.counts["safe"] += 1
            return
        if _is_named(left) or _is_named(right):
            self.counts["sites"] += 1
            self.counts["safe"] += 1

    def _judge_membership(self, op, left, right, qual):
        self.counts["sites"] += 1
        members = None
        if isinstance(right, (ast.Tuple, ast.List, ast.Set)):
            members = list(right.elts)
        elif isinstance(right, ast.Call) and isinstance(
                right.func, ast.Name) \
                and right.func.id in ("frozenset", "set",
                                      "tuple", "list") \
                and len(right.args) == 1 \
                and not right.keywords \
                and isinstance(right.args[0],
                               (ast.Tuple, ast.List, ast.Set)):
            members = list(right.args[0].elts)
        if members is None:
            if _is_named(right):
                self.counts["safe"] += 1
            else:
                self.counts["dynamic_skipped"] += 1
            return
        magic = []
        unknown = False
        for member in members:
            const = _const_number(member)
            if const is not None and const[0] == "unknown":
                unknown = True
            elif const is not None and _is_magic(const[1]):
                magic.append(_value_token(const[1]))
        if magic:
            self._add("magic_membership", qual,
                      f"{_OPS[type(op)]}:"
                      f"{','.join(sorted(set(magic)))}")
        elif unknown:
            self.counts["unknown"] += 1
        else:
            self.counts["safe"] += 1


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never
    bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [],
                "counts": {}, "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "exclusions must be an iterable of "
                          "identities"}
    excluded = set(exclusions)
    findings = []
    counts = {"sites": 0, "safe": 0, "unknown": 0,
              "dynamic_skipped": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        scanner = _Scanner(path, sources[path]).run()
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
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["sites"] == 0 and counts["unknown"] == 0:
        status = "no_sites"
    elif findings:
        status = "findings"
    elif counts["unknown"] or (
            counts["dynamic_skipped"] and not counts["safe"]):
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded -
                                        used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a
    regression, even when the total falls. Unknown scans
    cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input",
                                "no_sources", "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok",
            "new": new, "stale": stale, "live": len(live),
            "baseline": len(base)}
