"""Context-manager contract ratchet (Workshop 87, pure slice).

Statically judges the context-manager contract in both its spellings.
A ``@contextmanager`` function must be a generator that yields
exactly once: no yield in its own body (a nested function's yield
does not count) hands ``contextlib`` a non-iterator, and two
unconditional yields raise ``RuntimeError: generator didn't stop``
on exit; ``@contextmanager`` on an ``async def`` and
``@asynccontextmanager`` on a plain ``def`` hand over the wrong
iterator kind; calling the decorator (``@contextmanager()``) is a
``TypeError`` at decoration time.  A class defining one half of
``__enter__``/``__exit__`` (or ``__aenter__``/``__aexit__``) without
the other does not support the protocol; dunder arity that cannot
accept the call the ``with`` statement makes (0 arguments past the
receiver for enter, 3 for exit, receiver adjusted for
``staticmethod``/``classmethod``) raises ``TypeError``; an ``async``
sync dunder (or a sync async dunder) hands back a coroutine nobody
awaits -- an async ``__exit__`` even suppresses the in-flight
exception with its truthy coroutine; a duplicate dunder definition
silently discards the earlier one, and a plain assignment after the
definition silently overwrites it.  Single-yield generators
(including the ``try``/``finally`` spelling and ``yield from``),
complete pairs, defaulted parameters and ``*args`` exits are counted
safe beside findings.  Semantics verified against CPython.

Pure stdlib over a path -> text mapping, parse only, never executes
the scanned source.  Only provable sites are judged: shadowed or
aliased-from-elsewhere decorator names, conditional/loop yields,
decorator call forms with arguments, a missing pair half when the
class has bases that could supply it, conditionally defined or
assignment-defined dunders and unknown decorators on dunders are
``unknown``, never guessed.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("contextmanager_no_yield", "contextmanager_multiple_yield",
         "decorator_async_mismatch", "invalid_decorator_call",
         "enter_without_exit", "exit_without_enter",
         "aenter_without_aexit", "aexit_without_aenter",
         "dunder_arity", "async_dunder_mismatch",
         "duplicate_context_dunder", "context_dunder_overwritten")

_DECORATORS = ("contextmanager", "asynccontextmanager")
_DUNDERS = ("__enter__", "__exit__", "__aenter__", "__aexit__")
_PAIRS = (("__enter__", "__exit__", "enter_without_exit",
           "exit_without_enter"),
          ("__aenter__", "__aexit__", "aenter_without_aexit",
           "aexit_without_aenter"))


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _decorator_names(tree):
    """Map local name -> canonical decorator, plus shadowed names."""
    aliases, shadowed = {}, set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            if node.name in _DECORATORS:
                shadowed.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) and sub.id in _DECORATORS:
                        shadowed.add(sub.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _DECORATORS:
                    local = alias.asname or alias.name
                    if node.module == "contextlib" and node.level == 0:
                        aliases[local] = alias.name
                    else:
                        shadowed.add(local)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname in _DECORATORS:
                    shadowed.add(alias.asname)
    for name in _DECORATORS:
        aliases.setdefault(name, name)
    return aliases, shadowed


def _decorator_kind(node, aliases, shadowed):
    """(canonical, form, shadowed_flag) for a decorator expression.

    form is 'bare', 'call_empty', 'call_args' or None when the
    expression is not a recognised context-manager decorator."""
    target, form = node, "bare"
    if isinstance(node, ast.Call):
        target = node.func
        form = "call_args" if (node.args or node.keywords) else "call_empty"
    if isinstance(target, ast.Name) and target.id in aliases:
        return aliases[target.id], form, target.id in shadowed
    if isinstance(target, ast.Attribute) and target.attr in _DECORATORS:
        if isinstance(target.value, ast.Name) and \
                target.value.id == "contextlib":
            return target.attr, form, False
        return target.attr, form, True
    return None, None, False


def _own_yields(func):
    """(total, unconditional, yield_from) yield counts in func's own
    body.  A yield is unconditional when every container between it
    and the body is a try/with body entered unconditionally."""
    total = unconditional = yield_from = 0

    def visit(node, uncond):
        nonlocal total, unconditional, yield_from
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            total += 1
            if isinstance(node, ast.YieldFrom):
                yield_from += 1
            if uncond:
                unconditional += 1
            visit(node.value, uncond) if node.value else None
            return
        if isinstance(node, (ast.Try, ast.TryStar)):
            for stmt in node.body:
                visit(stmt, uncond)
            for handler in node.handlers:
                visit(handler, False)
            for stmt in node.orelse + node.finalbody:
                visit(stmt, False)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                visit(item, uncond)
            for stmt in node.body:
                visit(stmt, uncond)
            return
        # Expression containers keep the flag; every other nesting
        # (if/for/while/match/bool-op/...) makes a yield conditional.
        keep = isinstance(node, (ast.Expr, ast.Assign, ast.AnnAssign,
                                 ast.AugAssign, ast.Return, ast.withitem,
                                 ast.Tuple, ast.Starred))
        for child in ast.iter_child_nodes(node):
            visit(child, uncond and keep)

    for stmt in func.body:
        visit(stmt, True)
    return total, unconditional, yield_from


def _collect(tree):
    """(qualname, node) for every function and class, any nesting."""
    out = []

    def visit(node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                q = qual + "." + child.name if qual else child.name
                out.append((q, child))
                visit(child, q)
            else:
                visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


class _Judge:
    def __init__(self, emit, unknown, counts, aliases, shadowed):
        self.emit, self.unknown, self.counts = emit, unknown, counts
        self.aliases, self.shadowed = aliases, shadowed
        self._findings = 0
        self._unknowns = 0

    def _site(self, findings_before, unknowns_before):
        self.counts["sites"] += 1
        if self._unknowns == unknowns_before:
            self.counts["judged"] += 1
            if self._findings == findings_before:
                self.counts["safe"] += 1
        else:
            self.counts["dynamic_skipped"] += 1

    def judge_function(self, qual, node):
        matched = []
        for dec in node.decorator_list:
            canon, form, shadowed = _decorator_kind(
                dec, self.aliases, self.shadowed)
            if canon:
                matched.append((canon, form, shadowed))
        if not matched:
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["functions"] += 1
        for canon, form, shadowed in matched:
            if shadowed:
                self._mark(qual, "shadowed_decorator")
                continue
            if form == "call_empty":
                self._emit(qual, "invalid_decorator_call",
                           "decorator=%s" % canon)
                continue
            if form == "call_args":
                self._mark(qual, "decorator_call_form")
                continue
            is_async = isinstance(node, ast.AsyncFunctionDef)
            if (canon == "contextmanager") == is_async:
                self._emit(qual, "decorator_async_mismatch",
                           "decorator=%s async=%s" % (canon, is_async))
                continue
            total, uncond, yfrom = _own_yields(node)
            self.counts["yield_from"] += yfrom
            if total == 0:
                self._emit(qual, "contextmanager_no_yield",
                           "decorator=%s" % canon)
            elif uncond >= 2:
                self._emit(qual, "contextmanager_multiple_yield",
                           "decorator=%s yields=%d" % (canon, total))
            elif total == 1 and uncond == 1:
                self.counts["single_yield"] += 1
            elif total == 1:
                self._mark(qual, "conditional_yield")
            else:
                self._mark(qual, "multiple_conditional_yields")
        self._site(before_f, before_u)

    def judge_class(self, qual, node):
        defs, assigns, conditional = {}, {}, set()
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and stmt.name in _DUNDERS:
                defs.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for target in targets:
                    if isinstance(target, ast.Name) and \
                            target.id in _DUNDERS:
                        assigns.setdefault(target.id, []).append(stmt)
            else:
                for sub in ast.walk(stmt):
                    if isinstance(sub, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)) and \
                            sub.name in _DUNDERS:
                        conditional.add(sub.name)
        present = set(defs) | set(assigns) | conditional
        if not present:
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["classes"] += 1
        bases = [b for b in node.bases
                 if not (isinstance(b, ast.Name) and b.id == "object")]
        for name in sorted(conditional):
            self._mark(qual, "conditional_dunder")
        for name in sorted(assigns):
            if name in defs and \
                    assigns[name][-1].lineno > defs[name][-1].lineno:
                self._emit(qual, "context_dunder_overwritten",
                           "dunder=%s" % name)
            elif name not in defs:
                self._mark(qual, "dynamic_dunder")
        for enter, exit_, missing_exit, missing_enter in _PAIRS:
            has_enter = enter in defs
            has_exit = exit_ in defs
            if has_enter and has_exit:
                self.counts["pairs_complete"] += 1
            elif has_enter or has_exit:
                if bases or conditional or assigns:
                    self._mark(qual, "inherited_pair")
                else:
                    self._emit(qual,
                               missing_exit if has_enter else missing_enter,
                               "dunder=%s" % (enter if has_enter else exit_))
        for name in sorted(defs):
            if len(defs[name]) > 1:
                self._emit(qual, "duplicate_context_dunder",
                           "dunder=%s definitions=%d"
                           % (name, len(defs[name])))
            self._judge_dunder(qual, name, defs[name][-1])
        self._site(before_f, before_u)

    def _judge_dunder(self, qual, name, node):
        receiver = 1
        for dec in node.decorator_list:
            dec_name = dec.id if isinstance(dec, ast.Name) else \
                dec.attr if isinstance(dec, ast.Attribute) else None
            if dec_name == "staticmethod":
                receiver = 0
            elif dec_name == "classmethod":
                receiver = 1
            else:
                self._mark(qual, "descriptor_decorator")
                return
        is_async = isinstance(node, ast.AsyncFunctionDef)
        want_async = name.startswith("__a")
        if is_async != want_async:
            self._emit(qual, "async_dunder_mismatch",
                       "dunder=%s async=%s" % (name, is_async))
        args = node.args
        positional = list(args.posonlyargs) + list(args.args)
        required = len(positional) - len(args.defaults)
        capacity = float("inf") if args.vararg else len(positional)
        want = receiver + (3 if name in ("__exit__", "__aexit__") else 0)
        kw_required = any(d is None for d in args.kw_defaults)
        if required > want or want > capacity or kw_required:
            self._emit(qual, "dunder_arity",
                       "dunder=%s want=%d required=%d"
                       % (name, want, required))

    # emit/mark wrappers keep per-site tallies for _site().
    def _emit(self, qual, kind, detail):
        self._findings += 1
        self.emit(qual, kind, detail)

    def _mark(self, qual, reason):
        self._unknowns += 1
        self.unknown(qual, reason)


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
    counts = {"sites": 0, "judged": 0, "safe": 0, "functions": 0,
              "classes": 0, "single_yield": 0, "yield_from": 0,
              "pairs_complete": 0, "dynamic_skipped": 0,
              "test_exempt": 0, "excluded": 0}
    used = set()
    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used.add(path)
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
        aliases, shadowed = _decorator_names(tree)
        seen = {}

        def emit(qual, kind, detail, path=path, seen=seen):
            occ = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occ + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occ}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity})

        def mark(qual, reason, path=path):
            unknown.append({"path": path, "qualname": qual,
                            "reason": reason})

        judge = _Judge(emit, mark, counts, aliases, shadowed)
        for qual, node in _collect(tree):
            if isinstance(node, ast.ClassDef):
                judge.judge_class(qual, node)
            else:
                judge.judge_function(qual, node)
    unused = [e for e in exclusions if e not in used]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "counts": counts, "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a regression,
    even when the total falls.  An unknown scan can never pass."""
    if not isinstance(scan, dict) or "findings" not in scan or \
            not isinstance(baseline_identities,
                           (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources",
                               "no_sites"):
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
