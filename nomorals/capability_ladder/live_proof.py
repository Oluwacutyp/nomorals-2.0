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
