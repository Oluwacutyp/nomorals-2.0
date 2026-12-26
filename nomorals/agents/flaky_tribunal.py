"""Flaky-test tribunal — judge test history, never guess (workshop 6).

The suite has runners (``tools/pytest_runner.py``, ``agents/bg_tests.py``)
and a bisect hunter (``agents/bisect.py``), but nothing that reads a
test's *history* and decides whether a failure is a real break, a
proven flake, or not enough evidence either way.  Without that judge,
every red run is argued from vibes: real regressions get waved through
as "probably flaky", and genuine flakes block merges until someone
reruns CI by hand.

This module is the pure verdict layer.  It takes observations
(test id, outcome, commit, timestamp) and returns, per test, a named
classification with the evidence behind it:

* ``stable_pass`` — only passes observed.
* ``stable_fail`` — only failures observed.  This is a *broken* test,
  not a flaky one; the tribunal never recommends quarantining it,
  because quarantine would hide a real break.
* ``flaky_proven`` — pass AND fail observed at the *same commit*.
  Same code, different verdict: nondeterminism is proven, not
  suspected.  Only this class may be quarantined.
* ``flaky_suspect`` — pass and fail observed, but never at the same
  commit.  That pattern is equally consistent with a regression that
  was later fixed; calling it flaky would be a guess, so the verdict
  says suspect and names what evidence would prove it.
* ``insufficient_evidence`` — too few conclusive observations to
  judge.  Never dressed up as stable.

Errors/timeouts/skips are counted and named but are not conclusive
evidence of pass/fail behaviour; a test that only ever errors is
``insufficient_evidence`` with the error count named, not stable.

Quarantine is a sentence with an expiry, not a pardon: a quarantine
record carries ``until`` and the gate verdict treats an expired
quarantine as blocking again, so a flaky test cannot be forgotten
forever.  The gate (``gate_verdict``) splits a run's failures into
blocking vs quarantined-non-blocking, naming every test in both
buckets — never a bare pass.

Pure stdlib, deterministic, caller-supplied clock, no I/O, no test
execution, no wiring.  Garbage input is refused as ``bad_input``
naming the offending field; the tribunal never returns an empty
success for a history it could not read.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

__all__ = [
    "OUTCOMES",
    "CONCLUSIVE",
    "classify_history",
    "gate_verdict",
    "TribunalError",
]

OUTCOMES = ("pass", "fail", "error", "timeout", "skip")
CONCLUSIVE = ("pass", "fail")

#: Default minimum conclusive observations before any stability
#: claim.  Below this the honest verdict is insufficient_evidence.
DEFAULT_MIN_OBSERVATIONS = 3

#: Default quarantine length in seconds (7 days).  A quarantine with
#: no expiry is how flaky tests become permanent blind spots.
DEFAULT_QUARANTINE_SECONDS = 7 * 24 * 3600


class TribunalError(ValueError):
    """Refused input; ``kind`` is always ``bad_input``."""

    kind = "bad_input"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _validate_observations(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise TribunalError("observations must be a list of records")
    out: list[dict[str, Any]] = []
    for i, rec in enumerate(raw):
        if not isinstance(rec, Mapping):
            raise TribunalError(f"observations[{i}] must be an object")
        test_id = rec.get("test_id")
        if not isinstance(test_id, str) or not test_id.strip():
            raise TribunalError(f"observations[{i}].test_id must be a non-empty string")
        outcome = rec.get("outcome")
        if outcome not in OUTCOMES:
            raise TribunalError(
                f"observations[{i}].outcome must be one of {OUTCOMES}, got {outcome!r}")
        commit = rec.get("commit", "")
        if not isinstance(commit, str):
            raise TribunalError(f"observations[{i}].commit must be a string")
        ts = rec.get("ts", 0)
        if not _is_number(ts):
            raise TribunalError(f"observations[{i}].ts must be a finite number")
        out.append({"test_id": test_id, "outcome": outcome,
                    "commit": commit, "ts": float(ts)})
    return out


def _wilson_interval(successes: int, total: int) -> tuple[float, float]:
    """95% Wilson score interval for a proportion; honest at small n."""
    if total == 0:
        return (0.0, 1.0)
    z = 1.96
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def classify_history(
    observations: Sequence[Mapping[str, Any]],
    *,
    now: float,
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
    quarantine_seconds: float = DEFAULT_QUARANTINE_SECONDS,
) -> dict[str, Any]:
    """Classify every test in ``observations``; verdict per test.

    Returns ``{"verdicts": {test_id: {...}}, "summary": {...}}``.
    An empty history is a named refusal, not an empty success: the
    tribunal cannot certify a suite it has never seen run.
    """
    if not _is_number(now):
        raise TribunalError("now must be a finite number (caller clock)")
    if not isinstance(min_observations, int) or isinstance(min_observations, bool) \
            or min_observations < 1:
        raise TribunalError("min_observations must be a positive int")
    if not _is_number(quarantine_seconds) or quarantine_seconds <= 0:
        raise TribunalError("quarantine_seconds must be positive")
    records = _validate_observations(observations)
    if not records:
        raise TribunalError("observations is empty — no history to judge")

    by_test: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        by_test.setdefault(rec["test_id"], []).append(rec)

    verdicts: dict[str, dict[str, Any]] = {}
    for test_id in sorted(by_test):
        recs = sorted(by_test[test_id], key=lambda r: r["ts"])
        counts = {o: sum(1 for r in recs if r["outcome"] == o) for o in OUTCOMES}
        conclusive = counts["pass"] + counts["fail"]
        # Same-commit pass+fail is the only proof of nondeterminism.
        by_commit: dict[str, set[str]] = {}
        for r in recs:
            if r["commit"] and r["outcome"] in CONCLUSIVE:
                by_commit.setdefault(r["commit"], set()).add(r["outcome"])
        proven_commits = sorted(c for c, s in by_commit.items() if s == {"pass", "fail"})
        # Flip rate over consecutive conclusive outcomes, in time order.
        seq = [r["outcome"] for r in recs if r["outcome"] in CONCLUSIVE]
        flips = sum(1 for a, b in zip(seq, seq[1:]) if a != b)
        flip_rate = flips / (len(seq) - 1) if len(seq) > 1 else 0.0
        fail_lo, fail_hi = _wilson_interval(counts["fail"], conclusive)

        if conclusive < min_observations and not proven_commits:
            classification = "insufficient_evidence"
            reason = (f"{conclusive} conclusive observation(s), "
                      f"need {min_observations} to judge stability")
        elif proven_commits:
            classification = "flaky_proven"
            reason = ("pass and fail at the same commit "
                      f"({', '.join(proven_commits)}): nondeterminism proven")
        elif counts["pass"] and counts["fail"]:
            classification = "flaky_suspect"
            reason = ("pass and fail observed but never at the same commit; "
                      "consistent with a fixed regression — rerun at one "
                      "commit to prove or clear")
        elif counts["fail"]:
            classification = "stable_fail"
            reason = "only failures observed: broken, not flaky"
        else:
            classification = "stable_pass"
            reason = "only passes observed"

        quarantine = None
        if classification == "flaky_proven":
            quarantine = {"until": float(now) + float(quarantine_seconds),
                          "reason": reason}
        verdicts[test_id] = {
            "classification": classification,
            "reason": reason,
            "counts": counts,
            "conclusive": conclusive,
            "proven_commits": proven_commits,
            "flips": flips,
            "flip_rate": round(flip_rate, 4),
            "fail_rate_interval": [round(fail_lo, 4), round(fail_hi, 4)],
            "quarantine": quarantine,
            "last_outcome": recs[-1]["outcome"],
            "last_ts": recs[-1]["ts"],
        }

    summary: dict[str, int] = {}
    for v in verdicts.values():
        summary[v["classification"]] = summary.get(v["classification"], 0) + 1
    return {"verdicts": verdicts, "summary": summary,
            "tests_judged": len(verdicts)}


def gate_verdict(
    failing_test_ids: Sequence[str],
    tribunal: Mapping[str, Any],
    *,
    now: float,
) -> dict[str, Any]:
    """Split a run's failures into blocking vs quarantined.

    A failure blocks unless the tribunal classified the test
    ``flaky_proven`` AND its quarantine has not expired at ``now``.
    Unknown tests block (no history = no pardon), stable_fail blocks
    (broken is broken), suspect blocks (unproven).  Every failure is
    named in exactly one bucket; the verdict is never a bare pass.
    """
    if not _is_number(now):
        raise TribunalError("now must be a finite number (caller clock)")
    if not isinstance(failing_test_ids, Sequence) \
            or isinstance(failing_test_ids, (str, bytes)):
        raise TribunalError("failing_test_ids must be a list of strings")
    if not isinstance(tribunal, Mapping) or not isinstance(
            tribunal.get("verdicts"), Mapping):
        raise TribunalError("tribunal must be a classify_history result")
    verdicts = tribunal["verdicts"]

    blocking: list[dict[str, str]] = []
    quarantined: list[dict[str, str]] = []
    seen: set[str] = set()
    for test_id in failing_test_ids:
        if not isinstance(test_id, str) or not test_id.strip():
            raise TribunalError("failing_test_ids entries must be non-empty strings")
        if test_id in seen:
            continue
        seen.add(test_id)
        v = verdicts.get(test_id)
        if v is None:
            blocking.append({"test_id": test_id,
                             "why": "no tribunal history — unknown tests block"})
        elif v.get("classification") != "flaky_proven":
            blocking.append({"test_id": test_id,
                             "why": f"classified {v.get('classification')}, not proven flaky"})
        else:
            q = v.get("quarantine") or {}
            until = q.get("until")
            if not _is_number(until) or float(now) >= float(until):
                blocking.append({"test_id": test_id,
                                 "why": "quarantine expired — flaky tests do not "
                                        "stay pardoned forever"})
            else:
                quarantined.append({"test_id": test_id,
                                    "why": f"proven flaky, quarantined until {until}"})
    return {
        "verdict": "blocked" if blocking else "clear",
        "blocking": blocking,
        "quarantined": quarantined,
        "failures_named": len(blocking) + len(quarantined),
    }
