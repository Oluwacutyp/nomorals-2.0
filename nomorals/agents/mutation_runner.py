"""Mutation runner: verdicts and score over an injected test runner.

Workshop invention (coding-system workshop 1, slice 2). Slice 1
(``mutation_oracle.generate_mutants``) manufactures deliberately broken
variants; this slice composes the verdicts: for each mutant, an injected
``runner`` callable reports how the selected tests behaved against that
mutant, and this module turns those reports into killed / survived /
timeout / error verdicts plus an honest mutation score.

Deliberately no execution wiring lives here. This module never imports,
execs, compiles or subprocesses mutant source, and it never chooses test
commands: arbitrary execution of mutated code is exactly the unsafe part,
so it stays behind the caller's injected callable, which a later slice
can back with a real sandbox (separate process, no network, resource
caps) without changing verdict semantics. What is proved here is the
composition: given runner outcomes, the score cannot lie.

Runner contract: ``runner(mutant)`` receives a shallow copy of one mutant
dict (as emitted by ``generate_mutants``) and returns a dict::

    {"status": "passed" | "failed" | "timeout" | "error",
     "detail": str,            # optional, truncated when reported
     "duration_ms": number}    # optional, finite and >= 0

Verdict mapping: tests ``failed`` against the mutant -> ``killed`` (the
suite caught the breakage); tests ``passed`` -> ``survived`` (the suite
noticed nothing; the mutant is named in ``survivors``); ``timeout`` and
``error`` are inconclusive and are excluded from the score denominator
rather than counted as kills, which would inflate the score.

Honesty rules, matching the house style:
* empty / garbage mutant input, a non-callable runner, garbage limits
  and duplicate mutant ids are named refusals, never an empty success;
* an optional ``baseline`` outcome (the same tests against unmutated
  code) that is not ``passed`` refuses by name before any mutant runs,
  because kills against an already-red suite prove nothing; when no
  baseline is supplied the result says ``baseline_checked: False``
  instead of implying one;
* a runner that raises, or returns a garbage outcome, yields a named
  ``error`` verdict for that mutant and evaluation continues;
* if no mutant reaches a conclusive verdict the result is a named
  refusal (``no_conclusive_verdicts``) with ``mutation_score: None``,
  never a vacuous 0.0 or 1.0;
* truncation at ``limit`` is reported (``truncated`` + counts), never
  hidden, and evaluation order is the caller's mutant order.
"""

from __future__ import annotations

import math
from typing import Any, Callable

__all__ = ["evaluate_mutants", "VERDICTS", "RUNNER_STATUSES"]

VERDICTS = ("killed", "survived", "timeout", "error")
RUNNER_STATUSES = ("passed", "failed", "timeout", "error")

_STATUS_TO_VERDICT = {
    "failed": "killed",
    "passed": "survived",
    "timeout": "timeout",
    "error": "error",
}

_DEFAULT_LIMIT = 64
_MAX_LIMIT = 512
_MAX_DETAIL_CHARS = 500


def _err(kind: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": kind,
        "detail": detail,
        "verdicts": [],
        "survivors": [],
        "mutation_score": None,
    }


def _named(mutant: dict[str, Any]) -> dict[str, Any]:
    """The identifying fields of a mutant, for survivor/error naming."""
    return {
        "id": mutant["id"],
        "operator": mutant.get("operator"),
        "lineno": mutant.get("lineno"),
        "description": mutant.get("description"),
    }


def _validate_mutants(mutants: Any) -> str | None:
    """Return a refusal detail, or None when ``mutants`` is well-formed."""
    if not isinstance(mutants, (list, tuple)):
        return "mutants must be a list of mutant dicts"
    if not mutants:
        return "mutants must be non-empty; an empty run proves nothing"
    seen: set[str] = set()
    for index, mutant in enumerate(mutants):
        if not isinstance(mutant, dict):
            return f"mutant at index {index} must be a dict"
        mutant_id = mutant.get("id")
        if not isinstance(mutant_id, str) or not mutant_id.strip():
            return f"mutant at index {index} must have a non-empty string id"
        if mutant_id in seen:
            return f"duplicate mutant id: {mutant_id!r}"
        seen.add(mutant_id)
        source = mutant.get("source")
        if not isinstance(source, str) or not source.strip():
            return f"mutant {mutant_id!r} must have non-empty string source"
    return None


def _validate_outcome(outcome: Any) -> tuple[str, str, float | None] | None:
    """Normalise a runner outcome to (status, detail, duration_ms).

    Returns None for a garbage outcome; the caller turns that into a
    named ``error`` verdict rather than trusting or crashing on it.
    """
    if not isinstance(outcome, dict):
        return None
    status = outcome.get("status")
    if status not in RUNNER_STATUSES:
        return None
    detail = outcome.get("detail", "")
    if not isinstance(detail, str):
        return None
    if len(detail) > _MAX_DETAIL_CHARS:
        detail = detail[:_MAX_DETAIL_CHARS] + "...[truncated]"
    duration = outcome.get("duration_ms")
    if duration is not None:
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            return None
        if not math.isfinite(duration) or duration < 0:
            return None
        duration = float(duration)
    return status, detail, duration


def evaluate_mutants(
    mutants: Any,
    runner: Callable[[dict[str, Any]], Any],
    *,
    baseline: Any = None,
    limit: int = _DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Evaluate ``mutants`` through the injected ``runner`` callable.

    Returns ``{"ok": True, "verdicts": [...], "counts": {...},
    "mutation_score": killed / (killed + survived), "survivors": [...],
    "timeouts": [...], "errors": [...], "total_mutants": N,
    "evaluated": M, "truncated": bool, "baseline_checked": bool}`` or a
    named refusal ``{"ok": False, "error": ..., "mutation_score": None}``.
    Each verdict: ``id``, ``operator``, ``verdict``, ``runner_status``
    (None when the runner raised or returned garbage), ``detail`` and
    ``duration_ms``.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        return _err("bad_input", "limit must be an int")
    if limit < 1 or limit > _MAX_LIMIT:
        return _err("bad_input", f"limit must be within 1..{_MAX_LIMIT}")
    if not callable(runner):
        return _err("bad_input", "runner must be a callable")
    problem = _validate_mutants(mutants)
    if problem is not None:
        return _err("bad_input", problem)

    baseline_checked = baseline is not None
    if baseline_checked:
        normalised = _validate_outcome(baseline)
        if normalised is None:
            return _err("bad_input", "baseline must be a valid runner outcome")
        if normalised[0] != "passed":
            return _err(
                "baseline_not_green",
                f"baseline status is {normalised[0]!r}, not 'passed'; "
                "kills against an already-red suite prove nothing",
            )

    selected = list(mutants[:limit])
    verdicts: list[dict[str, Any]] = []
    counts = {verdict: 0 for verdict in VERDICTS}
    for mutant in selected:
        try:
            outcome = runner(dict(mutant))
        except Exception as exc:  # runner failure is data, not a crash
            status, duration = None, None
            detail = f"runner raised {type(exc).__name__}: {exc}"
            if len(detail) > _MAX_DETAIL_CHARS:
                detail = detail[:_MAX_DETAIL_CHARS] + "...[truncated]"
            verdict = "error"
        else:
            normalised = _validate_outcome(outcome)
            if normalised is None:
                status, detail, duration = None, "garbage runner outcome", None
                verdict = "error"
            else:
                status, detail, duration = normalised
                verdict = _STATUS_TO_VERDICT[status]
        counts[verdict] += 1
        verdicts.append(
            {
                **_named(mutant),
                "verdict": verdict,
                "runner_status": status,
                "detail": detail,
                "duration_ms": duration,
            }
        )

    conclusive = counts["killed"] + counts["survived"]
    result: dict[str, Any] = {
        "ok": conclusive > 0,
        "verdicts": verdicts,
        "counts": counts,
        "mutation_score": (counts["killed"] / conclusive) if conclusive else None,
        "survivors": [_named(m) for m, v in zip(selected, verdicts)
                      if v["verdict"] == "survived"],
        "timeouts": [_named(m) for m, v in zip(selected, verdicts)
                     if v["verdict"] == "timeout"],
        "errors": [_named(m) for m, v in zip(selected, verdicts)
                   if v["verdict"] == "error"],
        "total_mutants": len(mutants),
        "evaluated": len(selected),
        "truncated": len(mutants) > len(selected),
        "baseline_checked": baseline_checked,
    }
    if not conclusive:
        result["error"] = "no_conclusive_verdicts"
        result["detail"] = (
            "no mutant was killed or survived; timeout/error verdicts "
            "cannot produce a mutation score"
        )
    return result
