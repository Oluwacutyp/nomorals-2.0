"""Ceiling-pin audit watch delivery audit watch delivery audit watch.

PR #187 audits one caller-owned PR #180 delivery chain and
mints a hash-bound audit receipt, but a single audit is only
evidence after the fact: nothing notices the poll where a new
critical finding appears, a recipient outside the sealed
allowlist is delivered to, dead letters grow, the live ack
rate falls through a floor, a fixture starts claiming live,
the underlying fixture-as-live count grows, or the audit
itself stops being derivable. This successor is the watch
over that audit, in the shape the earlier audit-watch organs
established:

* **a sealed watch spec**: ``make_delivery_audit_watch_spec``
  binds a watch id, an optional delivery-spec digest, the
  thresholds (``ack_rate_floor``, ``ack_rate_drop``,
  ``dead_letter_growth``, ``new_finding_severities``), and
  the enabled event set into one closed-shape spec under
  ``spec_sha256``. Hand edits, unknown fields, unknown
  events, and out-of-range thresholds refuse by name; the
  spec a receipt was issued under is the spec it is verified
  against, never a silently swapped one;
* **caller-owned state, hash-verified strict**: the watch
  keeps no state of its own. Each observation takes the
  caller's previous watch receipt, verifies its closed
  shape, recomputes its ``receipt_sha256``, and re-checks
  the carried snapshot's internal consistency (finding
  severities, verdict, ack rate, dead letters, fixture flag,
  recipient-breach flag, underlying fixture-as-live count
  all re-derived) before trusting a single field. A
  tampered, rehashed-but-inconsistent, wrong-spec, or
  clock-regressed previous receipt refuses the observation
  by name and returns the previous state unchanged — the
  watch never advances on unverified state;
* **nine named events, derived not asserted**: ``baseline``
  (first verified observation), ``no_change``,
  ``new_finding`` (finding codes new since the previous
  snapshot at a spec-named severity; below-severity codes
  are named in the receipt, never dropped silently),
  ``finding_resolved``, ``dead_letter_growth`` (at or past
  the spec threshold), ``ack_rate_drop`` (drop at or past
  the spec threshold, or live ack rate below the spec
  floor), ``fixture_as_live`` (critical, alarmed every poll
  while present, never counted as live delivery),
  ``recovered`` (previous poll rung-down, verdict clean
  after attention/invalid, or fixture-as-live cleared),
  and ``rung_down`` (the current audit could not be
  hash-verified or derived — comparison is not claimed,
  never reported as ``no_change``, and the last comparable
  snapshot is carried forward so recovery still compares
  against it). Events outside the spec's enabled set are
  still recorded, with ``alert: false`` — suppression is
  visible in the receipt, never silent;
* **current audit, supplied or derived**: an observation
  takes either a PR #187 audit receipt/result (hash-
  verified strict, snapshot consistency re-derived) or the
  delivery spec + chain (+ optional watch receipt, as-of,
  prior audit receipt) and derives the audit by re-running
  PR #187's read-only audit. A supplied audit whose receipt
  does not recompute, whose snapshot contradicts itself, or
  whose delivery spec does not match the watch spec's bound
  digest is a ``rung_down`` poll, not a comparison;
* **recipient breach and underlying fixture named, never
  laundered**: the snapshot carries
  ``recipient_breach_named`` (the PR #187
  ``recipient_not_allowlisted`` / ``recipient_masked_mismatch``
  findings) and ``underlying_fixture_as_live_named`` plus
  its count, re-derived from finding codes and counts on
  every snapshot check, so acking an alert can never trend
  either condition into silence. The underlying named
  finding is info severity in the audit; here it is named
  in below-threshold detail when new, never upgraded to a
  live-delivery claim and never dropped;
* **ack rate is live-only**: ``ack_rate`` is
  ``live_acked / deliveries`` from the audit counts —
  fixture acks never raise it, suppressed deliveries stay
  in the denominator, and a zero-delivery audit reports
  ``ack_rate: null`` named unknown, never a manufactured
  0 or 1. An ack still does not mean fixed, and no event
  here claims the underlying watch outcome changed;
* **secret refusal, no echo**: secret-shaped strings
  anywhere in the spec, current audit, delivery chain, or
  previous receipt refuse the whole observation by path
  only; the value never appears in an event, digest,
  receipt, render, or blocker, and state does not advance;
* **delivery is receipt-only**: this organ sends nothing.
  There is no sender parameter, no network, mail, webhook,
  or chat path in this module, no ``--send``, ``--plan``,
  ``--apply``, ``--write``, or ``--out`` flag, and every
  receipt carries ``delivery.mode = receipt_only`` with
  ``external_send: false`` and ``delivered_by_organ:
  false``. Handing the receipt to a human or another
  system is the caller's act, and the receipt says so;
* **verify re-derives field by field**:
  ``verify_delivery_audit_watch_receipt`` does not trust
  the receipt's own claims — it re-runs the observation
  from spec + previous receipt + current audit (or chain)
  at the receipt's claimed ``observed_at`` and compares
  every field, so a rehashed forgery (events softened,
  outcome flipped, snapshot rolled back) refuses by field
  name. ``verify_delivery_audit_watch_chain`` checks a
  stored receipt sequence's linkage, sequence, spec
  binding, and clock monotonicity.

Honesty bounds, named in every spec and receipt: the
digests are *unkeyed* sha256 — consistency, not
authenticity; anyone who can recompute a hash can mint a
self-consistent spec, audit receipt, or watch receipt, and
only comparing digests against copies held through a
trusted channel (which this organ deliberately does not
invent) detects wholesale replacement. The clock is
caller-supplied (``observed_at``); the organ reads no wall
clock. State is caller-owned; nothing is persisted or
delivered by the organ, the census is never written, and
no ceiling is ever raised. Even a ``no_change`` poll
proves only that two audit receipts are internally
consistent and unchanged at threshold — not that anything
was received by any far side, and never that the
underlying outcome is fixed. Fixture is never live; ack
is never fixed.

CLI (watch / verify only — there is no --make-spec,
--send, --plan, --apply, --write, or --out flag; mint the
spec through the Python API and store it caller-side)::

    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch \
        --spec-json spec.json --audit-receipt-json audit.json \
        --observed-at 1767225600 \
        --previous-receipt-json watch-receipt.json
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch \
        --spec-json spec.json --delivery-spec-json dspec.json \
        --chain-json chain.json --observed-at 1767225600
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch \
        --spec-json spec.json --audit-receipt-json audit.json \
        --verify-receipt-json watch-receipt.json

Exit 0 when the observation outcome is ``ok`` (or verify
passes), exit 2 when it alerts, is blocked, or verify
refuses, with named events/blockers either way. The next
receipt is printed (``--json`` for the machine form);
storing and delivering it are the caller's acts, never
this organ's.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS,
    audit_delivery_chain,
    finding_severity,
    is_known_audit_finding,
    verify_delivery_audit_receipt,
)

__all__ = [
    "EVENTS",
    "RECEIPT_FIELDS",
    "SNAPSHOT_FIELDS",
    "SPEC_FIELDS",
    "WATCH_BLOCKERS",
    "SpecResult",
    "WatchResult",
    "WatchVerdict",
    "export_watch_receipt_json",
    "import_watch_receipt",
    "import_watch_spec",
    "is_known_watch_blocker",
    "make_delivery_audit_watch_spec",
    "observe_delivery_audit",
    "observe_delivery_chain_audit",
    "render_watch_result",
    "verify_delivery_audit_watch_chain",
    "verify_delivery_audit_watch_chain_receipt",
    "verify_delivery_audit_watch_receipt",
    "verify_delivery_audit_watch_spec",
    "main",
]

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_WATCH_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SECRET_LIKE = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|bearer|"
    r"private[_-]?key|authorization)\s*[:=]|"
    r"\bsk-[A-Za-z0-9_-]{16,}|\bghp_[A-Za-z0-9]{20,}|"
    r"\bgithub_pat_[A-Za-z0-9_]{20,}|\bAKIA[0-9A-Z]{16}\b|"
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.",
    re.IGNORECASE)

SPEC_VERSION = 1
SPEC_KIND = ("ceiling_pin_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_spec")
RECEIPT_VERSION = 1
RECEIPT_KIND = (
    "ceiling_pin_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_receipt")
MAX_COUNT = 100_000
MAX_DEAD_LETTER_GROWTH = 1_000

#: The closed event vocabulary, in canonical receipt order.
#: Adapted from the transit audit-watch vocabulary to audit
#: findings: the compared object is a PR #187 audit snapshot
#: (finding codes, severity counts, completeness counts),
#: so ``new_finding`` / ``finding_resolved`` compare finding
#: codes, ``dead_letter_growth`` and ``ack_rate_drop``
#: compare audit counts, and ``fixture_as_live`` fires on
#: the audit's fixture findings, not on delivery rows.
EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down",
)
_EVENT_SET = frozenset(EVENTS)
_SEVERITY = {
    "baseline": "info", "no_change": "info",
    "new_finding": "warning", "finding_resolved": "info",
    "dead_letter_growth": "warning",
    "ack_rate_drop": "warning",
    "fixture_as_live": "critical", "recovered": "info",
    "rung_down": "warning",
}
_OUTCOMES = frozenset({"ok", "alert", "blocked"})
_SEVERITIES = ("critical", "major", "info")
_FIXTURE_CODES = frozenset({
    "fixture_as_live", "fixture_suppressed_live"})
_COUNT_FIELDS = (
    "receipts", "deliveries", "planned", "attempted",
    "acked", "failed", "dead_letter", "suppressed",
    "live_acked", "fixture_acked", "retry_pending",
    "retry_overdue", "partial_groups", "channels",
    "underlying_fixture_as_live", "payload_dead_letters",
)

SPEC_FIELDS = frozenset({
    "version", "kind", "watch_id", "delivery_spec_sha256",
    "thresholds", "events_enabled", "honesty", "spec_sha256",
})
THRESHOLD_FIELDS = frozenset({
    "ack_rate_floor", "ack_rate_drop",
    "dead_letter_growth", "new_finding_severities",
})
RECEIPT_FIELDS = frozenset({
    "version", "kind", "watch_id", "spec_sha256", "sequence",
    "prev_receipt_sha256", "observed_at", "current_source",
    "snapshot", "carried_snapshot", "rung_down",
    "rung_error", "below_threshold", "events", "outcome",
    "blockers", "delivery", "honesty", "receipt_sha256",
})
SNAPSHOT_FIELDS = frozenset({
    "audit_receipt_sha256", "delivery_spec_sha256",
    "watch_receipt_sha256", "audited_receipt_sha256s",
    "chain_head_sha256", "finding_codes",
    "finding_severities", "severity_counts", "counts",
    "valid", "verdict", "as_of", "ack_rate",
    "ack_rate_denominator_named", "ack_rate_unknown_named",
    "dead_letters", "fixture_as_live_named",
    "ack_claimed_fixed_named", "recipient_breach_named",
    "underlying_fixture_as_live_named",
    "underlying_fixture_as_live_count_named",
    "payload_dead_letters_named",
})
EVENT_FIELDS = frozenset({"event", "severity", "alert", "detail"})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "state": "caller_owned_previous_receipt",
    "persisted_by_organ": False,
    "delivery": "receipt_only_no_external_send",
    "external_send": False,
    "delivered_by_organ": False,
    "built_in_send": False,
    "ack_means_fixed": False,
    "fixture_never_live": True,
    "clock": "caller_supplied_observed_at_not_proven",
    "census_written": False,
    "ceiling_raised": False,
}
DELIVERY = {
    "mode": "receipt_only",
    "external_send": False,
    "delivered_by_organ": False,
    "channel": None,
    "caller_must_deliver": True,
}

#: Closed vocabulary of blockers this organ may emit.
WATCH_BLOCKERS = frozenset({
    "spec_missing", "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_watch_id_malformed",
    "spec_delivery_spec_malformed",
    "spec_thresholds_not_a_dict", "spec_events_enabled_invalid",
    "spec_honesty_mismatch", "spec_not_canonical_json",
    "prev_receipt_not_a_dict", "prev_receipt_version_unknown",
    "prev_receipt_kind_unknown", "prev_receipt_hash_mismatch",
    "prev_receipt_spec_mismatch", "prev_receipt_watch_mismatch",
    "prev_receipt_honesty_mismatch",
    "prev_receipt_delivery_mismatch",
    "prev_receipt_events_invalid", "prev_receipt_outcome_unknown",
    "prev_receipt_state_invalid",
    "prev_receipt_snapshot_invalid",
    "observed_at_invalid", "watch_clock_regression",
    "audit_input_missing",
    "receipt_missing", "receipt_not_a_dict",
    "receipt_version_unknown", "receipt_kind_unknown",
    "receipt_hash_mismatch", "receipt_honesty_mismatch",
    "receipt_delivery_mismatch", "receipt_events_invalid",
    "receipt_outcome_unknown", "receipt_state_invalid",
    "receipt_snapshot_invalid", "receipt_not_rederivable",
    "watch_chain_not_a_list", "watch_chain_entry_not_a_dict",
    "watch_chain_sequence_broken", "watch_chain_broken_linkage",
    "watch_chain_hash_mismatch", "watch_chain_spec_mismatch",
    "watch_chain_clock_regression", "watch_chain_honesty_mismatch",
    "import_not_json", "import_duplicate_json_keys",
    "import_not_an_object",
})
_WATCH_BLOCKER_PREFIXES = (
    "spec_unknown_field:", "spec_missing_field:",
    "spec_threshold_unknown:", "spec_threshold_missing:",
    "spec_threshold_invalid:",
    "prev_receipt_unknown_field:", "prev_receipt_missing_field:",
    "receipt_unknown_field:", "receipt_missing_field:",
    "watch_receipt_mismatch:",
    "secret_like_input_refused_at:",
)


def is_known_watch_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    if blocker in WATCH_BLOCKERS:
        return True
    return any(blocker.startswith(p)
               for p in _WATCH_BLOCKER_PREFIXES)


def _canonical_sha(body: Any) -> str | None:
    try:
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(canonical).hexdigest()


def _as_body(value: Any) -> dict[str, Any] | None:
    if hasattr(value, "as_dict"):
        value = value.as_dict()
    return copy.deepcopy(value) if isinstance(value, dict) else None


def _seal(body: dict[str, Any], field: str) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k != field}
    body[field] = _canonical_sha(body)
    return body


def _is_count(value: Any, minimum: int = 0) -> bool:
    return (isinstance(value, int)
            and not isinstance(value, bool) and value >= minimum)


def _is_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _is_rate(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0 <= float(value) <= 1)


def _secret_path(value: Any, path: str) -> str | None:
    """First secret-shaped string's path, never its value."""
    if hasattr(value, "as_dict"):
        value = value.as_dict()
    if isinstance(value, str):
        return path if _SECRET_LIKE.search(value) else None
    if isinstance(value, dict):
        for key in sorted(value, key=str):
            found = _secret_path(value[key], f"{path}.{key}")
            if found:
                return found
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = _secret_path(item, f"{path}[{index}]")
            if found:
                return found
    return None


def _escape(value: Any, cap: int = 160) -> str:
    text = str(value)[:cap]
    text = "".join(ch for ch in text if ch >= " " or ch == "\t")
    return html.escape(text, quote=True)


@dataclass(frozen=True)
class SpecResult:
    ok: bool
    blockers: tuple[str, ...]
    spec: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "spec": copy.deepcopy(self.spec),
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class WatchResult:
    ok: bool
    outcome: str
    blockers: tuple[str, ...]
    events: tuple[dict[str, Any], ...]
    receipt: dict[str, Any] | None
    state_advanced: bool
    digest: str

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "outcome": self.outcome,
                "blockers": list(self.blockers),
                "events": copy.deepcopy(list(self.events)),
                "event_names": [e["event"] for e in self.events],
                "event_vocabulary": list(EVENTS),
                "receipt": copy.deepcopy(self.receipt),
                "state_advanced": self.state_advanced,
                "digest": self.digest,
                "persisted_by_organ": False,
                "delivery": dict(DELIVERY),
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class WatchVerdict:
    ok: bool
    blockers: tuple[str, ...]
    outcome: str | None
    events: tuple[str, ...]
    receipt_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "outcome": self.outcome,
                "events": list(self.events),
                "receipt_sha256": self.receipt_sha256,
                "delivery": dict(DELIVERY),
                "honesty": dict(HONESTY)}


def _threshold_blockers(thresholds: Any) -> list[str]:
    if not isinstance(thresholds, dict):
        return ["spec_thresholds_not_a_dict"]
    blockers: list[str] = []
    for name in sorted(set(thresholds) - THRESHOLD_FIELDS):
        blockers.append(f"spec_threshold_unknown:{name}")
    for name in sorted(THRESHOLD_FIELDS - set(thresholds)):
        blockers.append(f"spec_threshold_missing:{name}")
    if "ack_rate_floor" in thresholds and not _is_rate(
            thresholds["ack_rate_floor"]):
        blockers.append("spec_threshold_invalid:ack_rate_floor")
    if "ack_rate_drop" in thresholds and not (
            _is_rate(thresholds["ack_rate_drop"])
            and float(thresholds["ack_rate_drop"]) > 0):
        blockers.append("spec_threshold_invalid:ack_rate_drop")
    if "dead_letter_growth" in thresholds and not (
            _is_count(thresholds["dead_letter_growth"], 1)
            and thresholds["dead_letter_growth"]
            <= MAX_DEAD_LETTER_GROWTH):
        blockers.append(
            "spec_threshold_invalid:dead_letter_growth")
    if "new_finding_severities" in thresholds:
        severities = thresholds["new_finding_severities"]
        if not (isinstance(severities, list) and severities
                and all(s in _SEVERITIES for s in severities)
                and len(set(severities)) == len(severities)):
            blockers.append(
                "spec_threshold_invalid:new_finding_severities")
    return blockers


def make_delivery_audit_watch_spec(
        watch_id: Any,
        delivery_spec_sha256: str | None = None,
        ack_rate_floor: Any = 0,
        ack_rate_drop: Any = 0.2,
        dead_letter_growth: Any = 1,
        new_finding_severities: Any = ("critical", "major"),
        events_enabled: Any = None) -> SpecResult:
    """Mint a sealed watch spec, or refuse by name.

    ``ack_rate_floor`` 0 disables the floor (named in the
    spec thresholds as the value itself, never silently);
    ``ack_rate_drop`` must be in (0, 1] — a zero drop
    threshold would alert on every poll, which is a broken
    watch, not a strict one. The enabled event set defaults
    to all nine events; naming a subset is allowed, and
    suppressed events still appear in receipts with
    ``alert: false`` so the suppression itself is auditable.
    """
    blockers: list[str] = []
    if not (isinstance(watch_id, str)
            and _WATCH_ID.match(watch_id)):
        blockers.append("spec_watch_id_malformed")
    if delivery_spec_sha256 is not None and not _is_digest(
            delivery_spec_sha256):
        blockers.append("spec_delivery_spec_malformed")
    if isinstance(new_finding_severities, (list, tuple)):
        severities = [s for s in _SEVERITIES
                      if s in new_finding_severities] \
            if all(s in _SEVERITIES
                   for s in new_finding_severities) \
            and len(set(new_finding_severities)) \
            == len(new_finding_severities) \
            and new_finding_severities else \
            list(new_finding_severities)
    else:
        severities = new_finding_severities
    thresholds = {
        "ack_rate_floor": ack_rate_floor,
        "ack_rate_drop": ack_rate_drop,
        "dead_letter_growth": dead_letter_growth,
        "new_finding_severities": severities,
    }
    blockers.extend(_threshold_blockers(thresholds))
    if events_enabled is None:
        enabled = list(EVENTS)
    elif (isinstance(events_enabled, (list, tuple))
          and events_enabled
          and all(e in _EVENT_SET for e in events_enabled)
          and len(set(events_enabled)) == len(events_enabled)):
        enabled = [e for e in EVENTS if e in set(events_enabled)]
    else:
        blockers.append("spec_events_enabled_invalid")
        enabled = list(EVENTS)
    found = _secret_path(
        {"watch_id": watch_id,
         "delivery_spec_sha256": delivery_spec_sha256}, "spec")
    if found:
        blockers.append(f"secret_like_input_refused_at:{found}")
    blockers = list(dict.fromkeys(blockers))
    if blockers:
        return SpecResult(False, tuple(blockers), None)
    spec = _seal({
        "version": SPEC_VERSION, "kind": SPEC_KIND,
        "watch_id": watch_id,
        "delivery_spec_sha256": delivery_spec_sha256,
        "thresholds": thresholds, "events_enabled": enabled,
        "honesty": dict(HONESTY),
    }, "spec_sha256")
    return SpecResult(True, (), spec)


def verify_delivery_audit_watch_spec(spec: Any) -> tuple[str, ...]:
    """Closed-shape, threshold, event-set, honesty, hash checks."""
    if spec is None:
        return ("spec_missing",)
    body = _as_body(spec)
    if body is None:
        return ("spec_not_a_dict",)
    blockers: list[str] = []
    for field in sorted(set(body) - SPEC_FIELDS):
        blockers.append(f"spec_unknown_field:{field}")
    for field in sorted(SPEC_FIELDS - set(body)):
        blockers.append(f"spec_missing_field:{field}")
    if "version" in body and body["version"] != SPEC_VERSION:
        blockers.append("spec_version_unknown")
    if "kind" in body and body["kind"] != SPEC_KIND:
        blockers.append("spec_kind_unknown")
    if "watch_id" in body and not (
            isinstance(body["watch_id"], str)
            and _WATCH_ID.match(body["watch_id"])):
        blockers.append("spec_watch_id_malformed")
    bound = body.get("delivery_spec_sha256")
    if bound is not None and not _is_digest(bound):
        blockers.append("spec_delivery_spec_malformed")
    if "thresholds" in body:
        blockers.extend(_threshold_blockers(body["thresholds"]))
    enabled = body.get("events_enabled")
    if "events_enabled" in body and not (
            isinstance(enabled, list) and enabled
            and all(e in _EVENT_SET for e in enabled)
            and len(set(enabled)) == len(enabled)):
        blockers.append("spec_events_enabled_invalid")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append("spec_honesty_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "spec_sha256"}
    recomputed = _canonical_sha(unsigned)
    if recomputed is None:
        blockers.append("spec_not_canonical_json")
    elif body.get("spec_sha256") != recomputed:
        blockers.append("spec_hash_mismatch")
    return tuple(dict.fromkeys(blockers))


def _snapshot_error(snapshot: Any) -> str | None:
    """None when a snapshot is internally consistent.

    Every derived field is recomputed from the finding codes
    and counts, so a rehashed receipt carrying a softened
    snapshot (verdict flipped, ack rate raised, fixture flag
    cleared) is inconsistent by construction.
    """
    if not isinstance(snapshot, dict):
        return "snapshot_not_object"
    if set(snapshot) != SNAPSHOT_FIELDS:
        return "snapshot_fields_mismatch"
    if not _is_digest(snapshot.get("audit_receipt_sha256")):
        return "snapshot_audit_receipt_hash_unusable"
    for field in ("delivery_spec_sha256",
                  "watch_receipt_sha256", "chain_head_sha256"):
        value = snapshot.get(field)
        if value is not None and not _is_digest(value):
            return "snapshot_digest_unusable"
    audited = snapshot.get("audited_receipt_sha256s")
    if not isinstance(audited, list) or len(audited) > 500 \
            or any(h is not None and not _is_digest(h)
                   for h in audited):
        return "snapshot_audited_hashes_unusable"
    if snapshot.get("chain_head_sha256") != (
            audited[-1] if audited else None):
        return "snapshot_chain_head_inconsistent"
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) \
            or len(codes) > len(AUDIT_FINDINGS) \
            or any(not is_known_audit_finding(c) for c in codes) \
            or codes != sorted(set(codes)):
        return "snapshot_finding_codes_unusable"
    severities = {c: finding_severity(c) for c in codes}
    if snapshot.get("finding_severities") != severities:
        return "snapshot_finding_severities_inconsistent"
    severity_counts = snapshot.get("severity_counts")
    if not isinstance(severity_counts, dict) \
            or set(severity_counts) != set(_SEVERITIES) \
            or any(not _is_count(severity_counts[s])
                   or severity_counts[s] > MAX_COUNT
                   for s in _SEVERITIES):
        return "snapshot_severity_counts_unusable"
    for severity in _SEVERITIES:
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if severity_counts[severity] < derived:
            return "snapshot_severity_counts_inconsistent"
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    if snapshot.get("verdict") != verdict \
            or snapshot.get("valid") is not (verdict == "clean"):
        return "snapshot_verdict_inconsistent"
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) \
            or set(counts) != set(_COUNT_FIELDS) \
            or any(not _is_count(counts[f])
                   or counts[f] > MAX_COUNT
                   for f in _COUNT_FIELDS):
        return "snapshot_counts_unusable"
    if counts["live_acked"] + counts["fixture_acked"] \
            != counts["acked"]:
        return "snapshot_counts_inconsistent"
    if counts["deliveries"] > counts["receipts"] \
            or counts["retry_pending"] > counts["failed"] \
            or counts["retry_overdue"] > counts["retry_pending"] \
            or counts["partial_groups"] > counts["deliveries"]:
        return "snapshot_counts_inconsistent"
    if snapshot.get("as_of") is not None and not _is_count(
            snapshot.get("as_of")):
        return "snapshot_as_of_unusable"
    denominator = counts["deliveries"]
    ack_rate = (round(counts["live_acked"] / denominator, 6)
                if denominator else None)
    if snapshot.get("ack_rate") != ack_rate \
            or snapshot.get("ack_rate_denominator_named") \
            != denominator \
            or snapshot.get("ack_rate_unknown_named") \
            is not (ack_rate is None):
        return "snapshot_ack_rate_inconsistent"
    if snapshot.get("dead_letters") != counts["dead_letter"]:
        return "snapshot_dead_letters_inconsistent"
    if snapshot.get("fixture_as_live_named") is not bool(
            _FIXTURE_CODES & set(codes)):
        return "snapshot_fixture_flag_inconsistent"
    if snapshot.get("ack_claimed_fixed_named") is not (
            "ack_claimed_fixed" in codes):
        return "snapshot_ack_fixed_flag_inconsistent"
    if snapshot.get("recipient_breach_named") is not bool(
            {"recipient_not_allowlisted",
             "recipient_masked_mismatch"} & set(codes)):
        return "snapshot_recipient_breach_flag_inconsistent"
    if snapshot.get("underlying_fixture_as_live_named") is not (
            "underlying_fixture_as_live_named" in codes):
        return "snapshot_underlying_fixture_flag_inconsistent"
    if snapshot.get(
            "underlying_fixture_as_live_count_named") != counts[
                "underlying_fixture_as_live"]:
        return "snapshot_underlying_fixture_count_inconsistent"
    if snapshot.get("payload_dead_letters_named") != counts[
            "payload_dead_letters"]:
        return "snapshot_payload_dead_letters_inconsistent"
    if bool(counts["underlying_fixture_as_live"]) is not (
            "underlying_fixture_as_live_named" in codes):
        return "snapshot_underlying_fixture_count_inconsistent"
    return None


def _audit_snapshot(audit_receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None).

    Normalise a hash-verified PR #187 audit receipt into the
    comparable snapshot. The receipt hash is recomputed via
    PR #187's own verify; anything structurally unusable or
    inconsistent with the closed finding vocabulary is a
    named error, never repaired or defaulted upward.
    """
    body = _as_body(audit_receipt)
    if body is None:
        # An AuditResult rides as its as_dict, whose receipt
        # is the auditable object.
        return None, "audit_receipt_not_object"
    if "receipt" in body and isinstance(body.get("receipt"), dict) \
            and body.get("verdict") is not None:
        result_codes = body.get("finding_codes")
        body = body["receipt"]
        if isinstance(result_codes, list) and sorted(
                result_codes) != body.get("finding_codes"):
            return None, "audit_result_receipt_mismatch"
    verdict = verify_delivery_audit_receipt(body)
    if not verdict.ok:
        return None, "audit_receipt_unverified:" + ",".join(
            verdict.blockers)
    counts_raw = body.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if not _is_count(value) or value > MAX_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    codes = sorted(body.get("finding_codes") or [])
    denominator = counts["deliveries"]
    ack_rate = (round(counts["live_acked"] / denominator, 6)
                if denominator else None)
    audited = body.get("audited_receipt_sha256s") or []
    snapshot = {
        "audit_receipt_sha256": body.get("receipt_sha256"),
        "delivery_spec_sha256": body.get("spec_sha256"),
        "watch_receipt_sha256":
            body.get("watch_receipt_sha256"),
        "audited_receipt_sha256s": list(audited),
        "chain_head_sha256": body.get("chain_head_sha256"),
        "finding_codes": codes,
        "finding_severities": {
            c: finding_severity(c) for c in codes},
        "severity_counts": dict(body.get("severity_counts")
                                or {}),
        "counts": counts,
        "valid": body.get("valid"),
        "verdict": body.get("verdict"),
        "as_of": body.get("as_of"),
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_unknown_named": ack_rate is None,
        "dead_letters": counts["dead_letter"],
        "fixture_as_live_named": bool(
            _FIXTURE_CODES & set(codes)),
        "ack_claimed_fixed_named":
            "ack_claimed_fixed" in codes,
        "recipient_breach_named": bool(
            {"recipient_not_allowlisted",
             "recipient_masked_mismatch"} & set(codes)),
        "underlying_fixture_as_live_named":
            "underlying_fixture_as_live_named" in codes,
        "underlying_fixture_as_live_count_named":
            counts["underlying_fixture_as_live"],
        "payload_dead_letters_named":
            counts["payload_dead_letters"],
    }
    error = _snapshot_error(snapshot)
    if error:
        return None, error
    return snapshot, None


def _receipt_shape_blockers(body: dict[str, Any],
                            prefix: str) -> list[str]:
    """Shape/hash/honesty/delivery/state/snapshot checks.

    ``prefix`` is ``prev_receipt`` for caller state being
    trusted and ``receipt`` for a receipt being verified;
    the checks are identical, only the names differ, so a
    refusal says which side of the seam broke.
    """
    blockers: list[str] = []
    for field in sorted(set(body) - RECEIPT_FIELDS):
        blockers.append(f"{prefix}_unknown_field:{field}")
    for field in sorted(RECEIPT_FIELDS - set(body)):
        blockers.append(f"{prefix}_missing_field:{field}")
    if "version" in body and body["version"] != RECEIPT_VERSION:
        blockers.append(f"{prefix}_version_unknown")
    if "kind" in body and body["kind"] != RECEIPT_KIND:
        blockers.append(f"{prefix}_kind_unknown")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append(f"{prefix}_honesty_mismatch")
    if "delivery" in body and body["delivery"] != DELIVERY:
        blockers.append(f"{prefix}_delivery_mismatch")
    if "outcome" in body and body["outcome"] not in _OUTCOMES:
        blockers.append(f"{prefix}_outcome_unknown")
    events = body.get("events")
    if "events" in body and not (
            isinstance(events, list) and all(
                isinstance(e, dict) and set(e) == EVENT_FIELDS
                and e.get("event") in _EVENT_SET
                and e.get("severity") in
                ("info", "warning", "critical")
                and isinstance(e.get("alert"), bool)
                and isinstance(e.get("detail"), dict)
                for e in events)):
        blockers.append(f"{prefix}_events_invalid")
    state_ok = (
        _is_count(body.get("sequence"), 1)
        and _is_count(body.get("observed_at"))
        and isinstance(body.get("rung_down"), bool)
        and isinstance(body.get("blockers"), list)
        and all(is_known_watch_blocker(b)
                for b in body.get("blockers", []))
        and isinstance(body.get("below_threshold"), dict))
    if not state_ok:
        blockers.append(f"{prefix}_state_invalid")
    for field in ("snapshot", "carried_snapshot"):
        snapshot = body.get(field)
        if snapshot is not None and _snapshot_error(snapshot):
            blockers.append(f"{prefix}_snapshot_invalid")
            break
    if body.get("rung_down") is True \
            and body.get("snapshot") is not None:
        blockers.append(f"{prefix}_state_invalid")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append(f"{prefix}_hash_mismatch")
    return list(dict.fromkeys(blockers))


def _event(name: str, enabled: set[str],
           detail: dict[str, Any],
           severity: str | None = None) -> dict[str, Any]:
    severity = severity or _SEVERITY[name]
    return {"event": name, "severity": severity,
            "alert": name in enabled
            and severity in ("warning", "critical"),
            "detail": detail}


def _blocked(blockers: list[str],
             prev: dict[str, Any] | None) -> WatchResult:
    blockers = list(dict.fromkeys(blockers))
    return WatchResult(
        False, "blocked", tuple(blockers), (), prev, False,
        _escape("Delivery audit watch: blocked; "
                + ",".join(blockers)
                + "; state unchanged, nothing sent."))


def _observe(spec: Any, current: dict[str, Any] | None,
             rung_error: str | None, current_source: str,
             observed_at: Any,
             previous_receipt: Any) -> WatchResult:
    """Shared observation core over a snapshot or rung-down."""
    prev = _as_body(previous_receipt) \
        if previous_receipt is not None else None
    blockers: list[str] = list(
        verify_delivery_audit_watch_spec(spec))
    if previous_receipt is not None and prev is None:
        blockers.append("prev_receipt_not_a_dict")
    if not _is_count(observed_at):
        blockers.append("observed_at_invalid")
    spec_body = _as_body(spec) or {}
    if prev is not None:
        blockers.extend(_receipt_shape_blockers(
            prev, "prev_receipt"))
        if prev.get("spec_sha256") != spec_body.get("spec_sha256"):
            blockers.append("prev_receipt_spec_mismatch")
        if prev.get("watch_id") != spec_body.get("watch_id"):
            blockers.append("prev_receipt_watch_mismatch")
        if _is_count(observed_at) \
                and _is_count(prev.get("observed_at")) \
                and observed_at < prev["observed_at"]:
            blockers.append("watch_clock_regression")
    if blockers:
        return _blocked(blockers, prev)

    enabled = set(spec_body["events_enabled"])
    thresholds = spec_body["thresholds"]
    if prev is None:
        prev_snapshot = None
        prev_rung_down = False
        sequence = 1
        prev_receipt_sha = None
    else:
        # Rung-down receipts carry the last comparable
        # snapshot forward so recovery still compares.
        prev_snapshot = prev.get("snapshot") \
            or prev.get("carried_snapshot")
        prev_rung_down = bool(prev.get("rung_down"))
        sequence = prev["sequence"] + 1
        prev_receipt_sha = prev["receipt_sha256"]

    events: list[dict[str, Any]] = []
    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None}
    carried = None
    if rung_error is not None or current is None:
        events.append(_event("rung_down", enabled, {
            "error": rung_error or "audit_unavailable_named",
            "current_source": current_source,
            "comparison_claimed_named": False,
            "previous_snapshot_carried_named":
                prev_snapshot is not None,
            "previous_verdict_named":
                (prev_snapshot or {}).get("verdict")}))
        snapshot = None
        carried = prev_snapshot
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor = float(thresholds["ack_rate_floor"])
        floor_breach = bool(
            floor > 0 and ack_rate is not None
            and ack_rate < floor)
        if prev_snapshot is None:
            if prev_rung_down:
                events.append(_event("recovered", enabled, {
                    "detail": "previous poll was rung_down; "
                              "this poll derived a "
                              "hash-verified audit snapshot",
                    "current_verdict": current["verdict"]}))
            else:
                events.append(_event("baseline", enabled, {
                    "detail": "no comparable previous audit "
                              "snapshot; this receipt is "
                              "the baseline the caller stores",
                    "previous_present_named": prev is not None,
                    "current_verdict": current["verdict"],
                    "current_finding_codes":
                        current["finding_codes"]}))
            if fixture_now:
                events.append(_event("fixture_as_live", enabled, {
                    "finding_codes": sorted(
                        _FIXTURE_CODES
                        & set(current["finding_codes"])),
                    "previously_present_named": False,
                    "detail": "fixture-as-live findings "
                              "present in the current "
                              "audit; never treated as "
                              "live delivery"}))
            if floor_breach:
                events.append(_event("ack_rate_drop", enabled, {
                    "triggers_named": ["ack_rate_floor"],
                    "previous_ack_rate": None,
                    "current_ack_rate": ack_rate,
                    "ack_rate_floor": floor,
                    "ack_rate_denominator_named":
                        current["ack_rate_denominator_named"]}))
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes if c not in firing_new]
            dead_delta = current["dead_letters"] \
                - prev_snapshot["dead_letters"]
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            prev_fixture = bool(
                _FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append("previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                events.append(_event("recovered", enabled, {
                    "reasons_named": recovered_reasons,
                    "previous_verdict":
                        prev_snapshot.get("verdict"),
                    "current_verdict": current["verdict"]}))
            if fixture_now:
                events.append(_event("fixture_as_live", enabled, {
                    "finding_codes": sorted(
                        _FIXTURE_CODES & curr_codes),
                    "previously_present_named": prev_fixture,
                    "detail": "fixture-as-live findings "
                              "present in the current "
                              "audit; alarmed every poll "
                              "while present, never live "
                              "delivery"}))
            if firing_new:
                events.append(_event(
                    "new_finding", enabled, {
                        "finding_codes": firing_new,
                        "finding_severities": {
                            c: current["finding_severities"][c]
                            for c in firing_new},
                        "new_finding_severities":
                            thresholds[
                                "new_finding_severities"]},
                    severity="critical" if any(
                        current["finding_severities"][c]
                        == "critical" for c in firing_new)
                    else None))
            if resolved_codes:
                events.append(_event(
                    "finding_resolved", enabled,
                    {"finding_codes": resolved_codes}))
            if dead_delta >= thresholds["dead_letter_growth"]:
                events.append(_event(
                    "dead_letter_growth", enabled, {
                        "previous_dead_letters":
                            prev_snapshot["dead_letters"],
                        "current_dead_letters":
                            current["dead_letters"],
                        "dead_letter_delta": dead_delta,
                        "dead_letter_growth_threshold":
                            thresholds["dead_letter_growth"]}))
            drop = float(thresholds["ack_rate_drop"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= drop)
            if drop_fires or floor_breach:
                events.append(_event("ack_rate_drop", enabled, {
                    "triggers_named": [
                        name for name, fired in (
                            ("ack_rate_drop", drop_fires),
                            ("ack_rate_floor", floor_breach))
                        if fired],
                    "previous_ack_rate": prev_rate,
                    "current_ack_rate": ack_rate,
                    "ack_rate_delta": ack_delta,
                    "ack_rate_drop_threshold": drop,
                    "ack_rate_floor": floor,
                    "ack_rate_denominator_named":
                        current["ack_rate_denominator_named"],
                    "ack_rate_unknown_named":
                        current["ack_rate_unknown_named"]}))
            if not events:
                events.append(_event("no_change", enabled, {
                    "current_verdict": current["verdict"],
                    "finding_codes_unchanged_named":
                        prev_codes == curr_codes,
                    "audit_receipt_sha256":
                        current["audit_receipt_sha256"],
                    "below_threshold_named": dict(below),
                    "ack_rate_unknown_named":
                        current["ack_rate_unknown_named"]}))
    order = {name: i for i, name in enumerate(EVENTS)}
    events.sort(key=lambda e: order[e["event"]])
    outcome = "alert" if any(e["alert"] for e in events) else "ok"
    receipt = _seal({
        "version": RECEIPT_VERSION, "kind": RECEIPT_KIND,
        "watch_id": spec_body["watch_id"],
        "spec_sha256": spec_body["spec_sha256"],
        "sequence": sequence,
        "prev_receipt_sha256": prev_receipt_sha,
        "observed_at": observed_at,
        "current_source": current_source,
        "snapshot": snapshot,
        "carried_snapshot": carried,
        "rung_down": snapshot is None,
        "rung_error": rung_error if snapshot is None else None,
        "below_threshold": below,
        "events": events, "outcome": outcome,
        "blockers": [],
        "delivery": dict(DELIVERY), "honesty": dict(HONESTY),
    }, "receipt_sha256")
    shown = snapshot or carried or {}
    digest = _escape(
        "Delivery audit watch: "
        + ",".join(e["event"] for e in events)
        + f"; verdict {shown.get('verdict', 'unknown')}"
        + f"; findings {len(shown.get('finding_codes') or [])}"
        + f"; dead_letters {shown.get('dead_letters', 'unknown')}"
        + f"; ack_rate {shown.get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.", 800)
    return WatchResult(outcome == "ok", outcome, (),
                       tuple(events), receipt, True, digest)


def _secret_blocker(pairs: list) -> str | None:
    for label, payload in pairs:
        if payload is None:
            continue
        found = _secret_path(payload, label)
        if found:
            return f"secret_like_input_refused_at:{found}"
    return None


def observe_delivery_audit(spec: Any, audit_receipt: Any,
                           observed_at: Any,
                           previous_receipt: Any = None
                           ) -> WatchResult:
    """Observe one PR #187 audit receipt under one spec.

    The previous watch receipt (caller-owned state) is
    hash-verified strict before any field is trusted; a
    broken spec, broken previous state, malformed
    ``observed_at``, regressed clock, or secret-shaped
    input blocks the observation and returns the previous
    state unchanged. A current audit that does not
    hash-verify, contradicts itself, or binds a different
    delivery spec than the watch spec names is a
    ``rung_down`` poll carrying the last comparable
    snapshot — never ``no_change``.
    """
    prev = _as_body(previous_receipt) \
        if previous_receipt is not None else None
    secret = _secret_blocker([
        ("spec", spec), ("audit_receipt", audit_receipt),
        ("previous_receipt", previous_receipt)])
    if secret:
        return _blocked([secret], prev)
    if audit_receipt is None:
        return _blocked(["audit_input_missing"], prev)
    current, rung_error = _audit_snapshot(audit_receipt)
    spec_body = _as_body(spec) or {}
    bound = spec_body.get("delivery_spec_sha256")
    if current is not None and bound is not None \
            and current["delivery_spec_sha256"] != bound:
        current, rung_error = None, \
            "delivery_spec_mismatch_named"
    return _observe(spec, current, rung_error,
                    "audit_receipt_supplied", observed_at,
                    previous_receipt)


def observe_delivery_chain_audit(
        spec: Any, delivery_spec: Any, chain: Any,
        observed_at: Any, previous_receipt: Any = None,
        watch_receipt: Any = None,
        as_of: Any = None,
        prior_audit_receipt: Any = None) -> WatchResult:
    """Observe by deriving the audit from the delivery chain.

    Re-runs PR #187's read-only audit over the caller-owned
    chain, then observes its receipt exactly as
    ``observe_delivery_audit`` does. A derivation the audit
    itself blocks (oversized chain, invalid as-of) is a
    ``rung_down`` poll; secret-shaped input refuses the
    whole observation un-echoed before any derivation.
    """
    prev = _as_body(previous_receipt) \
        if previous_receipt is not None else None
    secret = _secret_blocker([
        ("spec", spec), ("delivery_spec", delivery_spec),
        ("chain", chain), ("watch_receipt", watch_receipt),
        ("prior_audit_receipt", prior_audit_receipt),
        ("previous_receipt", previous_receipt)])
    if secret:
        return _blocked([secret], prev)
    if delivery_spec is None or chain is None:
        return _blocked(["audit_input_missing"], prev)
    derived = audit_delivery_chain(
        delivery_spec, chain, watch_receipt, as_of=as_of,
        prior_audit_receipt=prior_audit_receipt)
    if not derived.ok or derived.receipt is None:
        rung = "audit_derivation_failed_named:" + ",".join(
            derived.blockers or ("blocked",))
        return _observe(spec, None, rung,
                        "derived_from_delivery_chain",
                        observed_at, previous_receipt)
    current, rung_error = _audit_snapshot(derived.receipt)
    spec_body = _as_body(spec) or {}
    bound = spec_body.get("delivery_spec_sha256")
    if current is not None and bound is not None \
            and current["delivery_spec_sha256"] != bound:
        current, rung_error = None, \
            "delivery_spec_mismatch_named"
    return _observe(spec, current, rung_error,
                    "derived_from_delivery_chain",
                    observed_at, previous_receipt)


def _verify(spec: Any, receipt: Any,
            previous_receipt: Any,
            rederived: WatchResult | None) -> WatchVerdict:
    if receipt is None:
        return WatchVerdict(False, ("receipt_missing",), None,
                            (), None)
    body = _as_body(receipt)
    if body is None:
        return WatchVerdict(False, ("receipt_not_a_dict",),
                            None, (), None)
    blockers = _receipt_shape_blockers(body, "receipt")
    blockers.extend(verify_delivery_audit_watch_spec(spec))
    spec_body = _as_body(spec) or {}
    if body.get("spec_sha256") != spec_body.get("spec_sha256"):
        blockers.append("watch_receipt_mismatch:spec_sha256")
    if rederived is None or rederived.receipt is None \
            or rederived.outcome == "blocked":
        blockers.append("receipt_not_rederivable")
        if rederived is not None:
            blockers.extend(rederived.blockers)
    else:
        for field in sorted(RECEIPT_FIELDS - {"receipt_sha256"}):
            if body.get(field) != rederived.receipt.get(field):
                blockers.append(
                    f"watch_receipt_mismatch:{field}")
    blockers = list(dict.fromkeys(blockers))
    events = tuple(e["event"] for e in body.get("events", [])
                   if isinstance(e, dict)
                   and e.get("event") in _EVENT_SET)
    return WatchVerdict(
        not blockers, tuple(blockers),
        body.get("outcome") if body.get("outcome") in _OUTCOMES
        else None, events,
        body.get("receipt_sha256")
        if _is_digest(body.get("receipt_sha256")) else None)


def verify_delivery_audit_watch_receipt(
        spec: Any, audit_receipt: Any, receipt: Any,
        previous_receipt: Any = None) -> WatchVerdict:
    """Re-derive one watch receipt from spec + audit + previous.

    Shape, honesty, delivery, snapshot consistency, and the
    receipt self-hash are checked first; then the
    observation is re-run at the receipt's claimed
    ``observed_at`` and every field compared, so a rehashed
    forgery — softened events, flipped outcome, rolled-back
    snapshot, invented delivery — refuses as
    ``watch_receipt_mismatch:<field>``. Secret-shaped input
    refuses un-echoed.
    """
    secret = _secret_blocker([
        ("spec", spec), ("audit_receipt", audit_receipt),
        ("receipt", receipt),
        ("previous_receipt", previous_receipt)])
    if secret:
        return WatchVerdict(False, (secret,), None, (), None)
    body = _as_body(receipt) or {}
    rederived = observe_delivery_audit(
        spec, audit_receipt, body.get("observed_at"),
        previous_receipt) if audit_receipt is not None else None
    return _verify(spec, receipt, previous_receipt, rederived)


def verify_delivery_audit_watch_chain_receipt(
        spec: Any, delivery_spec: Any, chain: Any,
        receipt: Any, previous_receipt: Any = None,
        watch_receipt: Any = None,
        as_of: Any = None) -> WatchVerdict:
    """Verify variant deriving the audit from the chain."""
    secret = _secret_blocker([
        ("spec", spec), ("delivery_spec", delivery_spec),
        ("chain", chain), ("receipt", receipt),
        ("previous_receipt", previous_receipt),
        ("watch_receipt", watch_receipt)])
    if secret:
        return WatchVerdict(False, (secret,), None, (), None)
    body = _as_body(receipt) or {}
    rederived = observe_delivery_chain_audit(
        spec, delivery_spec, chain, body.get("observed_at"),
        previous_receipt, watch_receipt, as_of,
        prior_audit_receipt) \
        if chain is not None else None
    return _verify(spec, receipt, previous_receipt, rederived)


def verify_delivery_audit_watch_chain(
        spec: Any, receipts: Any) -> WatchVerdict:
    """Verify a stored receipt sequence's linkage and clock.

    Each receipt is shape/hash/honesty/delivery/snapshot
    checked, bound to the spec, sequenced from 1, linked to
    its predecessor's digest, and non-regressing in
    ``observed_at``. Audit-level re-derivation is
    ``verify_delivery_audit_watch_receipt``'s job, one audit
    per receipt; this checks the state chain the caller
    stored.
    """
    if not isinstance(receipts, (list, tuple)):
        return WatchVerdict(False, ("watch_chain_not_a_list",),
                            None, (), None)
    blockers: list[str] = list(
        verify_delivery_audit_watch_spec(spec))
    spec_body = _as_body(spec) or {}
    prev_sha: str | None = None
    prev_at: int | None = None
    events: list[str] = []
    for index, raw in enumerate(receipts):
        body = _as_body(raw)
        if body is None:
            blockers.append("watch_chain_entry_not_a_dict")
            continue
        for blocker in _receipt_shape_blockers(body, "receipt"):
            blockers.append(
                "watch_chain_hash_mismatch"
                if blocker == "receipt_hash_mismatch"
                else "watch_chain_honesty_mismatch"
                if blocker in ("receipt_honesty_mismatch",
                               "receipt_delivery_mismatch")
                else blocker)
        if body.get("sequence") != index + 1:
            blockers.append("watch_chain_sequence_broken")
        if body.get("prev_receipt_sha256") != prev_sha:
            blockers.append("watch_chain_broken_linkage")
        if body.get("spec_sha256") != spec_body.get("spec_sha256"):
            blockers.append("watch_chain_spec_mismatch")
        if prev_at is not None and _is_count(
                body.get("observed_at")) \
                and body["observed_at"] < prev_at:
            blockers.append("watch_chain_clock_regression")
        prev_sha = body.get("receipt_sha256")
        if _is_count(body.get("observed_at")):
            prev_at = body["observed_at"]
        events.extend(e["event"] for e in body.get("events", [])
                      if isinstance(e, dict)
                      and e.get("event") in _EVENT_SET)
    blockers = list(dict.fromkeys(blockers))
    last = _as_body(receipts[-1]) if receipts else None
    return WatchVerdict(
        not blockers, tuple(blockers),
        last.get("outcome") if last else None, tuple(events),
        prev_sha if _is_digest(prev_sha) else None)


def export_watch_receipt_json(receipt: Any) -> str | None:
    """Canonical JSON for caller-owned storage, or None if invalid."""
    body = _as_body(receipt)
    if body is None or _receipt_shape_blockers(body, "receipt"):
        return None
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _import_json(payload: Any) -> tuple:
    if isinstance(payload, dict) or hasattr(payload, "as_dict"):
        return _as_body(payload), ()
    if not isinstance(payload, str):
        return None, ("import_not_an_object",)
    duplicates: list[str] = []

    def _no_duplicates(pairs: list) -> dict:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                duplicates.append(key)
            obj[key] = value
        return obj

    try:
        parsed = json.loads(payload,
                            object_pairs_hook=_no_duplicates)
    except ValueError:
        return None, ("import_not_json",)
    if duplicates:
        return None, ("import_duplicate_json_keys",)
    if not isinstance(parsed, dict):
        return None, ("import_not_an_object",)
    return parsed, ()


def import_watch_receipt(payload: Any) -> WatchResult:
    """Import stored state: parse strictly, then hash-verify.

    Duplicate JSON keys refuse — a stored file carrying two
    values for one field is a smuggled second state. The
    parsed receipt must pass the full shape/hash/honesty/
    delivery/snapshot checks before it may be trusted as
    previous state.
    """
    body, blockers = _import_json(payload)
    if body is None:
        return _blocked(list(blockers), None)
    shape = _receipt_shape_blockers(body, "receipt")
    if shape:
        return _blocked(shape, None)
    return WatchResult(True, body["outcome"], (),
                       tuple(body["events"]), body, False, "")


def import_watch_spec(payload: Any) -> SpecResult:
    """Import a stored spec: parse strictly, then verify fully."""
    body, blockers = _import_json(payload)
    if body is None:
        return SpecResult(False, blockers, None)
    shape = verify_delivery_audit_watch_spec(body)
    if shape:
        return SpecResult(False, shape, None)
    return SpecResult(True, (), body)


def render_watch_result(result: WatchResult) -> str:
    receipt = result.receipt or {}
    snapshot = receipt.get("snapshot") \
        or receipt.get("carried_snapshot") or {}
    lines = [
        "ceiling_pin_audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_"
        f"outcome={result.outcome}",
        f"watch_id={receipt.get('watch_id')}",
        f"watch_sequence={receipt.get('sequence')}",
        f"observed_at={receipt.get('observed_at')}",
        f"verdict={snapshot.get('verdict')}",
        f"dead_letters={snapshot.get('dead_letters')}",
        f"ack_rate={snapshot.get('ack_rate')}",
        "recipient_breach_named="
        f"{str(snapshot.get('recipient_breach_named')).lower()}",
        "underlying_fixture_as_live_named="
        f"{str(snapshot.get('underlying_fixture_as_live_named')).lower()}",
        "underlying_fixture_as_live_count_named="
        f"{snapshot.get('underlying_fixture_as_live_count_named')}",
        "payload_dead_letters_named="
        f"{snapshot.get('payload_dead_letters_named')}",
        f"receipt_sha256={receipt.get('receipt_sha256')}",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "state=caller_owned_previous_receipt",
        "delivery=receipt_only_no_external_send",
        "external_send=false",
        "delivered_by_organ=false",
        "persisted_by_organ=false",
        "ack_means_fixed=false",
        "fixture_never_live=true",
        "real_census_written=false",
        "ceiling_raised=false",
        f"digest={result.digest}",
    ]
    lines += [f"event={e['event']} severity={e['severity']} "
              f"alert={str(e['alert']).lower()}"
              for e in result.events]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Watch ceiling-pin audit watch delivery "
                    "audit receipts under a sealed spec and "
                    "print the next receipt. Watch/verify "
                    "only, receipt-only: there is no "
                    "--make-spec, --send, --plan, --apply, "
                    "--write, or --out flag — storing and "
                    "delivering the receipt are the "
                    "caller's acts.")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--audit-receipt-json", default=None)
    parser.add_argument("--delivery-spec-json", default=None)
    parser.add_argument("--chain-json", default=None)
    parser.add_argument("--watch-receipt-json", default=None,
                        help="PR #170 watch receipt, chain "
                             "derivation cross-binding")
    parser.add_argument("--as-of", type=int, default=None)
    parser.add_argument("--prior-audit-receipt-json",
                        default=None)
    parser.add_argument("--previous-receipt-json", default=None)
    parser.add_argument("--verify-receipt-json", default=None)
    parser.add_argument("--observed-at", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _read(path: str | None) -> str | None:
        if path is None:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return None

    def _read_json(path: str | None) -> Any:
        try:
            return json.loads(_read(path) or "")
        except ValueError:
            return None

    spec_result = import_watch_spec(_read(args.spec_json))
    if not spec_result.ok:
        for blocker in spec_result.blockers:
            print(f"blocker={blocker}")
        return 2
    previous = None
    if args.previous_receipt_json:
        imported = import_watch_receipt(
            _read(args.previous_receipt_json))
        if not imported.ok:
            for blocker in imported.blockers:
                print(f"blocker={blocker}")
            return 2
        previous = imported.receipt
    audit_receipt = _read_json(args.audit_receipt_json) \
        if args.audit_receipt_json else None
    delivery_spec = _read_json(args.delivery_spec_json) \
        if args.delivery_spec_json else None
    chain = _read_json(args.chain_json) \
        if args.chain_json else None
    watch = _read_json(args.watch_receipt_json) \
        if args.watch_receipt_json else None
    prior = _read_json(args.prior_audit_receipt_json) \
        if args.prior_audit_receipt_json else None
    if args.verify_receipt_json:
        imported = import_watch_receipt(
            _read(args.verify_receipt_json))
        if imported.receipt is None:
            for blocker in imported.blockers:
                print(f"blocker={blocker}")
            return 2
        if chain is not None:
            verdict = verify_delivery_audit_watch_chain_receipt(
                spec_result.spec, delivery_spec, chain,
                imported.receipt, previous, watch, args.as_of,
                prior)
        else:
            verdict = verify_delivery_audit_watch_receipt(
                spec_result.spec, audit_receipt,
                imported.receipt, previous)
        if args.json:
            print(json.dumps(verdict.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print("ceiling_pin_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_verify_ok="
                  f"{str(verdict.ok).lower()}")
            for blocker in verdict.blockers:
                print(f"blocker={blocker}")
            print("delivery=receipt_only_no_external_send")
        return 0 if verdict.ok else 2
    if args.observed_at is None:
        parser.print_usage(sys.stderr)
        return 2
    if chain is not None:
        result = observe_delivery_chain_audit(
            spec_result.spec, delivery_spec, chain,
            args.observed_at, previous, watch, args.as_of,
            prior)
    else:
        result = observe_delivery_audit(
            spec_result.spec, audit_receipt,
            args.observed_at, previous)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2,
                         sort_keys=True))
    else:
        print(render_watch_result(result))
        if result.receipt is not None \
                and result.outcome != "blocked":
            print(json.dumps(result.receipt, sort_keys=True))
    return 0 if result.ok else 2


if __name__ == "__main__":
    sys.exit(main())
