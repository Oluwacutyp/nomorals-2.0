"""Always-raises / never-return contract ratchet (Workshop 81, pure slice).

Statically judges function definitions whose every provable path raises
(or calls a provably never-returning function) but whose return
annotation is not ``NoReturn``/``Never``, and the mirror defect:
``NoReturn``/``Never`` annotations on functions that can return or
fall through.  Callers and type checkers trust the annotation; an
unannotated always-raiser silently poisons unreachable-code and
exhaustiveness reasoning, and a violated ``NoReturn`` makes code
after the call wrongly unreachable.

Pure stdlib over a path -> text mapping, parse only, never executes
the scanned source.  Outcomes are over-approximated (raise / return /
fall / break / continue / loop); a function is only claimed
always-raising when the outcome set is exactly ``{raise}``.
Generators, abstract methods and overloads are skipped and counted;
unknown decorators that could wrap the outcome are counted unknown,
never guessed.
"""
from __future__ import annotations

import ast
import hashlib
import re

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("always_raises_unannotated", "never_annotation_violated")

_NEVER_ATTRS = {("sys", "exit"), ("os", "_exit"), ("typing", "assert_never")}
_NEVER_BARE = {"assert_never"}
_KNOWN_DECORATORS = {
    "staticmethod", "classmethod", "property", "abstractmethod",
    "overload", "setter", "getter", "deleter", "cached_property",
}
_SKIP_DUNDERS = {"__init__", "__new__"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _annotation_is_never(node):
    if node is None:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(re.search(r"\b(NoReturn|Never)\b", node.value))
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in ("NoReturn", "Never"):
            return True
        if isinstance(sub, ast.Attribute) and sub.attr in ("NoReturn", "Never"):
            return True
    return False


def _annotation_label(node):
    if node is None:
        return "missing"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant):
        return "literal"
    return type(node).__name__.lower()


def _decorator_names(node):
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
        else:
            names.append("?")
    return names


def _own_level_nodes(body):
    """Nodes in a function body excluding nested function/class bodies."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            stack.append(child)


def _is_generator(node):
    return any(isinstance(n, (ast.Yield, ast.YieldFrom))
               for n in _own_level_nodes(node.body))


def _bound_names(node):
    bound = set()
    args = node.args
    for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
        bound.add(a.arg)
    if args.vararg:
        bound.add(args.vararg.arg)
    if args.kwarg:
        bound.add(args.kwarg.arg)
    for n in _own_level_nodes(node.body):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            bound.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                bound.add((alias.asname or alias.name).split(".")[0])
    return bound


class _Judge:
    def __init__(self, never_names, never_methods):
        self.never_names = never_names      # simple names, same source
        self.never_methods = never_methods  # unique method names
        self.bound = set()

    def is_never_call(self, expr):
        if isinstance(expr, ast.Await):
            expr = expr.value
        if not isinstance(expr, ast.Call):
            return False
        func = expr.func
        if isinstance(func, ast.Name):
            if func.id in self.bound:
                return False
            return func.id in _NEVER_BARE or func.id in self.never_names
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name):
                if func.value.id not in self.bound and \
                        (func.value.id, func.attr) in _NEVER_ATTRS:
                    return True
            return func.attr in self.never_methods
        return False

    def stmt_outcomes(self, stmt):
        if isinstance(stmt, ast.Raise):
            return {"raise"}
        if isinstance(stmt, ast.Return):
            if stmt.value is not None and self.is_never_call(stmt.value):
                return {"raise"}
            return {"return"}
        if isinstance(stmt, ast.Break):
            return {"break"}
        if isinstance(stmt, ast.Continue):
            return {"continue"}
        if isinstance(stmt, ast.Expr):
            return {"raise"} if self.is_never_call(stmt.value) else {"fall"}
        if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            value = stmt.value
            if value is not None and self.is_never_call(value):
                return {"raise"}
            return {"fall"}
        if isinstance(stmt, ast.Assert):
            if isinstance(stmt.test, ast.Constant) and not stmt.test.value:
                return {"raise"}
            return {"fall", "raise"}
        if isinstance(stmt, ast.If):
            out = self.block_outcomes(stmt.body)
            out |= self.block_outcomes(stmt.orelse) if stmt.orelse else {"fall"}
            return out
        if isinstance(stmt, ast.While):
            body = self.block_outcomes(stmt.body)
            const_true = isinstance(stmt.test, ast.Constant) and bool(stmt.test.value)
            if const_true:
                out = set()
                if "break" in body:
                    out.add("fall")
                out |= body - {"break", "continue", "fall"}
                if body & {"continue", "fall"}:
                    out.add("loop")
                return out or {"loop"}
            out = {"fall"} | (body - {"break", "continue", "fall"})
            if stmt.orelse:
                out |= self.block_outcomes(stmt.orelse)
            return out
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            body = self.block_outcomes(stmt.body)
            out = {"fall"} | (body - {"break", "continue", "fall"})
            if stmt.orelse:
                out |= self.block_outcomes(stmt.orelse)
            return out
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            out = self.block_outcomes(stmt.body)
            if "raise" in out:  # __exit__ may suppress
                out.add("fall")
            return out
        if isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
            body = self.block_outcomes(stmt.body)
            out = body - {"raise"}
            if "raise" in body:
                if stmt.handlers:
                    for handler in stmt.handlers:
                        out |= self.block_outcomes(handler.body)
                else:
                    out.add("raise")
            if "fall" in body and stmt.orelse:
                out = (out - {"fall"}) | self.block_outcomes(stmt.orelse)
            if stmt.finalbody:
                fin = self.block_outcomes(stmt.finalbody)
                if fin == {"raise"}:
                    return {"raise"}
                out |= fin - {"fall"}
            return out or {"fall"}
        if isinstance(stmt, ast.Match):
            out = set()
            exhaustive = False
            for case in stmt.cases:
                out |= self.block_outcomes(case.body)
                pat = case.pattern
                if isinstance(pat, ast.MatchAs) and pat.pattern is None:
                    exhaustive = True
                if case.guard is not None:
                    out.add("fall")
            if not exhaustive:
                out.add("fall")
            return out
        return {"fall"}

    def block_outcomes(self, stmts):
        result = set()
        reachable = True
        for stmt in stmts:
            if not reachable:
                break
            outcomes = self.stmt_outcomes(stmt)
            result |= outcomes - {"fall"}
            reachable = "fall" in outcomes
        if reachable:
            result.add("fall")
        return result or {"fall"}


def _collect_functions(tree):
    """(qualname, node, in_class) for every function definition."""
    found = []

    def visit(body, prefix, in_class):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = prefix + node.name
                found.append((qual, node, in_class))
                visit(node.body, qual + ".", False)
            elif isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + ".", True)
            else:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.stmt):
                        visit([child], prefix, in_class)

    visit(tree.body, "", False)
    return found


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
    counts = {"functions": 0, "judged": 0, "safe": 0,
              "generator_skipped": 0, "abstract_skipped": 0,
              "overload_skipped": 0, "test_exempt": 0,
              "excluded": 0, "dynamic_skipped": 0}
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
        functions = _collect_functions(tree)
        counts["functions"] += len(functions)

        # Fixpoint: same-source functions proven always-raising become
        # never-call targets for their callers in this source.
        never_names, never_methods = set(), set()
        outcomes_by_id = {}
        for _ in range(len(functions) + 2):
            judge = _Judge(never_names, never_methods)
            changed = False
            name_outcomes, method_outcomes = {}, {}
            for qual, node, in_class in functions:
                judge.bound = _bound_names(node)
                outcomes = judge.block_outcomes(node.body)
                outcomes_by_id[id(node)] = outcomes
                if _is_generator(node):
                    continue
                bucket = method_outcomes if in_class else name_outcomes
                bucket.setdefault(node.name, []).append(outcomes)
            for name, outs in name_outcomes.items():
                if all(o == {"raise"} for o in outs) and name not in never_names:
                    never_names.add(name)
                    changed = True
            for name, outs in method_outcomes.items():
                if len(outs) == 1 and outs[0] == {"raise"} \
                        and name not in never_methods:
                    never_methods.add(name)
                    changed = True
            if not changed:
                break

        seen = {}
        for qual, node, in_class in functions:
            decorators = _decorator_names(node)
            if "abstractmethod" in decorators:
                counts["abstract_skipped"] += 1
                continue
            if "overload" in decorators:
                counts["overload_skipped"] += 1
                continue
            if _is_generator(node):
                counts["generator_skipped"] += 1
                continue
            outcomes = outcomes_by_id[id(node)]
            annotated_never = _annotation_is_never(node.returns)
            unknown_decorators = [d for d in decorators
                                  if d not in _KNOWN_DECORATORS]
            if unknown_decorators and (outcomes == {"raise"} or annotated_never):
                unknown.append({"path": path, "qualname": qual,
                                "reason": "unknown_decorator"})
                continue
            counts["judged"] += 1
            kind = detail = None
            if outcomes == {"raise"} and not annotated_never \
                    and node.name not in _SKIP_DUNDERS:
                kind = "always_raises_unannotated"
                detail = "annotation=" + _annotation_label(node.returns)
            elif annotated_never and outcomes != {"raise"}:
                kind = "never_annotation_violated"
                detail = "outcomes=" + ",".join(sorted(outcomes))
            if kind is None:
                counts["safe"] += 1
                continue
            occurrence = seen.get((qual, kind), 0)
            seen[(qual, kind)] = occurrence + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{occurrence}".encode()).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity,
                             "async": isinstance(node, ast.AsyncFunctionDef)})

    unused = [e for e in exclusions if e not in used_exclusions]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["judged"] == 0:
        verdict = "no_sites"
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
