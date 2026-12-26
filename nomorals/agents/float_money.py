"""Float-money ratchet (workshop 28).

Devon's money organs speak integer minor units (``amount_kobo: int``);
binary float cannot represent 0.1 exactly, so a float that reaches an
amount/price/balance silently drifts by fractions of a kobo and sums
disagree with the ledger.  This pure organ statically finds float
entering a money context -- assignment, annotation, keyword argument,
return, ``float()`` conversion of a money expression, ``round(money, 2)``
banker's rounding, and int division assigned to money -- and ratchets
sites by identity so a new site regresses even when the total falls.
Non-money floats are counted and classified, never flagged; Decimal and
integer minor units in money contexts are counted safe.  No wiring.
"""
from __future__ import annotations

import ast
import fnmatch
import re
from datetime import date

MONEY_TOKENS = {
    "amount", "price", "balance", "cost", "fee", "fees", "payment",
    "charge", "kobo", "naira", "dollar", "dollars", "cent", "cents",
    "money", "salary", "wage", "rent", "bill", "budget", "spend",
    "spending", "expense", "income", "revenue", "profit", "loss",
    "refund", "deposit", "withdrawal", "fare", "total_cost",
    "subtotal", "tax", "discount", "payout", "invoice", "wallet",
    "ledger", "principal", "interest", "premium", "tuition",
}
MONEY_PATH_PARTS = (
    "finance", "commerce", "trading", "money", "currency", "payment",
    "billing", "wallet", "ledger", "budget", "invoice", "checkout",
)
_STALE_DAYS = 90


def _is_test(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    base = p.rsplit("/", 1)[-1]
    return p.startswith("tests/") or "/tests/" in p or base.startswith("test_") or base.endswith("_test.py")


def _money_name(name: str) -> bool:
    low = name.lower()
    if low in MONEY_TOKENS:
        return True
    parts = set(re.split(r"[^a-z]+", low)) - {""}
    return bool(parts & MONEY_TOKENS)


def _money_path(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    return any(part in p for part in MONEY_PATH_PARTS)


def _target_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) \
            and isinstance(node.slice.value, str):
        return node.slice.value
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:
        return _target_name(node.elts[0])
    return None


def _expr_money(node) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and _money_name(sub.id):
            return True
        if isinstance(sub, ast.Attribute) and _money_name(sub.attr):
            return True
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and _money_name(sub.value):
            return True
    return False


def _float_sources(node, shadowed: bool):
    """Named float-introducing shapes inside an expression."""
    found = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, float):
            found.append("float_literal")
        elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                and sub.func.id == "float" and not shadowed:
            found.append("float_call")
        elif isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Div):
            found.append("true_division")
    return sorted(set(found))


def _is_decimal_call(node) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == "Decimal")
        or (isinstance(node.func, ast.Attribute) and node.func.attr == "Decimal"))


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, include_tests):
        self.path = path
        self.money_path = _money_path(path)
        self.sites = []
        self.counts = {"non_money_float": 0, "safe_money": 0, "shadowed_float": 0,
                       "money_contexts": 0, "unknown": 0}
        self.qual = []
        self.func_money = []
        self.shadow_stack = []
        self._ordinals = {}

    def _shadowed(self):
        return any(self.shadow_stack)

    def _add(self, kind, context, detail, line):
        qual = ".".join(self.qual) or "<module>"
        key = (qual, kind, context)
        self._ordinals[key] = self._ordinals.get(key, 0) + 1
        self.sites.append({
            "id": f"{self.path}:{qual}:{kind}:{context}#{self._ordinals[key]}",
            "path": self.path, "qualname": qual, "kind": kind,
            "context": context, "detail": detail, "line": line,
        })

    def _visit_func(self, node):
        args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        if node.args.vararg: args.append(node.args.vararg)
        if node.args.kwarg: args.append(node.args.kwarg)
        shadowed = any(a.arg == "float" for a in args)
        # money-named parameter annotated float
        for a in args:
            if a.annotation is not None and _money_name(a.arg):
                self.counts["money_contexts"] += 1
                if isinstance(a.annotation, ast.Name) and a.annotation.id == "float":
                    self._add("float_money_annotation", a.arg, "parameter annotated float", node.lineno)
                else:
                    self.counts["safe_money"] += 1
        self.qual.append(node.name)
        self.func_money.append(_money_name(node.name) or self.money_path)
        self.shadow_stack.append(shadowed)
        for stmt in node.body:
            self.visit(stmt)
        self.shadow_stack.pop(); self.func_money.pop(); self.qual.pop()

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def visit_ClassDef(self, node):
        self.qual.append(node.name)
        for stmt in node.body:
            self.visit(stmt)
        self.qual.pop()

    def _check_value(self, context, value, line, kind="float_money_assignment"):
        self.counts["money_contexts"] += 1
        if _is_decimal_call(value):
            self.counts["safe_money"] += 1
            return
        sources = _float_sources(value, self._shadowed())
        if sources:
            self._add(kind, context, ",".join(sources), line)
        elif isinstance(value, ast.Constant) and isinstance(value.value, int) \
                and not isinstance(value.value, bool):
            self.counts["safe_money"] += 1

    def visit_Assign(self, node):
        money = False
        for t in node.targets:
            name = _target_name(t)
            if name and _money_name(name):
                self._check_value(name, node.value, node.lineno)
                money = True
                break
        self._in_money_assign = money
        self.generic_visit(node)
        self._in_money_assign = False

    def visit_AnnAssign(self, node):
        name = _target_name(node.target)
        if name and _money_name(name):
            self.counts["money_contexts"] += 1
            if isinstance(node.annotation, ast.Name) and node.annotation.id == "float":
                self._add("float_money_annotation", name, "annotated float", node.lineno)
            elif node.value is not None:
                self._check_value(name, node.value, node.lineno)
            else:
                self.counts["safe_money"] += 1
            self._in_money_assign = True
            self.generic_visit(node)
            self._in_money_assign = False
            return
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        name = _target_name(node.target)
        if name and _money_name(name):
            self._check_value(name, node.value, node.lineno)
            self._in_money_assign = True
            self.generic_visit(node)
            self._in_money_assign = False
            return
        self.generic_visit(node)

    def visit_Return(self, node):
        if node.value is not None and self.func_money and self.func_money[-1]:
            self._check_value(self.qual[-1] if self.qual else "<module>",
                              node.value, node.lineno, kind="float_money_return")
            self._in_money_assign = True
            self.generic_visit(node)
            self._in_money_assign = False
            return
        self.generic_visit(node)

    def visit_Call(self, node):
        fname = node.func.id if isinstance(node.func, ast.Name) else \
            node.func.attr if isinstance(node.func, ast.Attribute) else None
        if fname == "float":
            if self._shadowed():
                self.counts["shadowed_float"] += 1
            elif node.args and _expr_money(node.args[0]):
                ctx = _target_name(node.args[0]) or "money_expr"
                # assignment visitor already names float_call there; only
                # flag standalone conversions to avoid double-counting.
                if not getattr(self, "_in_money_assign", False):
                    self.counts["money_contexts"] += 1
                    self._add("float_money_conversion", ctx,
                              "float() conversion of money expression", node.lineno)
            elif not (self.func_money and self.func_money[-1]):
                self.counts["non_money_float"] += 1
        if fname == "round" and node.args and (_expr_money(node.args[0])
                or (self.func_money and self.func_money[-1])):
            if len(node.args) > 1:
                self.counts["money_contexts"] += 1
                self._add("money_round_float", _target_name(node.args[0]) or "money_expr",
                          "round(money, ndigits) returns float, banker's rounding", node.lineno)
        for kw in node.keywords:
            if kw.arg is None:
                if fname and _money_name(fname):
                    self.counts["unknown"] += 1
                continue
            if _money_name(kw.arg):
                self._check_value(kw.arg, kw.value, node.lineno,
                                  kind="float_money_argument")
                self._in_money_assign = True
        self.generic_visit(node)
        self._in_money_assign = False

    def visit_Constant(self, node):
        if isinstance(node.value, float) and not (self.func_money and self.func_money[-1]):
            pass  # classified via assignment/call contexts; bare literals not sites


def scan_float_money(sources, exclusions=(), include_tests=False):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be a path->text mapping"}
    if not isinstance(exclusions, (list, tuple)) or not all(isinstance(e, str) for e in exclusions):
        return {"verdict": "bad_input", "detail": "exclusions must be a list of path patterns"}
    if not sources:
        return {"verdict": "no_sources", "sites": [], "detail": "empty source mapping never passes"}
    sites, counts = [], {"non_money_float": 0, "safe_money": 0, "shadowed_float": 0,
                         "money_contexts": 0, "unknown": 0}
    excluded, test_exempt, parse_errors, used_exclusions = [], [], [], set()
    scanned = 0
    for path in sorted(sources):
        matched = [e for e in exclusions if fnmatch.fnmatch(path, e)]
        if matched:
            excluded.append(path); used_exclusions.update(matched); continue
        if _is_test(path) and not include_tests:
            test_exempt.append(path); continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "detail": str(exc)}); continue
        scanned += 1
        # module-level float shadowing
        scanner = _Scanner(path, include_tests)
        scanner.shadow_stack.append(any(
            isinstance(n, ast.Assign) and any(_target_name(t) == "float" for t in n.targets)
            for n in tree.body))
        for stmt in tree.body:
            scanner.visit(stmt)
        sites.extend(scanner.sites)
        for k in counts:
            counts[k] += scanner.counts[k]
    unused = sorted(set(exclusions) - used_exclusions)
    result = {
        "sites": sites, "counts": counts, "scanned_files": scanned,
        "excluded_files": excluded, "test_exempt_files": test_exempt,
        "unused_exclusions": unused, "parse_errors": parse_errors,
        "denominator": counts["money_contexts"],
    }
    if parse_errors:
        result["verdict"] = "unknown"
        result["detail"] = "parse error in: " + ", ".join(e["path"] for e in parse_errors)
    elif scanned == 0:
        result["verdict"] = "unknown"
        result["detail"] = "nothing scanned (all excluded or test-exempt) never passes"
    elif sites:
        result["verdict"] = "float_money_found"
    elif counts["money_contexts"] == 0:
        result["verdict"] = "no_money_sites"
        result["detail"] = "no money contexts seen; absence of evidence is not clean"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(scan, recorded_at):
    return {"sites": sorted(s["id"] for s in scan.get("sites", [])),
            "exclusions": sorted(scan.get("excluded_files", [])),
            "recorded_at": recorded_at}


def _baseline_sites(baseline):
    if not isinstance(baseline, dict) or not isinstance(baseline.get("sites"), list):
        return None
    return set(baseline["sites"])


def check_ratchet(scan, baseline, today=None):
    if not isinstance(scan, dict) or "verdict" not in scan:
        return {"verdict": "bad_input", "detail": "scan must come from scan_float_money"}
    base = _baseline_sites(baseline)
    if base is None:
        return {"verdict": "bad_input", "detail": "baseline.sites must be a list"}
    if scan["verdict"] in ("unknown", "bad_input", "no_sources", "no_money_sites"):
        return {"verdict": "unknown", "detail": f"scan verdict {scan['verdict']} cannot ratchet"}
    widened = sorted(set(baseline.get("exclusions", [])) - set(scan.get("excluded_files", [])))
    # exclusion widening: baseline recorded fewer exclusions than scan used is
    # checked in transition; here refuse if scan excluded files baseline lacks
    new_exclusions = sorted(set(scan.get("excluded_files", [])) - set(baseline.get("exclusions", [])))
    if new_exclusions:
        return {"verdict": "regression", "detail": "exclusion widening refused",
                "new_exclusions": new_exclusions}
    current = {s["id"] for s in scan.get("sites", [])}
    new_sites = sorted(current - base)
    notes = []
    recorded = baseline.get("recorded_at")
    if recorded and today:
        try:
            age = (date.fromisoformat(today) - date.fromisoformat(recorded)).days
            if age < 0:
                notes.append("future_baseline")
            elif age > _STALE_DAYS:
                notes.append("stale_baseline")
        except ValueError:
            return {"verdict": "bad_input", "detail": "recorded_at/today must be YYYY-MM-DD"}
    if new_sites:
        return {"verdict": "regression", "new_sites": new_sites,
                "detail": "new float-money site regresses even if total falls",
                "notes": notes}
    return {"verdict": "ok", "removed_sites": sorted(base - current), "notes": notes}


def validate_baseline_transition(old, new):
    old_sites, new_sites = _baseline_sites(old), _baseline_sites(new)
    if old_sites is None or new_sites is None:
        return {"verdict": "bad_input", "detail": "baselines need sites lists"}
    blessed = sorted(new_sites - old_sites)
    if blessed:
        return {"verdict": "regression", "detail": "blessing new float-money sites refused",
                "blessed": blessed}
    added_excl = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if added_excl:
        return {"verdict": "regression", "detail": "added exclusions refused",
                "added_exclusions": added_excl}
    return {"verdict": "ok", "removed_sites": sorted(old_sites - new_sites)}
