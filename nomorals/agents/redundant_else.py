"""Redundant-else ratchet: else branches that can never fall through.

Pure stdlib over path->text, parse only. Finds else/elif branches
whose presence misstates control flow because the guarded body
already leaves unconditionally, plus loop/try else clauses that
are unreachable for the same reason:

- ``else_after_return``   ``if c: return x`` / ``else: ...`` (or
  ``elif``): the else body runs exactly when the if body did not,
  so the nesting is pure indentation debt and hides that the code
  after the if is the real else.
- ``else_after_raise``    same shape with ``raise``.
- ``else_after_break``    same shape with ``break`` in a loop.
- ``else_after_continue`` same shape with ``continue`` in a loop.
- ``loop_else_unreachable`` ``for``/``while`` ... ``else`` where
  the loop body definitely breaks/returns/raises: loop-else runs
  only on exhaustion without break, which can never happen.
- ``try_else_unreachable`` ``try`` body definitely returns or
  raises, so the ``else`` clause (runs only on clean completion)
  can never execute.

Termination is proven structurally, never guessed: a block
terminates when any statement in it definitely terminates (the
rest is unreachable, a different organ's claim); an ``if``
terminates only with an else and both sides terminating; a
``try`` terminates when its body and every handler terminate (a
terminating ``finally`` also terminates); ``with`` terminates
with its body; ``match`` terminates only with a wildcard case and
every case terminating. A nested function/class definition never
terminates the enclosing block. The denominator is branch sites
examined: ``if``/loop/``try`` statements carrying an else clause,
named as such.

Counted safe: an else whose body may fall through (conditional
return, match without wildcard, loop body that may exhaust,
``continue``-only loop body -- exhaustion still runs loop-else),
and branches with no else at all are not sites. Unknown counted,
never guessed: a body ending in an exit-like call (``sys.exit``,
``os._exit``, ``exit``, ``quit`` -- shadowing unprovable) or
``assert False``/``assert 0`` guarding an else, and parse errors.
Unknowns block a clean verdict. No branch sites at all is
``no_sites``, never clean. Identity is stable across line moves.
Ratchet is tighten-only; a falling total with a new site is a
regression; an unknown scan cannot pass.

Residuals named: deliberate symmetry elses (both arms spelled out
for parity) and generated code need exclusions, counted and
named; ``sys.exit`` proven by import tracking is slice-2 work,
unknown here; else-after-``return`` inside a generator is the
same shape and is flagged identically.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "else_after_return",
    "else_after_raise",
    "else_after_break",
    "else_after_continue",
    "loop_else_unreachable",
    "try_else_unreachable",
)

_TERMINATORS = {
    ast.Return: "return",
    ast.Raise: "raise",
    ast.Break: "break",
    ast.Continue: "continue",
}

_EXIT_CALLS = {"exit", "quit", "sys.exit", "os._exit"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _is_wildcard(pattern):
    return isinstance(pattern, ast.MatchAs) \
        and pattern.pattern is None and pattern.name is None


def _stmt_terminators(node):
    """Set of terminator names if stmt definitely leaves, else None."""
    for cls, name in _TERMINATORS.items():
        if isinstance(node, cls):
            return {name}
    if isinstance(node, ast.If):
        if not node.orelse:
            return None
        body = _block_terminators(node.body)
        other = _block_terminators(node.orelse)
        if body and other:
            return body | other
        return None
    if isinstance(node, ast.Try):
        if node.finalbody:
            final = _block_terminators(node.finalbody)
            if final:
                return final
        body = _block_terminators(node.body)
        if not body:
            return None
        if node.orelse and not _block_terminators(node.orelse):
            return None  # clean path falls through the else
        names = set(body)
        for handler in node.handlers:
            term = _block_terminators(handler.body)
            if not term:
                return None
            names |= term
        return names
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return _block_terminators(node.body)
    if isinstance(node, ast.Match):
        if not any(_is_wildcard(case.pattern)
                   for case in node.cases):
            return None
        names = set()
        for case in node.cases:
            if case.guard is not None and _is_wildcard(case.pattern):
                return None  # guarded wildcard may not match
            term = _block_terminators(case.body)
            if not term:
                return None
            names |= term
        return names
    return None


def _block_terminators(stmts):
    for stmt in stmts:
        term = _stmt_terminators(stmt)
        if term:
            return term
    return None


def _maybe_terminator(stmts):
    """Exit-like call / assert-False at block end: unprovable."""
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call):
        return _dotted(last.value.func) in _EXIT_CALLS
    if isinstance(last, ast.Assert) \
            and isinstance(last.test, ast.Constant):
        return last.test.value is False or last.test.value == 0
    return False


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.seen = {}

    def run(self):
        self._walk(self.tree, qual="")
        return self

    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self._walk(child, qual + child.name + ".")
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                self._walk(child, qual + child.name + ".")
            else:
                if isinstance(child, ast.If) and child.orelse:
                    self._check_if(child, qual)
                elif isinstance(child, (ast.For, ast.AsyncFor,
                                        ast.While)) and child.orelse:
                    self._check_loop(child, qual)
                elif isinstance(child, ast.Try) and child.orelse:
                    self._check_try(child, qual)
                self._walk(child, qual)

    def _check_if(self, node, qual):
        self.counts["sites"] += 1
        terms = _block_terminators(node.body)
        shape = "elif" if len(node.orelse) == 1 and isinstance(
            node.orelse[0], ast.If) else "else"
        if terms:
            kind = next(n for n in ("return", "raise", "break",
                                    "continue") if n in terms)
            detail = shape if len(terms) == 1 \
                else shape + "_mixed_" + "_".join(sorted(terms))
            self._add(f"else_after_{kind}", qual, node, detail)
        elif _maybe_terminator(node.body):
            self.counts["unknown"] += 1
        else:
            self.counts["safe"] += 1

    def _check_loop(self, node, qual):
        self.counts["sites"] += 1
        terms = _block_terminators(node.body)
        if terms and "continue" not in terms:
            # break/return/raise on every path: exhaustion
            # without break can never happen.
            self._add("loop_else_unreachable", qual, node,
                      "_".join(sorted(terms)))
        elif terms or not _maybe_terminator(node.body):
            # continue paths still exhaust -> loop-else reachable;
            # or body may fall through normally.
            self.counts["safe"] += 1
        else:
            self.counts["unknown"] += 1

    def _check_try(self, node, qual):
        self.counts["sites"] += 1
        terms = _block_terminators(node.body)
        if terms:
            # return/raise/break/continue all skip try-else.
            self._add("try_else_unreachable", qual, node,
                      "_".join(sorted(terms)))
        elif _maybe_terminator(node.body):
            self.counts["unknown"] += 1
        else:
            self.counts["safe"] += 1

    def _add(self, kind, qual, node, detail):
        test = ""
        if isinstance(node, ast.If):
            test = ast.dump(node.test)[:80]
        base = f"{self.path}|{qual}|{kind}|{detail}|{test}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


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
    findings = []
    counts = {"sites": 0, "safe": 0, "unknown": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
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
        scanner = _Scanner(path, tree).run()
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
    elif counts["unknown"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live),
            "baseline": len(base)}
