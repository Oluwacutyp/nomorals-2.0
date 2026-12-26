"""Vacuous-test ratchet: tests that cannot fail are not evidence.

Workshop 14 scoped gap. The census counts tens of thousands of test
functions, the mutation oracle (PR512) proves tests catch broken code,
and tests/SKIP_REGISTER.md registers skip/xfail markers -- but nothing
finds a test function with no assertion at all. Such a test passes
forever, inflates the denominator, and survives every mutant.

This organ scans test sources (path -> text mappings, pure stdlib, no
I/O) and names every test function with no assertion evidence:

- ``assert`` statements, ``pytest.raises``/``warns``/``deprecated_call``
  contexts, ``unittest`` ``self.assert*`` / ``assertRaises`` calls,
  mock ``assert_*`` calls, and ``pytest.fail`` count as evidence.
- A call to a same-file helper that itself asserts counts, named as
  ``helper_asserted`` (one level; deeper chains are not guessed).
- An ``assert`` inside a ``try`` whose handler catches
  ``AssertionError``/``Exception``/bare and passes is *swallowed* --
  it cannot fail the test, so it is vacuous with that reason named.
- Empty / ``pass`` / ``...`` / docstring-only bodies are vacuous.
- Unknown shapes are never guessed: unparseable source is ``unknown``
  naming the file, garbage input is ``bad_input``, empty input is
  ``no_sources`` / ``no_tests`` -- never a clean pass.

``check_ratchet`` regresses on any *new* vacuous test even when the
total falls; ``validate_baseline_transition`` is tighten-only (added
exclusions, blessed new vacuous tests, or a raised ceiling refuse).
Exclusions are counted and unused patterns named. Baseline age is
checked: stale/future baselines are named, not silently trusted.

No wiring, no census change: slice 2 is a repo door + baseline file +
CI gate, after review.
"""
from __future__ import annotations

import ast
import fnmatch
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["scan_vacuous_tests", "check_ratchet", "make_baseline",
           "validate_baseline_transition"]

_RAISES_CTX = {"raises", "warns", "deprecated_call", "raises_group"}
_SWALLOW_EXC = {"AssertionError", "Exception", "BaseException"}


def _bad(detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "detail": detail, "vacuous": [],
            "tests_scanned": 0}


def _is_test_func(node: ast.AST, in_test_class: bool) -> bool:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    return node.name.startswith("test_") or (in_test_class and node.name.startswith("test"))


def _call_name(node: ast.Call) -> str:
    f = node.func
    parts: list[str] = []
    while isinstance(f, ast.Attribute):
        parts.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        parts.append(f.id)
    return ".".join(reversed(parts))


def _evidence(body: list[ast.stmt], helpers: set[str]) -> tuple[set[str], bool]:
    """Return (evidence kinds, swallowed_assert_seen)."""
    kinds: set[str] = set()
    swallowed = False

    def visit(node: ast.AST, in_swallow_try: bool) -> None:
        nonlocal swallowed
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return  # nested defs are deferred; not this test's evidence
        if isinstance(node, ast.Try):
            swallows = any(
                h.type is None
                or (isinstance(h.type, ast.Name) and h.type.id in _SWALLOW_EXC)
                or (isinstance(h.type, ast.Tuple) and any(
                    isinstance(e, ast.Name) and e.id in _SWALLOW_EXC
                    for e in h.type.elts))
                for h in node.handlers)
            for stmt in node.body:
                visit(stmt, in_swallow_try or swallows)
            for h in node.handlers:
                for stmt in h.body:
                    visit(stmt, in_swallow_try)
            for stmt in node.orelse + node.finalbody:
                visit(stmt, in_swallow_try)
            return
        if isinstance(node, ast.Assert):
            if in_swallow_try:
                swallowed = True
            else:
                kinds.add("assert")
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            tail = name.rsplit(".", 1)[-1]
            if tail in _RAISES_CTX and ("pytest" in name or "." not in name):
                kinds.add("raises_context")
            elif tail.startswith("assert") and tail != "assert":
                # self.assertEqual, mock.assert_called_once, assertRaises...
                kinds.add("assert_call")
            elif tail == "fail" and "pytest" in name:
                kinds.add("pytest_fail")
            elif tail in helpers:
                kinds.add("helper_asserted")
        for child in ast.iter_child_nodes(node):
            visit(child, in_swallow_try)

    for stmt in body:
        visit(stmt, False)
    return kinds, swallowed


def _body_is_empty(body: list[ast.stmt]) -> bool:
    real = [s for s in body if not (
        isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
        and isinstance(s.value.value, str))]
    return all(isinstance(s, ast.Pass) or (
        isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
        and s.value.value is Ellipsis) for s in real)


def _scan_one(path: str, text: str) -> tuple[list[dict], int, dict[str, int], str | None]:
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [], 0, {}, f"{path}: parse error line {exc.lineno}: {exc.msg}"
    # same-file helpers that assert (top-level + methods, one level)
    helpers: set[str] = set()
    funcs: list[tuple[ast.AST, str, bool]] = []  # node, qualname, in_test_class

    def collect(node: ast.AST, prefix: str, in_test_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                collect(child, f"{prefix}{child.name}.",
                        child.name.startswith("Test"))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs.append((child, f"{prefix}{child.name}", in_test_class))
                collect(child, f"{prefix}{child.name}.", False)
            else:
                collect(child, prefix, in_test_class)
    collect(tree, "", False)
    for node, _q, _t in funcs:
        kinds, _sw = _evidence(node.body, set())
        if kinds - {"helper_asserted"}:
            helpers.add(node.name)
    vacuous: list[dict] = []
    counts = {"assert": 0, "raises_context": 0, "assert_call": 0,
              "pytest_fail": 0, "helper_asserted": 0}
    scanned = 0
    for node, qual, in_test_class in funcs:
        if not _is_test_func(node, in_test_class):
            continue
        scanned += 1
        kinds, swallowed = _evidence(node.body, helpers)
        for k in kinds:
            counts[k] += 1
        if kinds:
            continue
        if _body_is_empty(node.body):
            reason = "empty_body"
        elif swallowed:
            reason = "assertion_swallowed"
        else:
            reason = "no_assertion"
        vacuous.append({"id": f"{path}::{qual}", "path": path,
                        "qualname": qual, "line": node.lineno,
                        "reason": reason})
    return vacuous, scanned, counts, None


def scan_vacuous_tests(sources: Any, exclusions: Sequence[str] = ()) -> dict[str, Any]:
    if not isinstance(sources, Mapping):
        return _bad("sources must be a mapping of path -> text")
    if isinstance(exclusions, (str, bytes)) or not isinstance(exclusions, Sequence):
        return _bad("exclusions must be a sequence of patterns")
    if not sources:
        return {"verdict": "no_sources", "vacuous": [], "tests_scanned": 0,
                "detail": "no sources supplied; empty is not clean"}
    vacuous: list[dict] = []
    unknown: list[str] = []
    scanned = 0
    counts: dict[str, int] = {}
    excluded_files = 0
    used_patterns: set[str] = set()
    for path, text in sources.items():
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("every path and source text must be a string")
        matched = [p for p in exclusions
                   if isinstance(p, str) and (path == p or path.startswith(p.rstrip("/") + "/")
                                              or fnmatch.fnmatch(path, p))]
        if matched:
            excluded_files += 1
            used_patterns.update(matched)
            continue
        v, n, c, err = _scan_one(path, text)
        if err:
            unknown.append(err)
            continue
        vacuous.extend(v)
        scanned += n
        for k, val in c.items():
            counts[k] = counts.get(k, 0) + val
    vacuous.sort(key=lambda d: d["id"])
    unused = [p for p in exclusions if p not in used_patterns]
    if unknown:
        verdict = "unknown"
    elif scanned == 0:
        verdict = "no_tests"
    elif vacuous:
        verdict = "vacuous_found"
    else:
        verdict = "clean"
    return {"verdict": verdict, "vacuous": vacuous,
            "vacuous_count": len(vacuous), "tests_scanned": scanned,
            "evidence_counts": counts, "unknown_files": unknown,
            "excluded_files": excluded_files,
            "unused_exclusions": unused,
            "denominator": f"{scanned} test functions scanned, "
                           f"{len(vacuous)} vacuous, {len(unknown)} unknown files"}


def make_baseline(scan: Mapping[str, Any], recorded_at: str,
                  exclusions: Sequence[str] = ()) -> dict[str, Any]:
    return {"vacuous_ids": sorted(v["id"] for v in scan.get("vacuous", [])),
            "vacuous_count": len(scan.get("vacuous", [])),
            "tests_scanned": scan.get("tests_scanned", 0),
            "exclusions": list(exclusions), "recorded_at": recorded_at}


def _baseline_problems(baseline: Any) -> str | None:
    if not isinstance(baseline, Mapping):
        return "baseline must be a mapping"
    if not isinstance(baseline.get("vacuous_ids"), list) or not all(
            isinstance(x, str) for x in baseline["vacuous_ids"]):
        return "baseline vacuous_ids must be a list of strings"
    if not isinstance(baseline.get("recorded_at"), str):
        return "baseline recorded_at must be an ISO date string"
    return None


def check_ratchet(scan: Mapping[str, Any], baseline: Any,
                  today: str, max_age_days: int = 90) -> dict[str, Any]:
    problem = _baseline_problems(baseline)
    if problem:
        return {"verdict": "bad_input", "detail": problem, "regressions": []}
    if scan.get("verdict") in ("bad_input", "no_sources", "no_tests", "unknown"):
        return {"verdict": "unknown", "regressions": [],
                "detail": f"scan verdict {scan.get('verdict')} cannot ratchet"}
    from datetime import date
    try:
        recorded = date.fromisoformat(baseline["recorded_at"][:10])
        now = date.fromisoformat(today[:10])
    except ValueError:
        return {"verdict": "bad_input", "regressions": [],
                "detail": "recorded_at/today must be ISO dates"}
    age = (now - recorded).days
    if age < 0:
        return {"verdict": "stale_baseline", "regressions": [],
                "detail": "baseline recorded in the future"}
    if age > max_age_days:
        return {"verdict": "stale_baseline", "regressions": [],
                "detail": f"baseline {age} days old, max {max_age_days}"}
    known = set(baseline["vacuous_ids"])
    current = {v["id"] for v in scan.get("vacuous", [])}
    new = sorted(current - known)
    fixed = sorted(known - current)
    regressions = [f"new vacuous test {i}" for i in new]
    return {"verdict": "regression" if regressions else "ok",
            "regressions": regressions, "new_vacuous": new,
            "fixed": fixed, "baseline_age_days": age,
            "detail": "new vacuous tests regress even when total falls"
                      if regressions else "no new vacuous tests"}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    for label, b in (("old", old), ("new", new)):
        problem = _baseline_problems(b)
        if problem:
            return {"verdict": "bad_input", "detail": f"{label}: {problem}",
                    "violations": []}
    violations: list[str] = []
    added_excl = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if added_excl:
        violations.append(f"added exclusions {added_excl}")
    blessed = sorted(set(new["vacuous_ids"]) - set(old["vacuous_ids"]))
    if blessed:
        violations.append(f"blessed new vacuous tests {blessed}")
    if len(new["vacuous_ids"]) > len(old["vacuous_ids"]):
        violations.append("vacuous ceiling raised")
    return {"verdict": "refused" if violations else "ok",
            "violations": violations}
