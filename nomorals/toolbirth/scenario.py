"""Tool-birth held-out eval: sealed cases, exact compare, honest score.

Held-out means the candidate only ever receives each case's
payload -- expected values never enter the sandbox, never appear
in results, and are bound before evaluation by a commitment hash
over the canonical case set. If sealed cases are edited after
sealing, the commitment stops matching and nothing is evaluated:
tampered proof is named, never scored. Comparison is exact
canonical JSON, so ``1``, ``1.0`` and ``true`` are three different
answers. Scores carry pass/fail counts, a failure breakdown and
regression against a baseline score when one is supplied.

An all-pass held-out run is still labelled ``unverified``: sandbox
proof against sealed cases is not live proof on the owner's phone,
and this module never upgrades the label. No category judgement:
any candidate may be evaluated; controls are owner sovereignty,
anti-hijack (commitment, no expected-value leakage) and
reliability (owner-set timeout, caps and parallelism) only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from .runner import (
    DEFAULT_MAX_OUTPUT_BYTES,
    DEFAULT_TIMEOUT_S,
    RUNNER_FAILURES,
    canonical_json,
    run_candidate,
    source_hash,
)

SCENARIO_FAILURES = RUNNER_FAILURES + ("mismatch",
                                       "commitment_mismatch")
_CASE_FIELDS = {"id", "payload", "expected"}
_COMMITMENT_VERSION = 1
Runner = Callable[..., dict[str, Any]]


def normalize_cases(cases: Any) -> list[dict[str, Any]]:
    """Validate and deep-copy cases; caller mutation cannot reach in.

    Each case is exactly ``{"id", "payload", "expected"}`` with a
    unique label id and JSON-able payload/expected (``None`` is a
    real value; the key must be present). Errors name the case
    index and field only -- never a payload or expected value.
    """
    if isinstance(cases, (str, bytes, dict)) \
            or not isinstance(cases, (list, tuple)):
        raise ValueError("cases must be a list of case objects")
    if not cases:
        raise ValueError("held-out eval needs at least one case; "
                         "zero cases prove nothing")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"case {index} must be an object")
        unknown = sorted(set(case) - _CASE_FIELDS)
        if unknown:
            raise ValueError(
                f"case {index} has unknown field(s): "
                f"{', '.join(unknown)}")
        missing = sorted(_CASE_FIELDS - set(case))
        if missing:
            raise ValueError(
                f"case {index} is missing field(s): "
                f"{', '.join(missing)}")
        case_id = case["id"]
        if not isinstance(case_id, str) or not case_id.strip() \
                or len(case_id) > 256 \
                or any(ord(c) < 32 or ord(c) == 127
                       for c in case_id):
            raise ValueError(f"case {index} id is not a valid label")
        if case_id in seen_ids:
            raise ValueError(f"case {index} id is duplicated")
        seen_ids.add(case_id)
        copied: dict[str, Any] = {"id": case_id}
        for field in ("payload", "expected"):
            try:
                copied[field] = json.loads(
                    canonical_json(case[field]))
            except ValueError:
                raise ValueError(
                    f"case {index} {field} is not JSON-able"
                ) from None
        normalized.append(copied)
    return normalized


def _commitment(normalized: list[dict[str, Any]]) -> str:
    # Sorted by id: the commitment binds the case set, not the
    # order the owner happened to list it in.
    body = {"version": _COMMITMENT_VERSION,
            "cases": sorted(normalized, key=lambda c: c["id"])}
    return hashlib.sha256(
        canonical_json(body).encode("utf-8")).hexdigest()


def commitment_hash(cases: Any) -> str:
    """Commitment over the canonical held-out case set."""
    return _commitment(normalize_cases(cases))


def seal_cases(cases: Any) -> dict[str, Any]:
    """Seal cases under their commitment before any candidate runs.

    The sealed dict holds deep copies; editing them afterwards
    breaks the commitment and evaluation refuses by name.
    """
    normalized = normalize_cases(cases)
    return {
        "sealed": True,
        "version": _COMMITMENT_VERSION,
        "commitment": _commitment(normalized),
        "case_count": len(normalized),
        "cases": normalized,
        "verification": "unverified",
        "note": "held-out cases sealed by commitment; the "
                "candidate receives payloads only, never "
                "expected values",
    }


def verify_commitment(cases: Any, commitment: Any) -> bool:
    """True only if ``commitment`` binds exactly these cases."""
    if not isinstance(commitment, str) or len(commitment) != 64 \
            or any(c not in "0123456789abcdefABCDEF"
                   for c in commitment):
        return False
    raw = cases.get("cases") if isinstance(cases, dict) else cases
    try:
        actual = commitment_hash(raw)
    except ValueError:
        return False
    return hmac.compare_digest(actual, commitment.lower())


def _normalize_baseline(baseline: Any) -> dict[str, Any] | None:
    if baseline is None:
        return None
    if not isinstance(baseline, dict):
        raise ValueError("baseline must be a score object")
    passed = baseline.get("passed")
    total = baseline.get("total")
    rate = baseline.get("pass_rate")
    if passed is not None or total is not None:
        if isinstance(passed, bool) or not isinstance(passed, int) \
                or isinstance(total, bool) \
                or not isinstance(total, int) \
                or total < 1 or not 0 <= passed <= total:
            raise ValueError("baseline passed/total is not a score")
        computed = passed / total
        if rate is not None and (
                isinstance(rate, bool)
                or not isinstance(rate, (int, float))
                or not math.isfinite(rate)
                or abs(rate - computed) > 1e-9):
            raise ValueError("baseline pass_rate disagrees with "
                             "baseline passed/total")
        return {"passed": passed, "total": total,
                "pass_rate": computed}
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) \
            or not math.isfinite(rate) or not 0.0 <= rate <= 1.0:
        raise ValueError("baseline needs passed/total or pass_rate")
    return {"passed": None, "total": None, "pass_rate": float(rate)}


def compare_to_baseline(passed: int, total: int,
                        baseline: Any = None) -> dict[str, Any]:
    """Regression is a strictly lower pass rate than baseline.

    No baseline means regression is unknown (``None``), never a
    silent ``False``. A previous evaluate result dict is a valid
    baseline as-is.
    """
    if isinstance(passed, bool) or not isinstance(passed, int) \
            or isinstance(total, bool) or not isinstance(total, int) \
            or total < 1 or not 0 <= passed <= total:
        raise ValueError("passed/total is not a score")
    base = _normalize_baseline(baseline)
    if base is None:
        return {"baseline": None, "regression": None,
                "improved": None, "delta_passed": None,
                "delta_pass_rate": None}
    rate = passed / total
    delta_rate = rate - base["pass_rate"]
    return {
        "baseline": base,
        "regression": delta_rate < -1e-12,
        "improved": delta_rate > 1e-12,
        "delta_passed": (passed - base["passed"]
                         if base["passed"] is not None else None),
        "delta_pass_rate": delta_rate,
    }


def _evaluate_case(source: str, case: dict[str, Any], *,
                   runner: Runner, timeout_s: float,
                   max_output_bytes: int) -> dict[str, Any]:
    # Payload is re-copied per run and expected never leaves this
    # process; the result names the case and outcome only.
    payload = json.loads(canonical_json(case["payload"]))
    expected = canonical_json(case["expected"])
    try:
        out = runner(source, payload, timeout_s=timeout_s,
                     max_output_bytes=max_output_bytes)
    except Exception:
        out = {"ok": False, "failure": "crash"}
    duration = out.get("duration_ms") if isinstance(out, dict) \
        else None
    if isinstance(duration, bool) \
            or not isinstance(duration, (int, float)) \
            or not math.isfinite(duration):
        duration = None
    record = {"id": case["id"], "status": "fail",
              "failure": "bad_output", "duration_ms": duration}
    if not isinstance(out, dict) \
            or not isinstance(out.get("ok"), bool):
        return record
    if not out["ok"]:
        failure = out.get("failure")
        record["failure"] = failure if failure in RUNNER_FAILURES \
            else "bad_output"
        return record
    try:
        actual = canonical_json(out.get("result"))
    except ValueError:
        return record
    if actual == expected:
        record["status"] = "pass"
        record["failure"] = None
    else:
        record["failure"] = "mismatch"
    return record


def evaluate_candidate(source: str, cases: Any, *,
                       timeout_s: float = DEFAULT_TIMEOUT_S,
                       max_output_bytes: int =
                       DEFAULT_MAX_OUTPUT_BYTES,
                       baseline: Any = None,
                       expected_commitment: str | None = None,
                       max_workers: int = 4,
                       runner: Runner = run_candidate,
                       ) -> dict[str, Any]:
    """Score a candidate against held-out cases, exact compare.

    ``cases`` is a case list or a ``seal_cases`` dict; a sealed
    dict (or ``expected_commitment``) that no longer matches the
    cases evaluates nothing and fails as ``commitment_mismatch``.
    Cases run in parallel up to the owner-set ``max_workers``
    (results stay in case order; a custom ``runner`` must accept
    concurrent calls when ``max_workers`` > 1). Caller errors
    (bad source type, malformed cases/baseline/limits) raise;
    candidate behaviour never does.
    """
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    if isinstance(timeout_s, bool) \
            or not isinstance(timeout_s, (int, float)) \
            or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout_s must be a finite number > 0")
    if isinstance(max_output_bytes, bool) \
            or not isinstance(max_output_bytes, int) \
            or max_output_bytes < 1:
        raise ValueError("max_output_bytes must be an integer >= 1")
    if isinstance(max_workers, bool) \
            or not isinstance(max_workers, int) or max_workers < 1:
        raise ValueError("max_workers must be an integer >= 1")
    base = _normalize_baseline(baseline)
    digest = source_hash(source)

    sealed_commitment: Any = None
    sealed_count: Any = None
    sealed_version: Any = None
    if isinstance(cases, dict):
        if "cases" not in cases or "commitment" not in cases:
            raise ValueError("sealed cases need cases + commitment; "
                             "use seal_cases")
        sealed_commitment = cases["commitment"]
        sealed_count = cases.get("case_count")
        sealed_version = cases.get("version")
        raw_cases = cases["cases"]
    else:
        raw_cases = cases
    normalized = normalize_cases(raw_cases)
    commitment = _commitment(normalized)
    total = len(normalized)

    def shell(**overrides: Any) -> dict[str, Any]:
        result = {
            "ok": False,
            "evaluated": False,
            "all_passed": False,
            "failure": None,
            "total": total,
            "passed": 0,
            "failed": 0,
            "not_evaluated": total,
            "pass_rate": 0.0,
            "failures": {kind: 0 for kind in
                         RUNNER_FAILURES + ("mismatch",)},
            "case_results": [],
            "commitment": commitment,
            "source_hash": digest,
            "baseline": base,
            "regression": None,
            "improved": None,
            "delta_passed": None,
            "delta_pass_rate": None,
            "verification": "unverified",
            "proof_level": "held_out_sandbox_unverified_live",
            "provenance": "toolbirth scenario",
            "note": "held-out sandbox eval only; unverified, "
                    "not live proof",
        }
        result.update(overrides)
        return result

    def commitment_matches(value: Any) -> bool:
        return isinstance(value, str) and hmac.compare_digest(
            value.lower(), commitment)

    if (sealed_commitment is not None
            and not commitment_matches(sealed_commitment)) \
            or (expected_commitment is not None
                and not commitment_matches(expected_commitment)) \
            or (sealed_count is not None
                and (isinstance(sealed_count, bool)
                     or sealed_count != total)) \
            or (sealed_version is not None
                and (isinstance(sealed_version, bool)
                     or sealed_version != _COMMITMENT_VERSION)):
        return shell(failure="commitment_mismatch")

    workers = min(max_workers, total)
    if workers == 1:
        records = [_evaluate_case(
            source, case, runner=runner, timeout_s=timeout_s,
            max_output_bytes=max_output_bytes)
            for case in normalized]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            records = list(pool.map(
                lambda case: _evaluate_case(
                    source, case, runner=runner,
                    timeout_s=timeout_s,
                    max_output_bytes=max_output_bytes),
                normalized))

    passed = sum(1 for r in records if r["status"] == "pass")
    failures = {kind: 0 for kind in RUNNER_FAILURES + ("mismatch",)}
    for record in records:
        if record["failure"] is not None:
            failures[record["failure"]] += 1
    comparison = compare_to_baseline(passed, total, base)
    return shell(
        ok=passed == total,
        evaluated=True,
        all_passed=passed == total,
        failure=None if passed == total else "held_out_failed",
        passed=passed,
        failed=total - passed,
        not_evaluated=0,
        pass_rate=passed / total,
        failures=failures,
        case_results=records,
        **comparison,
    )


__all__ = ["SCENARIO_FAILURES", "commitment_hash",
           "compare_to_baseline", "evaluate_candidate",
           "normalize_cases", "seal_cases", "verify_commitment"]
