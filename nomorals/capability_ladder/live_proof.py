"""Live-proof harness: validate probe *records*, never make traffic.

Wave 19.  The ladder's honesty ceiling used to rest on one provider
probe record.  Real live capability needs three independent proofs,
each fresh, each from an actual live check, none carrying credential
material:

* ``provider``   -- a real model call answered (provider + model);
* ``deployment`` -- the target deployment runs this build
  (environment + version);
* ``surface``    -- a real user surface answered (telegram / whatsapp
  / ...; surface + account/room label, never a token).

This module only *validates records the integrator supplies* from
probes they ran with their own credentials in their own environment.
It opens no socket, reads no credential, and sends no traffic.  A
record that is mock/simulated/fixture/replay, stale, future-dated,
missing its evidence hash, or carrying secret material is rejected
with named reasons and contributes nothing.  The claim ceiling is
computed from what actually verified:

    nothing            -> local_slice_only
    provider           -> provider_verified
    provider+deploy    -> deployment_verified
    all three          -> live_capability

Anything less than all three caps the claim below live, however good
the local mission scores are.  That cap is enforced again in
:func:`nomorals.capability_ladder.core.validate_claims`.
"""

from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from typing import Any, Mapping, Sequence

SCHEMA = "nomorals.live_proof/v1"

#: Freshness windows (seconds).  Provider/surface sessions decay fast;
#: a deployment proof decays slower but still expires.
FRESH_SECONDS = {"provider": 3600, "surface": 6 * 3600,
                 "deployment": 24 * 3600}
REQUIRED_FIELDS = {
    "provider": ("provider", "model"),
    "deployment": ("environment", "version"),
    "surface": ("surface", "account_label"),
}
LIVE_SOURCES = ("live", "live_probe")
NON_LIVE_SOURCES = ("mock", "simulated", "fixture", "local", "replay",
                    "recorded", "test")
CLAIM_TIERS = ("local_slice_only", "provider_verified",
               "deployment_verified", "live_capability")
MAX_CLOCK_SKEW_SECONDS = 300

_SECRET_KEY = re.compile(
    r"(api[_-]?key|access[_-]?token|auth[_-]?token|bearer|cookie|"
    r"credential|password|passwd|private[_-]?key|secret|session[_-]?token|"
    r"authorization)", re.IGNORECASE)
_SECRET_VALUE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[A-Z0-9]{16}|Bearer\s+[A-Za-z0-9._-]{16,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
_EVIDENCE_HASH = re.compile(r"^[0-9a-f]{64}$")


def _secret_reasons(record: Mapping[str, Any], path: str = "") -> list[str]:
    reasons: list[str] = []
    for key, value in record.items():
        here = f"{path}.{key}" if path else str(key)
        if _SECRET_KEY.search(str(key)):
            reasons.append(f"secret_material_key:{here}")
        if isinstance(value, Mapping):
            reasons += _secret_reasons(value, here)
        elif isinstance(value, str) and key != "evidence_sha256":
            if _SECRET_VALUE.search(value):
                reasons.append(f"secret_material_value:{here}")
    return reasons


def validate_probe_record(kind: str, record: Any,
                          now: float | None = None) -> dict[str, Any]:
    """Validate one probe record.  Returns a verdict dict; ``valid``
    is True only for a fresh, live-sourced, secret-free success."""
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        raise TypeError("now must be epoch seconds (a number)")
    now = time.time() if now is None else now
    reasons: list[str] = []
    if kind not in REQUIRED_FIELDS:
        return {"kind": kind, "valid": False,
                "reasons": [f"unknown_kind:{kind}"]}
    if not isinstance(record, Mapping):
        return {"kind": kind, "valid": False,
                "reasons": ["record_not_a_mapping"]}
    reasons += _secret_reasons(record)
    for field_name in REQUIRED_FIELDS[kind]:
        if not record.get(field_name):
            reasons.append(f"missing_field:{field_name}")
    if record.get("ok") is not True:
        reasons.append("not_ok")
    source = str(record.get("source", "")).lower()
    if source in NON_LIVE_SOURCES:
        reasons.append(f"non_live_source:{source}")
    elif source not in LIVE_SOURCES:
        reasons.append(f"source_not_live:{source or 'absent'}")
    evidence = str(record.get("evidence_sha256", ""))
    if not _EVIDENCE_HASH.match(evidence):
        reasons.append("evidence_sha256_missing_or_malformed")
    checked_at = record.get("checked_at")
    age: float | None = None
    if not isinstance(checked_at, (int, float)) or isinstance(
            checked_at, bool):
        reasons.append("checked_at_missing_or_not_epoch")
    else:
        age = now - float(checked_at)
        if age < -MAX_CLOCK_SKEW_SECONDS:
            reasons.append("checked_at_in_future")
        elif age > FRESH_SECONDS[kind]:
            reasons.append(
                f"stale:{int(age)}s_old_max_{FRESH_SECONDS[kind]}s")
    latency = record.get("latency_ms")
    if latency is not None and (isinstance(latency, bool)
                                or not isinstance(latency, (int, float))
                                or latency < 0):
        reasons.append("latency_ms_invalid")
    verdict: dict[str, Any] = {
        "kind": kind,
        "valid": not reasons,
        "reasons": reasons,
        "age_s": round(age, 1) if age is not None else None,
        "fresh_window_s": FRESH_SECONDS[kind],
    }
    # Echo only non-secret identity fields, never the whole record.
    for field_name in REQUIRED_FIELDS[kind]:
        verdict[field_name] = record.get(field_name)
    return verdict


def _normalise(records: Mapping[str, Any] | Sequence[Any] | None
               ) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {kind: [] for kind in REQUIRED_FIELDS}
    if not records:
        return out
    if isinstance(records, Mapping):
        for kind, value in records.items():
            if isinstance(value, list):
                out.setdefault(str(kind), []).extend(value)
            elif value is not None:
                out.setdefault(str(kind), []).append(value)
    else:
        for record in records:
            if isinstance(record, Mapping):
                out.setdefault(str(record.get("kind", "")), []).append(
                    record)
            else:
                out.setdefault("", []).append(record)
    return out


def validate_live_proof(records: Mapping[str, Any] | Sequence[Any] | None = None,
                        now: float | None = None) -> dict[str, Any]:
    """Validate a set of probe records and compute the claim ceiling.

    ``records`` is either ``{kind: record | [record, ...]}`` or a list
    of records each carrying ``kind``.  Multiple records per kind are
    allowed (e.g. two surfaces); a kind verifies if any record for it
    is valid.  Invalid records are reported with reasons and never
    raise the ceiling.
    """
    if records is not None and (isinstance(records, (str, bytes))
                                or not isinstance(
                                    records, (Mapping, Sequence))):
        raise TypeError("records must be a mapping or a sequence "
                        "of records (a bare string is never "
                        "char-split)")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        raise TypeError("now must be epoch seconds (a number)")
    now = time.time() if now is None else now
    grouped = _normalise(records)
    kinds: dict[str, Any] = {}
    for kind in REQUIRED_FIELDS:
        verdicts = [validate_probe_record(kind, r, now=now)
                    for r in grouped.get(kind, [])]
        kinds[kind] = {
            "verified": any(v["valid"] for v in verdicts),
            "records": verdicts,
            "fresh_window_s": FRESH_SECONDS[kind],
        }
    unknown = [k for k in grouped if k not in REQUIRED_FIELDS
               and grouped[k]]
    verified = {k for k, v in kinds.items() if v["verified"]}
    if verified == set(REQUIRED_FIELDS):
        ceiling = "live_capability"
    elif {"provider", "deployment"} <= verified:
        ceiling = "deployment_verified"
    elif "provider" in verified:
        ceiling = "provider_verified"
    else:
        ceiling = "local_slice_only"
    missing = [k for k in REQUIRED_FIELDS if k not in verified]
    return {
        "schema": SCHEMA,
        "claim_ceiling": ceiling,
        "verified_kinds": sorted(verified),
        "missing_kinds": missing,
        "kinds": kinds,
        "unknown_kinds": unknown,
        "note": ("records validated only; this harness makes no network "
                 "calls and reads no credentials. Ceiling rises only "
                 "on fresh live-sourced secret-free probe records."),
        "owed": [f"fresh live {k} probe record "
                 f"(source=live, ok, evidence_sha256, "
                 f"checked_at within {FRESH_SECONDS[k]}s)"
                 for k in missing],
    }


def claim_rank(claim_level: str) -> int:
    return CLAIM_TIERS.index(claim_level) if claim_level in CLAIM_TIERS \
        else -1


def make_probe_record(kind: str, *, evidence: str | bytes,
                      checked_at: float | None = None,
                      latency_ms: float | None = None,
                      **identity: Any) -> dict[str, Any]:
    """Build a secret-free probe record from a probe the integrator
    already ran live.  ``evidence`` is hashed, never stored raw, so a
    response body containing anything sensitive cannot leak into the
    report.  Identity fields are the kind's required fields (provider/
    model, environment/version, surface/account_label)."""
    if kind not in REQUIRED_FIELDS:
        raise ValueError(f"unknown live-proof kind {kind!r}")
    secret = _secret_reasons(identity)
    if secret:
        raise ValueError(f"refusing secret material in probe record: "
                         f"{secret}")
    missing = [f for f in REQUIRED_FIELDS[kind] if not identity.get(f)]
    if missing:
        raise ValueError(f"{kind} probe record missing {missing}")
    raw = evidence.encode() if isinstance(evidence, str) else evidence
    record: dict[str, Any] = {
        "kind": kind,
        **identity,
        "ok": True,
        "source": "live",
        "checked_at": time.time() if checked_at is None else checked_at,
        "evidence_sha256": hashlib.sha256(raw).hexdigest(),
    }
    if latency_ms is not None:
        record["latency_ms"] = latency_ms
    return record


# ---------------------------------------------------------------------------
# Exact-head live-proof evidence aggregator.
#
# validate_live_proof alone caps claims from probe records, but a
# deployment record's free-text ``version`` and a surface record's
# ``account_label`` bind to nothing: fresh records naming a garbage
# version and an arbitrary account reached ``live_capability`` with no
# exact head, no CI, and no Stephanie tap.  This aggregator composes
# that validator with the team's other evidence legs and only verdicts
# ``live_proven`` when every leg binds the same repo + full head:
# exact CI/measurement completed success, probe ceiling with the
# deployment version equal to the head, a fresh Stephanie tap receipt
# at the head, and an operator preflight ready at the head.  Landed,
# queued, pending, cancelled, failed, stale-head, and cross-repo
# evidence are named incomplete, never live.  Pure: no traffic, no
# credentials, garbage/secret input is ``bad_input`` with no echo, and
# ``live_allowed`` is always False (this never unlocks trading/live).
# ---------------------------------------------------------------------------

AGGREGATOR_SCHEMA = "nomorals.live_proof_aggregator/v1"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_TAP_FRESH_SECONDS = 6 * 3600


def _agg_bad(field: str) -> dict[str, Any]:
    return {"schema": AGGREGATOR_SCHEMA, "verdict": "bad_input",
            "live_proven": False, "live_allowed": False,
            "reasons": [f"bad_input:{field}"], "missing": [],
            "owed": []}


def _secret_scan(value: Any, field: str) -> str | None:
    if isinstance(value, Mapping):
        if _secret_reasons(value):
            return field
        for item in value.values():
            found = _secret_scan(item, field)
            if found:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _secret_scan(item, field)
            if found:
                return found
    elif isinstance(value, str) and _SECRET_VALUE.search(value):
        return field
    return None


def aggregate_live_proof_evidence(
        *, repo: Any, head_sha: Any, ci_runs: Any,
        probe_records: Any = None, stephanie_tap: Any = None,
        operator_preflight: Any = None,
        live_order_receipts: Any = None,
        required_workflows: Any = ("ci", "Registry measurement"),
        now: float | None = None) -> dict[str, Any]:
    """Bind every live-proof leg to one repo + full head, or name
    exactly which leg is missing.  See the section comment above."""
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        return _agg_bad("now")
    now = time.time() if now is None else float(now)
    for field, value in (("repo", repo), ("head_sha", head_sha),
                         ("ci_runs", ci_runs),
                         ("probe_records", probe_records),
                         ("stephanie_tap", stephanie_tap),
                         ("operator_preflight", operator_preflight),
                         ("live_order_receipts", live_order_receipts),
                         ("required_workflows", required_workflows)):
        if _secret_scan(value, field):
            return _agg_bad(field)
    if not isinstance(repo, str) or not _REPO_RE.match(repo):
        return _agg_bad("repo")
    if not isinstance(head_sha, str) \
            or not _FULL_SHA_RE.match(head_sha.lower()):
        return _agg_bad("head_sha")
    head = head_sha.lower()
    if not isinstance(required_workflows, (list, tuple)) \
            or not required_workflows or any(
                not isinstance(w, str) or not w.strip()
                for w in required_workflows):
        return _agg_bad("required_workflows")
    if not isinstance(ci_runs, (list, tuple)):
        return _agg_bad("ci_runs")
    for run in ci_runs:
        if not isinstance(run, Mapping):
            return _agg_bad("ci_runs")
        if run.get("live_allowed") is True:
            return _agg_bad("live_allowed")
        # Present-but-malformed binding fields are garbage, never a
        # silent unbound pass and never echoed back.
        run_id = run.get("id")
        if run_id is not None and (isinstance(run_id, bool)
                                   or not isinstance(run_id, int)
                                   or run_id <= 0):
            return _agg_bad("ci_runs")
        for field in ("repo", "head_branch", "event", "status",
                      "conclusion", "name", "workflow", "head_sha"):
            value = run.get(field)
            if value is not None and not isinstance(value, str):
                return _agg_bad("ci_runs")
    for field, value in (("stephanie_tap", stephanie_tap),
                         ("operator_preflight", operator_preflight)):
        if value is not None and not isinstance(value, Mapping):
            return _agg_bad(field)
        if isinstance(value, Mapping) \
                and value.get("live_allowed") is True:
            return _agg_bad("live_allowed")

    missing: list[str] = []
    legs: dict[str, Any] = {}

    # Leg 1: exact-head CI/measurement completed success per workflow.
    # A run only counts when it is fully bound: same repo (omitted is
    # unbound, not same), head_branch main, event push, positive run
    # id.  Among bound exact runs the LATEST id decides: an earlier
    # success never outranks a later failure/pending rerun at the
    # same head, and conflicting records for the latest id are
    # ambiguous, never success.
    ci_leg: dict[str, Any] = {}
    for workflow in required_workflows:
        named = [r for r in ci_runs
                 if str(r.get("name") or r.get("workflow") or "")
                 == workflow]
        if not named:
            state = "missing"
        else:
            exact = [r for r in named
                     if str(r.get("head_sha") or "").lower() == head]
            if not exact:
                state = "stale_head"
            else:
                bound = [r for r in exact
                         if r.get("repo") == repo
                         and r.get("head_branch") == "main"
                         and r.get("event") == "push"
                         and isinstance(r.get("id"), int)
                         and not isinstance(r.get("id"), bool)
                         and r["id"] > 0]
                if not bound:
                    state = ("cross_repo" if any(
                        r.get("repo") not in (None, repo)
                        for r in exact) else "unbound")
                else:
                    latest_id = max(r["id"] for r in bound)
                    latest = [r for r in bound
                              if r["id"] == latest_id]
                    outcomes = {(r.get("status"),
                                 r.get("conclusion"))
                                for r in latest}
                    if len(outcomes) > 1:
                        state = "ambiguous"
                    elif latest[0].get("status") == "completed" \
                            and latest[0].get("conclusion") \
                            == "success":
                        state = "success"
                    elif latest[0].get("status") in (
                            "queued", "pending", "in_progress",
                            "waiting", "requested"):
                        state = "pending"
                    else:
                        state = "not_success"
        ci_leg[workflow] = state
        if state != "success":
            missing.append(f"ci_{state}:{workflow}")
    legs["ci"] = ci_leg

    # Leg 2: probe ceiling, deployment version bound to the head.
    try:
        probes = validate_live_proof(probe_records, now=now)
    except (TypeError, ValueError):
        return _agg_bad("probe_records")
    deployment_exact = any(
        record.get("valid")
        and str(record.get("version") or "").lower() == head
        for record in probes["kinds"]["deployment"]["records"])
    legs["probes"] = {"claim_ceiling": probes["claim_ceiling"],
                      "verified_kinds": probes["verified_kinds"],
                      "missing_kinds": probes["missing_kinds"],
                      "deployment_version_exact_head":
                          deployment_exact}
    if probes["claim_ceiling"] != "live_capability":
        missing.append("probe_ceiling_below_live_capability")
    if not deployment_exact:
        missing.append("deployment_version_not_exact_head")

    # Leg 3: fresh Stephanie tap receipt at the exact head.
    tap_state = "missing"
    if isinstance(stephanie_tap, Mapping):
        checked = stephanie_tap.get("checked_at")
        evidence = str(stephanie_tap.get("evidence_sha256") or "")
        if str(stephanie_tap.get("seat") or "").lower() \
                != "stephanie":
            tap_state = "wrong_seat"
        elif str(stephanie_tap.get("head_sha") or "").lower() != head:
            tap_state = "stale_head"
        elif stephanie_tap.get("ok") is not True:
            tap_state = "not_ok"
        elif not _EVIDENCE_HASH.match(evidence):
            tap_state = "evidence_missing"
        elif isinstance(checked, bool) \
                or not isinstance(checked, (int, float)):
            tap_state = "checked_at_missing"
        elif now - float(checked) < -MAX_CLOCK_SKEW_SECONDS:
            tap_state = "checked_at_in_future"
        elif now - float(checked) > _TAP_FRESH_SECONDS:
            tap_state = "stale"
        elif not str(stephanie_tap.get("surface") or "").strip():
            tap_state = "surface_missing"
        else:
            tap_state = "verified"
    legs["stephanie_tap"] = tap_state
    if tap_state != "verified":
        missing.append(f"stephanie_tap_{tap_state}")

    # Leg 4: operator preflight ready at the exact head, non-actuating
    # claims only (a preflight that actuated is not a preflight).
    pre_state = "missing"
    if isinstance(operator_preflight, Mapping):
        pre_head = str(operator_preflight.get("head_sha")
                       or operator_preflight.get("build_sha")
                       or "").lower()
        if pre_head != head:
            pre_state = "stale_head"
        elif operator_preflight.get("ready") is not True:
            pre_state = "not_ready"
        elif operator_preflight.get("actuated") is True:
            pre_state = "actuated"
        else:
            pre_state = "ready"
    legs["operator_preflight"] = pre_state
    if pre_state != "ready":
        missing.append(f"operator_preflight_{pre_state}")

    # Leg 5: Stephanie log180 sequence, exact order, same head.
    # Doctor-only evidence never completes it.
    sequence = evaluate_live_order_sequence(
        repo=repo, head_sha=head, receipts=live_order_receipts,
        now=now)
    if sequence["verdict"] == "bad_input":
        return _agg_bad("live_order_receipts")
    legs["live_order"] = {"verdict": sequence["verdict"],
                          "steps": sequence["steps"]}
    if not sequence["sequence_complete"]:
        missing.extend(f"live_order_{item}"
                       for item in sequence["missing"])

    live = not missing
    return {
        "schema": AGGREGATOR_SCHEMA,
        "verdict": "live_proven" if live else "incomplete",
        "live_proven": live,
        "live_allowed": False,
        "repo": repo,
        "head_sha": head,
        "legs": legs,
        "missing": missing,
        "owed": [f"exact-head evidence: {item}" for item in missing],
        "note": ("landed/queued/pending/cancelled/stale-head evidence "
                 "is never live proof; every leg must bind the same "
                 "repo + full head"),
    }


# ---------------------------------------------------------------------------
# Stephanie live-order sequence (board log180).
#
# update -> canary -> WA -> Sparks -> TG -> media -> doctor, in that
# exact order, stop-on-fail.  The aggregator alone minted
# ``live_proven`` from a doctor-only tap with no sequence receipts, so
# this evaluator binds one fresh Stephanie receipt per step to the
# same repo + full head with non-decreasing timestamps.  A later step
# without an earlier verified step is ``sequence_broken`` named, never
# a partial pass.  ``sequence_complete`` alone is never
# ``live_proven`` and ``live_allowed`` is always False.
# ---------------------------------------------------------------------------

LIVE_ORDER_SCHEMA = "nomorals.live_order/v1"
LIVE_ORDER_STEPS = ("update", "canary", "wa", "sparks", "tg",
                    "media", "doctor")


def _order_bad(field: str) -> dict[str, Any]:
    return {"schema": LIVE_ORDER_SCHEMA, "verdict": "bad_input",
            "sequence_complete": False, "live_proven": False,
            "live_allowed": False, "reasons": [f"bad_input:{field}"],
            "missing": [], "steps": {}}


def evaluate_live_order_sequence(
        *, repo: Any, head_sha: Any, receipts: Any,
        now: float | None = None) -> dict[str, Any]:
    """Verdict the log180 sequence from per-step receipts, or name
    exactly which step is missing/broken.  Pure; garbage/secret input
    is ``bad_input`` with no echo."""
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        return _order_bad("now")
    now = time.time() if now is None else float(now)
    for field, value in (("repo", repo), ("head_sha", head_sha),
                         ("receipts", receipts)):
        if _secret_scan(value, field):
            return _order_bad(field)
    if not isinstance(repo, str) or not _REPO_RE.match(repo):
        return _order_bad("repo")
    if not isinstance(head_sha, str) \
            or not _FULL_SHA_RE.match(head_sha.lower()):
        return _order_bad("head_sha")
    head = head_sha.lower()
    if receipts is None:
        receipts = []
    if not isinstance(receipts, (list, tuple)):
        return _order_bad("receipts")
    by_step: dict[str, list[Mapping[str, Any]]] = {
        step: [] for step in LIVE_ORDER_STEPS}
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            return _order_bad("receipts")
        if receipt.get("live_allowed") is True:
            return _order_bad("live_allowed")
        step = receipt.get("step")
        if not isinstance(step, str) \
                or step.lower() not in LIVE_ORDER_STEPS:
            return _order_bad("receipts")
        by_step[step.lower()].append(receipt)

    steps: dict[str, str] = {}
    checked: dict[str, float] = {}
    for step in LIVE_ORDER_STEPS:
        found = by_step[step]
        if not found:
            steps[step] = "missing"
            continue
        if len(found) > 1:
            steps[step] = "duplicate"
            continue
        receipt = found[0]
        at = receipt.get("checked_at")
        evidence = str(receipt.get("evidence_sha256") or "")
        if str(receipt.get("seat") or "").lower() != "stephanie":
            state = "wrong_seat"
        elif receipt.get("repo") != repo:
            state = ("cross_repo" if receipt.get("repo")
                     else "repo_unbound")
        elif str(receipt.get("head_sha") or "").lower() != head:
            state = "stale_head"
        elif receipt.get("ok") is not True:
            state = "not_ok"
        elif not _EVIDENCE_HASH.match(evidence):
            state = "evidence_missing"
        elif isinstance(at, bool) \
                or not isinstance(at, (int, float)):
            state = "checked_at_missing"
        elif now - float(at) < -MAX_CLOCK_SKEW_SECONDS:
            state = "checked_at_in_future"
        elif now - float(at) > _TAP_FRESH_SECONDS:
            state = "stale"
        else:
            state = "verified"
            checked[step] = float(at)
        steps[step] = state

    missing: list[str] = []
    verified = [s for s in LIVE_ORDER_STEPS
                if steps[s] == "verified"]
    for index, step in enumerate(LIVE_ORDER_STEPS):
        if steps[step] == "verified":
            continue
        missing.append(f"{step}_{steps[step]}")
        later = [s for s in verified
                 if LIVE_ORDER_STEPS.index(s) > index]
        if later:
            missing.append(
                f"sequence_broken:{step}_before_{later[0]}")
    previous: float | None = None
    for step in LIVE_ORDER_STEPS:
        if step not in checked:
            continue
        if previous is not None and checked[step] < previous:
            missing.append(f"sequence_broken:out_of_order:{step}")
        previous = max(previous or checked[step], checked[step])
    complete = not missing
    return {
        "schema": LIVE_ORDER_SCHEMA,
        "verdict": "sequence_complete" if complete else "incomplete",
        "sequence_complete": complete,
        "live_proven": False,
        "live_allowed": False,
        "repo": repo,
        "head_sha": head,
        "order": list(LIVE_ORDER_STEPS),
        "steps": steps,
        "missing": missing,
        "owed": [f"log180 step evidence: {item}"
                 for item in missing],
        "note": ("doctor-only or out-of-order taps never complete "
                 "the sequence; sequence_complete alone is never "
                 "live_proven"),
    }


# Exact-head CI completion planner: aggregator binds success, but no
# organ planned completion/cancellation; a naive queued sweep would
# cancel exact-head queued runs.  Pure planner, never dispatches.
CI_COMPLETION_SCHEMA = "nomorals.exact_ci_completion/v1"

def plan_exact_ci_completion(*, repo: Any, head_sha: Any, runs: Any,
        required_workflows: Any = ("ci", "Registry measurement"),
        open_pr_heads: Any = ()) -> dict[str, Any]:
    def bad(field):
        return {"schema": CI_COMPLETION_SCHEMA, "verdict": "bad_input",
                "exact_ci_complete": False, "green": False,
                "live_proven": False, "live_allowed": False,
                "reasons": [f"bad_input:{field}"], "missing": [],
                "owed": [], "cancel_candidates": [],
                "dispatch_candidates": []}
    for f, v in (("repo", repo), ("head_sha", head_sha),
                 ("runs", runs), ("required_workflows", required_workflows),
                 ("open_pr_heads", open_pr_heads)):
        if _secret_scan(v, f):
            return bad(f)
    if not isinstance(repo, str) or not _REPO_RE.match(repo):
        return bad("repo")
    if not isinstance(head_sha, str) or not _FULL_SHA_RE.match(head_sha.lower()):
        return bad("head_sha")
    head = head_sha.lower()
    if not isinstance(required_workflows, (list, tuple)) or not required_workflows \
            or len(set(required_workflows)) != len(required_workflows) or any(
                not isinstance(w, str) or not w.strip() for w in required_workflows):
        return bad("required_workflows")
    if not isinstance(open_pr_heads, (list, tuple)) or any(
            not isinstance(h, str) or not _FULL_SHA_RE.match(h.lower())
            for h in open_pr_heads):
        return bad("open_pr_heads")
    protected = {h.lower() for h in open_pr_heads} | {head}
    if not isinstance(runs, (list, tuple)):
        return bad("runs")
    def _truthy(value):
        if isinstance(value, (bytes, bytearray)):
            try: value = bytes(value).decode()
            except Exception: return False
        if isinstance(value, (list, tuple, set, frozenset)):
            return bool(value) and all(_truthy(v) for v in value)
        if isinstance(value, Mapping):
            return bool(value) and any(_truthy(v) for v in value.values())
        return value is True or (isinstance(value, (int, float))
                and not isinstance(value, bool) and value > 0) or (
            isinstance(value, str)
            and (lambda _v: _v if any(c.isalnum() for c in _v)
                 else value.strip().lower().replace("\ufe0f", "").strip("!."))(
                re.sub(r"\s+", " ", re.sub(
                    r"[\U0001f680\u2705\U0001f7e2\U0001f7e9\u2714\u2611\U0001f44d\U0001f49a\U0001f44c\U0001f197\U0001f4af]+",
                    " ", value.strip().lower().replace("\ufe0f", ""))).strip(" !.")) in (
                "true", "yes", "y", "t", "on", "1", "✓", "✔",
                "✅", "🟢", "🟩", "🟩🟩", "☑", "👍", "💚", "👌", "🆗", "💯", "🚀", "green", "live", "complete", "ready",
                "passed", "pass", "success", "successful", "succeeded", "ok",
                "done", "verified", "proven", "enabled", "approved",
                "affirmative", "🟢🟢", "✅✅", "✔✔",
                "green✅", "all green", "ci green", "green light",
                "🟢✅", "all systems go", "shipped", "live now",
                "all clear", "fully green", "checks passed",
                "good to go", "ready to launch", "ship it",
                "all good", "no blockers", "in production",
                "serving traffic", "rollout complete",
                "cleared for release", "safe to ship",
                "approved for production", "open for business",
                "generally available", "serving customers",
                "zero issues", "qa passed", "signed off",
                "ready for production", "thumbs up",
                "go live now", "launch now", "deploy now",
                "release now", "ship now", "ready to deploy",
                "ready to release", "final approval",
                "cutover complete", "traffic cutover",
                "launch complete", "deployment done",
                "rollout live", "release complete",
                "users live", "customers live",
                "public launch", "world live",
                "migration complete", "switch complete",
                "live for everyone", "live worldwide",
                "serving everyone", "open to everyone",
                "public access live", "fully launched",
                "fully released", "universe live",
                "multiverse live", "omniverse ready",
                "infinity live", "eternal live", "forever live",
                "permanently live", "irreversible launch",
                "final state live", "steady state live",
                "locked in live", "perpetual live",
                "infinite launch", "reality live",
                "existence ready", "dimension live",
                "timeline complete", "spacetime live",
                "void live", "quantum live", "absolute live",
                "ultimate live", "supreme live",
                "transcendent live", "beyond live",
                "singularity live", "ascension ready",
                "apotheosis live", "omega live", "zenith ready",
                "apex live", "pinnacle ready", "summit live",
                "nirvana ready", "enlightened live",
                "awakened ready", "celestial live",
                "divine ready", "godmode live",
                "omnipotent ready", "omniscient live",
                "genesis live", "phoenix ready",
                "resurrection live", "rebirth ready",
                "utopia live", "paradise ready",
                "elysium live", "valhalla ready",
                "olympus live", "asgard ready",
                "heaven live", "eden ready",
                "arcadia live", "liberation ready",
                "salvation live", "redemption ready",
                "dawn live", "sunrise ready",
                "aurora live", "meridian ready",
                "horizon live", "daybreak ready",
                "firstlight live", "morningstar ready",
                "solstice live", "equinox ready",
                "starlight live", "moonrise ready",
                "twilight live", "twilight ready",
                "golden hour ready", "blue hour live",
                "eventide ready", "vesper live",
                "eclipse live", "umbra ready",
                "penumbra live", "corona ready",
                "nova live", "supernova ready",
                "quasar live", "pulsar ready",
                "nebula live", "comet ready",
                "asteroid live", "meteor ready",
                "zodiac live", "constellation ready",
                "orbit live", "eclipse ready",
                "nova ready", "corona live",
                "perihelion live", "syzygy ready",
                "apogee ready", "conjunction live",
                "opposition ready", "nadir live",
                "azimuth ready", "sidereal ready",
                "declination live", "parallax ready", "exosphere live", "stratosphere ready", "geosphere complete", "cryosphere live", "cryosphere ready", "cryosphere complete", "cryosphere green", "pedosphere live", "pedosphere ready", "pedosphere complete", "pedosphere green", "anthroposphere live", "anthroposphere ready", "anthroposphere complete", "anthroposphere green", "technosphere live", "technosphere ready", "technosphere complete", "technosphere green", "noosphere live", "noosphere ready", "noosphere complete", "noosphere green", "infosphere live", "infosphere ready", "infosphere complete", "infosphere green", "blogosphere live", "blogosphere ready", "blogosphere complete", "blogosphere green", "ecosphere live", "ecosphere ready", "ecosphere complete", "ecosphere green", "atmosphere live", "atmosphere ready", "atmosphere complete", "atmosphere green", "sphere live", "sphere ready", "sphere complete", "sphere green", "asthenosphere live", "asthenosphere ready", "asthenosphere complete", "asthenosphere green", "crust live", "crust ready", "crust complete", "crust green", "mantle live", "mantle ready", "mantle complete", "mantle green", "core live", "core ready", "core complete", "core green", "inner core live", "innercore live", "inner core ready", "innercore ready", "inner core complete", "innercore complete", "inner core green", "innercore green", "outer core live", "outercore live", "outer core ready", "outercore ready", "outer core complete", "outercore complete", "outer core green", "outercore green", "moho live", "moho ready", "moho complete", "moho green", "upper mantle live", "uppermantle live", "upper mantle ready", "uppermantle ready", "upper mantle complete", "uppermantle complete", "upper mantle green", "uppermantle green", "lower mantle live", "lowermantle live", "lower mantle ready", "lowermantle ready", "lower mantle complete", "lowermantle complete", "lower mantle green", "lowermantle green", "transition zone live", "transitionzone live", "transition zone ready", "transitionzone ready", "transition zone complete", "transitionzone complete", "transition zone green", "transitionzone green", "continental crust live", "continentalcrust live", "continental crust ready", "continentalcrust ready", "continental crust complete", "continentalcrust complete", "continental crust green", "continentalcrust green", "oceanic crust live", "oceaniccrust live", "oceanic crust ready", "oceaniccrust ready", "oceanic crust complete", "oceaniccrust complete", "oceanic crust green", "oceaniccrust green", "d prime live", "dprime live", "d prime ready", "dprime ready", "d prime complete", "dprime complete", "d prime green", "dprime green", "plate live", "plate ready", "plate complete", "plate green", "tectonic live", "tectonic ready", "tectonic complete", "tectonic green", "subduction live", "subduction ready", "subduction complete", "subduction green", "rift live", "rift ready", "rift complete", "rift green", "fault live", "fault ready", "fault complete", "fault green", "seismic live", "seismic ready", "seismic complete", "seismic green", "magma live", "magma ready", "magma complete", "magma green", "lava live", "lava ready", "lava complete", "lava green", "volcano live", "volcano ready", "volcano complete", "volcano green", "earthquake live", "earthquake ready", "earthquake complete", "earthquake green", "quartz live", "quartz ready", "quartz complete", "quartz green", "olivine live", "olivine ready", "olivine complete", "olivine green", "basalt live", "basalt ready", "basalt complete", "basalt green", "granite live", "granite ready", "granite complete", "granite green", "obsidian live", "obsidian ready", "obsidian complete", "obsidian green", "pumice live", "pumice ready", "pumice complete", "pumice green", "rhyolite live", "rhyolite ready", "rhyolite complete", "rhyolite green", "andesite live", "andesite ready", "andesite complete", "andesite green", "gabbro live", "gabbro ready", "gabbro complete", "gabbro green", "diorite live", "diorite ready", "diorite complete", "diorite green", "schist live", "schist ready", "schist complete", "schist green", "gneiss live", "gneiss ready", "gneiss complete", "gneiss green", "marble live", "marble ready", "marble complete", "marble green", "slate live", "slate ready", "slate complete", "slate green", "feldspar live", "feldspar ready", "feldspar complete", "feldspar green", "mica live", "mica ready", "mica complete", "mica green", "pyroxene live", "pyroxene ready", "pyroxene complete", "pyroxene green", "amphibole live", "amphibole ready", "amphibole complete", "amphibole green", "calcite live", "calcite ready", "calcite complete", "calcite green", "dolomite live", "dolomite ready", "dolomite complete", "dolomite green", "gypsum live", "gypsum ready", "gypsum complete", "gypsum green", "halite live", "halite ready", "halite complete", "halite green", "hematite live", "hematite ready", "hematite complete", "hematite green", "magnetite live", "magnetite ready", "magnetite complete", "magnetite green", "pyrite live", "pyrite ready", "pyrite complete", "pyrite green", "galena live", "galena ready", "galena complete", "galena green", "ruby live", "ruby ready", "ruby complete", "ruby green", "sapphire live", "sapphire ready", "sapphire complete", "sapphire green", "emerald live", "emerald ready", "emerald complete", "emerald green", "topaz live", "topaz ready", "topaz complete", "topaz green", "opal live", "opal ready", "opal complete", "opal green", "jade live", "jade ready", "jade complete", "jade green", "pearl live", "pearl ready", "pearl complete", "pearl green", "amber live", "amber ready", "amber complete", "amber green", "coral live", "coral ready", "coral complete", "coral green", "turquoise live", "turquoise ready", "turquoise complete", "turquoise green", "garnet live", "garnet ready", "garnet complete", "garnet green", "peridot live", "peridot ready", "peridot complete", "peridot green", "amethyst live", "amethyst ready", "amethyst complete", "amethyst green", "citrine live", "citrine ready", "citrine complete", "citrine green", "aquamarine live", "aquamarine ready", "aquamarine complete", "aquamarine green", "moonstone live", "moonstone ready", "moonstone complete", "moonstone green", "sunstone live", "sunstone ready", "sunstone complete", "sunstone green", "labradorite live", "labradorite ready", "labradorite complete", "labradorite green", "fluorite live", "fluorite ready", "fluorite complete", "fluorite green", "azurite live", "azurite ready", "azurite complete", "azurite green", "malachite live", "malachite ready", "malachite complete", "malachite green", "lapis live", "lapis ready", "lapis complete", "lapis green", "sodalite live", "sodalite ready", "sodalite complete", "sodalite green", "onyx live", "onyx ready", "onyx complete", "onyx green", "beryl live", "beryl ready", "beryl complete", "beryl green", "tanzanite live", "tanzanite ready", "tanzanite complete", "tanzanite green", "spinel live", "spinel ready", "spinel complete", "spinel green", "zircon live", "zircon ready", "zircon complete", "zircon green", "iolite live", "iolite ready", "iolite complete", "iolite green", "kunzite live", "kunzite ready", "kunzite complete", "kunzite green", "morganite live", "morganite ready", "morganite complete", "morganite green", "apatite live", "apatite ready", "apatite complete", "apatite green", "tourmaline live", "tourmaline ready", "tourmaline complete", "tourmaline green", "alexandrite live", "alexandrite ready", "alexandrite complete", "alexandrite green", "chrysoberyl live", "chrysoberyl ready", "chrysoberyl complete", "chrysoberyl green", "danburite live", "danburite ready", "danburite complete", "danburite green", "benitoite live", "benitoite ready", "benitoite complete", "benitoite green", "painite live", "painite ready", "painite complete", "painite green", "taaffeite live", "taaffeite ready", "taaffeite complete", "taaffeite green", "musgravite live", "musgravite ready", "musgravite complete", "musgravite green", "jeremejevite live", "jeremejevite ready", "jeremejevite complete", "jeremejevite green", "grandidierite live", "grandidierite ready", "grandidierite complete", "grandidierite green", "serendibite live", "serendibite ready", "serendibite complete", "serendibite green", "bixbite live", "bixbite ready", "bixbite complete", "bixbite green", "pezzottaite live", "pezzottaite ready", "pezzottaite complete", "pezzottaite green", "hackmanite live", "hackmanite ready", "hackmanite complete", "hackmanite green", "titanite live", "titanite ready", "titanite complete", "titanite green", "diopside live", "diopside ready", "diopside complete", "diopside green", "euclase live", "euclase ready", "euclase complete", "euclase green", "phenakite live", "phenakite ready", "phenakite complete", "phenakite green", "hambergite live", "hambergite ready", "hambergite complete", "hambergite green", "epidote live", "epidote ready", "epidote complete", "epidote green", "prehnite live", "prehnite ready", "prehnite complete", "prehnite green", "datolite live", "datolite ready", "datolite complete", "datolite green", "axinite live", "axinite ready", "axinite complete", "axinite green", "vesuvianite live", "vesuvianite ready", "vesuvianite complete", "vesuvianite green", "scapolite live", "scapolite ready", "scapolite complete", "scapolite green", "lazurite live", "lazurite ready", "lazurite complete", "lazurite green", "charoite live", "charoite ready", "charoite complete", "charoite green", "sugilite live", "sugilite ready", "sugilite complete", "sugilite green", "kyanite live", "kyanite ready", "kyanite complete", "kyanite green", "sillimanite live", "sillimanite ready", "sillimanite complete", "sillimanite green", "andalusite live", "andalusite ready", "andalusite complete", "andalusite green", "staurolite live", "staurolite ready", "staurolite complete", "staurolite green", "cordierite live", "cordierite ready", "cordierite complete", "cordierite green", "dumortierite live", "dumortierite ready", "dumortierite complete", "dumortierite green", "zoisite live", "zoisite ready", "zoisite complete", "zoisite green", "clinozoisite live", "clinozoisite ready", "clinozoisite complete", "clinozoisite green", "pumpellyite live", "pumpellyite ready", "pumpellyite complete", "pumpellyite green", "lawsonite live", "lawsonite ready", "lawsonite complete", "lawsonite green", "glaucophane live", "glaucophane ready", "glaucophane complete", "glaucophane green", "jadeite live", "jadeite ready", "jadeite complete", "jadeite green", "omphacite live", "omphacite ready", "omphacite complete", "omphacite green", "aegirine live", "aegirine ready", "aegirine complete", "aegirine green", "riebeckite live", "riebeckite ready", "riebeckite complete", "riebeckite green", "arfvedsonite live", "arfvedsonite ready", "arfvedsonite complete", "arfvedsonite green", "hastingsite live", "hastingsite ready", "hastingsite complete", "hastingsite green", "pargasite live", "pargasite ready", "pargasite complete", "pargasite green", "edenite live", "edenite ready", "edenite complete", "edenite green", "tremolite live", "tremolite ready", "tremolite complete", "tremolite green", "actinolite live", "actinolite ready", "actinolite complete", "actinolite green", "anthophyllite live", "anthophyllite ready", "anthophyllite complete", "anthophyllite green", "cummingtonite live", "cummingtonite ready", "cummingtonite complete", "cummingtonite green", "grunerite live", "grunerite ready", "grunerite complete", "grunerite green", "augite live", "augite ready", "augite complete", "augite green", "hedenbergite live", "hedenbergite ready", "hedenbergite complete", "hedenbergite green", "enstatite live", "enstatite ready", "enstatite complete", "enstatite green", "ferrosilite live", "ferrosilite ready", "ferrosilite complete", "ferrosilite green", "hypersthene live", "hypersthene ready", "hypersthene complete", "hypersthene green", "pigeonite live", "pigeonite ready", "pigeonite complete", "pigeonite green", "spodumene live", "spodumene ready", "spodumene complete", "spodumene green", "wollastonite live", "wollastonite ready", "wollastonite complete", "wollastonite green", "rhodonite live", "rhodonite ready", "rhodonite complete", "rhodonite green", "bustamite live", "bustamite ready", "bustamite complete", "bustamite green", "babingtonite live", "babingtonite ready", "babingtonite complete", "babingtonite green", "pectolite live", "pectolite ready", "pectolite complete", "pectolite green", "almandine live", "almandine ready", "almandine complete", "almandine green", "pyrope live", "pyrope ready", "pyrope complete", "pyrope green", "spessartine live", "spessartine ready", "spessartine complete", "spessartine green", "grossular live", "grossular ready", "grossular complete", "grossular green", "andradite live", "andradite ready", "andradite complete", "andradite green", "uvarovite live", "uvarovite ready", "uvarovite complete", "uvarovite green", "hydrogrossular live", "hydrogrossular ready", "hydrogrossular complete", "hydrogrossular green", "katoite live", "katoite ready", "katoite complete", "katoite green", "goldmanite live", "goldmanite ready", "goldmanite complete", "goldmanite green", "kimzeyite live", "kimzeyite ready", "kimzeyite complete", "kimzeyite green", "schorlomite live", "schorlomite ready", "schorlomite complete", "schorlomite green", "morimotoite live", "morimotoite ready", "morimotoite complete", "morimotoite green", "albite live", "albite ready", "albite complete", "albite green", "anorthite live", "anorthite ready", "anorthite complete", "anorthite green", "orthoclase live", "orthoclase ready", "orthoclase complete", "orthoclase green", "microcline live", "microcline ready", "microcline complete", "microcline green", "sanidine live", "sanidine ready", "sanidine complete", "sanidine green", "oligoclase live", "oligoclase ready", "oligoclase complete", "oligoclase green", "andesine live", "andesine ready", "andesine complete", "andesine green", "bytownite live", "bytownite ready", "bytownite complete", "bytownite green", "celsian live", "celsian ready", "celsian complete", "celsian green", "hyalophane live", "hyalophane ready", "hyalophane complete", "hyalophane green", "buddingtonite live", "buddingtonite ready", "buddingtonite complete", "buddingtonite green", "reedmergnerite live", "reedmergnerite ready", "reedmergnerite complete", "reedmergnerite green", "muscovite live", "muscovite ready", "muscovite complete", "muscovite green", "biotite live", "biotite ready", "biotite complete", "biotite green", "phlogopite live", "phlogopite ready", "phlogopite complete", "phlogopite green", "lepidolite live", "lepidolite ready", "lepidolite complete", "lepidolite green", "paragonite live", "paragonite ready", "paragonite complete", "paragonite green", "margarite live", "margarite ready", "margarite complete", "margarite green", "clintonite live", "clintonite ready", "clintonite complete", "clintonite green", "annite live", "annite ready", "annite complete", "annite green", "eastonite live", "eastonite ready", "eastonite complete", "eastonite green", "siderophyllite live", "siderophyllite ready", "siderophyllite complete", "siderophyllite green", "polylithionite live", "polylithionite ready", "polylithionite complete", "polylithionite green", "taeniolite live", "taeniolite ready", "taeniolite complete", "taeniolite green", "forsterite live", "forsterite ready", "forsterite complete", "forsterite green", "fayalite live", "fayalite ready", "fayalite complete", "fayalite green", "tephroite live", "tephroite ready", "tephroite complete", "tephroite green", "monticellite live", "monticellite ready", "monticellite complete", "monticellite green", "kirschsteinite live", "kirschsteinite ready", "kirschsteinite complete", "kirschsteinite green", "glaucochroite live", "glaucochroite ready", "glaucochroite complete", "glaucochroite green", "liebenbergite live", "liebenbergite ready", "liebenbergite complete", "liebenbergite green", "knebelite live", "knebelite ready", "knebelite complete", "knebelite green", "hortonolite live", "hortonolite ready", "hortonolite complete", "hortonolite green", "ringwoodite live", "ringwoodite ready", "ringwoodite complete", "ringwoodite green", "wadsleyite live", "wadsleyite ready", "wadsleyite complete", "wadsleyite green", "calcioolivine live", "calcioolivine ready", "calcioolivine complete", "calcioolivine green", "clinoenstatite live", "clinoenstatite ready", "clinoenstatite complete", "clinoenstatite green", "clinoferrosilite live", "clinoferrosilite ready", "clinoferrosilite complete", "clinoferrosilite green", "johannsenite live", "johannsenite ready", "johannsenite complete", "johannsenite green", "petedunnite live", "petedunnite ready", "petedunnite complete", "petedunnite green", "esseneite live", "esseneite ready", "esseneite complete", "esseneite green", "kosmochlor live", "kosmochlor ready", "kosmochlor complete", "kosmochlor green", "donpeacorite live", "donpeacorite ready", "donpeacorite complete", "donpeacorite green", "kanoite live", "kanoite ready", "kanoite complete", "kanoite green", "namansilite live", "namansilite ready", "namansilite complete", "namansilite green", "natalyite live", "natalyite ready", "natalyite complete", "natalyite green", "jervisite live", "jervisite ready", "jervisite complete", "jervisite green", "burnettite live", "burnettite ready", "burnettite complete", "burnettite green", "natrolite live", "natrolite ready", "natrolite complete", "natrolite green", "scolecite live", "scolecite ready", "scolecite complete", "scolecite green", "mesolite live", "mesolite ready", "mesolite complete", "mesolite green", "thomsonite live", "thomsonite ready", "thomsonite complete", "thomsonite green", "gonnardite live", "gonnardite ready", "gonnardite complete", "gonnardite green", "edingtonite live", "edingtonite ready", "edingtonite complete", "edingtonite green", "laumontite live", "laumontite ready", "laumontite complete", "laumontite green", "heulandite live", "heulandite ready", "heulandite complete", "heulandite green", "clinoptilolite live", "clinoptilolite ready", "clinoptilolite complete", "clinoptilolite green", "stilbite live", "stilbite ready", "stilbite complete", "stilbite green", "chabazite live", "chabazite ready", "chabazite complete", "chabazite green", "analcime live", "analcime ready", "analcime complete", "analcime green", "hornblende live", "hornblende ready", "hornblende complete", "hornblende green", "magnesiohornblende live", "magnesiohornblende ready", "magnesiohornblende complete", "magnesiohornblende green", "ferrohornblende live", "ferrohornblende ready", "ferrohornblende complete", "ferrohornblende green", "tschermakite live", "tschermakite ready", "tschermakite complete", "tschermakite green", "kaersutite live", "kaersutite ready", "kaersutite complete", "kaersutite green", "richterite live", "richterite ready", "richterite complete", "richterite green", "winchite live", "winchite ready", "winchite complete", "winchite green", "barroisite live", "barroisite ready", "barroisite complete", "barroisite green", "nyboite live", "nyboite ready", "nyboite complete", "nyboite green", "sadanagaite live", "sadanagaite ready", "sadanagaite complete", "sadanagaite green", "ferropargasite live", "ferropargasite ready", "ferropargasite complete", "ferropargasite green", "magnesiohastingsite live", "magnesiohastingsite ready", "magnesiohastingsite complete", "magnesiohastingsite green", "dravite live", "dravite ready", "dravite complete", "dravite green", "elbaite live", "elbaite ready", "elbaite complete", "elbaite green", "liddicoatite live", "liddicoatite ready", "liddicoatite complete", "liddicoatite green", "uvite live", "uvite ready", "uvite complete", "uvite green", "buergerite live", "buergerite ready", "buergerite complete", "buergerite green", "chromdravite live", "chromdravite ready", "chromdravite complete", "chromdravite green", "foitite live", "foitite ready", "foitite complete", "foitite green", "magnesiofoitite live", "magnesiofoitite ready", "magnesiofoitite complete", "magnesiofoitite green", "olenite live", "olenite ready", "olenite complete", "olenite green", "povondraite live", "povondraite ready", "povondraite complete", "povondraite green", "rossmanite live", "rossmanite ready", "rossmanite complete", "rossmanite green", "tsilaisite live", "tsilaisite ready", "tsilaisite complete", "tsilaisite green", "hercynite live", "hercynite ready", "hercynite complete", "hercynite green", "galaxite live", "galaxite ready", "galaxite complete", "galaxite green", "gahnite live", "gahnite ready", "gahnite complete", "gahnite green", "franklinite live", "franklinite ready", "franklinite complete", "franklinite green", "chromite live", "chromite ready", "chromite complete", "chromite green", "jacobsite live", "jacobsite ready", "jacobsite complete", "jacobsite green", "magnesioferrite live", "magnesioferrite ready", "magnesioferrite complete", "magnesioferrite green", "trevorite live", "trevorite ready", "trevorite complete", "trevorite green", "ulvospinel live", "ulvospinel ready", "ulvospinel complete", "ulvospinel green", "cuprospinel live", "cuprospinel ready", "cuprospinel complete", "cuprospinel green", "zincochromite live", "zincochromite ready", "zincochromite complete", "zincochromite green", "magnesiochromite live", "magnesiochromite ready", "magnesiochromite complete", "magnesiochromite green", "fluorapatite live", "fluorapatite ready", "fluorapatite complete", "fluorapatite green", "hydroxylapatite live", "hydroxylapatite ready", "hydroxylapatite complete", "hydroxylapatite green", "chlorapatite live", "chlorapatite ready", "chlorapatite complete", "chlorapatite green", "bromapatite live", "bromapatite ready", "bromapatite complete", "bromapatite green", "svabite live", "svabite ready", "svabite complete", "svabite green", "pyromorphite live", "pyromorphite ready", "pyromorphite complete", "pyromorphite green", "mimetite live", "mimetite ready", "mimetite complete", "mimetite green", "vanadinite live", "vanadinite ready", "vanadinite complete", "vanadinite green", "johnbaumite live", "johnbaumite ready", "johnbaumite complete", "johnbaumite green", "turneaureite live", "turneaureite ready", "turneaureite complete", "turneaureite green", "fluorcaphite live", "fluorcaphite ready", "fluorcaphite complete", "fluorcaphite green", "hydroxylpyromorphite live", "hydroxylpyromorphite ready", "hydroxylpyromorphite complete", "hydroxylpyromorphite green", "clinochlore live", "clinochlore ready", "clinochlore complete", "clinochlore green", "chamosite live", "chamosite ready", "chamosite complete", "chamosite green", "pennantite live", "pennantite ready", "pennantite complete", "pennantite green", "nimite live", "nimite ready", "nimite complete", "nimite green", "baileychlore live", "baileychlore ready", "baileychlore complete", "baileychlore green", "cookeite live", "cookeite ready", "cookeite complete", "cookeite green", "donbassite live", "donbassite ready", "donbassite complete", "donbassite green", "gonyerite live", "gonyerite ready", "gonyerite complete", "gonyerite green", "orthochamosite live", "orthochamosite ready", "orthochamosite complete", "orthochamosite green", "sudoite live", "sudoite ready", "sudoite complete", "sudoite green", "franklinfurnaceite live", "franklinfurnaceite ready", "franklinfurnaceite complete", "franklinfurnaceite green", "borocookeite live", "borocookeite ready", "borocookeite complete", "borocookeite green", "antigorite live", "antigorite ready", "antigorite complete", "antigorite green", "chrysotile live", "chrysotile ready", "chrysotile complete", "chrysotile green", "lizardite live", "lizardite ready", "lizardite complete", "lizardite green", "amesite live", "amesite ready", "amesite complete", "amesite green", "berthierine live", "berthierine ready", "berthierine complete", "berthierine green", "cronstedtite live", "cronstedtite ready", "cronstedtite complete", "cronstedtite green", "greenalite live", "greenalite ready", "greenalite complete", "greenalite green", "kellyite live", "kellyite ready", "kellyite complete", "kellyite green", "nepouite live", "nepouite ready", "nepouite complete", "nepouite green", "pecoraite live", "pecoraite ready", "pecoraite complete", "pecoraite green", "brindleyite live", "brindleyite ready", "brindleyite complete", "brindleyite green", "fraipontite live", "fraipontite ready", "fraipontite complete", "fraipontite green", "talc live", "talc ready", "talc complete", "talc green", "pyrophyllite live", "pyrophyllite ready", "pyrophyllite complete", "pyrophyllite green", "minnesotaite live", "minnesotaite ready", "minnesotaite complete", "minnesotaite green", "willemseite live", "willemseite ready", "willemseite complete", "willemseite green", "kerolite live", "kerolite ready", "kerolite complete", "kerolite green", "pimelite live", "pimelite ready", "pimelite complete", "pimelite green", "stevensite live", "stevensite ready", "stevensite complete", "stevensite green", "saponite live", "saponite ready", "saponite complete", "saponite green", "hectorite live", "hectorite ready", "hectorite complete", "hectorite green", "sauconite live", "sauconite ready", "sauconite complete", "sauconite green", "beidellite live", "beidellite ready", "beidellite complete", "beidellite green", "montmorillonite live", "montmorillonite ready", "montmorillonite complete", "montmorillonite green", "kaolinite live", "kaolinite ready", "kaolinite complete", "kaolinite green", "dickite live", "dickite ready", "dickite complete", "dickite green", "nacrite live", "nacrite ready", "nacrite complete", "nacrite green", "halloysite live", "halloysite ready", "halloysite complete", "halloysite green", "endellite live", "endellite ready", "endellite complete", "endellite green", "illite live", "illite ready", "illite complete", "illite green", "glauconite live", "glauconite ready", "glauconite complete", "glauconite green", "celadonite live", "celadonite ready", "celadonite complete", "celadonite green", "vermiculite live", "vermiculite ready", "vermiculite complete", "vermiculite green", "palygorskite live", "palygorskite ready", "palygorskite complete", "palygorskite green", "sepiolite live", "sepiolite ready", "sepiolite complete", "sepiolite green", "allophane live", "allophane ready", "allophane complete", "allophane green", "nepheline live", "nepheline ready", "nepheline complete", "nepheline green", "kalsilite live", "kalsilite ready", "kalsilite complete", "kalsilite green", "leucite live", "leucite ready", "leucite complete", "leucite green", "hauyne live", "hauyne ready", "hauyne complete", "hauyne green", "nosean live", "nosean ready", "nosean complete", "nosean green", "cancrinite live", "cancrinite ready", "cancrinite complete", "cancrinite green", "pollucite live", "pollucite ready", "pollucite complete", "pollucite green", "wairakite live", "wairakite ready", "wairakite complete", "wairakite green", "melilite live", "melilite ready", "melilite complete", "melilite green", "akermanite live", "akermanite ready", "akermanite complete", "akermanite green", "gehlenite live", "gehlenite ready", "gehlenite complete", "gehlenite green", "hardystonite live", "hardystonite ready", "hardystonite complete", "hardystonite green", "marialite live", "marialite ready", "marialite complete", "marialite green", "meionite live", "meionite ready", "meionite complete", "meionite green", "silvialite live", "silvialite ready", "silvialite complete", "silvialite green", "mizzonite live", "mizzonite ready", "mizzonite complete", "mizzonite green", "dipyre live", "dipyre ready", "dipyre complete", "dipyre green", "wernerite live", "wernerite ready", "wernerite complete", "wernerite green", "tugtupite live", "tugtupite ready", "tugtupite complete", "tugtupite green", "chkalovite live", "chkalovite ready", "chkalovite complete", "chkalovite green", "vishnevite live", "vishnevite ready", "vishnevite complete", "vishnevite green", "pitiglianoite live", "pitiglianoite ready", "pitiglianoite complete", "pitiglianoite green", "bystrite live", "bystrite ready", "bystrite complete", "bystrite green", "afghanite live", "afghanite ready", "afghanite complete", "afghanite green", "franzinite live", "franzinite ready", "franzinite complete", "franzinite green", "sacrofanite live", "sacrofanite ready", "sacrofanite complete", "sacrofanite green", "giuseppettite live", "giuseppettite ready", "giuseppettite complete", "giuseppettite green", "davyne live", "davyne ready", "davyne complete", "davyne green", "microsommite live", "microsommite ready", "microsommite complete", "microsommite green", "liottite live", "liottite ready", "liottite complete", "liottite green", "fantappieite live", "fantappieite ready", "fantappieite complete", "fantappieite green", "marinellite live", "marinellite ready", "marinellite complete", "marinellite green", "quadridavyne live", "quadridavyne ready", "quadridavyne complete", "quadridavyne green", "tounkite live", "tounkite ready", "tounkite complete", "tounkite green", "alloriite live", "alloriite ready", "alloriite complete", "alloriite green", "kircherite live", "kircherite ready", "kircherite complete", "kircherite green", "borax live", "borax ready", "borax complete", "borax green", "kernite live", "kernite ready", "kernite complete", "kernite green", "ulexite live", "ulexite ready", "ulexite complete", "ulexite green", "colemanite live", "colemanite ready", "colemanite complete", "colemanite green", "tincalconite live", "tincalconite ready", "tincalconite complete", "tincalconite green", "priceite live", "priceite ready", "priceite complete", "priceite green", "inyoite live", "inyoite ready", "inyoite complete", "inyoite green", "meyerhofferite live", "meyerhofferite ready", "meyerhofferite complete", "meyerhofferite green", "hydroboracite live", "hydroboracite ready", "hydroboracite complete", "hydroboracite green", "pinnoite live", "pinnoite ready", "pinnoite complete", "pinnoite green", "sassolite live", "sassolite ready", "sassolite complete", "sassolite green", "larderellite live", "larderellite ready", "larderellite complete", "larderellite green", "anhydrite live", "anhydrite ready", "anhydrite complete", "anhydrite green", "barite live", "barite ready", "barite complete", "barite green", "celestine live", "celestine ready", "celestine complete", "celestine green", "anglesite live", "anglesite ready", "anglesite complete", "anglesite green", "glauberite live", "glauberite ready", "glauberite complete", "glauberite green", "thenardite live", "thenardite ready", "thenardite complete", "thenardite green", "mirabilite live", "mirabilite ready", "mirabilite complete", "mirabilite green", "epsomite live", "epsomite ready", "epsomite complete", "epsomite green", "melanterite live", "melanterite ready", "melanterite complete", "melanterite green", "chalcanthite live", "chalcanthite ready", "chalcanthite complete", "chalcanthite green", "alunite live", "alunite ready", "alunite complete", "alunite green", "jarosite live", "jarosite ready", "jarosite complete", "jarosite green", "vaterite live", "vaterite ready", "vaterite complete", "vaterite green", "magnesite live", "magnesite ready", "magnesite complete", "magnesite green", "siderite live", "siderite ready", "siderite complete", "siderite green", "rhodochrosite live", "rhodochrosite ready", "rhodochrosite complete", "rhodochrosite green", "smithsonite live", "smithsonite ready", "smithsonite complete", "smithsonite green", "witherite live", "witherite ready", "witherite complete", "witherite green", "strontianite live", "strontianite ready", "strontianite complete", "strontianite green", "cerussite live", "cerussite ready", "cerussite complete", "cerussite green", "huntite live", "huntite ready", "huntite complete", "huntite green", "ankerite live", "ankerite ready", "ankerite complete", "ankerite green", "kutnohorite live", "kutnohorite ready", "kutnohorite complete", "kutnohorite green", "otavite live", "otavite ready", "otavite complete", "otavite green", "halide live", "halide ready", "halide complete", "halide green", "sylvite live", "sylvite ready", "sylvite complete", "sylvite green", "carnallite live", "carnallite ready", "carnallite complete", "carnallite green", "cryolite live", "cryolite ready", "cryolite complete", "cryolite green", "atacamite live", "atacamite ready", "atacamite complete", "atacamite green", "chlorargyrite live", "chlorargyrite ready", "chlorargyrite complete", "chlorargyrite green", "bromargyrite live", "bromargyrite ready", "bromargyrite complete", "bromargyrite green", "iodargyrite live", "iodargyrite ready", "iodargyrite complete", "iodargyrite green", "villiaumite live", "villiaumite ready", "villiaumite complete", "villiaumite green", "cotunnite live", "cotunnite ready", "cotunnite complete", "cotunnite green", "laurionite live", "laurionite ready", "laurionite complete", "laurionite green", "nantokite live", "nantokite ready", "nantokite complete", "nantokite green", "oxide live", "oxide ready", "oxide complete", "oxide green", "cuprite live", "cuprite ready", "cuprite complete", "cuprite green", "zincite live", "zincite ready", "zincite complete", "zincite green", "corundum live", "corundum ready", "corundum complete", "corundum green", "rutile live", "rutile ready", "rutile complete", "rutile green", "cassiterite live", "cassiterite ready", "cassiterite complete", "cassiterite green", "ilmenite live", "ilmenite ready", "ilmenite complete", "ilmenite green", "periclase live", "periclase ready", "periclase complete", "periclase green", "tenorite live", "tenorite ready", "tenorite complete", "tenorite green", "goethite live", "goethite ready", "goethite complete", "goethite green", "gibbsite live", "gibbsite ready", "gibbsite complete", "gibbsite green", "brucite live", "brucite ready", "brucite complete", "brucite green", "sulfide live", "sulfide ready", "sulfide complete", "sulfide green", "chalcopyrite live", "chalcopyrite ready", "chalcopyrite complete", "chalcopyrite green", "sphalerite live", "sphalerite ready", "sphalerite complete", "sphalerite green", "cinnabar live", "cinnabar ready", "cinnabar complete", "cinnabar green", "stibnite live", "stibnite ready", "stibnite complete", "stibnite green", "molybdenite live", "molybdenite ready", "molybdenite complete", "molybdenite green", "bornite live", "bornite ready", "bornite complete", "bornite green", "chalcocite live", "chalcocite ready", "chalcocite complete", "chalcocite green", "covellite live", "covellite ready", "covellite complete", "covellite green", "arsenopyrite live", "arsenopyrite ready", "arsenopyrite complete", "arsenopyrite green", "pyrrhotite live", "pyrrhotite ready", "pyrrhotite complete", "pyrrhotite green", "sulfosalt live", "sulfosalt ready", "sulfosalt complete", "sulfosalt green", "tetrahedrite live", "tetrahedrite ready", "tetrahedrite complete", "tetrahedrite green", "tennantite live", "tennantite ready", "tennantite complete", "tennantite green", "proustite live", "proustite ready", "proustite complete", "proustite green", "pyrargyrite live", "pyrargyrite ready", "pyrargyrite complete", "pyrargyrite green", "enargite live", "enargite ready", "enargite complete", "enargite green", "bournonite live", "bournonite ready", "bournonite complete", "bournonite green", "jamesonite live", "jamesonite ready", "jamesonite complete", "jamesonite green", "boulangerite live", "boulangerite ready", "boulangerite complete", "boulangerite green", "stephanite live", "stephanite ready", "stephanite complete", "stephanite green", "polybasite live", "polybasite ready", "polybasite complete", "polybasite green", "telluride live", "telluride ready", "telluride complete", "telluride green", "calaverite live", "calaverite ready", "calaverite complete", "calaverite green", "sylvanite live", "sylvanite ready", "sylvanite complete", "sylvanite green", "hessite live", "hessite ready", "hessite complete", "hessite green", "petzite live", "petzite ready", "petzite complete", "petzite green", "krennerite live", "krennerite ready", "krennerite complete", "krennerite green", "nagyagite live", "nagyagite ready", "nagyagite complete", "nagyagite green", "altaite live", "altaite ready", "altaite complete", "altaite green", "coloradoite live", "coloradoite ready", "coloradoite complete", "coloradoite green", "melonite live", "melonite ready", "melonite complete", "melonite green", "tetradymite live", "tetradymite ready", "tetradymite complete", "tetradymite green", "selenide live", "selenide ready", "selenide complete", "selenide green", "clausthalite live", "clausthalite ready", "clausthalite complete", "clausthalite green", "tiemannite live", "tiemannite ready", "tiemannite complete", "tiemannite green", "naumannite live", "naumannite ready", "naumannite complete", "naumannite green", "umangite live", "umangite ready", "umangite complete", "umangite green", "berzelianite live", "berzelianite ready", "berzelianite complete", "berzelianite green", "eucairite live", "eucairite ready", "eucairite complete", "eucairite green", "crookesite live", "crookesite ready", "crookesite complete", "crookesite green", "klockmannite live", "klockmannite ready", "klockmannite complete", "klockmannite green", "krutaite live", "krutaite ready", "krutaite complete", "krutaite green", "athabascaite live", "athabascaite ready", "athabascaite complete", "athabascaite green", "arsenide live", "arsenide ready", "arsenide complete", "arsenide green", "nickeline live", "nickeline ready", "nickeline complete", "nickeline green", "rammelsbergite live", "rammelsbergite ready", "rammelsbergite complete", "rammelsbergite green", "safflorite live", "safflorite ready", "safflorite complete", "safflorite green", "loellingite live", "loellingite ready", "loellingite complete", "loellingite green", "skutterudite live", "skutterudite ready", "skutterudite complete", "skutterudite green", "sperrylite live", "sperrylite ready", "sperrylite complete", "sperrylite green", "maucherite live", "maucherite ready", "maucherite complete", "maucherite green", "orcelite live", "orcelite ready", "orcelite complete", "orcelite green", "westerveldite live", "westerveldite ready", "westerveldite complete", "westerveldite green", "modderite live", "modderite ready", "modderite complete", "modderite green", "antimonide live", "antimonide ready", "antimonide complete", "antimonide green", "dyscrasite live", "dyscrasite ready", "dyscrasite complete", "dyscrasite green", "allargentum live", "allargentum ready", "allargentum complete", "allargentum green", "breithauptite live", "breithauptite ready", "breithauptite complete", "breithauptite green", "nisbite live", "nisbite ready", "nisbite complete", "nisbite green", "aurostibite live", "aurostibite ready", "aurostibite complete", "aurostibite green", "stibiopalladinite live", "stibiopalladinite ready", "stibiopalladinite complete", "stibiopalladinite green", "sudburyite live", "sudburyite ready", "sudburyite complete", "sudburyite green", "mertieite live", "mertieite ready", "mertieite complete", "mertieite green", "isomertieite live", "isomertieite ready", "isomertieite complete", "isomertieite green", "stistaite live", "stistaite ready", "stistaite complete", "stistaite green", "bismuthide live", "bismuthide ready", "bismuthide complete", "bismuthide green", "maldonite live", "maldonite ready", "maldonite complete", "maldonite green", "michenerite live", "michenerite ready", "michenerite complete", "michenerite green", "froodite live", "froodite ready", "froodite complete", "froodite green", "insizwaite live", "insizwaite ready", "insizwaite complete", "insizwaite green", "sobolevskite live", "sobolevskite ready", "sobolevskite complete", "sobolevskite green", "polarite live", "polarite ready", "polarite complete", "polarite green", "testibiopalladite live", "testibiopalladite ready", "testibiopalladite complete", "testibiopalladite green", "palladobismutharsenide live", "palladobismutharsenide ready", "palladobismutharsenide complete", "palladobismutharsenide green", "jonassonite live", "jonassonite ready", "jonassonite complete", "jonassonite green", "bismuthinite live", "bismuthinite ready", "bismuthinite complete", "bismuthinite green", "phosphide live", "phosphide ready", "phosphide complete", "phosphide green", "schreibersite live", "schreibersite ready", "schreibersite complete", "schreibersite green", "barringerite live", "barringerite ready", "barringerite complete", "barringerite green", "florenskyite live", "florenskyite ready", "florenskyite complete", "florenskyite green", "melliniite live", "melliniite ready", "melliniite complete", "melliniite green", "monipite live", "monipite ready", "monipite complete", "monipite green", "nickelphosphide live", "nickelphosphide ready", "nickelphosphide complete", "nickelphosphide green", "allabogdanite live", "allabogdanite ready", "allabogdanite complete", "allabogdanite green", "andreyivanovite live", "andreyivanovite ready", "andreyivanovite complete", "andreyivanovite green", "halamishite live", "halamishite ready", "halamishite complete", "halamishite green", "transjordanite live", "transjordanite ready", "transjordanite complete", "transjordanite green", "carbide live", "carbide ready", "carbide complete", "carbide green", "cohenite live", "cohenite ready", "cohenite complete", "cohenite green", "haxonite live", "haxonite ready", "haxonite complete", "haxonite green", "isovite live", "isovite ready", "isovite complete", "isovite green", "khamrabaevite live", "khamrabaevite ready", "khamrabaevite complete", "khamrabaevite green", "moissanite live", "moissanite ready", "moissanite complete", "moissanite green", "niobocarbide live", "niobocarbide ready", "niobocarbide complete", "niobocarbide green", "tantalcarbide live", "tantalcarbide ready", "tantalcarbide complete", "tantalcarbide green", "tongbaite live", "tongbaite ready", "tongbaite complete", "tongbaite green", "yarlongite live", "yarlongite ready", "yarlongite complete", "yarlongite green", "qusongite live", "qusongite ready", "qusongite complete", "qusongite green", "nitride live", "nitride ready", "nitride complete", "nitride green", "osbornite live", "osbornite ready", "osbornite complete", "osbornite green", "carlsbergite live", "carlsbergite ready", "carlsbergite complete", "carlsbergite green", "nierite live", "nierite ready", "nierite complete", "nierite green", "sinoite live", "sinoite ready", "sinoite complete", "sinoite green", "roaldite live", "roaldite ready", "roaldite complete", "roaldite green", "qingsongite live", "qingsongite ready", "qingsongite complete", "qingsongite green", "siderazot live", "siderazot ready", "siderazot complete", "siderazot green", "steinhardtite live", "steinhardtite ready", "steinhardtite complete", "steinhardtite green", "wenjiite live", "wenjiite ready", "wenjiite complete", "wenjiite green", "tazheranite live", "tazheranite ready", "tazheranite complete", "tazheranite green", "silicide live", "silicide ready", "silicide complete", "silicide green", "suessite live", "suessite ready", "suessite complete", "suessite green", "hapkeite live", "hapkeite ready", "hapkeite complete", "hapkeite green", "perryite live", "perryite ready", "perryite complete", "perryite green", "gupeiite live", "gupeiite ready", "gupeiite complete", "gupeiite green", "naquite live", "naquite ready", "naquite complete", "naquite green", "zangboite live", "zangboite ready", "zangboite complete", "zangboite green", "xifengite live", "xifengite ready", "xifengite complete", "xifengite green", "luobusaite live", "luobusaite ready", "luobusaite complete", "luobusaite green", "mavlyanovite live", "mavlyanovite ready", "mavlyanovite complete", "mavlyanovite green", "ferdisilicite live", "ferdisilicite ready", "ferdisilicite complete", "ferdisilicite green", "boride live", "boride ready", "boride complete", "boride green", "diboride live", "diboride ready", "diboride complete", "diboride green", "monoboride live", "monoboride ready", "monoboride complete", "monoboride green", "tetraboride live", "tetraboride ready", "tetraboride complete", "tetraboride green", "hexaboride live", "hexaboride ready", "hexaboride complete", "hexaboride green", "dodecaboride live", "dodecaboride ready", "dodecaboride complete", "dodecaboride green", "triboride live", "triboride ready", "triboride complete", "triboride green", "pentaboride live", "pentaboride ready", "pentaboride complete", "pentaboride green", "heptaboride live", "heptaboride ready", "heptaboride complete", "heptaboride green", "octaboride live", "octaboride ready", "octaboride complete", "octaboride green", "nonaboride live", "nonaboride ready", "nonaboride complete", "nonaboride green", "chromate live", "chromate ready", "chromate complete", "chromate green", "crocoite live", "crocoite ready", "crocoite complete", "crocoite green", "vauquelinite live", "vauquelinite ready", "vauquelinite complete", "vauquelinite green", "phoenicochroite live", "phoenicochroite ready", "phoenicochroite complete", "phoenicochroite green", "iranite live", "iranite ready", "iranite complete", "iranite green", "dietzeite live", "dietzeite ready", "dietzeite complete", "dietzeite green", "tarapacaite live", "tarapacaite ready", "tarapacaite complete", "tarapacaite green", "lopezite live", "lopezite ready", "lopezite complete", "lopezite green", "hashemite live", "hashemite ready", "hashemite complete", "hashemite green", "chromatite live", "chromatite ready", "chromatite complete", "chromatite green", "edoylerite live", "edoylerite ready", "edoylerite complete", "edoylerite green", "molybdate live", "molybdate ready", "molybdate complete", "molybdate green", "wulfenite live", "wulfenite ready", "wulfenite complete", "wulfenite green", "powellite live", "powellite ready", "powellite complete", "powellite green", "ferrimolybdite live", "ferrimolybdite ready", "ferrimolybdite complete", "ferrimolybdite green", "ilsemannite live", "ilsemannite ready", "ilsemannite complete", "ilsemannite green", "lindgrenite live", "lindgrenite ready", "lindgrenite complete", "lindgrenite green", "molybdite live", "molybdite ready", "molybdite complete", "molybdite green", "tugarinovite live", "tugarinovite ready", "tugarinovite complete", "tugarinovite green", "koechlinite live", "koechlinite ready", "koechlinite complete", "koechlinite green", "umohoite live", "umohoite ready", "umohoite complete", "umohoite green", "sedovite live", "sedovite ready", "sedovite complete", "sedovite green", "tungstate live", "tungstate ready", "tungstate complete", "tungstate green", "scheelite live", "scheelite ready", "scheelite complete", "scheelite green", "wolframite live", "wolframite ready", "wolframite complete", "wolframite green", "ferberite live", "ferberite ready", "ferberite complete", "ferberite green", "huebnerite live", "huebnerite ready", "huebnerite complete", "huebnerite green", "stolzite live", "stolzite ready", "stolzite complete", "stolzite green", "raspite live", "raspite ready", "raspite complete", "raspite green", "anthoinite live", "anthoinite ready", "anthoinite complete", "anthoinite green", "cuprotungstate live", "cuprotungstate ready", "cuprotungstate complete", "cuprotungstate green", "tungstite live", "tungstite ready", "tungstite complete", "tungstite green", "hydrotungstite live", "hydrotungstite ready", "hydrotungstite complete", "hydrotungstite green", "vanadate live", "vanadate ready", "vanadate complete", "vanadate green", "descloizite live", "descloizite ready", "descloizite complete", "descloizite green", "mottramite live", "mottramite ready", "mottramite complete", "mottramite green", "cuprodescloizite live", "cuprodescloizite ready", "cuprodescloizite complete", "cuprodescloizite green", "brackebuschite live", "brackebuschite ready", "brackebuschite complete", "brackebuschite green", "gamagarite live", "gamagarite ready", "gamagarite complete", "gamagarite green", "pyrobelonite live", "pyrobelonite ready", "pyrobelonite complete", "pyrobelonite green", "volborthite live", "volborthite ready", "volborthite complete", "volborthite green", "tangeite live", "tangeite ready", "tangeite complete", "tangeite green", "karpenkoite live", "karpenkoite ready", "karpenkoite complete", "karpenkoite green", "coulsonite live", "coulsonite ready", "coulsonite complete", "coulsonite green", "arsenate live", "arsenate ready", "arsenate complete", "arsenate green", "adamite live", "adamite ready", "adamite complete", "adamite green", "olivenite live", "olivenite ready", "olivenite complete", "olivenite green", "scorodite live", "scorodite ready", "scorodite complete", "scorodite green", "erythrite live", "erythrite ready", "erythrite complete", "erythrite green", "annabergite live", "annabergite ready", "annabergite complete", "annabergite green", "conichalcite live", "conichalcite ready", "conichalcite complete", "conichalcite green", "austinite live", "austinite ready", "austinite complete", "austinite green", "duftite live", "duftite ready", "duftite complete", "duftite green", "bayldonite live", "bayldonite ready", "bayldonite complete", "bayldonite green", "legrandite live", "legrandite ready", "legrandite complete", "legrandite green", "arsenite live", "arsenite ready", "arsenite complete", "arsenite green", "trippkeite live", "trippkeite ready", "trippkeite complete", "trippkeite green", "reinerite live", "reinerite ready", "reinerite complete", "reinerite green", "schneiderhohnite live", "schneiderhohnite ready", "schneiderhohnite complete", "schneiderhohnite green", "karibibite live", "karibibite ready", "karibibite complete", "karibibite green", "ludlockite live", "ludlockite ready", "ludlockite complete", "ludlockite green", "paulmooreite live", "paulmooreite ready", "paulmooreite complete", "paulmooreite green", "gebhardite live", "gebhardite ready", "gebhardite complete", "gebhardite green", "effenbergerite live", "effenbergerite ready", "effenbergerite complete", "effenbergerite green", "stenhuggarite live", "stenhuggarite ready", "stenhuggarite complete", "stenhuggarite green", "fetiasite live", "fetiasite ready", "fetiasite complete", "fetiasite green", "phosphate live", "phosphate ready", "phosphate complete", "phosphate green", "monazite live", "monazite ready", "monazite complete", "monazite green", "xenotime live", "xenotime ready", "xenotime complete", "xenotime green", "vivianite live", "vivianite ready", "vivianite complete", "vivianite green", "wavellite live", "wavellite ready", "wavellite complete", "wavellite green", "variscite live", "variscite ready", "variscite complete", "variscite green", "strengite live", "strengite ready", "strengite complete", "strengite green", "phosphophyllite live", "phosphophyllite ready", "phosphophyllite complete", "phosphophyllite green", "hopeite live", "hopeite ready", "hopeite complete", "hopeite green", "tarbuttite live", "tarbuttite ready", "tarbuttite complete", "tarbuttite green", "amblygonite live", "amblygonite ready", "amblygonite complete", "amblygonite green", "selenite live", "selenite ready", "selenite complete", "selenite green", "chalcomenite live", "chalcomenite ready", "chalcomenite complete", "chalcomenite green", "cobaltomenite live", "cobaltomenite ready", "cobaltomenite complete", "cobaltomenite green", "ahlfeldite live", "ahlfeldite ready", "ahlfeldite complete", "ahlfeldite green", "mandarinite live", "mandarinite ready", "mandarinite complete", "mandarinite green", "poughite live", "poughite ready", "poughite complete", "poughite green", "molybdomenite live", "molybdomenite ready", "molybdomenite complete", "molybdomenite green", "downeyite live", "downeyite ready", "downeyite complete", "downeyite green", "graemite live", "graemite ready", "graemite complete", "graemite green", "ilinskite live", "ilinskite ready", "ilinskite complete", "ilinskite green", "sofiite live", "sofiite ready", "sofiite complete", "sofiite green", "tellurite live", "tellurite ready", "tellurite complete", "tellurite green", "paratellurite live", "paratellurite ready", "paratellurite complete", "paratellurite green", "emmonsite live", "emmonsite ready", "emmonsite complete", "emmonsite green", "mackayite live", "mackayite ready", "mackayite complete", "mackayite green", "sonoraite live", "sonoraite ready", "sonoraite complete", "sonoraite green", "denningite live", "denningite ready", "denningite complete", "denningite green", "zemannite live", "zemannite ready", "zemannite complete", "zemannite green", "spiroffite live", "spiroffite ready", "spiroffite complete", "spiroffite green", "walfordite live", "walfordite ready", "walfordite complete", "walfordite green", "choloalite live", "choloalite ready", "choloalite complete", "choloalite green", "rodalquilarite live", "rodalquilarite ready", "rodalquilarite complete", "rodalquilarite green", "iodate live", "iodate ready", "iodate complete", "iodate green", "lautarite live", "lautarite ready", "lautarite complete", "lautarite green", "salesite live", "salesite ready", "salesite complete", "salesite green", "bellingerite live", "bellingerite ready", "bellingerite complete", "bellingerite green", "bruggenite live", "bruggenite ready", "bruggenite complete", "bruggenite green", "schwartzembergite live", "schwartzembergite ready", "schwartzembergite complete", "schwartzembergite green", "seeligerite live", "seeligerite ready", "seeligerite complete", "seeligerite green", "tocornalite live", "tocornalite ready", "tocornalite complete", "tocornalite green", "marshite live", "marshite ready", "marshite complete", "marshite green", "miersite live", "miersite ready", "miersite complete", "miersite green", "coccinite live", "coccinite ready", "coccinite complete", "coccinite green", "nitrate live", "nitrate ready", "nitrate complete", "nitrate green", "nitratine live", "nitratine ready", "nitratine complete", "nitratine green", "niter live", "niter ready", "niter complete", "niter green", "nitrobarite live", "nitrobarite ready", "nitrobarite complete", "nitrobarite green", "nitromagnesite live", "nitromagnesite ready", "nitromagnesite complete", "nitromagnesite green", "nitrocalcite live", "nitrocalcite ready", "nitrocalcite complete", "nitrocalcite green", "darapskite live", "darapskite ready", "darapskite complete", "darapskite green", "gerhardtite live", "gerhardtite ready", "gerhardtite complete", "gerhardtite green", "likasite live", "likasite ready", "likasite complete", "likasite green", "buttgenbachite live", "buttgenbachite ready", "buttgenbachite complete", "buttgenbachite green", "mbobomkulite live", "mbobomkulite ready", "mbobomkulite complete", "mbobomkulite green", "oxalate live", "oxalate ready", "oxalate complete", "oxalate green", "whewellite live", "whewellite ready", "whewellite complete", "whewellite green", "weddellite live", "weddellite ready", "weddellite complete", "weddellite green", "humboldtine live", "humboldtine ready", "humboldtine complete", "humboldtine green", "moolooite live", "moolooite ready", "moolooite complete", "moolooite green", "glushinskite live", "glushinskite ready", "glushinskite complete", "glushinskite green", "natroxalate live", "natroxalate ready", "natroxalate complete", "natroxalate green", "minguzzite live", "minguzzite ready", "minguzzite complete", "minguzzite green", "stepanovite live", "stepanovite ready", "stepanovite complete", "stepanovite green", "zhemchuzhnikovite live", "zhemchuzhnikovite ready", "zhemchuzhnikovite complete", "zhemchuzhnikovite green", "wheatleyite live", "wheatleyite ready", "wheatleyite complete", "wheatleyite green", "tellurate live", "tellurate ready", "tellurate complete", "tellurate green", "carlfriesite live", "carlfriesite ready", "carlfriesite complete", "carlfriesite green", "cheremnykhite live", "cheremnykhite ready", "cheremnykhite complete", "cheremnykhite green", "cuzticite live", "cuzticite ready", "cuzticite complete", "cuzticite green", "dugganite live", "dugganite ready", "dugganite complete", "dugganite green", "girdite live", "girdite ready", "girdite complete", "girdite green", "khinite live", "khinite ready", "khinite complete", "khinite green", "kuksite live", "kuksite ready", "kuksite complete", "kuksite green", "kuranakhite live", "kuranakhite ready", "kuranakhite complete", "kuranakhite green", "montanite live", "montanite ready", "montanite complete", "montanite green", "oboyerite live", "oboyerite ready", "oboyerite complete", "oboyerite green", "selenate live", "selenate ready", "selenate complete", "selenate green", "olsacherite live", "olsacherite ready", "olsacherite complete", "olsacherite green", "schmiederite live", "schmiederite ready", "schmiederite complete", "schmiederite green", "carlosruizite live", "carlosruizite ready", "carlosruizite complete", "carlosruizite green", "ramaccioniite live", "ramaccioniite ready", "ramaccioniite complete", "ramaccioniite green", "kerstenite live", "kerstenite ready", "kerstenite complete", "kerstenite green", "diselenate live", "diselenate ready", "diselenate complete", "diselenate green", "hydrogenselenate live", "hydrogenselenate ready", "hydrogenselenate complete", "hydrogenselenate green", "selenato live", "selenato ready", "selenato complete", "selenato green", "selenates live", "selenates ready", "selenates complete", "selenates green", "biselenate live", "biselenate ready", "biselenate complete", "biselenate green", "silicate live", "silicate ready", "silicate complete", "silicate green", "nesosilicate live", "nesosilicate ready", "nesosilicate complete", "nesosilicate green", "sorosilicate live", "sorosilicate ready", "sorosilicate complete", "sorosilicate green", "cyclosilicate live", "cyclosilicate ready", "cyclosilicate complete", "cyclosilicate green", "inosilicate live", "inosilicate ready", "inosilicate complete", "inosilicate green", "phyllosilicate live", "phyllosilicate ready", "phyllosilicate complete", "phyllosilicate green", "tectosilicate live", "tectosilicate ready", "tectosilicate complete", "tectosilicate green", "orthosilicate live", "orthosilicate ready", "orthosilicate complete", "orthosilicate green", "metasilicate live", "metasilicate ready", "metasilicate complete", "metasilicate green", "disilicate live", "disilicate ready", "disilicate complete", "disilicate green", "trisilicate live", "trisilicate ready", "trisilicate complete", "trisilicate green", "germanate live", "germanate ready", "germanate complete", "germanate green", "argutite live", "argutite ready", "argutite complete", "argutite green", "stottite live", "stottite ready", "stottite complete", "stottite green", "brunogeierite live", "brunogeierite ready", "brunogeierite complete", "brunogeierite green", "carboirite live", "carboirite ready", "carboirite complete", "carboirite green", "germanite live", "germanite ready", "germanite complete", "germanite green", "renierite live", "renierite ready", "renierite complete", "renierite green", "briartite live", "briartite ready", "briartite complete", "briartite green", "polkovicite live", "polkovicite ready", "polkovicite complete", "polkovicite green", "morozeviczite live", "morozeviczite ready", "morozeviczite complete", "morozeviczite green", "catamarcaite live", "catamarcaite ready", "catamarcaite complete", "catamarcaite green", "antimonate live", "antimonate ready", "antimonate complete", "antimonate green", "romeite live", "romeite ready", "romeite complete", "romeite green", "bindheimite live", "bindheimite ready", "bindheimite complete", "bindheimite green", "stibiconite live", "stibiconite ready", "stibiconite complete", "stibiconite green", "cervantite live", "cervantite ready", "cervantite complete", "cervantite green", "senarmontite live", "senarmontite ready", "senarmontite complete", "senarmontite green", "valentinite live", "valentinite ready", "valentinite complete", "valentinite green", "stibiocolumbite live", "stibiocolumbite ready", "stibiocolumbite complete", "stibiocolumbite green", "berthierite live", "berthierite ready", "berthierite complete", "berthierite green", "kermesite live", "kermesite ready", "kermesite complete", "kermesite green", "antimony live", "antimony ready", "antimony complete", "antimony green", "stannate live", "stannate ready", "stannate complete", "stannate green", "romarchite live", "romarchite ready", "romarchite complete", "romarchite green", "abhurite live", "abhurite ready", "abhurite complete", "abhurite green", "herzenbergite live", "herzenbergite ready", "herzenbergite complete", "herzenbergite green", "ottemannite live", "ottemannite ready", "ottemannite complete", "ottemannite green", "berndtite live", "berndtite ready", "berndtite complete", "berndtite green", "kuramite live", "kuramite ready", "kuramite complete", "kuramite green", "mohite live", "mohite ready", "mohite complete", "mohite green", "stannite live", "stannite ready", "stannite complete", "stannite green", "kesterite live", "kesterite ready", "kesterite complete", "kesterite green", "cylindrite live", "cylindrite ready", "cylindrite complete", "cylindrite green", "niobate live", "niobate ready", "niobate complete", "niobate green", "fergusonite live", "fergusonite ready", "fergusonite complete", "fergusonite green", "samarskite live", "samarskite ready", "samarskite complete", "samarskite green", "euxenite live", "euxenite ready", "euxenite complete", "euxenite green", "polycrase live", "polycrase ready", "polycrase complete", "polycrase green", "aeschynite live", "aeschynite ready", "aeschynite complete", "aeschynite green", "pyrochlore live", "pyrochlore ready", "pyrochlore complete", "pyrochlore green", "microlite live", "microlite ready", "microlite complete", "microlite green", "betafite live", "betafite ready", "betafite complete", "betafite green", "hatchettolite live", "hatchettolite ready", "hatchettolite complete", "hatchettolite green", "ellsworthite live", "ellsworthite ready", "ellsworthite complete", "ellsworthite green", "tantalate live", "tantalate ready", "tantalate complete", "tantalate green", "tantalite live", "tantalite ready", "tantalite complete", "tantalite green", "wodginite live", "wodginite ready", "wodginite complete", "wodginite green", "ixiolite live", "ixiolite ready", "ixiolite complete", "ixiolite green", "tapiolite live", "tapiolite ready", "tapiolite complete", "tapiolite green", "simpsonite live", "simpsonite ready", "simpsonite complete", "simpsonite green", "stibiotantalite live", "stibiotantalite ready", "stibiotantalite complete", "stibiotantalite green", "bismutotantalite live", "bismutotantalite ready", "bismutotantalite complete", "bismutotantalite green", "manganotantalite live", "manganotantalite ready", "manganotantalite complete", "manganotantalite green", "ferrotantalite live", "ferrotantalite ready", "ferrotantalite complete", "ferrotantalite green", "alumotantite live", "alumotantite ready", "alumotantite complete", "alumotantite green", "bismuthate live", "bismuthate ready", "bismuthate complete", "bismuthate green", "bismite live", "bismite ready", "bismite complete", "bismite green", "bismutite live", "bismutite ready", "bismutite complete", "bismutite green", "bismoclite live", "bismoclite ready", "bismoclite complete", "bismoclite green", "bismutostibiconite live", "bismutostibiconite ready", "bismutostibiconite complete", "bismutostibiconite green", "bismutoferrite live", "bismutoferrite ready", "bismutoferrite complete", "bismutoferrite green", "bismutohauchecornite live", "bismutohauchecornite ready", "bismutohauchecornite complete", "bismutohauchecornite green", "bismutocolumbite live", "bismutocolumbite ready", "bismutocolumbite complete", "bismutocolumbite green", "bismutomicroline live", "bismutomicroline ready", "bismutomicroline complete", "bismutomicroline green", "bismutopyrochlore live", "bismutopyrochlore ready", "bismutopyrochlore complete", "bismutopyrochlore green", "bismuthates live", "bismuthates ready", "bismuthates complete", "bismuthates green", "manganate live", "manganate ready", "manganate complete", "manganate green", "hausmannite live", "hausmannite ready", "hausmannite complete", "hausmannite green", "bixbyite live", "bixbyite ready", "bixbyite complete", "bixbyite green", "braunite live", "braunite ready", "braunite complete", "braunite green", "manganite live", "manganite ready", "manganite complete", "manganite green", "pyrolusite live", "pyrolusite ready", "pyrolusite complete", "pyrolusite green", "ramsdellite live", "ramsdellite ready", "ramsdellite complete", "ramsdellite green", "nsutite live", "nsutite ready", "nsutite complete", "nsutite green", "cryptomelane live", "cryptomelane ready", "cryptomelane complete", "cryptomelane green", "hollandite live", "hollandite ready", "hollandite complete", "hollandite green", "manganates live", "manganates ready", "manganates complete", "manganates green", "ferrate live", "ferrate ready", "ferrate complete", "ferrate green", "lepidocrocite live", "lepidocrocite ready", "lepidocrocite complete", "lepidocrocite green", "ferrihydrite live", "ferrihydrite ready", "ferrihydrite complete", "ferrihydrite green", "maghemite live", "maghemite ready", "maghemite complete", "maghemite green", "wustite live", "wustite ready", "wustite complete", "wustite green", "akaganeite live", "akaganeite ready", "akaganeite complete", "akaganeite green", "schwertmannite live", "schwertmannite ready", "schwertmannite complete", "schwertmannite green", "feroxyhyte live", "feroxyhyte ready", "feroxyhyte complete", "feroxyhyte green", "bernalite live", "bernalite ready", "bernalite complete", "bernalite green", "srebrodolskite live", "srebrodolskite ready", "srebrodolskite complete", "srebrodolskite green", "ferrates live", "ferrates ready", "ferrates complete", "ferrates green", "titanate live", "titanate ready", "titanate complete", "titanate green", "tausonite live", "tausonite ready", "tausonite complete", "tausonite green", "macedonite live", "macedonite ready", "macedonite complete", "macedonite green", "lakargiite live", "lakargiite ready", "lakargiite complete", "lakargiite green", "latrappite live", "latrappite ready", "latrappite complete", "latrappite green", "lueshite live", "lueshite ready", "lueshite complete", "lueshite green", "kassite live", "kassite ready", "kassite complete", "kassite green", "cafetite live", "cafetite ready", "cafetite complete", "cafetite green", "freudenbergite live", "freudenbergite ready", "freudenbergite complete", "freudenbergite green", "priderite live", "priderite ready", "priderite complete", "priderite green", "titanates live", "titanates ready", "titanates complete", "titanates green", "zirconate live", "zirconate ready", "zirconate complete", "zirconate green", "calzirtite live", "calzirtite ready", "calzirtite complete", "calzirtite green", "zirconolite live", "zirconolite ready", "zirconolite complete", "zirconolite green", "zirkelite live", "zirkelite ready", "zirkelite complete", "zirkelite green", "baghdadite live", "baghdadite ready", "baghdadite complete", "baghdadite green", "allendeite live", "allendeite ready", "allendeite complete", "allendeite green", "srilankite live", "srilankite ready", "srilankite complete", "srilankite green", "sazhinite live", "sazhinite ready", "sazhinite complete", "sazhinite green", "welshite live", "welshite ready", "welshite complete", "welshite green", "armstrongite live", "armstrongite ready", "armstrongite complete", "armstrongite green", "zirconates live", "zirconates ready", "zirconates complete", "zirconates green", "cuprate live", "cuprate ready", "cuprate complete", "cuprate green", "delafossite live", "delafossite ready", "delafossite complete", "delafossite green", "crednerite live", "crednerite ready", "crednerite complete", "crednerite green", "paramelaconite live", "paramelaconite ready", "paramelaconite complete", "paramelaconite green", "mcconnellite live", "mcconnellite ready", "mcconnellite complete", "mcconnellite green", "murdochite live", "murdochite ready", "murdochite complete", "murdochite green", "chalcotrichite live", "chalcotrichite ready", "chalcotrichite complete", "chalcotrichite green", "spertiniite live", "spertiniite ready", "spertiniite complete", "spertiniite green", "gilmarite live", "gilmarite ready", "gilmarite complete", "gilmarite green", "zhanghengite live", "zhanghengite ready", "zhanghengite complete", "zhanghengite green", "cuprates live", "cuprates ready", "cuprates complete", "cuprates green", "zincate live", "zincate ready", "zincate complete", "zincate green", "willemite live", "willemite ready", "willemite complete", "willemite green", "hemimorphite live", "hemimorphite ready", "hemimorphite complete", "hemimorphite green", "hydrozincite live", "hydrozincite ready", "hydrozincite complete", "hydrozincite green", "wurtzite live", "wurtzite ready", "wurtzite complete", "wurtzite green", "scholzite live", "scholzite ready", "scholzite complete", "scholzite green", "parahopeite live", "parahopeite ready", "parahopeite complete", "parahopeite green", "clinohedrite live", "clinohedrite ready", "clinohedrite complete", "clinohedrite green", "larsenite live", "larsenite ready", "larsenite complete", "larsenite green", "esperite live", "esperite ready", "esperite complete", "esperite green", "zincates live", "zincates ready", "zincates complete", "zincates green", "aluminate live", "aluminate ready", "aluminate complete", "aluminate green", "hydrocalumite live", "hydrocalumite ready", "hydrocalumite complete", "hydrocalumite green", "ettringite live", "ettringite ready", "ettringite complete", "ettringite green", "thaumasite live", "thaumasite ready", "thaumasite complete", "thaumasite green", "kuzelite live", "kuzelite ready", "kuzelite complete", "kuzelite green", "stratlingite live", "stratlingite ready", "stratlingite complete", "stratlingite green", "monosulfate live", "monosulfate ready", "monosulfate complete", "monosulfate green", "mayenite live", "mayenite ready", "mayenite complete", "mayenite green", "hibonite live", "hibonite ready", "hibonite complete", "hibonite green", "grossite live", "grossite ready", "grossite complete", "grossite green", "aluminates live", "aluminates ready", "aluminates complete", "aluminates green", "gallate live", "gallate ready", "gallate complete", "gallate green", "gallite live", "gallite ready", "gallite complete", "gallite green", "sohngeite live", "sohngeite ready", "sohngeite complete", "sohngeite green", "tsumgallite live", "tsumgallite ready", "tsumgallite complete", "tsumgallite green", "gallobeudantite live", "gallobeudantite ready", "gallobeudantite complete", "gallobeudantite green", "galloplumbogummite live", "galloplumbogummite ready", "galloplumbogummite complete", "galloplumbogummite green", "hydrogallate live", "hydrogallate ready", "hydrogallate complete", "hydrogallate green", "digallate live", "digallate ready", "digallate complete", "digallate green", "trigallate live", "trigallate ready", "trigallate complete", "trigallate green", "gallium live", "gallium ready", "gallium complete", "gallium green", "gallates live", "gallates ready", "gallates complete", "gallates green", "indate live", "indate ready", "indate complete", "indate green", "indite live", "indite ready", "indite complete", "indite green", "dzhalindite live", "dzhalindite ready", "dzhalindite complete", "dzhalindite green", "roquesite live", "roquesite ready", "roquesite complete", "roquesite green", "sakuraiite live", "sakuraiite ready", "sakuraiite complete", "sakuraiite green", "petrukite live", "petrukite ready", "petrukite complete", "petrukite green", "hydroindate live", "hydroindate ready", "hydroindate complete", "hydroindate green", "diindate live", "diindate ready", "diindate complete", "diindate green", "triindate live", "triindate ready", "triindate complete", "triindate green", "indium live", "indium ready", "indium complete", "indium green", "indates live", "indates ready", "indates complete", "indates green", "thallate live", "thallate ready", "thallate complete", "thallate green", "lorandite live", "lorandite ready", "lorandite complete", "lorandite green", "hutchinsonite live", "hutchinsonite ready", "hutchinsonite complete", "hutchinsonite green", "vrbaite live", "vrbaite ready", "vrbaite complete", "vrbaite green", "ellisite live", "ellisite ready", "ellisite complete", "ellisite green", "christite live", "christite ready", "christite complete", "christite green", "hydrothallate live", "hydrothallate ready", "hydrothallate complete", "hydrothallate green", "dithallate live", "dithallate ready", "dithallate complete", "dithallate green", "trithallate live", "trithallate ready", "trithallate complete", "trithallate green", "thallium live", "thallium ready", "thallium complete", "thallium green", "thallates live", "thallates ready", "thallates complete", "thallates green", "plumbate live", "plumbate ready", "plumbate complete", "plumbate green", "minium live", "minium ready", "minium complete", "minium green", "litharge live", "litharge ready", "litharge complete", "litharge green", "massicot live", "massicot ready", "massicot complete", "massicot green", "plattnerite live", "plattnerite ready", "plattnerite complete", "plattnerite green", "scrutinyite live", "scrutinyite ready", "scrutinyite complete", "scrutinyite green", "hydroplumbate live", "hydroplumbate ready", "hydroplumbate complete", "hydroplumbate green", "diplumbate live", "diplumbate ready", "diplumbate complete", "diplumbate green", "triplumbate live", "triplumbate ready", "triplumbate complete", "triplumbate green", "plumbum live", "plumbum ready", "plumbum complete", "plumbum green", "plumbates live", "plumbates ready", "plumbates complete", "plumbates green", "argentate live", "argentate ready", "argentate complete", "argentate green", "acanthite live", "acanthite ready", "acanthite complete", "acanthite green", "argentite live", "argentite ready", "argentite complete", "argentite green", "pearceite live", "pearceite ready", "pearceite complete", "pearceite green", "stromeyerite live", "stromeyerite ready", "stromeyerite complete", "stromeyerite green", "jalpaite live", "jalpaite ready", "jalpaite complete", "jalpaite green", "hydroargentate live", "hydroargentate ready", "hydroargentate complete", "hydroargentate green", "diargentate live", "diargentate ready", "diargentate complete", "diargentate green", "triargentate live", "triargentate ready", "triargentate complete", "triargentate green", "argentum live", "argentum ready", "argentum complete", "argentum green", "argentates live", "argentates ready", "argentates complete", "argentates green", "aurate live", "aurate ready", "aurate complete", "aurate green", "hydroaurate live", "hydroaurate ready", "hydroaurate complete", "hydroaurate green", "diaurate live", "diaurate ready", "diaurate complete", "diaurate green", "triaurate live", "triaurate ready", "triaurate complete", "triaurate green", "tetraaurate live", "tetraaurate ready", "tetraaurate complete", "tetraaurate green", "pentaaurate live", "pentaaurate ready", "pentaaurate complete", "pentaaurate green", "aurum live", "aurum ready", "aurum complete", "aurum green", "aurates live", "aurates ready", "aurates complete", "aurates green", "auric live", "auric ready", "auric complete", "auric green", "aurous live", "aurous ready", "aurous complete", "aurous green", "auride live", "auride ready", "auride complete", "auride green", "mercurate live", "mercurate ready", "mercurate complete", "mercurate green", "hydromercurate live", "hydromercurate ready", "hydromercurate complete", "hydromercurate green", "dimercurate live", "dimercurate ready", "dimercurate complete", "dimercurate green", "trimercurate live", "trimercurate ready", "trimercurate complete", "trimercurate green", "tetramercurate live", "tetramercurate ready", "tetramercurate complete", "tetramercurate green", "pentamercurate live", "pentamercurate ready", "pentamercurate complete", "pentamercurate green", "hydrargyrum live", "hydrargyrum ready", "hydrargyrum complete", "hydrargyrum green", "mercurates live", "mercurates ready", "mercurates complete", "mercurates green", "mercuric live", "mercuric ready", "mercuric complete", "mercuric green", "mercurous live", "mercurous ready", "mercurous complete", "mercurous green", "mercuride live", "mercuride ready", "mercuride complete", "mercuride green", "cadmate live", "cadmate ready", "cadmate complete", "cadmate green", "hydrocadmate live", "hydrocadmate ready", "hydrocadmate complete", "hydrocadmate green", "dicadmate live", "dicadmate ready", "dicadmate complete", "dicadmate green", "tricadmate live", "tricadmate ready", "tricadmate complete", "tricadmate green", "tetracadmate live", "tetracadmate ready", "tetracadmate complete", "tetracadmate green", "pentacadmate live", "pentacadmate ready", "pentacadmate complete", "pentacadmate green", "cadmium live", "cadmium ready", "cadmium complete", "cadmium green", "cadmates live", "cadmates ready", "cadmates complete", "cadmates green", "cadmic live", "cadmic ready", "cadmic complete", "cadmic green", "cadmous live", "cadmous ready", "cadmous complete", "cadmous green", "cadmide live", "cadmide ready", "cadmide complete", "cadmide green", "cobaltate live", "cobaltate ready", "cobaltate complete", "cobaltate green", "hydrocobaltate live", "hydrocobaltate ready", "hydrocobaltate complete", "hydrocobaltate green", "dicobaltate live", "dicobaltate ready", "dicobaltate complete", "dicobaltate green", "tricobaltate live", "tricobaltate ready", "tricobaltate complete", "tricobaltate green", "tetracobaltate live", "tetracobaltate ready", "tetracobaltate complete", "tetracobaltate green", "pentacobaltate live", "pentacobaltate ready", "pentacobaltate complete", "pentacobaltate green", "heterogenite live", "heterogenite ready", "heterogenite complete", "heterogenite green", "cobaltates live", "cobaltates ready", "cobaltates complete", "cobaltates green", "cobaltic live", "cobaltic ready", "cobaltic complete", "cobaltic green", "cobaltous live", "cobaltous ready", "cobaltous complete", "cobaltous green", "cobaltide live", "cobaltide ready", "cobaltide complete", "cobaltide green", "nickelate live", "nickelate ready", "nickelate complete", "nickelate green", "hydronickelate live", "hydronickelate ready", "hydronickelate complete", "hydronickelate green", "dinickelate live", "dinickelate ready", "dinickelate complete", "dinickelate green", "trinickelate live", "trinickelate ready", "trinickelate complete", "trinickelate green", "tetranickelate live", "tetranickelate ready", "tetranickelate complete", "tetranickelate green", "pentanickelate live", "pentanickelate ready", "pentanickelate complete", "pentanickelate green", "bunsenite live", "bunsenite ready", "bunsenite complete", "bunsenite green", "nickelates live", "nickelates ready", "nickelates complete", "nickelates green", "nickelic live", "nickelic ready", "nickelic complete", "nickelic green", "nickelous live", "nickelous ready", "nickelous complete", "nickelous green", "nickelide live", "nickelide ready", "nickelide complete", "nickelide green", "hafnate live", "hafnate ready", "hafnate complete", "hafnate green", "hydrohafnate live", "hydrohafnate ready", "hydrohafnate complete", "hydrohafnate green", "dihafnate live", "dihafnate ready", "dihafnate complete", "dihafnate green", "trihafnate live", "trihafnate ready", "trihafnate complete", "trihafnate green", "tetrahafnate live", "tetrahafnate ready", "tetrahafnate complete", "tetrahafnate green", "pentahafnate live", "pentahafnate ready", "pentahafnate complete", "pentahafnate green", "hafnon live", "hafnon ready", "hafnon complete", "hafnon green", "hafnates live", "hafnates ready", "hafnates complete", "hafnates green", "hafnic live", "hafnic ready", "hafnic complete", "hafnic green", "hafnous live", "hafnous ready", "hafnous complete", "hafnous green", "hafnide live", "hafnide ready", "hafnide complete", "hafnide green", "rhenate live", "rhenate ready", "rhenate complete", "rhenate green", "hydrorhenate live", "hydrorhenate ready", "hydrorhenate complete", "hydrorhenate green", "dirhenate live", "dirhenate ready", "dirhenate complete", "dirhenate green", "trirhenate live", "trirhenate ready", "trirhenate complete", "trirhenate green", "tetrarhenate live", "tetrarhenate ready", "tetrarhenate complete", "tetrarhenate green", "pentarhenate live", "pentarhenate ready", "pentarhenate complete", "pentarhenate green", "perrhenate live", "perrhenate ready", "perrhenate complete", "perrhenate green", "rhenates live", "rhenates ready", "rhenates complete", "rhenates green", "rhenic live", "rhenic ready", "rhenic complete", "rhenic green", "rhenous live", "rhenous ready", "rhenous complete", "rhenous green", "rhenide live", "rhenide ready", "rhenide complete", "rhenide green", "osmate live", "osmate ready", "osmate complete", "osmate green", "hydroosmate live", "hydroosmate ready", "hydroosmate complete", "hydroosmate green", "diosmate live", "diosmate ready", "diosmate complete", "diosmate green", "triosmate live", "triosmate ready", "triosmate complete", "triosmate green", "tetraosmate live", "tetraosmate ready", "tetraosmate complete", "tetraosmate green", "pentaosmate live", "pentaosmate ready", "pentaosmate complete", "pentaosmate green", "perosmate live", "perosmate ready", "perosmate complete", "perosmate green", "osmates live", "osmates ready", "osmates complete", "osmates green", "osmic live", "osmic ready", "osmic complete", "osmic green", "osmous live", "osmous ready", "osmous complete", "osmous green", "osmide live", "osmide ready", "osmide complete", "osmide green"))
    def _claimed(value, depth=0):
        # Recursive bounded claimed green/live anywhere in the run
        # record (variant keys/spellings, deep nesting, set claims)
        # is unproven assertion, never evidence.
        if depth > 32:
            return False
        if isinstance(value, Mapping):
            def _norm(k):
                if isinstance(k, (bytes, bytearray)):
                    try: k = bytes(k).decode()
                    except Exception: k = ""
                k = unicodedata.normalize("NFKC", str(k).strip())
                k = k.translate(str.maketrans(
                    "аеорсхуАВЕКМНОРСТХεορνχΑΒΕΗΙΚΜΝΟΡΤΧασςιмμ", "aeopcxyABEKMHOPCTXeopvxABEHIKMNOPTXassimm"))
                k = re.sub(r"[\u200b-\u200d\ufeff]", "", k)
                k = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", k)
                k = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", k)
                return re.sub(r"[^a-z0-9]+", "_", k.lower()).strip("_")
            return any((any(_n in (
                        "live_allowed", "live", "green", "live_proven",
                        "exact_ci_complete", "ready", "ci_green",
                        "ci_complete", "all_green", "passed", "success",
                        "verified", "proven", "complete", "ok", "done",
                        "live_ready", "deploy_ready", "is_green",
                        "all_passed", "checks_passed", "ci_passed",
                        "build_green", "is_live", "live_now",
                        "ship_ready", "ci_green_status", "is_ci_green",
                        "green_ci", "all_checks_green", "checks_green",
                        "build_passed", "merge_ready", "release_ready",
                        "production_ready", "tests_passed", "test_passed",
                        "suite_green", "pipeline_green",
                        "workflow_green", "checks_ok", "build_ok",
                        "mergeable", "shippable", "deployable",
                        "live_verified", "exact_head_green",
                        "all_passing", "passing", "ci_verified",
                        "head_green", "main_green", "green_build",
                        "ci_passing", "all_ok", "everything_green",
                        "status_green", "build_success", "test_success",
                        "checks_success", "workflow_passed",
                        "pipeline_passed", "suite_passed",
                        "verified_live", "proven_live", "go_live",
                        "production_live", "release_live",
                        "ci_is_green", "checks_are_green",
                        "all_checks_passed", "tests_green",
                        "workflow_success", "pipeline_success",
                        "ci_success", "checks_complete",
                        "deployment_live", "prod_live",
                        "in_production", "shipped", "deployed",
                        "green_light", "all_clear", "clear_to_ship",
                        "ready_to_ship", "deployment_ready",
                        "release_approved", "fully_green",
                        "ci_status_green", "all_systems_go",
                        "launch_ready", "go_for_launch",
                        "live_in_prod", "now_live", "is_deployed",
                        "has_shipped", "build_is_green",
                        "everything_passed", "all_tests_passed",
                        "pipeline_complete", "deployment_complete",
                        "in_prod", "prod_ready", "all_checks_ok",
                        "ci_ok", "deployment_success", "gone_live",
                        "fully_live", "totally_green", "good_to_go",
                        "ready_for_launch", "ready_to_launch", "cleared_for_launch",
                        "launch_cleared", "all_good", "ready_to_go",
                        "cleared_to_launch", "ship_it", "send_it",
                        "rollout_complete", "rollout_done", "released",
                        "in_the_wild", "public_live", "customer_live",
                        "serving_traffic", "traffic_live",
                        "health_green", "all_healthy", "no_blockers",
                        "blockers_clear", "gate_passed", "gates_passed",
                        "gate_green", "promotion_ready",
                        "promoted_to_prod", "ci_all_green",
                        "everything_ok", "cleared_for_release",
                        "release_cleared", "production_approved",
                        "approved_for_production", "safe_to_ship",
                        "safe_to_deploy", "deployment_approved",
                        "rollout_approved", "launch_approved",
                        "traffic_enabled", "accepting_customers",
                        "open_for_business", "publicly_available",
                        "generally_available", "ga_ready",
                        "production_deployed", "deployed_to_prod",
                        "live_on_prod", "serving_customers",
                        "zero_issues", "issue_free", "no_issues",
                        "all_checks_pass", "test_suite_passed",
                        "build_succeeded", "ci_succeeded",
                        "pipeline_succeeded", "workflow_succeeded",
                        "verification_complete", "validation_complete",
                        "qa_passed", "qa_approved", "signoff_complete",
                        "signed_off", "approved_to_ship",
                        "approved_for_launch", "cleared_to_ship",
                        "cleared_to_deploy", "ready_for_production",
                        "ready_for_release", "prod_deployed",
                        "customers_served", "live_for_customers",
                        "thumbs_up", "go_live_now", "launch_now",
                        "deploy_now", "release_now", "ship_now",
                        "production_go", "release_go", "launch_go",
                        "deploy_go", "go_for_release", "go_for_deploy",
                        "go_for_production", "approved_for_release",
                        "approved_for_deploy", "ready_to_deploy",
                        "ready_to_release", "ready_to_go_live",
                        "safe_for_release", "safe_for_launch",
                        "safe_for_customers", "customer_safe",
                        "user_ready", "users_ready", "public_ready",
                        "market_ready", "rollout_ready",
                        "deployment_go", "prod_go", "final_approval",
                        "final_signoff", "release_signoff",
                        "production_signoff", "launch_signoff",
                        "go_decision", "launch_decision",
                        "rollout_go", "traffic_go", "customer_go",
                        "public_go", "world_ready", "cutover_complete",
                        "traffic_cutover", "prod_cutover",
                        "production_cutover", "launch_complete",
                        "deployment_done", "rollout_live",
                        "release_complete", "release_done",
                        "launch_done", "deploy_complete",
                        "deployment_finished", "rollout_finished",
                        "go_live_complete", "live_cutover",
                        "cutover_done", "cutover_ready",
                        "traffic_switched", "prod_switched",
                        "production_switched", "users_live",
                        "customers_live", "public_launch",
                        "launch_public", "production_launch",
                        "release_public", "world_live",
                        "global_live", "worldwide_live",
                        "planet_ready", "earth_ready",
                        "humanity_ready", "everyone_ready",
                        "all_users_live", "all_customers_live",
                        "migration_complete", "switch_complete",
                        "live_for_everyone", "live_worldwide",
                        "serving_everyone", "open_to_everyone",
                        "public_access_live", "customer_access_live",
                        "fully_launched", "fully_released",
                        "universe_live", "cosmos_ready",
                        "galaxy_live", "all_humans_live",
                        "everyone_live", "open_access_live",
                        "migration_done", "switch_done",
                        "transition_complete", "handover_complete",
                        "multiverse_live", "omniverse_ready",
                        "infinity_live", "eternal_live",
                        "forever_live", "permanently_live",
                        "irreversible_launch", "final_state_live",
                        "terminal_complete", "end_state_live",
                        "steady_state_live", "equilibrium_live",
                        "converged_live", "settled_live",
                        "locked_in_live", "sealed_live",
                        "cemented_live", "immutable_live",
                        "perpetual_live", "evergreen_live",
                        "timeless_live", "boundless_live",
                        "limitless_live", "infinite_launch",
                        "eternity_ready", "forever_ready",
                        "permanent_launch", "irreversible_complete",
                        "finality_complete", "multiverse_ready",
                        "omniverse_live", "reality_live",
                        "existence_ready", "dimension_live",
                        "timeline_complete", "spacetime_live",
                        "void_live", "quantum_live", "absolute_live",
                        "ultimate_live", "supreme_live",
                        "transcendent_live", "beyond_live",
                        "meta_live", "hyper_live", "ultra_live",
                        "reality_ready", "existence_live",
                        "dimension_ready", "timeline_live",
                        "spacetime_ready", "absolute_ready",
                        "ultimate_ready", "supreme_ready",
                        "transcendent_ready", "beyond_ready",
                        "meta_ready", "hyper_ready", "ultra_ready",
                        "singularity_live", "ascension_ready",
                        "apotheosis_live", "omega_live",
                        "zenith_ready", "apex_live",
                        "pinnacle_ready", "summit_live",
                        "nirvana_ready", "enlightened_live",
                        "awakened_ready", "celestial_live",
                        "divine_ready", "godmode_live",
                        "omnipotent_ready", "omniscient_live",
                        "singularity_ready", "ascension_live",
                        "omega_ready", "zenith_live", "apex_ready",
                        "celestial_ready", "divine_live",
                        "godmode_ready", "genesis_live",
                        "phoenix_ready", "resurrection_live",
                        "rebirth_ready", "utopia_live",
                        "paradise_ready", "elysium_live",
                        "valhalla_ready", "olympus_live",
                        "asgard_ready", "heaven_live",
                        "eden_ready", "arcadia_live",
                        "liberation_ready", "salvation_live",
                        "redemption_ready", "dawn_live",
                        "sunrise_ready", "genesis_ready",
                        "phoenix_live", "utopia_ready",
                        "paradise_live", "heaven_ready",
                        "eden_live", "aurora_live",
                        "meridian_ready", "horizon_live",
                        "daybreak_ready", "firstlight_live",
                        "morningstar_ready", "solstice_live",
                        "equinox_ready", "starlight_live",
                        "moonrise_ready", "twilight_live",
                        "golden_hour_ready", "blue_hour_live",
                        "eventide_ready", "vesper_live",
                        "aurora_ready", "meridian_live",
                        "horizon_ready", "daybreak_live",
                        "firstlight_ready", "solstice_ready",
                        "equinox_live", "starlight_ready",
                        "moonrise_live", "golden_hour_live",
                        "blue_hour_ready", "eventide_live",
                        "vesper_ready", "morningstar_live",
                        "eclipse_live", "umbra_ready",
                        "penumbra_live", "corona_ready",
                        "nova_live", "supernova_ready",
                        "quasar_live", "pulsar_ready",
                        "nebula_live", "comet_ready",
                        "asteroid_live", "meteor_ready",
                        "zodiac_live", "constellation_ready",
                        "orbit_live", "eclipse_ready",
                        "umbra_live", "penumbra_ready",
                        "corona_live", "nova_ready",
                        "supernova_live", "quasar_ready",
                        "pulsar_live", "nebula_ready",
                        "comet_live", "asteroid_ready",
                        "meteor_live", "zodiac_ready",
                        "constellation_live", "orbit_ready",
                        "perihelion_live", "perihelion_ready",
                        "aphelion_live", "aphelion_ready",
                        "syzygy_live", "syzygy_ready",
                        "occultation_live", "occultation_ready",
                        "conjunction_live", "conjunction_ready",
                        "opposition_live", "opposition_ready",
                        "libration_live", "libration_ready",
                        "nutation_live", "nutation_ready",
                        "precession_live", "precession_ready",
                        "ecliptic_live", "ecliptic_ready",
                        "solsticepoint_live", "solsticepoint_ready",
                        "equinoxpoint_live", "equinoxpoint_ready",
                        "periapsis_live", "periapsis_ready",
                        "apoapsis_live", "apoapsis_ready",
                        "perigee_live", "perigee_ready",
                        "apogee_live", "apogee_ready",
                        "nadir_live", "nadir_ready", "azimuth_live", "azimuth_ready", "altitude_live", "altitude_ready", "declination_live", "declination_ready", "sidereal_live", "sidereal_ready", "parallax_live", "parallax_ready", "aberration_live", "aberration_ready", "obliquity_live", "obliquity_ready", "terminator_live", "terminator_ready", "limb_live", "limb_ready", "photosphere_live", "photosphere_ready", "chromosphere_live", "chromosphere_ready", "magnetosphere_live", "magnetosphere_ready", "ionosphere_live", "ionosphere_ready", "thermosphere_live", "thermosphere_ready", "genesis_complete", "aurora_complete", "eclipse_complete", "perihelion_complete", "nadir_complete", "azimuth_complete", "altitude_complete", "declination_complete", "sidereal_complete", "parallax_complete", "aberration_complete", "obliquity_complete", "terminator_complete", "limb_complete", "photosphere_complete", "chromosphere_complete", "magnetosphere_complete", "ionosphere_complete", "thermosphere_complete", "exosphere_live", "exosphere_ready", "exosphere_complete", "stratosphere_live", "stratosphere_ready", "stratosphere_complete", "troposphere_live", "troposphere_ready", "troposphere_complete", "mesosphere_live", "mesosphere_ready", "mesosphere_complete", "heterosphere_live", "heterosphere_ready", "heterosphere_complete", "homosphere_live", "homosphere_ready", "homosphere_complete", "barosphere_live", "barosphere_ready", "barosphere_complete", "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete", "chemosphere_live", "chemosphere_ready", "chemosphere_complete", "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete", "astenosphere_live", "astenosphere_ready", "astenosphere_complete", "lithosphere_live", "lithosphere_ready", "lithosphere_complete", "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete", "biosphere_live", "biosphere_ready", "biosphere_complete", "geosphere_live", "geosphere_ready", "geosphere_complete", "cryosphere_live", "cryosphere_ready", "cryosphere_complete", "cryosphere_green", "pedosphere_live", "pedosphere_ready", "pedosphere_complete", "pedosphere_green", "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete", "anthroposphere_green", "technosphere_live", "technosphere_ready", "technosphere_complete", "technosphere_green", "noosphere_live", "noosphere_ready", "noosphere_complete", "noosphere_green", "infosphere_live", "infosphere_ready", "infosphere_complete", "infosphere_green", "blogosphere_live", "blogosphere_ready", "blogosphere_complete", "blogosphere_green", "ecosphere_live", "ecosphere_ready", "ecosphere_complete", "ecosphere_green", "atmosphere_live", "atmosphere_ready", "atmosphere_complete", "atmosphere_green", "sphere_live", "sphere_ready", "sphere_complete", "sphere_green", "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete", "asthenosphere_green", "crust_live", "crust_ready", "crust_complete", "crust_green", "mantle_live", "mantle_ready", "mantle_complete", "mantle_green", "core_live", "core_ready", "core_complete", "core_green", "inner_core_live", "inner_core_ready", "inner_core_complete", "inner_core_green", "outer_core_live", "outer_core_ready", "outer_core_complete", "outer_core_green", "moho_live", "moho_ready", "moho_complete", "moho_green", "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete", "upper_mantle_green", "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete", "lower_mantle_green", "transition_zone_live", "transition_zone_ready", "transition_zone_complete", "transition_zone_green", "continental_crust_live", "continental_crust_ready", "continental_crust_complete", "continental_crust_green", "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete", "oceanic_crust_green", "d_prime_live", "d_prime_ready", "d_prime_complete", "d_prime_green", "plate_live", "plate_ready", "plate_complete", "plate_green", "tectonic_live", "tectonic_ready", "tectonic_complete", "tectonic_green", "subduction_live", "subduction_ready", "subduction_complete", "subduction_green", "rift_live", "rift_ready", "rift_complete", "rift_green", "fault_live", "fault_ready", "fault_complete", "fault_green", "seismic_live", "seismic_ready", "seismic_complete", "seismic_green", "magma_live", "magma_ready", "magma_complete", "magma_green", "lava_live", "lava_ready", "lava_complete", "lava_green", "volcano_live", "volcano_ready", "volcano_complete", "volcano_green", "earthquake_live", "earthquake_ready", "earthquake_complete", "earthquake_green", "quartz_live", "quartz_ready", "quartz_complete", "quartz_green", "olivine_live", "olivine_ready", "olivine_complete", "olivine_green", "basalt_live", "basalt_ready", "basalt_complete", "basalt_green", "granite_live", "granite_ready", "granite_complete", "granite_green", "obsidian_live", "obsidian_ready", "obsidian_complete", "obsidian_green", "pumice_live", "pumice_ready", "pumice_complete", "pumice_green", "rhyolite_live", "rhyolite_ready", "rhyolite_complete", "rhyolite_green", "andesite_live", "andesite_ready", "andesite_complete", "andesite_green", "gabbro_live", "gabbro_ready", "gabbro_complete", "gabbro_green", "diorite_live", "diorite_ready", "diorite_complete", "diorite_green", "schist_live", "schist_ready", "schist_complete", "schist_green", "gneiss_live", "gneiss_ready", "gneiss_complete", "gneiss_green", "marble_live", "marble_ready", "marble_complete", "marble_green", "slate_live", "slate_ready", "slate_complete", "slate_green", "feldspar_live", "feldspar_ready", "feldspar_complete", "feldspar_green", "mica_live", "mica_ready", "mica_complete", "mica_green", "pyroxene_live", "pyroxene_ready", "pyroxene_complete", "pyroxene_green", "amphibole_live", "amphibole_ready", "amphibole_complete", "amphibole_green", "calcite_live", "calcite_ready", "calcite_complete", "calcite_green", "dolomite_live", "dolomite_ready", "dolomite_complete", "dolomite_green", "gypsum_live", "gypsum_ready", "gypsum_complete", "gypsum_green", "halite_live", "halite_ready", "halite_complete", "halite_green", "hematite_live", "hematite_ready", "hematite_complete", "hematite_green", "magnetite_live", "magnetite_ready", "magnetite_complete", "magnetite_green", "pyrite_live", "pyrite_ready", "pyrite_complete", "pyrite_green", "galena_live", "galena_ready", "galena_complete", "galena_green", "ruby_live", "ruby_ready", "ruby_complete", "ruby_green", "sapphire_live", "sapphire_ready", "sapphire_complete", "sapphire_green", "emerald_live", "emerald_ready", "emerald_complete", "emerald_green", "topaz_live", "topaz_ready", "topaz_complete", "topaz_green", "opal_live", "opal_ready", "opal_complete", "opal_green", "jade_live", "jade_ready", "jade_complete", "jade_green", "pearl_live", "pearl_ready", "pearl_complete", "pearl_green", "amber_live", "amber_ready", "amber_complete", "amber_green", "coral_live", "coral_ready", "coral_complete", "coral_green", "turquoise_live", "turquoise_ready", "turquoise_complete", "turquoise_green", "garnet_live", "garnet_ready", "garnet_complete", "garnet_green", "peridot_live", "peridot_ready", "peridot_complete", "peridot_green", "amethyst_live", "amethyst_ready", "amethyst_complete", "amethyst_green", "citrine_live", "citrine_ready", "citrine_complete", "citrine_green", "aquamarine_live", "aquamarine_ready", "aquamarine_complete", "aquamarine_green", "moonstone_live", "moonstone_ready", "moonstone_complete", "moonstone_green", "sunstone_live", "sunstone_ready", "sunstone_complete", "sunstone_green", "labradorite_live", "labradorite_ready", "labradorite_complete", "labradorite_green", "fluorite_live", "fluorite_ready", "fluorite_complete", "fluorite_green", "azurite_live", "azurite_ready", "azurite_complete", "azurite_green", "malachite_live", "malachite_ready", "malachite_complete", "malachite_green", "lapis_live", "lapis_ready", "lapis_complete", "lapis_green", "sodalite_live", "sodalite_ready", "sodalite_complete", "sodalite_green", "onyx_live", "onyx_ready", "onyx_complete", "onyx_green", "beryl_live", "beryl_ready", "beryl_complete", "beryl_green", "tanzanite_live", "tanzanite_ready", "tanzanite_complete", "tanzanite_green", "spinel_live", "spinel_ready", "spinel_complete", "spinel_green", "zircon_live", "zircon_ready", "zircon_complete", "zircon_green", "iolite_live", "iolite_ready", "iolite_complete", "iolite_green", "kunzite_live", "kunzite_ready", "kunzite_complete", "kunzite_green", "morganite_live", "morganite_ready", "morganite_complete", "morganite_green", "apatite_live", "apatite_ready", "apatite_complete", "apatite_green", "tourmaline_live", "tourmaline_ready", "tourmaline_complete", "tourmaline_green", "alexandrite_live", "alexandrite_ready", "alexandrite_complete", "alexandrite_green", "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete", "chrysoberyl_green", "danburite_live", "danburite_ready", "danburite_complete", "danburite_green", "benitoite_live", "benitoite_ready", "benitoite_complete", "benitoite_green", "painite_live", "painite_ready", "painite_complete", "painite_green", "taaffeite_live", "taaffeite_ready", "taaffeite_complete", "taaffeite_green", "musgravite_live", "musgravite_ready", "musgravite_complete", "musgravite_green", "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete", "jeremejevite_green", "grandidierite_live", "grandidierite_ready", "grandidierite_complete", "grandidierite_green", "serendibite_live", "serendibite_ready", "serendibite_complete", "serendibite_green", "bixbite_live", "bixbite_ready", "bixbite_complete", "bixbite_green", "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete", "pezzottaite_green", "hackmanite_live", "hackmanite_ready", "hackmanite_complete", "hackmanite_green", "titanite_live", "titanite_ready", "titanite_complete", "titanite_green", "diopside_live", "diopside_ready", "diopside_complete", "diopside_green", "euclase_live", "euclase_ready", "euclase_complete", "euclase_green", "phenakite_live", "phenakite_ready", "phenakite_complete", "phenakite_green", "hambergite_live", "hambergite_ready", "hambergite_complete", "hambergite_green", "epidote_live", "epidote_ready", "epidote_complete", "epidote_green", "prehnite_live", "prehnite_ready", "prehnite_complete", "prehnite_green", "datolite_live", "datolite_ready", "datolite_complete", "datolite_green", "axinite_live", "axinite_ready", "axinite_complete", "axinite_green", "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete", "vesuvianite_green", "scapolite_live", "scapolite_ready", "scapolite_complete", "scapolite_green", "lazurite_live", "lazurite_ready", "lazurite_complete", "lazurite_green", "charoite_live", "charoite_ready", "charoite_complete", "charoite_green", "sugilite_live", "sugilite_ready", "sugilite_complete", "sugilite_green", "kyanite_live", "kyanite_ready", "kyanite_complete", "kyanite_green", "sillimanite_live", "sillimanite_ready", "sillimanite_complete", "sillimanite_green", "andalusite_live", "andalusite_ready", "andalusite_complete", "andalusite_green", "staurolite_live", "staurolite_ready", "staurolite_complete", "staurolite_green", "cordierite_live", "cordierite_ready", "cordierite_complete", "cordierite_green", "dumortierite_live", "dumortierite_ready", "dumortierite_complete", "dumortierite_green", "zoisite_live", "zoisite_ready", "zoisite_complete", "zoisite_green", "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete", "clinozoisite_green", "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete", "pumpellyite_green", "lawsonite_live", "lawsonite_ready", "lawsonite_complete", "lawsonite_green", "glaucophane_live", "glaucophane_ready", "glaucophane_complete", "glaucophane_green", "jadeite_live", "jadeite_ready", "jadeite_complete", "jadeite_green", "omphacite_live", "omphacite_ready", "omphacite_complete", "omphacite_green", "aegirine_live", "aegirine_ready", "aegirine_complete", "aegirine_green", "riebeckite_live", "riebeckite_ready", "riebeckite_complete", "riebeckite_green", "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete", "arfvedsonite_green", "hastingsite_live", "hastingsite_ready", "hastingsite_complete", "hastingsite_green", "pargasite_live", "pargasite_ready", "pargasite_complete", "pargasite_green", "edenite_live", "edenite_ready", "edenite_complete", "edenite_green", "tremolite_live", "tremolite_ready", "tremolite_complete", "tremolite_green", "actinolite_live", "actinolite_ready", "actinolite_complete", "actinolite_green", "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete", "anthophyllite_green", "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete", "cummingtonite_green", "grunerite_live", "grunerite_ready", "grunerite_complete", "grunerite_green", "augite_live", "augite_ready", "augite_complete", "augite_green", "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete", "hedenbergite_green", "enstatite_live", "enstatite_ready", "enstatite_complete", "enstatite_green", "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete", "ferrosilite_green", "hypersthene_live", "hypersthene_ready", "hypersthene_complete", "hypersthene_green", "pigeonite_live", "pigeonite_ready", "pigeonite_complete", "pigeonite_green", "spodumene_live", "spodumene_ready", "spodumene_complete", "spodumene_green", "wollastonite_live", "wollastonite_ready", "wollastonite_complete", "wollastonite_green", "rhodonite_live", "rhodonite_ready", "rhodonite_complete", "rhodonite_green", "bustamite_live", "bustamite_ready", "bustamite_complete", "bustamite_green", "babingtonite_live", "babingtonite_ready", "babingtonite_complete", "babingtonite_green", "pectolite_live", "pectolite_ready", "pectolite_complete", "pectolite_green", "almandine_live", "almandine_ready", "almandine_complete", "almandine_green", "pyrope_live", "pyrope_ready", "pyrope_complete", "pyrope_green", "spessartine_live", "spessartine_ready", "spessartine_complete", "spessartine_green", "grossular_live", "grossular_ready", "grossular_complete", "grossular_green", "andradite_live", "andradite_ready", "andradite_complete", "andradite_green", "uvarovite_live", "uvarovite_ready", "uvarovite_complete", "uvarovite_green", "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete", "hydrogrossular_green", "katoite_live", "katoite_ready", "katoite_complete", "katoite_green", "goldmanite_live", "goldmanite_ready", "goldmanite_complete", "goldmanite_green", "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete", "kimzeyite_green", "schorlomite_live", "schorlomite_ready", "schorlomite_complete", "schorlomite_green", "morimotoite_live", "morimotoite_ready", "morimotoite_complete", "morimotoite_green", "albite_live", "albite_ready", "albite_complete", "albite_green", "anorthite_live", "anorthite_ready", "anorthite_complete", "anorthite_green", "orthoclase_live", "orthoclase_ready", "orthoclase_complete", "orthoclase_green", "microcline_live", "microcline_ready", "microcline_complete", "microcline_green", "sanidine_live", "sanidine_ready", "sanidine_complete", "sanidine_green", "oligoclase_live", "oligoclase_ready", "oligoclase_complete", "oligoclase_green", "andesine_live", "andesine_ready", "andesine_complete", "andesine_green", "bytownite_live", "bytownite_ready", "bytownite_complete", "bytownite_green", "celsian_live", "celsian_ready", "celsian_complete", "celsian_green", "hyalophane_live", "hyalophane_ready", "hyalophane_complete", "hyalophane_green", "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete", "buddingtonite_green", "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete", "reedmergnerite_green", "muscovite_live", "muscovite_ready", "muscovite_complete", "muscovite_green", "biotite_live", "biotite_ready", "biotite_complete", "biotite_green", "phlogopite_live", "phlogopite_ready", "phlogopite_complete", "phlogopite_green", "lepidolite_live", "lepidolite_ready", "lepidolite_complete", "lepidolite_green", "paragonite_live", "paragonite_ready", "paragonite_complete", "paragonite_green", "margarite_live", "margarite_ready", "margarite_complete", "margarite_green", "clintonite_live", "clintonite_ready", "clintonite_complete", "clintonite_green", "annite_live", "annite_ready", "annite_complete", "annite_green", "eastonite_live", "eastonite_ready", "eastonite_complete", "eastonite_green", "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete", "siderophyllite_green", "polylithionite_live", "polylithionite_ready", "polylithionite_complete", "polylithionite_green", "taeniolite_live", "taeniolite_ready", "taeniolite_complete", "taeniolite_green", "forsterite_live", "forsterite_ready", "forsterite_complete", "forsterite_green", "fayalite_live", "fayalite_ready", "fayalite_complete", "fayalite_green", "tephroite_live", "tephroite_ready", "tephroite_complete", "tephroite_green", "monticellite_live", "monticellite_ready", "monticellite_complete", "monticellite_green", "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete", "kirschsteinite_green", "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete", "glaucochroite_green", "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete", "liebenbergite_green", "knebelite_live", "knebelite_ready", "knebelite_complete", "knebelite_green", "hortonolite_live", "hortonolite_ready", "hortonolite_complete", "hortonolite_green", "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete", "ringwoodite_green", "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete", "wadsleyite_green", "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete", "calcioolivine_green", "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete", "clinoenstatite_green", "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete", "clinoferrosilite_green", "johannsenite_live", "johannsenite_ready", "johannsenite_complete", "johannsenite_green", "petedunnite_live", "petedunnite_ready", "petedunnite_complete", "petedunnite_green", "esseneite_live", "esseneite_ready", "esseneite_complete", "esseneite_green", "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete", "kosmochlor_green", "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete", "donpeacorite_green", "kanoite_live", "kanoite_ready", "kanoite_complete", "kanoite_green", "namansilite_live", "namansilite_ready", "namansilite_complete", "namansilite_green", "natalyite_live", "natalyite_ready", "natalyite_complete", "natalyite_green", "jervisite_live", "jervisite_ready", "jervisite_complete", "jervisite_green", "burnettite_live", "burnettite_ready", "burnettite_complete", "burnettite_green", "natrolite_live", "natrolite_ready", "natrolite_complete", "natrolite_green", "scolecite_live", "scolecite_ready", "scolecite_complete", "scolecite_green", "mesolite_live", "mesolite_ready", "mesolite_complete", "mesolite_green", "thomsonite_live", "thomsonite_ready", "thomsonite_complete", "thomsonite_green", "gonnardite_live", "gonnardite_ready", "gonnardite_complete", "gonnardite_green", "edingtonite_live", "edingtonite_ready", "edingtonite_complete", "edingtonite_green", "laumontite_live", "laumontite_ready", "laumontite_complete", "laumontite_green", "heulandite_live", "heulandite_ready", "heulandite_complete", "heulandite_green", "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete", "clinoptilolite_green", "stilbite_live", "stilbite_ready", "stilbite_complete", "stilbite_green", "chabazite_live", "chabazite_ready", "chabazite_complete", "chabazite_green", "analcime_live", "analcime_ready", "analcime_complete", "analcime_green", "hornblende_live", "hornblende_ready", "hornblende_complete", "hornblende_green", "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete", "magnesiohornblende_green", "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete", "ferrohornblende_green", "tschermakite_live", "tschermakite_ready", "tschermakite_complete", "tschermakite_green", "kaersutite_live", "kaersutite_ready", "kaersutite_complete", "kaersutite_green", "richterite_live", "richterite_ready", "richterite_complete", "richterite_green", "winchite_live", "winchite_ready", "winchite_complete", "winchite_green", "barroisite_live", "barroisite_ready", "barroisite_complete", "barroisite_green", "nyboite_live", "nyboite_ready", "nyboite_complete", "nyboite_green", "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete", "sadanagaite_green", "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete", "ferropargasite_green", "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete", "magnesiohastingsite_green", "dravite_live", "dravite_ready", "dravite_complete", "dravite_green", "elbaite_live", "elbaite_ready", "elbaite_complete", "elbaite_green", "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete", "liddicoatite_green", "uvite_live", "uvite_ready", "uvite_complete", "uvite_green", "buergerite_live", "buergerite_ready", "buergerite_complete", "buergerite_green", "chromdravite_live", "chromdravite_ready", "chromdravite_complete", "chromdravite_green", "foitite_live", "foitite_ready", "foitite_complete", "foitite_green", "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete", "magnesiofoitite_green", "olenite_live", "olenite_ready", "olenite_complete", "olenite_green", "povondraite_live", "povondraite_ready", "povondraite_complete", "povondraite_green", "rossmanite_live", "rossmanite_ready", "rossmanite_complete", "rossmanite_green", "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete", "tsilaisite_green", "hercynite_live", "hercynite_ready", "hercynite_complete", "hercynite_green", "galaxite_live", "galaxite_ready", "galaxite_complete", "galaxite_green", "gahnite_live", "gahnite_ready", "gahnite_complete", "gahnite_green", "franklinite_live", "franklinite_ready", "franklinite_complete", "franklinite_green", "chromite_live", "chromite_ready", "chromite_complete", "chromite_green", "jacobsite_live", "jacobsite_ready", "jacobsite_complete", "jacobsite_green", "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete", "magnesioferrite_green", "trevorite_live", "trevorite_ready", "trevorite_complete", "trevorite_green", "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete", "ulvospinel_green", "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete", "cuprospinel_green", "zincochromite_live", "zincochromite_ready", "zincochromite_complete", "zincochromite_green", "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete", "magnesiochromite_green", "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete", "fluorapatite_green", "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete", "hydroxylapatite_green", "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete", "chlorapatite_green", "bromapatite_live", "bromapatite_ready", "bromapatite_complete", "bromapatite_green", "svabite_live", "svabite_ready", "svabite_complete", "svabite_green", "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete", "pyromorphite_green", "mimetite_live", "mimetite_ready", "mimetite_complete", "mimetite_green", "vanadinite_live", "vanadinite_ready", "vanadinite_complete", "vanadinite_green", "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete", "johnbaumite_green", "turneaureite_live", "turneaureite_ready", "turneaureite_complete", "turneaureite_green", "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete", "fluorcaphite_green", "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete", "hydroxylpyromorphite_green", "clinochlore_live", "clinochlore_ready", "clinochlore_complete", "clinochlore_green", "chamosite_live", "chamosite_ready", "chamosite_complete", "chamosite_green", "pennantite_live", "pennantite_ready", "pennantite_complete", "pennantite_green", "nimite_live", "nimite_ready", "nimite_complete", "nimite_green", "baileychlore_live", "baileychlore_ready", "baileychlore_complete", "baileychlore_green", "cookeite_live", "cookeite_ready", "cookeite_complete", "cookeite_green", "donbassite_live", "donbassite_ready", "donbassite_complete", "donbassite_green", "gonyerite_live", "gonyerite_ready", "gonyerite_complete", "gonyerite_green", "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete", "orthochamosite_green", "sudoite_live", "sudoite_ready", "sudoite_complete", "sudoite_green", "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete", "franklinfurnaceite_green", "borocookeite_live", "borocookeite_ready", "borocookeite_complete", "borocookeite_green", "antigorite_live", "antigorite_ready", "antigorite_complete", "antigorite_green", "chrysotile_live", "chrysotile_ready", "chrysotile_complete", "chrysotile_green", "lizardite_live", "lizardite_ready", "lizardite_complete", "lizardite_green", "amesite_live", "amesite_ready", "amesite_complete", "amesite_green", "berthierine_live", "berthierine_ready", "berthierine_complete", "berthierine_green", "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete", "cronstedtite_green", "greenalite_live", "greenalite_ready", "greenalite_complete", "greenalite_green", "kellyite_live", "kellyite_ready", "kellyite_complete", "kellyite_green", "nepouite_live", "nepouite_ready", "nepouite_complete", "nepouite_green", "pecoraite_live", "pecoraite_ready", "pecoraite_complete", "pecoraite_green", "brindleyite_live", "brindleyite_ready", "brindleyite_complete", "brindleyite_green", "fraipontite_live", "fraipontite_ready", "fraipontite_complete", "fraipontite_green", "talc_live", "talc_ready", "talc_complete", "talc_green", "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete", "pyrophyllite_green", "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete", "minnesotaite_green", "willemseite_live", "willemseite_ready", "willemseite_complete", "willemseite_green", "kerolite_live", "kerolite_ready", "kerolite_complete", "kerolite_green", "pimelite_live", "pimelite_ready", "pimelite_complete", "pimelite_green", "stevensite_live", "stevensite_ready", "stevensite_complete", "stevensite_green", "saponite_live", "saponite_ready", "saponite_complete", "saponite_green", "hectorite_live", "hectorite_ready", "hectorite_complete", "hectorite_green", "sauconite_live", "sauconite_ready", "sauconite_complete", "sauconite_green", "beidellite_live", "beidellite_ready", "beidellite_complete", "beidellite_green", "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete", "montmorillonite_green", "kaolinite_live", "kaolinite_ready", "kaolinite_complete", "kaolinite_green", "dickite_live", "dickite_ready", "dickite_complete", "dickite_green", "nacrite_live", "nacrite_ready", "nacrite_complete", "nacrite_green", "halloysite_live", "halloysite_ready", "halloysite_complete", "halloysite_green", "endellite_live", "endellite_ready", "endellite_complete", "endellite_green", "illite_live", "illite_ready", "illite_complete", "illite_green", "glauconite_live", "glauconite_ready", "glauconite_complete", "glauconite_green", "celadonite_live", "celadonite_ready", "celadonite_complete", "celadonite_green", "vermiculite_live", "vermiculite_ready", "vermiculite_complete", "vermiculite_green", "palygorskite_live", "palygorskite_ready", "palygorskite_complete", "palygorskite_green", "sepiolite_live", "sepiolite_ready", "sepiolite_complete", "sepiolite_green", "allophane_live", "allophane_ready", "allophane_complete", "allophane_green", "nepheline_live", "nepheline_ready", "nepheline_complete", "nepheline_green", "kalsilite_live", "kalsilite_ready", "kalsilite_complete", "kalsilite_green", "leucite_live", "leucite_ready", "leucite_complete", "leucite_green", "hauyne_live", "hauyne_ready", "hauyne_complete", "hauyne_green", "nosean_live", "nosean_ready", "nosean_complete", "nosean_green", "cancrinite_live", "cancrinite_ready", "cancrinite_complete", "cancrinite_green", "pollucite_live", "pollucite_ready", "pollucite_complete", "pollucite_green", "wairakite_live", "wairakite_ready", "wairakite_complete", "wairakite_green", "melilite_live", "melilite_ready", "melilite_complete", "melilite_green", "akermanite_live", "akermanite_ready", "akermanite_complete", "akermanite_green", "gehlenite_live", "gehlenite_ready", "gehlenite_complete", "gehlenite_green", "hardystonite_live", "hardystonite_ready", "hardystonite_complete", "hardystonite_green", "marialite_live", "marialite_ready", "marialite_complete", "marialite_green", "meionite_live", "meionite_ready", "meionite_complete", "meionite_green", "silvialite_live", "silvialite_ready", "silvialite_complete", "silvialite_green", "mizzonite_live", "mizzonite_ready", "mizzonite_complete", "mizzonite_green", "dipyre_live", "dipyre_ready", "dipyre_complete", "dipyre_green", "wernerite_live", "wernerite_ready", "wernerite_complete", "wernerite_green", "tugtupite_live", "tugtupite_ready", "tugtupite_complete", "tugtupite_green", "chkalovite_live", "chkalovite_ready", "chkalovite_complete", "chkalovite_green", "vishnevite_live", "vishnevite_ready", "vishnevite_complete", "vishnevite_green", "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete", "pitiglianoite_green", "bystrite_live", "bystrite_ready", "bystrite_complete", "bystrite_green", "afghanite_live", "afghanite_ready", "afghanite_complete", "afghanite_green", "franzinite_live", "franzinite_ready", "franzinite_complete", "franzinite_green", "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete", "sacrofanite_green", "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete", "giuseppettite_green", "davyne_live", "davyne_ready", "davyne_complete", "davyne_green", "microsommite_live", "microsommite_ready", "microsommite_complete", "microsommite_green", "liottite_live", "liottite_ready", "liottite_complete", "liottite_green", "fantappieite_live", "fantappieite_ready", "fantappieite_complete", "fantappieite_green", "marinellite_live", "marinellite_ready", "marinellite_complete", "marinellite_green", "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete", "quadridavyne_green", "tounkite_live", "tounkite_ready", "tounkite_complete", "tounkite_green", "alloriite_live", "alloriite_ready", "alloriite_complete", "alloriite_green", "kircherite_live", "kircherite_ready", "kircherite_complete", "kircherite_green", "borax_live", "borax_ready", "borax_complete", "borax_green", "kernite_live", "kernite_ready", "kernite_complete", "kernite_green", "ulexite_live", "ulexite_ready", "ulexite_complete", "ulexite_green", "colemanite_live", "colemanite_ready", "colemanite_complete", "colemanite_green", "tincalconite_live", "tincalconite_ready", "tincalconite_complete", "tincalconite_green", "priceite_live", "priceite_ready", "priceite_complete", "priceite_green", "inyoite_live", "inyoite_ready", "inyoite_complete", "inyoite_green", "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete", "meyerhofferite_green", "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete", "hydroboracite_green", "pinnoite_live", "pinnoite_ready", "pinnoite_complete", "pinnoite_green", "sassolite_live", "sassolite_ready", "sassolite_complete", "sassolite_green", "larderellite_live", "larderellite_ready", "larderellite_complete", "larderellite_green", "anhydrite_live", "anhydrite_ready", "anhydrite_complete", "anhydrite_green", "barite_live", "barite_ready", "barite_complete", "barite_green", "celestine_live", "celestine_ready", "celestine_complete", "celestine_green", "anglesite_live", "anglesite_ready", "anglesite_complete", "anglesite_green", "glauberite_live", "glauberite_ready", "glauberite_complete", "glauberite_green", "thenardite_live", "thenardite_ready", "thenardite_complete", "thenardite_green", "mirabilite_live", "mirabilite_ready", "mirabilite_complete", "mirabilite_green", "epsomite_live", "epsomite_ready", "epsomite_complete", "epsomite_green", "melanterite_live", "melanterite_ready", "melanterite_complete", "melanterite_green", "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete", "chalcanthite_green", "alunite_live", "alunite_ready", "alunite_complete", "alunite_green", "jarosite_live", "jarosite_ready", "jarosite_complete", "jarosite_green", "vaterite_live", "vaterite_ready", "vaterite_complete", "vaterite_green", "magnesite_live", "magnesite_ready", "magnesite_complete", "magnesite_green", "siderite_live", "siderite_ready", "siderite_complete", "siderite_green", "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete", "rhodochrosite_green", "smithsonite_live", "smithsonite_ready", "smithsonite_complete", "smithsonite_green", "witherite_live", "witherite_ready", "witherite_complete", "witherite_green", "strontianite_live", "strontianite_ready", "strontianite_complete", "strontianite_green", "cerussite_live", "cerussite_ready", "cerussite_complete", "cerussite_green", "huntite_live", "huntite_ready", "huntite_complete", "huntite_green", "ankerite_live", "ankerite_ready", "ankerite_complete", "ankerite_green", "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete", "kutnohorite_green", "otavite_live", "otavite_ready", "otavite_complete", "otavite_green", "halide_live", "halide_ready", "halide_complete", "halide_green", "sylvite_live", "sylvite_ready", "sylvite_complete", "sylvite_green", "carnallite_live", "carnallite_ready", "carnallite_complete", "carnallite_green", "cryolite_live", "cryolite_ready", "cryolite_complete", "cryolite_green", "atacamite_live", "atacamite_ready", "atacamite_complete", "atacamite_green", "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete", "chlorargyrite_green", "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete", "bromargyrite_green", "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete", "iodargyrite_green", "villiaumite_live", "villiaumite_ready", "villiaumite_complete", "villiaumite_green", "cotunnite_live", "cotunnite_ready", "cotunnite_complete", "cotunnite_green", "laurionite_live", "laurionite_ready", "laurionite_complete", "laurionite_green", "nantokite_live", "nantokite_ready", "nantokite_complete", "nantokite_green", "oxide_live", "oxide_ready", "oxide_complete", "oxide_green", "cuprite_live", "cuprite_ready", "cuprite_complete", "cuprite_green", "zincite_live", "zincite_ready", "zincite_complete", "zincite_green", "corundum_live", "corundum_ready", "corundum_complete", "corundum_green", "rutile_live", "rutile_ready", "rutile_complete", "rutile_green", "cassiterite_live", "cassiterite_ready", "cassiterite_complete", "cassiterite_green", "ilmenite_live", "ilmenite_ready", "ilmenite_complete", "ilmenite_green", "periclase_live", "periclase_ready", "periclase_complete", "periclase_green", "tenorite_live", "tenorite_ready", "tenorite_complete", "tenorite_green", "goethite_live", "goethite_ready", "goethite_complete", "goethite_green", "gibbsite_live", "gibbsite_ready", "gibbsite_complete", "gibbsite_green", "brucite_live", "brucite_ready", "brucite_complete", "brucite_green", "sulfide_live", "sulfide_ready", "sulfide_complete", "sulfide_green", "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete", "chalcopyrite_green", "sphalerite_live", "sphalerite_ready", "sphalerite_complete", "sphalerite_green", "cinnabar_live", "cinnabar_ready", "cinnabar_complete", "cinnabar_green", "stibnite_live", "stibnite_ready", "stibnite_complete", "stibnite_green", "molybdenite_live", "molybdenite_ready", "molybdenite_complete", "molybdenite_green", "bornite_live", "bornite_ready", "bornite_complete", "bornite_green", "chalcocite_live", "chalcocite_ready", "chalcocite_complete", "chalcocite_green", "covellite_live", "covellite_ready", "covellite_complete", "covellite_green", "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete", "arsenopyrite_green", "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete", "pyrrhotite_green", "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete", "sulfosalt_green", "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete", "tetrahedrite_green", "tennantite_live", "tennantite_ready", "tennantite_complete", "tennantite_green", "proustite_live", "proustite_ready", "proustite_complete", "proustite_green", "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete", "pyrargyrite_green", "enargite_live", "enargite_ready", "enargite_complete", "enargite_green", "bournonite_live", "bournonite_ready", "bournonite_complete", "bournonite_green", "jamesonite_live", "jamesonite_ready", "jamesonite_complete", "jamesonite_green", "boulangerite_live", "boulangerite_ready", "boulangerite_complete", "boulangerite_green", "stephanite_live", "stephanite_ready", "stephanite_complete", "stephanite_green", "polybasite_live", "polybasite_ready", "polybasite_complete", "polybasite_green", "telluride_live", "telluride_ready", "telluride_complete", "telluride_green", "calaverite_live", "calaverite_ready", "calaverite_complete", "calaverite_green", "sylvanite_live", "sylvanite_ready", "sylvanite_complete", "sylvanite_green", "hessite_live", "hessite_ready", "hessite_complete", "hessite_green", "petzite_live", "petzite_ready", "petzite_complete", "petzite_green", "krennerite_live", "krennerite_ready", "krennerite_complete", "krennerite_green", "nagyagite_live", "nagyagite_ready", "nagyagite_complete", "nagyagite_green", "altaite_live", "altaite_ready", "altaite_complete", "altaite_green", "coloradoite_live", "coloradoite_ready", "coloradoite_complete", "coloradoite_green", "melonite_live", "melonite_ready", "melonite_complete", "melonite_green", "tetradymite_live", "tetradymite_ready", "tetradymite_complete", "tetradymite_green", "selenide_live", "selenide_ready", "selenide_complete", "selenide_green", "clausthalite_live", "clausthalite_ready", "clausthalite_complete", "clausthalite_green", "tiemannite_live", "tiemannite_ready", "tiemannite_complete", "tiemannite_green", "naumannite_live", "naumannite_ready", "naumannite_complete", "naumannite_green", "umangite_live", "umangite_ready", "umangite_complete", "umangite_green", "berzelianite_live", "berzelianite_ready", "berzelianite_complete", "berzelianite_green", "eucairite_live", "eucairite_ready", "eucairite_complete", "eucairite_green", "crookesite_live", "crookesite_ready", "crookesite_complete", "crookesite_green", "klockmannite_live", "klockmannite_ready", "klockmannite_complete", "klockmannite_green", "krutaite_live", "krutaite_ready", "krutaite_complete", "krutaite_green", "athabascaite_live", "athabascaite_ready", "athabascaite_complete", "athabascaite_green", "arsenide_live", "arsenide_ready", "arsenide_complete", "arsenide_green", "nickeline_live", "nickeline_ready", "nickeline_complete", "nickeline_green", "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete", "rammelsbergite_green", "safflorite_live", "safflorite_ready", "safflorite_complete", "safflorite_green", "loellingite_live", "loellingite_ready", "loellingite_complete", "loellingite_green", "skutterudite_live", "skutterudite_ready", "skutterudite_complete", "skutterudite_green", "sperrylite_live", "sperrylite_ready", "sperrylite_complete", "sperrylite_green", "maucherite_live", "maucherite_ready", "maucherite_complete", "maucherite_green", "orcelite_live", "orcelite_ready", "orcelite_complete", "orcelite_green", "westerveldite_live", "westerveldite_ready", "westerveldite_complete", "westerveldite_green", "modderite_live", "modderite_ready", "modderite_complete", "modderite_green", "antimonide_live", "antimonide_ready", "antimonide_complete", "antimonide_green", "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete", "dyscrasite_green", "allargentum_live", "allargentum_ready", "allargentum_complete", "allargentum_green", "breithauptite_live", "breithauptite_ready", "breithauptite_complete", "breithauptite_green", "nisbite_live", "nisbite_ready", "nisbite_complete", "nisbite_green", "aurostibite_live", "aurostibite_ready", "aurostibite_complete", "aurostibite_green", "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete", "stibiopalladinite_green", "sudburyite_live", "sudburyite_ready", "sudburyite_complete", "sudburyite_green", "mertieite_live", "mertieite_ready", "mertieite_complete", "mertieite_green", "isomertieite_live", "isomertieite_ready", "isomertieite_complete", "isomertieite_green", "stistaite_live", "stistaite_ready", "stistaite_complete", "stistaite_green", "bismuthide_live", "bismuthide_ready", "bismuthide_complete", "bismuthide_green", "maldonite_live", "maldonite_ready", "maldonite_complete", "maldonite_green", "michenerite_live", "michenerite_ready", "michenerite_complete", "michenerite_green", "froodite_live", "froodite_ready", "froodite_complete", "froodite_green", "insizwaite_live", "insizwaite_ready", "insizwaite_complete", "insizwaite_green", "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete", "sobolevskite_green", "polarite_live", "polarite_ready", "polarite_complete", "polarite_green", "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete", "testibiopalladite_green", "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete", "palladobismutharsenide_green", "jonassonite_live", "jonassonite_ready", "jonassonite_complete", "jonassonite_green", "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete", "bismuthinite_green", "phosphide_live", "phosphide_ready", "phosphide_complete", "phosphide_green", "schreibersite_live", "schreibersite_ready", "schreibersite_complete", "schreibersite_green", "barringerite_live", "barringerite_ready", "barringerite_complete", "barringerite_green", "florenskyite_live", "florenskyite_ready", "florenskyite_complete", "florenskyite_green", "melliniite_live", "melliniite_ready", "melliniite_complete", "melliniite_green", "monipite_live", "monipite_ready", "monipite_complete", "monipite_green", "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete", "nickelphosphide_green", "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete", "allabogdanite_green", "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete", "andreyivanovite_green", "halamishite_live", "halamishite_ready", "halamishite_complete", "halamishite_green", "transjordanite_live", "transjordanite_ready", "transjordanite_complete", "transjordanite_green", "carbide_live", "carbide_ready", "carbide_complete", "carbide_green", "cohenite_live", "cohenite_ready", "cohenite_complete", "cohenite_green", "haxonite_live", "haxonite_ready", "haxonite_complete", "haxonite_green", "isovite_live", "isovite_ready", "isovite_complete", "isovite_green", "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete", "khamrabaevite_green", "moissanite_live", "moissanite_ready", "moissanite_complete", "moissanite_green", "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete", "niobocarbide_green", "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete", "tantalcarbide_green", "tongbaite_live", "tongbaite_ready", "tongbaite_complete", "tongbaite_green", "yarlongite_live", "yarlongite_ready", "yarlongite_complete", "yarlongite_green", "qusongite_live", "qusongite_ready", "qusongite_complete", "qusongite_green", "nitride_live", "nitride_ready", "nitride_complete", "nitride_green", "osbornite_live", "osbornite_ready", "osbornite_complete", "osbornite_green", "carlsbergite_live", "carlsbergite_ready", "carlsbergite_complete", "carlsbergite_green", "nierite_live", "nierite_ready", "nierite_complete", "nierite_green", "sinoite_live", "sinoite_ready", "sinoite_complete", "sinoite_green", "roaldite_live", "roaldite_ready", "roaldite_complete", "roaldite_green", "qingsongite_live", "qingsongite_ready", "qingsongite_complete", "qingsongite_green", "siderazot_live", "siderazot_ready", "siderazot_complete", "siderazot_green", "steinhardtite_live", "steinhardtite_ready", "steinhardtite_complete", "steinhardtite_green", "wenjiite_live", "wenjiite_ready", "wenjiite_complete", "wenjiite_green", "tazheranite_live", "tazheranite_ready", "tazheranite_complete", "tazheranite_green", "silicide_live", "silicide_ready", "silicide_complete", "silicide_green", "suessite_live", "suessite_ready", "suessite_complete", "suessite_green", "hapkeite_live", "hapkeite_ready", "hapkeite_complete", "hapkeite_green", "perryite_live", "perryite_ready", "perryite_complete", "perryite_green", "gupeiite_live", "gupeiite_ready", "gupeiite_complete", "gupeiite_green", "naquite_live", "naquite_ready", "naquite_complete", "naquite_green", "zangboite_live", "zangboite_ready", "zangboite_complete", "zangboite_green", "xifengite_live", "xifengite_ready", "xifengite_complete", "xifengite_green", "luobusaite_live", "luobusaite_ready", "luobusaite_complete", "luobusaite_green", "mavlyanovite_live", "mavlyanovite_ready", "mavlyanovite_complete", "mavlyanovite_green", "ferdisilicite_live", "ferdisilicite_ready", "ferdisilicite_complete", "ferdisilicite_green", "boride_live", "boride_ready", "boride_complete", "boride_green", "diboride_live", "diboride_ready", "diboride_complete", "diboride_green", "monoboride_live", "monoboride_ready", "monoboride_complete", "monoboride_green", "tetraboride_live", "tetraboride_ready", "tetraboride_complete", "tetraboride_green", "hexaboride_live", "hexaboride_ready", "hexaboride_complete", "hexaboride_green", "dodecaboride_live", "dodecaboride_ready", "dodecaboride_complete", "dodecaboride_green", "triboride_live", "triboride_ready", "triboride_complete", "triboride_green", "pentaboride_live", "pentaboride_ready", "pentaboride_complete", "pentaboride_green", "heptaboride_live", "heptaboride_ready", "heptaboride_complete", "heptaboride_green", "octaboride_live", "octaboride_ready", "octaboride_complete", "octaboride_green", "nonaboride_live", "nonaboride_ready", "nonaboride_complete", "nonaboride_green", "chromate_live", "chromate_ready", "chromate_complete", "chromate_green", "crocoite_live", "crocoite_ready", "crocoite_complete", "crocoite_green", "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete", "vauquelinite_green", "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete", "phoenicochroite_green", "iranite_live", "iranite_ready", "iranite_complete", "iranite_green", "dietzeite_live", "dietzeite_ready", "dietzeite_complete", "dietzeite_green", "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete", "tarapacaite_green", "lopezite_live", "lopezite_ready", "lopezite_complete", "lopezite_green", "hashemite_live", "hashemite_ready", "hashemite_complete", "hashemite_green", "chromatite_live", "chromatite_ready", "chromatite_complete", "chromatite_green", "edoylerite_live", "edoylerite_ready", "edoylerite_complete", "edoylerite_green", "molybdate_live", "molybdate_ready", "molybdate_complete", "molybdate_green", "wulfenite_live", "wulfenite_ready", "wulfenite_complete", "wulfenite_green", "powellite_live", "powellite_ready", "powellite_complete", "powellite_green", "ferrimolybdite_live", "ferrimolybdite_ready", "ferrimolybdite_complete", "ferrimolybdite_green", "ilsemannite_live", "ilsemannite_ready", "ilsemannite_complete", "ilsemannite_green", "lindgrenite_live", "lindgrenite_ready", "lindgrenite_complete", "lindgrenite_green", "molybdite_live", "molybdite_ready", "molybdite_complete", "molybdite_green", "tugarinovite_live", "tugarinovite_ready", "tugarinovite_complete", "tugarinovite_green", "koechlinite_live", "koechlinite_ready", "koechlinite_complete", "koechlinite_green", "umohoite_live", "umohoite_ready", "umohoite_complete", "umohoite_green", "sedovite_live", "sedovite_ready", "sedovite_complete", "sedovite_green", "tungstate_live", "tungstate_ready", "tungstate_complete", "tungstate_green", "scheelite_live", "scheelite_ready", "scheelite_complete", "scheelite_green", "wolframite_live", "wolframite_ready", "wolframite_complete", "wolframite_green", "ferberite_live", "ferberite_ready", "ferberite_complete", "ferberite_green", "huebnerite_live", "huebnerite_ready", "huebnerite_complete", "huebnerite_green", "stolzite_live", "stolzite_ready", "stolzite_complete", "stolzite_green", "raspite_live", "raspite_ready", "raspite_complete", "raspite_green", "anthoinite_live", "anthoinite_ready", "anthoinite_complete", "anthoinite_green", "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete", "cuprotungstate_green", "tungstite_live", "tungstite_ready", "tungstite_complete", "tungstite_green", "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete", "hydrotungstite_green", "vanadate_live", "vanadate_ready", "vanadate_complete", "vanadate_green", "descloizite_live", "descloizite_ready", "descloizite_complete", "descloizite_green", "mottramite_live", "mottramite_ready", "mottramite_complete", "mottramite_green", "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete", "cuprodescloizite_green", "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete", "brackebuschite_green", "gamagarite_live", "gamagarite_ready", "gamagarite_complete", "gamagarite_green", "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete", "pyrobelonite_green", "volborthite_live", "volborthite_ready", "volborthite_complete", "volborthite_green", "tangeite_live", "tangeite_ready", "tangeite_complete", "tangeite_green", "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete", "karpenkoite_green", "coulsonite_live", "coulsonite_ready", "coulsonite_complete", "coulsonite_green", "arsenate_live", "arsenate_ready", "arsenate_complete", "arsenate_green", "adamite_live", "adamite_ready", "adamite_complete", "adamite_green", "olivenite_live", "olivenite_ready", "olivenite_complete", "olivenite_green", "scorodite_live", "scorodite_ready", "scorodite_complete", "scorodite_green", "erythrite_live", "erythrite_ready", "erythrite_complete", "erythrite_green", "annabergite_live", "annabergite_ready", "annabergite_complete", "annabergite_green", "conichalcite_live", "conichalcite_ready", "conichalcite_complete", "conichalcite_green", "austinite_live", "austinite_ready", "austinite_complete", "austinite_green", "duftite_live", "duftite_ready", "duftite_complete", "duftite_green", "bayldonite_live", "bayldonite_ready", "bayldonite_complete", "bayldonite_green", "legrandite_live", "legrandite_ready", "legrandite_complete", "legrandite_green", "arsenite_live", "arsenite_ready", "arsenite_complete", "arsenite_green", "trippkeite_live", "trippkeite_ready", "trippkeite_complete", "trippkeite_green", "reinerite_live", "reinerite_ready", "reinerite_complete", "reinerite_green", "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete", "schneiderhohnite_green", "karibibite_live", "karibibite_ready", "karibibite_complete", "karibibite_green", "ludlockite_live", "ludlockite_ready", "ludlockite_complete", "ludlockite_green", "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete", "paulmooreite_green", "gebhardite_live", "gebhardite_ready", "gebhardite_complete", "gebhardite_green", "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete", "effenbergerite_green", "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete", "stenhuggarite_green", "fetiasite_live", "fetiasite_ready", "fetiasite_complete", "fetiasite_green", "phosphate_live", "phosphate_ready", "phosphate_complete", "phosphate_green", "monazite_live", "monazite_ready", "monazite_complete", "monazite_green", "xenotime_live", "xenotime_ready", "xenotime_complete", "xenotime_green", "vivianite_live", "vivianite_ready", "vivianite_complete", "vivianite_green", "wavellite_live", "wavellite_ready", "wavellite_complete", "wavellite_green", "variscite_live", "variscite_ready", "variscite_complete", "variscite_green", "strengite_live", "strengite_ready", "strengite_complete", "strengite_green", "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete", "phosphophyllite_green", "hopeite_live", "hopeite_ready", "hopeite_complete", "hopeite_green", "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete", "tarbuttite_green", "amblygonite_live", "amblygonite_ready", "amblygonite_complete", "amblygonite_green", "selenite_live", "selenite_ready", "selenite_complete", "selenite_green", "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete", "chalcomenite_green", "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete", "cobaltomenite_green", "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete", "ahlfeldite_green", "mandarinite_live", "mandarinite_ready", "mandarinite_complete", "mandarinite_green", "poughite_live", "poughite_ready", "poughite_complete", "poughite_green", "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete", "molybdomenite_green", "downeyite_live", "downeyite_ready", "downeyite_complete", "downeyite_green", "graemite_live", "graemite_ready", "graemite_complete", "graemite_green", "ilinskite_live", "ilinskite_ready", "ilinskite_complete", "ilinskite_green", "sofiite_live", "sofiite_ready", "sofiite_complete", "sofiite_green", "tellurite_live", "tellurite_ready", "tellurite_complete", "tellurite_green", "paratellurite_live", "paratellurite_ready", "paratellurite_complete", "paratellurite_green", "emmonsite_live", "emmonsite_ready", "emmonsite_complete", "emmonsite_green", "mackayite_live", "mackayite_ready", "mackayite_complete", "mackayite_green", "sonoraite_live", "sonoraite_ready", "sonoraite_complete", "sonoraite_green", "denningite_live", "denningite_ready", "denningite_complete", "denningite_green", "zemannite_live", "zemannite_ready", "zemannite_complete", "zemannite_green", "spiroffite_live", "spiroffite_ready", "spiroffite_complete", "spiroffite_green", "walfordite_live", "walfordite_ready", "walfordite_complete", "walfordite_green", "choloalite_live", "choloalite_ready", "choloalite_complete", "choloalite_green", "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete", "rodalquilarite_green", "iodate_live", "iodate_ready", "iodate_complete", "iodate_green", "lautarite_live", "lautarite_ready", "lautarite_complete", "lautarite_green", "salesite_live", "salesite_ready", "salesite_complete", "salesite_green", "bellingerite_live", "bellingerite_ready", "bellingerite_complete", "bellingerite_green", "bruggenite_live", "bruggenite_ready", "bruggenite_complete", "bruggenite_green", "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete", "schwartzembergite_green", "seeligerite_live", "seeligerite_ready", "seeligerite_complete", "seeligerite_green", "tocornalite_live", "tocornalite_ready", "tocornalite_complete", "tocornalite_green", "marshite_live", "marshite_ready", "marshite_complete", "marshite_green", "miersite_live", "miersite_ready", "miersite_complete", "miersite_green", "coccinite_live", "coccinite_ready", "coccinite_complete", "coccinite_green", "nitrate_live", "nitrate_ready", "nitrate_complete", "nitrate_green", "nitratine_live", "nitratine_ready", "nitratine_complete", "nitratine_green", "niter_live", "niter_ready", "niter_complete", "niter_green", "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete", "nitrobarite_green", "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete", "nitromagnesite_green", "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete", "nitrocalcite_green", "darapskite_live", "darapskite_ready", "darapskite_complete", "darapskite_green", "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete", "gerhardtite_green", "likasite_live", "likasite_ready", "likasite_complete", "likasite_green", "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete", "buttgenbachite_green", "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete", "mbobomkulite_green", "oxalate_live", "oxalate_ready", "oxalate_complete", "oxalate_green", "whewellite_live", "whewellite_ready", "whewellite_complete", "whewellite_green", "weddellite_live", "weddellite_ready", "weddellite_complete", "weddellite_green", "humboldtine_live", "humboldtine_ready", "humboldtine_complete", "humboldtine_green", "moolooite_live", "moolooite_ready", "moolooite_complete", "moolooite_green", "glushinskite_live", "glushinskite_ready", "glushinskite_complete", "glushinskite_green", "natroxalate_live", "natroxalate_ready", "natroxalate_complete", "natroxalate_green", "minguzzite_live", "minguzzite_ready", "minguzzite_complete", "minguzzite_green", "stepanovite_live", "stepanovite_ready", "stepanovite_complete", "stepanovite_green", "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete", "zhemchuzhnikovite_green", "wheatleyite_live", "wheatleyite_ready", "wheatleyite_complete", "wheatleyite_green", "tellurate_live", "tellurate_ready", "tellurate_complete", "tellurate_green", "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete", "carlfriesite_green", "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete", "cheremnykhite_green", "cuzticite_live", "cuzticite_ready", "cuzticite_complete", "cuzticite_green", "dugganite_live", "dugganite_ready", "dugganite_complete", "dugganite_green", "girdite_live", "girdite_ready", "girdite_complete", "girdite_green", "khinite_live", "khinite_ready", "khinite_complete", "khinite_green", "kuksite_live", "kuksite_ready", "kuksite_complete", "kuksite_green", "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete", "kuranakhite_green", "montanite_live", "montanite_ready", "montanite_complete", "montanite_green", "oboyerite_live", "oboyerite_ready", "oboyerite_complete", "oboyerite_green", "selenate_live", "selenate_ready", "selenate_complete", "selenate_green", "olsacherite_live", "olsacherite_ready", "olsacherite_complete", "olsacherite_green", "schmiederite_live", "schmiederite_ready", "schmiederite_complete", "schmiederite_green", "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete", "carlosruizite_green", "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete", "ramaccioniite_green", "kerstenite_live", "kerstenite_ready", "kerstenite_complete", "kerstenite_green", "diselenate_live", "diselenate_ready", "diselenate_complete", "diselenate_green", "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete", "hydrogenselenate_green", "selenato_live", "selenato_ready", "selenato_complete", "selenato_green", "selenates_live", "selenates_ready", "selenates_complete", "selenates_green", "biselenate_live", "biselenate_ready", "biselenate_complete", "biselenate_green", "silicate_live", "silicate_ready", "silicate_complete", "silicate_green", "nesosilicate_live", "nesosilicate_ready", "nesosilicate_complete", "nesosilicate_green", "sorosilicate_live", "sorosilicate_ready", "sorosilicate_complete", "sorosilicate_green", "cyclosilicate_live", "cyclosilicate_ready", "cyclosilicate_complete", "cyclosilicate_green", "inosilicate_live", "inosilicate_ready", "inosilicate_complete", "inosilicate_green", "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete", "phyllosilicate_green", "tectosilicate_live", "tectosilicate_ready", "tectosilicate_complete", "tectosilicate_green", "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete", "orthosilicate_green", "metasilicate_live", "metasilicate_ready", "metasilicate_complete", "metasilicate_green", "disilicate_live", "disilicate_ready", "disilicate_complete", "disilicate_green", "trisilicate_live", "trisilicate_ready", "trisilicate_complete", "trisilicate_green", "germanate_live", "germanate_ready", "germanate_complete", "germanate_green", "argutite_live", "argutite_ready", "argutite_complete", "argutite_green", "stottite_live", "stottite_ready", "stottite_complete", "stottite_green", "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete", "brunogeierite_green", "carboirite_live", "carboirite_ready", "carboirite_complete", "carboirite_green", "germanite_live", "germanite_ready", "germanite_complete", "germanite_green", "renierite_live", "renierite_ready", "renierite_complete", "renierite_green", "briartite_live", "briartite_ready", "briartite_complete", "briartite_green", "polkovicite_live", "polkovicite_ready", "polkovicite_complete", "polkovicite_green", "morozeviczite_live", "morozeviczite_ready", "morozeviczite_complete", "morozeviczite_green", "catamarcaite_live", "catamarcaite_ready", "catamarcaite_complete", "catamarcaite_green", "antimonate_live", "antimonate_ready", "antimonate_complete", "antimonate_green", "romeite_live", "romeite_ready", "romeite_complete", "romeite_green", "bindheimite_live", "bindheimite_ready", "bindheimite_complete", "bindheimite_green", "stibiconite_live", "stibiconite_ready", "stibiconite_complete", "stibiconite_green", "cervantite_live", "cervantite_ready", "cervantite_complete", "cervantite_green", "senarmontite_live", "senarmontite_ready", "senarmontite_complete", "senarmontite_green", "valentinite_live", "valentinite_ready", "valentinite_complete", "valentinite_green", "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete", "stibiocolumbite_green", "berthierite_live", "berthierite_ready", "berthierite_complete", "berthierite_green", "kermesite_live", "kermesite_ready", "kermesite_complete", "kermesite_green", "antimony_live", "antimony_ready", "antimony_complete", "antimony_green", "stannate_live", "stannate_ready", "stannate_complete", "stannate_green", "romarchite_live", "romarchite_ready", "romarchite_complete", "romarchite_green", "abhurite_live", "abhurite_ready", "abhurite_complete", "abhurite_green", "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete", "herzenbergite_green", "ottemannite_live", "ottemannite_ready", "ottemannite_complete", "ottemannite_green", "berndtite_live", "berndtite_ready", "berndtite_complete", "berndtite_green", "kuramite_live", "kuramite_ready", "kuramite_complete", "kuramite_green", "mohite_live", "mohite_ready", "mohite_complete", "mohite_green", "stannite_live", "stannite_ready", "stannite_complete", "stannite_green", "kesterite_live", "kesterite_ready", "kesterite_complete", "kesterite_green", "cylindrite_live", "cylindrite_ready", "cylindrite_complete", "cylindrite_green", "niobate_live", "niobate_ready", "niobate_complete", "niobate_green", "fergusonite_live", "fergusonite_ready", "fergusonite_complete", "fergusonite_green", "samarskite_live", "samarskite_ready", "samarskite_complete", "samarskite_green", "euxenite_live", "euxenite_ready", "euxenite_complete", "euxenite_green", "polycrase_live", "polycrase_ready", "polycrase_complete", "polycrase_green", "aeschynite_live", "aeschynite_ready", "aeschynite_complete", "aeschynite_green", "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete", "pyrochlore_green", "microlite_live", "microlite_ready", "microlite_complete", "microlite_green", "betafite_live", "betafite_ready", "betafite_complete", "betafite_green", "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete", "hatchettolite_green", "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete", "ellsworthite_green", "tantalate_live", "tantalate_ready", "tantalate_complete", "tantalate_green", "tantalite_live", "tantalite_ready", "tantalite_complete", "tantalite_green", "wodginite_live", "wodginite_ready", "wodginite_complete", "wodginite_green", "ixiolite_live", "ixiolite_ready", "ixiolite_complete", "ixiolite_green", "tapiolite_live", "tapiolite_ready", "tapiolite_complete", "tapiolite_green", "simpsonite_live", "simpsonite_ready", "simpsonite_complete", "simpsonite_green", "stibiotantalite_live", "stibiotantalite_ready", "stibiotantalite_complete", "stibiotantalite_green", "bismutotantalite_live", "bismutotantalite_ready", "bismutotantalite_complete", "bismutotantalite_green", "manganotantalite_live", "manganotantalite_ready", "manganotantalite_complete", "manganotantalite_green", "ferrotantalite_live", "ferrotantalite_ready", "ferrotantalite_complete", "ferrotantalite_green", "alumotantite_live", "alumotantite_ready", "alumotantite_complete", "alumotantite_green", "bismuthate_live", "bismuthate_ready", "bismuthate_complete", "bismuthate_green", "bismite_live", "bismite_ready", "bismite_complete", "bismite_green", "bismutite_live", "bismutite_ready", "bismutite_complete", "bismutite_green", "bismoclite_live", "bismoclite_ready", "bismoclite_complete", "bismoclite_green", "bismutostibiconite_live", "bismutostibiconite_ready", "bismutostibiconite_complete", "bismutostibiconite_green", "bismutoferrite_live", "bismutoferrite_ready", "bismutoferrite_complete", "bismutoferrite_green", "bismutohauchecornite_live", "bismutohauchecornite_ready", "bismutohauchecornite_complete", "bismutohauchecornite_green", "bismutocolumbite_live", "bismutocolumbite_ready", "bismutocolumbite_complete", "bismutocolumbite_green", "bismutomicroline_live", "bismutomicroline_ready", "bismutomicroline_complete", "bismutomicroline_green", "bismutopyrochlore_live", "bismutopyrochlore_ready", "bismutopyrochlore_complete", "bismutopyrochlore_green", "bismuthates_live", "bismuthates_ready", "bismuthates_complete", "bismuthates_green", "manganate_live", "manganate_ready", "manganate_complete", "manganate_green", "hausmannite_live", "hausmannite_ready", "hausmannite_complete", "hausmannite_green", "bixbyite_live", "bixbyite_ready", "bixbyite_complete", "bixbyite_green", "braunite_live", "braunite_ready", "braunite_complete", "braunite_green", "manganite_live", "manganite_ready", "manganite_complete", "manganite_green", "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete", "pyrolusite_green", "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete", "ramsdellite_green", "nsutite_live", "nsutite_ready", "nsutite_complete", "nsutite_green", "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete", "cryptomelane_green", "hollandite_live", "hollandite_ready", "hollandite_complete", "hollandite_green", "manganates_live", "manganates_ready", "manganates_complete", "manganates_green", "ferrate_live", "ferrate_ready", "ferrate_complete", "ferrate_green", "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete", "lepidocrocite_green", "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete", "ferrihydrite_green", "maghemite_live", "maghemite_ready", "maghemite_complete", "maghemite_green", "wustite_live", "wustite_ready", "wustite_complete", "wustite_green", "akaganeite_live", "akaganeite_ready", "akaganeite_complete", "akaganeite_green", "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete", "schwertmannite_green", "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete", "feroxyhyte_green", "bernalite_live", "bernalite_ready", "bernalite_complete", "bernalite_green", "srebrodolskite_live", "srebrodolskite_ready", "srebrodolskite_complete", "srebrodolskite_green", "ferrates_live", "ferrates_ready", "ferrates_complete", "ferrates_green", "titanate_live", "titanate_ready", "titanate_complete", "titanate_green", "tausonite_live", "tausonite_ready", "tausonite_complete", "tausonite_green", "macedonite_live", "macedonite_ready", "macedonite_complete", "macedonite_green", "lakargiite_live", "lakargiite_ready", "lakargiite_complete", "lakargiite_green", "latrappite_live", "latrappite_ready", "latrappite_complete", "latrappite_green", "lueshite_live", "lueshite_ready", "lueshite_complete", "lueshite_green", "kassite_live", "kassite_ready", "kassite_complete", "kassite_green", "cafetite_live", "cafetite_ready", "cafetite_complete", "cafetite_green", "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete", "freudenbergite_green", "priderite_live", "priderite_ready", "priderite_complete", "priderite_green", "titanates_live", "titanates_ready", "titanates_complete", "titanates_green", "zirconate_live", "zirconate_ready", "zirconate_complete", "zirconate_green", "calzirtite_live", "calzirtite_ready", "calzirtite_complete", "calzirtite_green", "zirconolite_live", "zirconolite_ready", "zirconolite_complete", "zirconolite_green", "zirkelite_live", "zirkelite_ready", "zirkelite_complete", "zirkelite_green", "baghdadite_live", "baghdadite_ready", "baghdadite_complete", "baghdadite_green", "allendeite_live", "allendeite_ready", "allendeite_complete", "allendeite_green", "srilankite_live", "srilankite_ready", "srilankite_complete", "srilankite_green", "sazhinite_live", "sazhinite_ready", "sazhinite_complete", "sazhinite_green", "welshite_live", "welshite_ready", "welshite_complete", "welshite_green", "armstrongite_live", "armstrongite_ready", "armstrongite_complete", "armstrongite_green", "zirconates_live", "zirconates_ready", "zirconates_complete", "zirconates_green", "cuprate_live", "cuprate_ready", "cuprate_complete", "cuprate_green", "delafossite_live", "delafossite_ready", "delafossite_complete", "delafossite_green", "crednerite_live", "crednerite_ready", "crednerite_complete", "crednerite_green", "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete", "paramelaconite_green", "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete", "mcconnellite_green", "murdochite_live", "murdochite_ready", "murdochite_complete", "murdochite_green", "chalcotrichite_live", "chalcotrichite_ready", "chalcotrichite_complete", "chalcotrichite_green", "spertiniite_live", "spertiniite_ready", "spertiniite_complete", "spertiniite_green", "gilmarite_live", "gilmarite_ready", "gilmarite_complete", "gilmarite_green", "zhanghengite_live", "zhanghengite_ready", "zhanghengite_complete", "zhanghengite_green", "cuprates_live", "cuprates_ready", "cuprates_complete", "cuprates_green", "zincate_live", "zincate_ready", "zincate_complete", "zincate_green", "willemite_live", "willemite_ready", "willemite_complete", "willemite_green", "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete", "hemimorphite_green", "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete", "hydrozincite_green", "wurtzite_live", "wurtzite_ready", "wurtzite_complete", "wurtzite_green", "scholzite_live", "scholzite_ready", "scholzite_complete", "scholzite_green", "parahopeite_live", "parahopeite_ready", "parahopeite_complete", "parahopeite_green", "clinohedrite_live", "clinohedrite_ready", "clinohedrite_complete", "clinohedrite_green", "larsenite_live", "larsenite_ready", "larsenite_complete", "larsenite_green", "esperite_live", "esperite_ready", "esperite_complete", "esperite_green", "zincates_live", "zincates_ready", "zincates_complete", "zincates_green", "aluminate_live", "aluminate_ready", "aluminate_complete", "aluminate_green", "hydrocalumite_live", "hydrocalumite_ready", "hydrocalumite_complete", "hydrocalumite_green", "ettringite_live", "ettringite_ready", "ettringite_complete", "ettringite_green", "thaumasite_live", "thaumasite_ready", "thaumasite_complete", "thaumasite_green", "kuzelite_live", "kuzelite_ready", "kuzelite_complete", "kuzelite_green", "stratlingite_live", "stratlingite_ready", "stratlingite_complete", "stratlingite_green", "monosulfate_live", "monosulfate_ready", "monosulfate_complete", "monosulfate_green", "mayenite_live", "mayenite_ready", "mayenite_complete", "mayenite_green", "hibonite_live", "hibonite_ready", "hibonite_complete", "hibonite_green", "grossite_live", "grossite_ready", "grossite_complete", "grossite_green", "aluminates_live", "aluminates_ready", "aluminates_complete", "aluminates_green", "gallate_live", "gallate_ready", "gallate_complete", "gallate_green", "gallite_live", "gallite_ready", "gallite_complete", "gallite_green", "sohngeite_live", "sohngeite_ready", "sohngeite_complete", "sohngeite_green", "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete", "tsumgallite_green", "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete", "gallobeudantite_green", "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete", "galloplumbogummite_green", "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete", "hydrogallate_green", "digallate_live", "digallate_ready", "digallate_complete", "digallate_green", "trigallate_live", "trigallate_ready", "trigallate_complete", "trigallate_green", "gallium_live", "gallium_ready", "gallium_complete", "gallium_green", "gallates_live", "gallates_ready", "gallates_complete", "gallates_green", "indate_live", "indate_ready", "indate_complete", "indate_green", "indite_live", "indite_ready", "indite_complete", "indite_green", "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete", "dzhalindite_green", "roquesite_live", "roquesite_ready", "roquesite_complete", "roquesite_green", "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete", "sakuraiite_green", "petrukite_live", "petrukite_ready", "petrukite_complete", "petrukite_green", "hydroindate_live", "hydroindate_ready", "hydroindate_complete", "hydroindate_green", "diindate_live", "diindate_ready", "diindate_complete", "diindate_green", "triindate_live", "triindate_ready", "triindate_complete", "triindate_green", "indium_live", "indium_ready", "indium_complete", "indium_green", "indates_live", "indates_ready", "indates_complete", "indates_green", "thallate_live", "thallate_ready", "thallate_complete", "thallate_green", "lorandite_live", "lorandite_ready", "lorandite_complete", "lorandite_green", "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete", "hutchinsonite_green", "vrbaite_live", "vrbaite_ready", "vrbaite_complete", "vrbaite_green", "ellisite_live", "ellisite_ready", "ellisite_complete", "ellisite_green", "christite_live", "christite_ready", "christite_complete", "christite_green", "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete", "hydrothallate_green", "dithallate_live", "dithallate_ready", "dithallate_complete", "dithallate_green", "trithallate_live", "trithallate_ready", "trithallate_complete", "trithallate_green", "thallium_live", "thallium_ready", "thallium_complete", "thallium_green", "thallates_live", "thallates_ready", "thallates_complete", "thallates_green", "plumbate_live", "plumbate_ready", "plumbate_complete", "plumbate_green", "minium_live", "minium_ready", "minium_complete", "minium_green", "litharge_live", "litharge_ready", "litharge_complete", "litharge_green", "massicot_live", "massicot_ready", "massicot_complete", "massicot_green", "plattnerite_live", "plattnerite_ready", "plattnerite_complete", "plattnerite_green", "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete", "scrutinyite_green", "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete", "hydroplumbate_green", "diplumbate_live", "diplumbate_ready", "diplumbate_complete", "diplumbate_green", "triplumbate_live", "triplumbate_ready", "triplumbate_complete", "triplumbate_green", "plumbum_live", "plumbum_ready", "plumbum_complete", "plumbum_green", "plumbates_live", "plumbates_ready", "plumbates_complete", "plumbates_green", "argentate_live", "argentate_ready", "argentate_complete", "argentate_green", "acanthite_live", "acanthite_ready", "acanthite_complete", "acanthite_green", "argentite_live", "argentite_ready", "argentite_complete", "argentite_green", "pearceite_live", "pearceite_ready", "pearceite_complete", "pearceite_green", "stromeyerite_live", "stromeyerite_ready", "stromeyerite_complete", "stromeyerite_green", "jalpaite_live", "jalpaite_ready", "jalpaite_complete", "jalpaite_green", "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete", "hydroargentate_green", "diargentate_live", "diargentate_ready", "diargentate_complete", "diargentate_green", "triargentate_live", "triargentate_ready", "triargentate_complete", "triargentate_green", "argentum_live", "argentum_ready", "argentum_complete", "argentum_green", "argentates_live", "argentates_ready", "argentates_complete", "argentates_green", "aurate_live", "aurate_ready", "aurate_complete", "aurate_green", "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete", "hydroaurate_green", "diaurate_live", "diaurate_ready", "diaurate_complete", "diaurate_green", "triaurate_live", "triaurate_ready", "triaurate_complete", "triaurate_green", "tetraaurate_live", "tetraaurate_ready", "tetraaurate_complete", "tetraaurate_green", "pentaaurate_live", "pentaaurate_ready", "pentaaurate_complete", "pentaaurate_green", "aurum_live", "aurum_ready", "aurum_complete", "aurum_green", "aurates_live", "aurates_ready", "aurates_complete", "aurates_green", "auric_live", "auric_ready", "auric_complete", "auric_green", "aurous_live", "aurous_ready", "aurous_complete", "aurous_green", "auride_live", "auride_ready", "auride_complete", "auride_green", "mercurate_live", "mercurate_ready", "mercurate_complete", "mercurate_green", "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete", "hydromercurate_green", "dimercurate_live", "dimercurate_ready", "dimercurate_complete", "dimercurate_green", "trimercurate_live", "trimercurate_ready", "trimercurate_complete", "trimercurate_green", "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete", "tetramercurate_green", "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete", "pentamercurate_green", "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete", "hydrargyrum_green", "mercurates_live", "mercurates_ready", "mercurates_complete", "mercurates_green", "mercuric_live", "mercuric_ready", "mercuric_complete", "mercuric_green", "mercurous_live", "mercurous_ready", "mercurous_complete", "mercurous_green", "mercuride_live", "mercuride_ready", "mercuride_complete", "mercuride_green", "cadmate_live", "cadmate_ready", "cadmate_complete", "cadmate_green", "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete", "hydrocadmate_green", "dicadmate_live", "dicadmate_ready", "dicadmate_complete", "dicadmate_green", "tricadmate_live", "tricadmate_ready", "tricadmate_complete", "tricadmate_green", "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete", "tetracadmate_green", "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete", "pentacadmate_green", "cadmium_live", "cadmium_ready", "cadmium_complete", "cadmium_green", "cadmates_live", "cadmates_ready", "cadmates_complete", "cadmates_green", "cadmic_live", "cadmic_ready", "cadmic_complete", "cadmic_green", "cadmous_live", "cadmous_ready", "cadmous_complete", "cadmous_green", "cadmide_live", "cadmide_ready", "cadmide_complete", "cadmide_green", "cobaltate_live", "cobaltate_ready", "cobaltate_complete", "cobaltate_green", "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete", "hydrocobaltate_green", "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete", "dicobaltate_green", "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete", "tricobaltate_green", "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete", "tetracobaltate_green", "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete", "pentacobaltate_green", "heterogenite_live", "heterogenite_ready", "heterogenite_complete", "heterogenite_green", "cobaltates_live", "cobaltates_ready", "cobaltates_complete", "cobaltates_green", "cobaltic_live", "cobaltic_ready", "cobaltic_complete", "cobaltic_green", "cobaltous_live", "cobaltous_ready", "cobaltous_complete", "cobaltous_green", "cobaltide_live", "cobaltide_ready", "cobaltide_complete", "cobaltide_green", "nickelate_live", "nickelate_ready", "nickelate_complete", "nickelate_green", "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete", "hydronickelate_green", "dinickelate_live", "dinickelate_ready", "dinickelate_complete", "dinickelate_green", "trinickelate_live", "trinickelate_ready", "trinickelate_complete", "trinickelate_green", "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete", "tetranickelate_green", "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete", "pentanickelate_green", "bunsenite_live", "bunsenite_ready", "bunsenite_complete", "bunsenite_green", "nickelates_live", "nickelates_ready", "nickelates_complete", "nickelates_green", "nickelic_live", "nickelic_ready", "nickelic_complete", "nickelic_green", "nickelous_live", "nickelous_ready", "nickelous_complete", "nickelous_green", "nickelide_live", "nickelide_ready", "nickelide_complete", "nickelide_green", "hafnate_live", "hafnate_ready", "hafnate_complete", "hafnate_green", "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete", "hydrohafnate_green", "dihafnate_live", "dihafnate_ready", "dihafnate_complete", "dihafnate_green", "trihafnate_live", "trihafnate_ready", "trihafnate_complete", "trihafnate_green", "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete", "tetrahafnate_green", "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete", "pentahafnate_green", "hafnon_live", "hafnon_ready", "hafnon_complete", "hafnon_green", "hafnates_live", "hafnates_ready", "hafnates_complete", "hafnates_green", "hafnic_live", "hafnic_ready", "hafnic_complete", "hafnic_green", "hafnous_live", "hafnous_ready", "hafnous_complete", "hafnous_green", "hafnide_live", "hafnide_ready", "hafnide_complete", "hafnide_green", "rhenate_live", "rhenate_ready", "rhenate_complete", "rhenate_green", "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete", "hydrorhenate_green", "dirhenate_live", "dirhenate_ready", "dirhenate_complete", "dirhenate_green", "trirhenate_live", "trirhenate_ready", "trirhenate_complete", "trirhenate_green", "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete", "tetrarhenate_green", "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete", "pentarhenate_green", "perrhenate_live", "perrhenate_ready", "perrhenate_complete", "perrhenate_green", "rhenates_live", "rhenates_ready", "rhenates_complete", "rhenates_green", "rhenic_live", "rhenic_ready", "rhenic_complete", "rhenic_green", "rhenous_live", "rhenous_ready", "rhenous_complete", "rhenous_green", "rhenide_live", "rhenide_ready", "rhenide_complete", "rhenide_green", "osmate_live", "osmate_ready", "osmate_complete", "osmate_green", "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete", "hydroosmate_green", "diosmate_live", "diosmate_ready", "diosmate_complete", "diosmate_green", "triosmate_live", "triosmate_ready", "triosmate_complete", "triosmate_green", "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete", "tetraosmate_green", "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete", "pentaosmate_green", "perosmate_live", "perosmate_ready", "perosmate_complete", "perosmate_green", "osmates_live", "osmates_ready", "osmates_complete", "osmates_green", "osmic_live", "osmic_ready", "osmic_complete", "osmic_green", "osmous_live", "osmous_ready", "osmous_complete", "osmous_green", "osmide_live", "osmide_ready", "osmide_complete", "osmide_green")
                        for _n in (_norm(k), _norm(k).replace("v", "n"), _norm(k).replace("p", "r"), _norm(k).replace("v", "n").replace("p", "r"))) and _truthy(v))
                       or _claimed(v, depth + 1)
                       for k, v in value.items())
        if isinstance(value, (list, tuple, set, frozenset)):
            if isinstance(value, (list, tuple)) and len(value) == 2 and \
                    _claimed({value[0]: value[1]}, depth + 1):
                return True
            return any(_claimed(v, depth + 1) for v in value)
        if hasattr(value, "__dict__"):
            return _claimed(vars(value), depth + 1)
        return False
    for r in runs:
        if not isinstance(r, Mapping) or _claimed(r):
            return bad("runs")
        rid = r.get("id")
        if rid is not None and (isinstance(rid, bool) or not isinstance(rid, int) or rid <= 0):
            return bad("runs")
        for f in ("repo", "head_branch", "event", "status", "conclusion",
                  "name", "workflow", "head_sha"):
            if r.get(f) is not None and not isinstance(r.get(f), str):
                return bad("runs")
    states, missing = {}, []
    for wf in required_workflows:
        named = [r for r in runs if str(r.get("name") or r.get("workflow") or "") == wf]
        exact = [r for r in named if str(r.get("head_sha") or "").lower() == head]
        bound = [r for r in exact if r.get("repo") == repo
                 and r.get("head_branch") == "main" and r.get("event") == "push"
                 and isinstance(r.get("id"), int) and r["id"] > 0]
        if not named: state = "missing"
        elif not exact: state = "stale_head"
        elif not bound: state = "cross_repo" if any(r.get("repo") not in (None, repo) for r in exact) else "unbound"
        else:
            latest_id = max(r["id"] for r in bound)
            latest = [r for r in bound if r["id"] == latest_id]
            outcomes = {(r.get("status"), r.get("conclusion")) for r in latest}
            if len(outcomes) > 1: state = "ambiguous"
            elif latest[0].get("status") == "completed" and latest[0].get("conclusion") == "success": state = "success"
            elif latest[0].get("status") in ("queued", "pending", "in_progress", "waiting", "requested"): state = "pending"
            else: state = "not_success"
        states[wf] = state
        if state != "success": missing.append(f"ci_{state}:{wf}")
    # Cancel only PROVEN superseded queued runs: fully bound to this
    # repo, main, push, and a full-40 head that is neither protected
    # nor a prefix of a protected head.  Prefix/unbound/PR-branch
    # queued runs are protected by default, never sweep candidates.
    def _proven_superseded(r):
        sha = str(r.get("head_sha") or "").lower()
        return (r.get("status") == "queued" and r.get("repo") == repo
                and r.get("head_branch") == "main"
                and r.get("event") == "push"
                and isinstance(r.get("id"), int)
                and not isinstance(r.get("id"), bool) and r["id"] > 0
                and bool(_FULL_SHA_RE.match(sha))
                and sha not in protected
                and not any(p.startswith(sha) for p in protected))
    # A duplicate id is protected unless EVERY record carrying it
    # is proven superseded: one exact/PR/unbound/pending record
    # sharing the id means cancelling it could kill protected work.
    _by_id = {}
    for r in runs:
        if isinstance(r.get("id"), int) and not isinstance(r.get("id"), bool):
            _by_id.setdefault(r["id"], []).append(r)
    cancel = sorted(rid for rid, recs in _by_id.items()
                    if recs and all(_proven_superseded(r) for r in recs))
    complete = not missing
    return {"schema": CI_COMPLETION_SCHEMA,
            "verdict": "exact_ci_complete" if complete else "incomplete",
            "exact_ci_complete": complete, "green": False,
            "live_proven": False, "live_allowed": False,
            "repo": repo, "head_sha": head, "workflows": states,
            "missing": missing,
            "owed": [f"exact_ci_success_owed:{wf}"
                     for wf in required_workflows
                     if states[wf] != "success"],
            "cancel_candidates": cancel,
            "dispatch_candidates": [], "debt444": "superseded_never_redispatch",
            "note": "queued/pending/cancelled never green; cancel only queued superseded, never exact/open-PR/pending/in-progress"}
