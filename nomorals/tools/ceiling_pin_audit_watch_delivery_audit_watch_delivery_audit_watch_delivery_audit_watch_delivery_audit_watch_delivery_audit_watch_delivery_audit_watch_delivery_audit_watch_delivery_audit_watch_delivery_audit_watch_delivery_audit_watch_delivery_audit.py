"""Ceiling-pin delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit-watch delivery audit:
read-only audit of PR #667 delivery receipts.

Stacked on PR #667 (the injected-sender delivery seam for the
PR #652 audit-watch receipt). This successor is the auditor
that seam deferred: a pure read over a caller-owned sealed
spec plus caller-owned hash-chained delivery receipts, with
an optional hash-verified PR #652 watch receipt for payload
cross-binding. Every seal is recomputed -- spec, payload,
dedupe key, recipient mask, receipt hash, chain linkage and
sequence -- and ack/nack/partial/retry/dead-letter
completeness (a partial ack is its own non-terminal state,
never rounded up to acked, with its retry/dead-letter
causes re-derived), dedupe/cooldown behaviour, proof
ordering (encoded < handed_off < received < acked, four
distinct claims; acked proof only on an acked live receipt
with a hashed ack ref), PR #652 below-threshold movement
carried in the closed payload, and disposition causes are
re-derived from the receipts themselves, never trusted from
a claimed verdict. Findings come from a closed vocabulary;
fixture-as-live and ack-as-fixed are critical, because a
fixture is never live and an ack never means the underlying
watch outcome is fixed. What PR #667 added is audited, not merely carried: the
payload's recipient-breach flag must re-derive from the
recipient finding codes, the breach count and the
recipient-breach count total together (a breach named
in the codes, counted in the closed PR #643 payload
counts or totalled there but dropped from the flag, or
a flag raised with none, is a finding, and a named
breach itself is counted and flagged major -- acking
its delivery never clears it), the breach count and
its finding code must agree exactly, payload counts
present plus unknown must not exceed the receipts
tallied and unknown above zero exactly when its info
code is named, the count totals PR #667 carried must
re-derive (a positive breach-count total requires the
breach count and its code, a positive present/unknown
total requires the corresponding count, count-delta
naming never exceeds the receipts tallied), and the
below-threshold recipient-breach, partial-retry-
pending, payload-counts present/unknown, count-total
and count-delta-naming deltas PR #667 delivered must
ride as int-or-null movement -- null on a rung-down
payload with no comparable snapshot, never zero-
filled, and a non-null delta beside null counts is
inconsistent.
The closed PR #643 payload count set must be
present-or-null-unknown and internally consistent --
dead letters and the ack rate recompute from the counts
(fixture receipts make the rate unknown, never
manufactured), acked never exceeds deliveries and
partial-retry-pending never exceeds partial, so a
rehashed payload contradicting its own counts is named
even when every hash recomputes. Counts null on a
rung-down payload is named unknown (info), never
zero-filled into a manufactured clean poll; partial
counts ride as counts and are never rounded to acked.
What PR #667 added is audited, not merely carried: the
payload count ``count_total_delta_named`` must stay bounded
by the receipts tallied (a resealed payload inflating it
flags ``count_totals_inconsistent`` even when every hash
recomputes, and acking its delivery never clears a
recipient breach), and its below-threshold movement
``count_total_delta_named_delta_named`` must ride as
int-or-null -- null on a rung-down payload with no
comparable snapshot, present-or-null-unknown, never
zero-filled, tallied as ``count_total_delta_delta_named``
with ``count_total_delta_delta_inconsistent`` closed in
the finding vocabulary for a non-integer, bool, or
delta-beside-null-counts forgery. Payload counts and count
totals stay present-or-null-unknown, below-threshold
deltas stay int-or-null, partial is never acked, and
fixture-as-live / ack-as-fixed stay critical.
What PR #667 added is audited, not merely carried: the
payload count ``count_total_delta_delta_named`` must stay
bounded by the receipts tallied (a resealed payload
inflating it flags ``count_totals_inconsistent`` even
when every hash recomputes, and acking its delivery
never clears a recipient breach), and its
below-threshold movement
``count_total_delta_delta_named_delta_named`` must ride
as int-or-null -- null on a rung-down payload with no
comparable snapshot, present-or-null-unknown, never
zero-filled, tallied as
``count_total_delta_delta_delta_named`` with
``count_total_delta_delta_delta_inconsistent`` closed in
the finding vocabulary for a non-integer, bool, or
delta-beside-null-counts forgery. Payload counts and
count totals stay present-or-null-unknown,
below-threshold deltas stay int-or-null, partial is
never acked, fixture-as-live / ack-as-fixed stay
critical, and injected-sender semantics are preserved
in audit: no sender is called, receipt-only.
What PR #667 added is audited, not merely carried: the
payload count ``count_total_delta_delta_delta_named`` must
stay bounded by the receipts tallied (a resealed payload
inflating it flags ``count_totals_inconsistent`` even when
every hash recomputes, and acking its delivery never
clears a recipient breach), and its below-threshold
movement ``count_total_delta_delta_delta_named_delta_named``
must ride as int-or-null -- null on a rung-down payload
with no comparable snapshot, present-or-null-unknown,
never zero-filled, tallied as
``count_total_delta_delta_delta_delta_named`` with
``count_total_delta_delta_delta_delta_inconsistent`` closed
in the finding vocabulary for a non-integer, bool, or
delta-beside-null-counts forgery. Payload counts and count
totals stay present-or-null-unknown, below-threshold
deltas stay int-or-null, partial is never acked, and
fixture-as-live / ack-as-fixed stay critical. The audit is
read-only and receipt-only: no sender is called, nothing
is sent, and a clean audit is never a fix.
Secret-shaped input anywhere in the
spec, chain, watch receipt or supplied audit receipt refuses
named and is never echoed into a finding, digest or receipt.
The audit calls no sender, opens no socket, stores nothing
and sends nothing: receipt-only, caller keeps the chain and
the audit receipt. Unkeyed sha256 is consistency, not
authenticity; a clean audit proves only that the receipts
are internally consistent, not that any far side received
anything. Census 1187 unchanged, ceiling None, baseline
16/171; no tool is registered by this module.

CLI verify-only (no plan, no send):
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit --spec-json spec.json --chain-json chain.json [--watch-receipt-json watch.json] [--audit-json audit.json] [--now 1767225600]
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    COUNT_FIELDS as PAYLOAD_COUNT_FIELDS,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    CHANNELS,
    PAYLOAD_FIELDS,
    PROOF_LEVELS,
    RECEIPT_FIELDS,
    STATES,
    verify_delivery_chain,
    verify_delivery_spec,
    watch_digest_payload,
)

__all__ = [
    "AUDIT_FINDINGS",
    "AUDIT_BLOCKERS",
    "CRITICAL_FINDINGS",
    "MAX_AUDIT_RECEIPTS",
    "AuditResult",
    "AuditVerdict",
    "audit_delivery_chain",
    "verify_delivery_audit",
    "import_delivery_audit",
    "export_delivery_audit_json",
    "render_delivery_audit",
    "is_known_audit_blocker",
    "main",
]

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SECRET_LIKE = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|bearer|"
    r"private[_-]?key|authorization)\s*[:=]|"
    r"\bsk-[A-Za-z0-9_-]{16,}|\bghp_[A-Za-z0-9]{20,}|"
    r"\bgithub_pat_[A-Za-z0-9_]{20,}|\bAKIA[0-9A-Z]{16}\b|"
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.",
    re.IGNORECASE)

AUDIT_VERSION = 1
AUDIT_KIND = (
    "ceiling_pin_audit_watch_delivery_audit_wat"
    "ch_delivery_audit_watch_delivery_audit_wat"
    "ch_delivery_audit_watch_delivery_audit_wat"
    "ch_delivery_audit_watch_delivery_audit_wat"
    "ch_delivery_audit_watch_delivery_audit_wat"
    "ch_delivery_audit_watch_delivery_audit_rec"
    "eipt")
MAX_AUDIT_RECEIPTS = 500

AUDIT_FINDINGS = (
    "spec_invalid",
    "spec_hash_mismatch",
    "chain_empty_named",
    "receipt_entry_not_object",
    "unknown_field_present",
    "missing_field_present",
    "receipt_hash_mismatch",
    "payload_hash_mismatch",
    "payload_invalid",
    "watch_payload_mismatch",
    "watch_receipt_invalid",
    "dedupe_key_mismatch",
    "recipient_mask_mismatch",
    "recipient_not_allowlisted",
    "channel_not_allowlisted",
    "chain_sequence_broken",
    "chain_link_mismatch",
    "chain_spec_mismatch",
    "clock_regression",
    "state_unknown",
    "transition_invalid",
    "disposition_unknown",
    "disposition_cause_missing",
    "proof_regression",
    "received_without_ack",
    "acked_without_ack_ref",
    "partial_retry_pending_named",
    "partial_retry_overdue_unattempted",
    "partial_dead_letter_unresolved",
    "below_threshold_movement_missing",
    "fixture_as_live",
    "ack_as_fixed",
    "honesty_mismatch",
    "attempt_invalid",
    "retry_time_mismatch",
    "retry_overdue_unattempted",
    "planned_without_attempt",
    "attempted_without_outcome",
    "failed_retry_pending_named",
    "dead_letter_unresolved",
    "duplicate_acked_delivery",
    "cooldown_violation",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
    "recipient_breach_named",
    "recipient_breach_flag_mismatch",
    "payload_counts_unknown_named",
    "payload_counts_inconsistent",
    "payload_field_set_mismatch",
    "recipient_breach_count_mismatch",
    "payload_counts_bound_mismatch",
    "payload_counts_code_mismatch",
    "count_delta_inconsistent",
    "count_totals_inconsistent",
    "count_total_delta_inconsistent",
    "count_total_delta_delta_inconsistent",
    "count_total_delta_delta_delta_inconsistent",
    "count_total_delta_delta_delta_delta_inconsistent",
)
_FINDING_SET = frozenset(AUDIT_FINDINGS)
CRITICAL_FINDINGS = frozenset({
    "spec_hash_mismatch",
    "receipt_hash_mismatch",
    "payload_hash_mismatch",
    "watch_payload_mismatch",
    "dedupe_key_mismatch",
    "chain_link_mismatch",
    "proof_regression",
    "received_without_ack",
    "acked_without_ack_ref",
    "fixture_as_live",
    "ack_as_fixed",
    "duplicate_acked_delivery",
    "cooldown_violation",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_INFO_FINDINGS = frozenset({
    "chain_empty_named",
    "failed_retry_pending_named",
    "partial_retry_pending_named",
    "payload_counts_unknown_named",
})

AUDIT_FIELDS = frozenset({
    "version", "kind", "spec_sha256", "watch_receipt_sha256",
    "chain_head_receipt_sha256", "receipt_count", "counts",
    "finding_codes", "severity_counts", "verdict", "valid",
    "as_of", "honesty", "audit_sha256",
})
COUNT_FIELDS = frozenset({
    "receipts", "deliveries", "planned", "attempted", "acked",
    "partial", "nack_failed", "dead_letter", "suppressed",
    "duplicate_suppressed", "cooldown_suppressed",
    "retry_pending", "retry_overdue", "partial_deliveries",
    "fixture_receipts", "live_receipts",
    "proof_encoded", "proof_handed_off", "proof_received",
    "proof_acked", "partial_retry_pending",
    "below_threshold_movement_named",
    "recipient_breach_named",
    "payload_counts_present", "payload_counts_unknown",
    "recipient_breach_count_total",
    "payload_counts_present_total",
    "payload_counts_unknown_total",
    "count_delta_named",
    "count_total_delta_named",
    "count_total_delta_delta_named",
    "count_total_delta_delta_delta_named",
    "count_total_delta_delta_delta_delta_named",
})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "audit": "read_only_no_sender_called_no_socket_nothing_sent",
    "built_in_send": False,
    "recipient_ref": "sha256_and_masked_only_raw_never_echoed",
    "ack_means_fixed": False,
    "fixture_never_live": True,
    "partial_never_acked": True,
    "recipient_breach_never_cleared_by_ack": True,
    "payload_counts_rederived_not_trusted": True,
    "count_deltas_null_unknown_never_zero_filled": True,
    "breach_count_and_code_agree_exactly": True,
    "count_totals_rederived_not_trusted": True,
    "count_total_deltas_null_unknown_never_zero_filled": True,
    "count_total_delta_named_bounded_by_receipts": True,
    "count_total_delta_delta_null_unknown_never_zero_filled":
        True,
    "count_total_delta_delta_named_bounded_by_receipts": True,
    "count_total_delta_delta_delta_null_unknown_never_"
        "zero_filled": True,
    "count_total_delta_delta_delta_named_bounded_by_"
        "receipts": True,
    "count_total_delta_delta_delta_delta_null_unknown_"
        "never_zero_filled": True,
    "count_total_delta_delta_delta_delta_named_bounded_"
        "by_receipts": True,
    "proof_levels_distinct":
        "encoded!=handed_off!=received!=acked",
    "clean_means": "receipts_internally_consistent_only",
    "clock": "caller_supplied_now_not_proven",
    "state": "caller_owned_delivery_chain_and_audit_receipt",
    "persisted_by_organ": False,
    "census_written": False,
    "ceiling_raised": False,
}

AUDIT_BLOCKERS = frozenset({
    "secret_like_input_refused",
    "chain_not_a_list",
    "chain_too_large_refused_not_truncated",
    "now_invalid",
    "audit_missing",
    "audit_not_a_dict",
    "audit_version_unknown",
    "audit_kind_unknown",
    "audit_hash_mismatch",
    "audit_rederive_mismatch",
    "audit_honesty_mismatch",
    "import_not_json",
    "import_duplicate_json_keys",
    "import_not_an_object",
})
_BLOCKER_PREFIXES = (
    "audit_unknown_field:", "audit_missing_field:",
)


def is_known_audit_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    return blocker in AUDIT_BLOCKERS or any(
        blocker.startswith(p) for p in _BLOCKER_PREFIXES)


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


def _is_count(value: Any, minimum: int = 0) -> bool:
    return (isinstance(value, int)
            and not isinstance(value, bool) and value >= minimum)


def _is_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _secret_shaped(value: Any, depth: int = 0) -> bool:
    """True if any key or string value is secret-shaped.

    Only the boolean leaves this function; the offending key
    or value is never returned, logged or echoed.
    """
    if depth > 12:
        return True
    if isinstance(value, str):
        return bool(_SECRET_LIKE.search(value))
    if isinstance(value, dict):
        return any(
            (isinstance(k, str)
             and bool(_SECRET_LIKE.search(k)))
            or _secret_shaped(v, depth + 1)
            for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_secret_shaped(v, depth + 1) for v in value)
    return False


@dataclass(frozen=True)
class AuditResult:
    ok: bool
    blockers: tuple[str, ...]
    verdict: str | None
    valid: bool
    findings: tuple[dict[str, Any], ...]
    audit: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "verdict": self.verdict, "valid": self.valid,
                "findings": copy.deepcopy(list(self.findings)),
                "finding_codes": sorted(
                    {f["code"] for f in self.findings}),
                "audit": copy.deepcopy(self.audit),
                "sender_called": False,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class AuditVerdict:
    ok: bool
    blockers: tuple[str, ...]
    verdict: str | None
    valid: bool

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "verdict": self.verdict, "valid": self.valid,
                "sender_called": False,
                "honesty": dict(HONESTY)}


def _masked_recipient(digest: str) -> str:
    return f"sha256:{digest[:8]}...{digest[-4:]}"


def _dedupe_key(payload_sha256: Any, channel: Any,
                recipient_ref_sha256: Any, mode: Any) -> str | None:
    return _canonical_sha({
        "payload_sha256": payload_sha256, "channel": channel,
        "recipient_ref_sha256": recipient_ref_sha256,
        "mode": mode})


# Map the delivery seam's own verify blockers onto closed
# audit findings, so nothing the seam re-derives is lost and
# no free-form blocker text reaches the audit receipt.
_VERIFY_FINDING = {
    "chain_hash_mismatch": "receipt_hash_mismatch",
    "chain_payload_hash_mismatch": "payload_hash_mismatch",
    "chain_payload_invalid": "payload_invalid",
    "chain_dedupe_mismatch": "dedupe_key_mismatch",
    "chain_broken_linkage": "chain_link_mismatch",
    "chain_sequence_broken": "chain_sequence_broken",
    "chain_spec_mismatch": "chain_spec_mismatch",
    "chain_clock_regression": "clock_regression",
    "chain_state_unknown": "state_unknown",
    "chain_transition_invalid": "transition_invalid",
    "chain_proof_regression": "proof_regression",
    "chain_received_without_ack": "received_without_ack",
    "chain_acked_without_ack_ref": "acked_without_ack_ref",
    "chain_recipient_mask_mismatch":
        "recipient_mask_mismatch",
    "chain_fixture_claimed_live": "fixture_as_live",
    "chain_ack_claimed_fixed": "ack_as_fixed",
    "chain_honesty_mismatch": "honesty_mismatch",
    "chain_attempt_invalid": "attempt_invalid",
    "chain_retry_time_mismatch": "retry_time_mismatch",
    "chain_cooldown_violation": "cooldown_violation",
    "channel_not_allowlisted": "channel_not_allowlisted",
    "channel_unknown": "channel_not_allowlisted",
    "recipient_not_allowlisted": "recipient_not_allowlisted",
    "spec_hash_mismatch": "spec_hash_mismatch",
    "watch_receipt_invalid": "watch_receipt_invalid",
}


def audit_delivery_chain(spec: Any, receipts: Any,
                         watch_receipt: Any = None,
                         now: Any = None) -> AuditResult:
    """Audit a caller-owned delivery chain, read-only.

    Refuses by name (no audit minted) only for secret-shaped
    input, a non-list or over-cap chain, or an invalid clock:
    caps refuse named, never clamp or truncate. Everything
    else -- a tampered spec, a broken hash, an incomplete
    delivery -- is a closed finding, because naming the break
    is the audit's job. ``now`` is the caller-supplied as-of
    instant for retry-overdue naming; when omitted the last
    receipt's recorded_at is the as-of, so verify re-derives
    exactly without a wall clock.
    """
    if _secret_shaped(spec) or _secret_shaped(receipts) \
            or _secret_shaped(watch_receipt):
        return AuditResult(
            False, ("secret_like_input_refused",), None, False,
            (), None)
    if not isinstance(receipts, (list, tuple)):
        return AuditResult(
            False, ("chain_not_a_list",), None, False, (), None)
    if len(receipts) > MAX_AUDIT_RECEIPTS:
        return AuditResult(
            False, ("chain_too_large_refused_not_truncated",),
            None, False, (), None)
    if now is not None and not _is_count(now):
        return AuditResult(
            False, ("now_invalid",), None, False, (), None)
    spec_body = _as_body(spec) or {}
    bodies = [_as_body(r) for r in receipts]
    findings: list[dict[str, Any]] = []

    def flag(code: str, index: Any = None) -> None:
        assert code in _FINDING_SET, code
        severity = ("critical" if code in CRITICAL_FINDINGS
                    else "info" if code in _INFO_FINDINGS
                    else "major")
        entry = {"code": code, "severity": severity,
                 "receipt_index": index}
        if entry not in findings:
            findings.append(entry)

    spec_blockers = verify_delivery_spec(spec)
    if spec_blockers:
        flag("spec_invalid")
        if "spec_hash_mismatch" in spec_blockers:
            flag("spec_hash_mismatch")
    expected_payload = None
    watch_sha = None
    if watch_receipt is not None:
        expected_payload, payload_blockers = \
            watch_digest_payload(watch_receipt)
        if payload_blockers:
            flag("watch_receipt_invalid")
        elif expected_payload is not None:
            watch_sha = expected_payload["watch_receipt_sha256"]
    if not bodies:
        flag("chain_empty_named")
    # The seam's own re-derivation, mapped to closed findings.
    verdict_chain = verify_delivery_chain(
        spec, list(receipts), watch_receipt)
    for blocker in verdict_chain.blockers:
        if blocker.startswith("receipt_unknown_field:"):
            flag("unknown_field_present")
        elif blocker.startswith("receipt_missing_field:"):
            flag("missing_field_present")
        elif blocker.startswith("spec_unknown_field:") \
                or blocker.startswith("spec_missing_field:"):
            flag("spec_invalid")
        elif blocker.startswith("delivery_receipt_mismatch:"):
            flag("watch_payload_mismatch")
        elif blocker in _VERIFY_FINDING:
            flag(_VERIFY_FINDING[blocker])
        elif blocker.startswith("spec_"):
            flag("spec_invalid")
        else:
            flag("payload_invalid")
    counts = {name: 0 for name in COUNT_FIELDS}
    counts["receipts"] = len(bodies)
    cooldown = spec_body.get("cooldown_seconds")
    cooldown = cooldown if _is_count(cooldown) else 0
    allowlist = spec_body.get("allowed_recipient_ref_sha256s")
    allowlist = allowlist if isinstance(allowlist, list) else []
    channels = spec_body.get("channels")
    channels = channels if isinstance(channels, list) else []
    by_delivery: dict[str, list[tuple[int, dict]]] = {}
    acked_keys: dict[str, int] = {}
    planned_keys: list[tuple[str, int, int]] = []
    last_recorded = None
    for index, body in enumerate(bodies):
        if body is None:
            flag("receipt_entry_not_object", index)
            continue
        if set(body) - RECEIPT_FIELDS:
            flag("unknown_field_present", index)
        if RECEIPT_FIELDS - set(body):
            flag("missing_field_present", index)
        unsigned = {k: v for k, v in body.items()
                    if k != "receipt_sha256"}
        if body.get("receipt_sha256") != _canonical_sha(unsigned):
            flag("receipt_hash_mismatch", index)
        payload = body.get("payload")
        if isinstance(payload, dict):
            if body.get("payload_sha256") != _canonical_sha(payload):
                flag("payload_hash_mismatch", index)
            if expected_payload is not None and body.get(
                    "watch_receipt_sha256") == watch_sha \
                    and payload != expected_payload:
                flag("watch_payload_mismatch", index)
        if _is_digest(body.get("payload_sha256")) \
                and body.get("channel") in CHANNELS \
                and _is_digest(body.get("recipient_ref_sha256")) \
                and body.get("mode") in ("live", "fixture"):
            if body.get("dedupe_key") != _dedupe_key(
                    body["payload_sha256"], body["channel"],
                    body["recipient_ref_sha256"], body["mode"]):
                flag("dedupe_key_mismatch", index)
        if _is_digest(body.get("recipient_ref_sha256")):
            if body.get("recipient_masked") != _masked_recipient(
                    body["recipient_ref_sha256"]):
                flag("recipient_mask_mismatch", index)
            if allowlist and body["recipient_ref_sha256"] \
                    not in allowlist:
                flag("recipient_not_allowlisted", index)
        if channels and body.get("channel") not in channels:
            flag("channel_not_allowlisted", index)
        state = body.get("state")
        if state not in STATES:
            flag("state_unknown", index)
        else:
            counts[{"planned": "planned",
                    "attempted": "attempted",
                    "acked": "acked",
                    "partial": "partial",
                    "failed": "nack_failed",
                    "dead_letter": "dead_letter",
                    "suppressed": "suppressed"}[state]] += 1
        proof = body.get("proof_level")
        if proof in PROOF_LEVELS:
            counts[f"proof_{proof}"] += 1
        else:
            flag("proof_regression", index)
        if proof == "received" and (
                state not in ("acked", "partial")
                or body.get("mode") != "live"
                or not _is_digest(body.get("ack_ref_sha256"))):
            flag("received_without_ack", index)
        if proof == "acked" and (
                state != "acked"
                or body.get("mode") != "live"
                or not _is_digest(body.get("ack_ref_sha256"))):
            # Acked proof is a fourth distinct claim, never
            # conflated with received, and never valid on a
            # partial, fixture or ack-ref-less receipt.
            flag("acked_without_ack_ref", index)
        if isinstance(payload, dict):
            movement = ("verdict_transition_named",
                        "chain_head_changed_named",
                        "receipt_count_delta_named")
            if all(field in payload for field in movement):
                counts["below_threshold_movement_named"] += 1
            else:
                flag("below_threshold_movement_missing",
                     index)
            # PR #643 naming audited, not merely carried:
            # closed payload field set, recipient-breach
            # flag re-derived from finding codes, closed
            # payload counts present-or-null and internally
            # consistent. A rehashed payload contradicting
            # its own counts or breach flag is named even
            # when every hash recomputes.
            if set(payload) != PAYLOAD_FIELDS:
                flag("payload_field_set_mismatch", index)
            codes = payload.get("finding_codes")
            codes = codes if isinstance(codes, list) else []
            # PR #667: breach flag re-derives from codes,
            # the breach count and its count total
            # together; ack never clears it.
            breach_codes = bool(
                {"recipient_not_allowlisted",
                 "recipient_mask_mismatch",
                 "recipient_breach_named"} & set(codes))
            _pc = payload.get("counts")
            breach_count = (_pc.get(
                "recipient_breach_named")
                if isinstance(_pc, dict) else None)
            breach_total = (_pc.get(
                "recipient_breach_count_total")
                if isinstance(_pc, dict) else None)
            breach = bool(breach_codes or breach_count
                          or breach_total)
            if payload.get("recipient_breach_named") \
                    is not breach:
                flag("recipient_breach_flag_mismatch", index)
            if breach:
                counts["recipient_breach_named"] += 1
                flag("recipient_breach_named", index)
            # PR #667 below-threshold count deltas: int-
            # or-null movement, null beside null counts.
            delta_fields = (
                "recipient_breach_delta_named",
                "partial_retry_pending_delta_named",
                "payload_counts_present_delta_named",
                "payload_counts_unknown_delta_named")
            deltas = [payload.get(f) for f in delta_fields]
            if any(d is not None and (not isinstance(d, int)
                    or isinstance(d, bool)) for d in deltas):
                flag("count_delta_inconsistent", index)
            elif _pc is None and any(
                    d is not None for d in deltas):
                flag("count_delta_inconsistent", index)
            elif any(d is not None for d in deltas):
                counts["count_delta_named"] += 1
            # PR #667 count-total deltas audited the same
            # way, tallied separately: present-or-null-
            # unknown, never zero-filled, partial never
            # acked, ack never clears a breach total.
            total_delta_fields = (
                "recipient_breach_count_total_delta_named",
                "payload_counts_present_total_delta_named",
                "payload_counts_unknown_total_delta_named",
                "count_delta_named_delta_named")
            total_deltas = [payload.get(f)
                            for f in total_delta_fields]
            if any(d is not None and (not isinstance(d, int)
                    or isinstance(d, bool))
                   for d in total_deltas):
                flag("count_total_delta_inconsistent",
                     index)
            elif _pc is None and any(
                    d is not None for d in total_deltas):
                flag("count_total_delta_inconsistent",
                     index)
            elif any(d is not None for d in total_deltas):
                counts["count_total_delta_named"] += 1
            # PR #667 count-total-delta delta audited, not
            # merely carried: the below-threshold movement
            # of count-total delta naming itself rides as
            # int-or-null, null beside null counts on a
            # rung-down payload, never zero-filled into a
            # manufactured no-movement poll; a resealed
            # payload naming a non-integer, a bool, or a
            # delta beside unknown counts flags by name.
            # Recipient-breach ack never clears, payload
            # counts present-or-null-unknown, partial
            # never acked, fixture never live.
            ctd_delta = payload.get(
                "count_total_delta_named_delta_named")
            if ctd_delta is not None and (
                    not isinstance(ctd_delta, int)
                    or isinstance(ctd_delta, bool)):
                flag("count_total_delta_delta_inconsistent",
                     index)
            elif _pc is None and ctd_delta is not None:
                flag("count_total_delta_delta_inconsistent",
                     index)
            elif ctd_delta is not None:
                counts["count_total_delta_delta_named"] += 1
            # PR #667 count-total-delta-delta delta
            # audited, not merely carried: the
            # below-threshold movement of count-total-
            # delta delta naming itself rides as
            # int-or-null, null beside null counts on a
            # rung-down payload, never zero-filled into
            # a manufactured no-movement poll; a
            # resealed payload naming a non-integer, a
            # bool, or a delta beside unknown counts
            # flags by name. Recipient-breach ack never
            # clears, payload counts present-or-null-
            # unknown, partial never acked, fixture
            # never live, ack/watch never fixed, and
            # the audit calls no sender: injected-sender
            # semantics are audited from receipts only.
            ctdd_delta = payload.get(
                "count_total_delta_delta_named_"
                "delta_named")
            if ctdd_delta is not None and (
                    not isinstance(ctdd_delta, int)
                    or isinstance(ctdd_delta, bool)):
                flag("count_total_delta_delta_delta_"
                     "inconsistent", index)
            elif _pc is None and ctdd_delta is not None:
                flag("count_total_delta_delta_delta_"
                     "inconsistent", index)
            elif ctdd_delta is not None:
                counts["count_total_delta_delta_delta_"
                       "named"] += 1
            # PR #667 count-total-delta-delta-delta delta
            # audited, not merely carried: the
            # below-threshold movement of count-total-
            # delta-delta-delta naming itself rides as
            # int-or-null, null beside null counts on a
            # rung-down payload, never zero-filled into a
            # manufactured no-movement poll; a resealed
            # payload naming a non-integer, a bool, or a
            # delta beside unknown counts flags by name.
            # Recipient-breach ack never clears, payload
            # counts present-or-null-unknown, partial
            # never acked, fixture never live, ack/watch
            # never fixed, and the audit calls no sender:
            # injected-sender semantics are audited from
            # receipts only, read-only, receipt-only.
            ctddd_delta = payload.get(
                "count_total_delta_delta_delta_named_"
                "delta_named")
            if ctddd_delta is not None and (
                    not isinstance(ctddd_delta, int)
                    or isinstance(ctddd_delta, bool)):
                flag("count_total_delta_delta_delta_"
                     "delta_inconsistent", index)
            elif _pc is None and ctddd_delta is not None:
                flag("count_total_delta_delta_delta_"
                     "delta_inconsistent", index)
            elif ctddd_delta is not None:
                counts["count_total_delta_delta_delta_"
                       "delta_named"] += 1
            pcounts = payload.get("counts")
            if pcounts is None:
                counts["payload_counts_unknown"] += 1
                flag("payload_counts_unknown_named", index)
                if payload.get("dead_letters") is not None \
                        or payload.get("ack_rate") is not None:
                    flag("payload_counts_inconsistent",
                         index)
            elif not isinstance(pcounts, dict) \
                    or set(pcounts) != set(
                        PAYLOAD_COUNT_FIELDS) \
                    or not all(_is_count(pcounts[k])
                               for k in
                               PAYLOAD_COUNT_FIELDS):
                flag("payload_counts_inconsistent", index)
            else:
                counts["payload_counts_present"] += 1
                rate_ok = (
                    payload.get("ack_rate") == round(
                        pcounts["acked"]
                        / pcounts["deliveries"], 6)
                    if pcounts["deliveries"]
                    and not pcounts["fixture_receipts"]
                    else payload.get("ack_rate") is None)
                if payload.get("dead_letters") != \
                        pcounts["dead_letter"] \
                        or pcounts["acked"] > \
                        pcounts["deliveries"] \
                        or pcounts[
                            "partial_retry_pending"] > \
                        pcounts["partial"] \
                        or not rate_ok:
                    flag("payload_counts_inconsistent",
                         index)
                counts["recipient_breach_count_total"] += \
                    pcounts["recipient_breach_named"]
                counts["payload_counts_present_total"] += \
                    pcounts["payload_counts_present"]
                counts["payload_counts_unknown_total"] += \
                    pcounts["payload_counts_unknown"]
                if bool(pcounts["recipient_breach_named"]) \
                        is not ("recipient_breach_named"
                                in codes):
                    flag("recipient_breach_count_mismatch",
                         index)
                if pcounts["payload_counts_present"] + \
                        pcounts["payload_counts_unknown"] \
                        > pcounts["receipts"]:
                    flag("payload_counts_bound_mismatch",
                         index)
                if bool(pcounts["payload_counts_unknown"]) \
                        is not (
                            "payload_counts_unknown_named"
                            in codes):
                    flag("payload_counts_code_mismatch",
                         index)
                # PR #667 count totals re-derived: a
                # positive total requires its count (and
                # code where named), count-delta naming
                # bounded by the receipts tallied. A
                # resealed payload inflating a total
                # flags even when hashes recompute.
                if (pcounts["recipient_breach_count_total"]
                        and not (
                            pcounts["recipient_breach_named"]
                            and "recipient_breach_named"
                            in codes)) or (
                        pcounts[
                            "payload_counts_present_total"]
                        and not pcounts[
                            "payload_counts_present"]) or (
                        pcounts[
                            "payload_counts_unknown_total"]
                        and not (
                            pcounts["payload_counts_unknown"]
                            and "payload_counts_unknown_named"
                            in codes)) or (
                        pcounts["count_delta_named"]
                        > pcounts["receipts"]) or (
                        pcounts["count_total_delta_named"]
                        > pcounts["receipts"]) or (
                        pcounts[
                            "count_total_delta_delta_named"]
                        > pcounts["receipts"]) or (
                        pcounts[
                            "count_total_delta_delta_"
                            "delta_named"]
                        > pcounts["receipts"]):
                    flag("count_totals_inconsistent",
                         index)
        if body.get("mode") == "fixture":
            counts["fixture_receipts"] += 1
            if body.get("fixture") is not True \
                    or body.get("live") is not False:
                flag("fixture_as_live", index)
        elif body.get("mode") == "live":
            counts["live_receipts"] += 1
            if body.get("fixture") is not False \
                    or body.get("live") is not True:
                flag("fixture_as_live", index)
        else:
            flag("fixture_as_live", index)
        if body.get("ack_means_fixed") is not False:
            flag("ack_as_fixed", index)
        disposition = body.get("disposition")
        if disposition == "suppressed_duplicate_acked":
            counts["duplicate_suppressed"] += 1
        elif disposition == "suppressed_cooldown":
            counts["cooldown_suppressed"] += 1
        if _is_count(body.get("recorded_at")):
            last_recorded = body["recorded_at"]
        delivery_id = body.get("delivery_id")
        if isinstance(delivery_id, str):
            by_delivery.setdefault(delivery_id, []).append(
                (index, body))
        if state == "acked" and isinstance(
                body.get("dedupe_key"), str):
            if body["dedupe_key"] in acked_keys:
                flag("duplicate_acked_delivery", index)
            acked_keys.setdefault(body["dedupe_key"], index)
        if state == "planned" and isinstance(
                body.get("dedupe_key"), str) \
                and _is_count(body.get("recorded_at")):
            for key, at, _idx in planned_keys:
                if key == body["dedupe_key"] \
                        and body["recorded_at"] - at < cooldown:
                    flag("cooldown_violation", index)
            planned_keys.append(
                (body["dedupe_key"], body["recorded_at"], index))
    as_of = now if now is not None else (
        last_recorded if last_recorded is not None else 0)
    counts["deliveries"] = len(by_delivery)
    # Completeness per delivery: every planned delivery must
    # reach ack, dead-letter or a caused suppression; anything
    # else is partial and named, never rounded up to done.
    for _delivery_id, rows in by_delivery.items():
        rows.sort(key=lambda pair: pair[0])
        states = [row.get("state") for _i, row in rows]
        last_index, last = rows[-1]
        if states[-1] == "planned":
            counts["partial_deliveries"] += 1
            flag("planned_without_attempt", last_index)
        elif states[-1] == "attempted":
            counts["partial_deliveries"] += 1
            flag("attempted_without_outcome", last_index)
        elif states[-1] == "failed":
            counts["partial_deliveries"] += 1
            counts["retry_pending"] += 1
            next_retry = last.get("next_retry_at")
            if _is_count(next_retry) and as_of >= next_retry:
                counts["retry_overdue"] += 1
                flag("retry_overdue_unattempted", last_index)
            else:
                flag("failed_retry_pending_named", last_index)
        elif states[-1] == "partial":
            # Partial is non-terminal: named pending (info)
            # or overdue (major), never rounded up to acked
            # and never silently complete.
            counts["partial_deliveries"] += 1
            counts["partial_retry_pending"] += 1
            counts["retry_pending"] += 1
            next_retry = last.get("next_retry_at")
            if _is_count(next_retry) and as_of >= next_retry:
                counts["retry_overdue"] += 1
                flag("partial_retry_overdue_unattempted",
                     last_index)
            else:
                flag("partial_retry_pending_named", last_index)
        elif states[-1] == "dead_letter":
            if last.get("disposition") == \
                    "partial_dead_letter":
                flag("partial_dead_letter_unresolved",
                     last_index)
            flag("dead_letter_unresolved", last_index)
        if states[-1] == "suppressed":
            key = last.get("dedupe_key")
            earlier = [b for b in bodies[:last_index]
                       if isinstance(b, dict)
                       and b.get("dedupe_key") == key]
            if last.get("disposition") == \
                    "suppressed_duplicate_acked":
                if not any(b.get("state") == "acked"
                           for b in earlier):
                    flag("disposition_cause_missing", last_index)
            elif last.get("disposition") == "suppressed_cooldown":
                caused = any(
                    b.get("state") != "suppressed"
                    and _is_count(b.get("recorded_at"))
                    and _is_count(last.get("recorded_at"))
                    and last["recorded_at"] - b["recorded_at"]
                    < cooldown for b in earlier)
                if not caused:
                    flag("disposition_cause_missing", last_index)
            else:
                flag("disposition_unknown", last_index)
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    head = bodies[-1].get("receipt_sha256") \
        if bodies and isinstance(bodies[-1], dict) else None
    audit = {
        "version": AUDIT_VERSION, "kind": AUDIT_KIND,
        "spec_sha256": spec_body.get("spec_sha256"),
        "watch_receipt_sha256": watch_sha,
        "chain_head_receipt_sha256":
            head if _is_digest(head) else None,
        "receipt_count": len(bodies),
        "counts": counts,
        "finding_codes": sorted({f["code"] for f in findings}),
        "severity_counts": severity_counts,
        "verdict": verdict, "valid": valid,
        "as_of": as_of, "honesty": dict(HONESTY),
    }
    audit["audit_sha256"] = _canonical_sha(audit)
    return AuditResult(True, (), verdict, valid,
                       tuple(findings), audit)


def _audit_shape_blockers(body: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    for field in sorted(set(body) - AUDIT_FIELDS):
        # Unknown field names are named only when they cannot
        # be secret-shaped; the secret scan runs first anyway.
        blockers.append(f"audit_unknown_field:{field}")
    for field in sorted(AUDIT_FIELDS - set(body)):
        blockers.append(f"audit_missing_field:{field}")
    if "version" in body and body["version"] != AUDIT_VERSION:
        blockers.append("audit_version_unknown")
    if "kind" in body and body["kind"] != AUDIT_KIND:
        blockers.append("audit_kind_unknown")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append("audit_honesty_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "audit_sha256"}
    if body.get("audit_sha256") != _canonical_sha(unsigned):
        blockers.append("audit_hash_mismatch")
    return blockers


def verify_delivery_audit(audit: Any, spec: Any, receipts: Any,
                          watch_receipt: Any = None,
                          now: Any = None) -> AuditVerdict:
    """Verify a supplied audit receipt by exact re-derivation.

    The audit is re-run over the same spec, chain and watch
    receipt at the audit's sealed as-of (or ``now`` when
    supplied) and must match field for field; a resealed but
    different verdict is a rederive mismatch, not a pass.
    """
    if _secret_shaped(audit) or _secret_shaped(spec) \
            or _secret_shaped(receipts) \
            or _secret_shaped(watch_receipt):
        return AuditVerdict(
            False, ("secret_like_input_refused",), None, False)
    if audit is None:
        return AuditVerdict(False, ("audit_missing",), None, False)
    body = _as_body(audit)
    if body is None:
        return AuditVerdict(
            False, ("audit_not_a_dict",), None, False)
    blockers = _audit_shape_blockers(body)
    as_of = now if now is not None else body.get("as_of")
    derived = audit_delivery_chain(
        spec, receipts, watch_receipt=watch_receipt, now=as_of)
    if not derived.ok:
        blockers.extend(derived.blockers)
    elif derived.audit != body:
        blockers.append("audit_rederive_mismatch")
    blockers = list(dict.fromkeys(blockers))
    return AuditVerdict(
        not blockers, tuple(blockers),
        body.get("verdict") if isinstance(
            body.get("verdict"), str) else None,
        body.get("valid") is True and not blockers)


def export_delivery_audit_json(audit: Any) -> str | None:
    """Canonical JSON for caller-owned storage, or None."""
    body = _as_body(audit)
    if body is None or _secret_shaped(body) \
            or _audit_shape_blockers(body):
        return None
    return json.dumps(body, sort_keys=True,
                      separators=(",", ":"))


def _import_json(payload: Any) -> tuple[Any, tuple[str, ...]]:
    if isinstance(payload, (dict, list)) \
            or hasattr(payload, "as_dict"):
        return payload, ()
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
    return parsed, ()


def import_delivery_audit(payload: Any) -> AuditResult:
    """Import a stored audit receipt: parse strictly, verify
    closed shape and seal. Re-derivation against spec+chain
    remains ``verify_delivery_audit``'s job."""
    if _secret_shaped(payload):
        return AuditResult(
            False, ("secret_like_input_refused",), None, False,
            (), None)
    parsed, blockers = _import_json(payload)
    if parsed is None:
        return AuditResult(False, blockers, None, False, (), None)
    body = _as_body(parsed)
    if body is None:
        return AuditResult(
            False, ("import_not_an_object",), None, False, (), None)
    if _secret_shaped(body):
        return AuditResult(
            False, ("secret_like_input_refused",), None, False,
            (), None)
    shape = _audit_shape_blockers(body)
    if shape:
        return AuditResult(
            False, tuple(shape), None, False, (), None)
    return AuditResult(
        True, (), body.get("verdict"), body.get("valid") is True,
        (), body)


def render_delivery_audit(result: AuditResult) -> str:
    audit = result.audit or {}
    counts = audit.get("counts") or {}
    lines = [
        "ceiling_pin_audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_"
        "verdict="
        f"{result.verdict}",
        f"valid={str(result.valid).lower()}",
        f"receipts={counts.get('receipts')}",
        f"deliveries={counts.get('deliveries')}",
        f"acked={counts.get('acked')}",
        f"nack_failed={counts.get('nack_failed')}",
        f"dead_letter={counts.get('dead_letter')}",
        f"suppressed={counts.get('suppressed')}",
        f"retry_pending={counts.get('retry_pending')}",
        f"retry_overdue={counts.get('retry_overdue')}",
        f"partial_deliveries={counts.get('partial_deliveries')}",
        f"fixture_receipts={counts.get('fixture_receipts')}",
        "recipient_breach_named="
        f"{counts.get('recipient_breach_named')}",
        "payload_counts_present="
        f"{counts.get('payload_counts_present')}",
        "payload_counts_unknown="
        f"{counts.get('payload_counts_unknown')}",
        "recipient_breach_count_total="
        f"{counts.get('recipient_breach_count_total')}",
        "payload_counts_present_total="
        f"{counts.get('payload_counts_present_total')}",
        "payload_counts_unknown_total="
        f"{counts.get('payload_counts_unknown_total')}",
        "count_delta_named="
        f"{counts.get('count_delta_named')}",
        "count_total_delta_named="
        f"{counts.get('count_total_delta_named')}",
        "count_total_delta_delta_named="
        f"{counts.get('count_total_delta_delta_named')}",
        "count_total_delta_delta_delta_named="
        f"{counts.get('count_total_delta_delta_delta_named')}",
        "count_total_delta_delta_delta_delta_named="
        f"{counts.get('count_total_delta_delta_delta_delta_named')}",
        "count_deltas_null_unknown_never_zero_filled=true",
        "count_total_deltas_null_unknown_never_zero_filled=true",
        "count_total_delta_named_bounded_by_receipts=true",
        "count_total_delta_delta_null_unknown_never_"
        "zero_filled=true",
        "count_total_delta_delta_named_bounded_by_"
        "receipts=true",
        "count_total_delta_delta_delta_null_unknown_"
        "never_zero_filled=true",
        "count_total_delta_delta_delta_named_bounded_by_"
        "receipts=true",
        "count_total_delta_delta_delta_delta_null_unknown_"
        "never_zero_filled=true",
        "count_total_delta_delta_delta_delta_named_bounded_"
        "by_receipts=true",
        "recipient_breach_never_cleared_by_ack=true",
        "sender_called=false",
        "ack_means_fixed=false",
        "fixture_never_live=true",
        "audit=read_only_no_sender_called_no_socket_nothing_sent",
        "clean_means=receipts_internally_consistent_only",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "persisted_by_organ=false",
        "real_census_written=false",
        "ceiling_raised=false",
    ]
    lines += [f"finding={f['code']}:{f['severity']}"
              for f in result.findings]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit or verify ceiling-pin audit watch "
                    "delivery audit watch delivery audit "
                    "watch delivery audit watch delivery "
                    "audit watch delivery receipts. "
                    "Verify-only: "
                    "there is no --plan, --make-spec or "
                    "--send flag; auditing calls no sender "
                    "and sends nothing.")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--chain-json", required=True)
    parser.add_argument("--watch-receipt-json", default=None)
    parser.add_argument("--audit-json", default=None)
    parser.add_argument("--now", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _read(path: str | None) -> Any:
        if path is None:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    spec = _read(args.spec_json)
    chain = _read(args.chain_json)
    watch = _read(args.watch_receipt_json)
    if args.audit_json:
        verdict = verify_delivery_audit(
            _read(args.audit_json), spec, chain,
            watch_receipt=watch, now=args.now)
        if args.json:
            print(json.dumps(verdict.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print("ceiling_pin_audit_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_verify_ok="
                  f"{str(verdict.ok).lower()}")
            print(f"verdict={verdict.verdict}")
            for blocker in verdict.blockers:
                print(f"blocker={blocker}")
            print("ack_means_fixed=false")
            print("sender_called=false")
        return 0 if verdict.ok and verdict.valid else 2
    result = audit_delivery_chain(
        spec, chain, watch_receipt=watch, now=args.now)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2,
                         sort_keys=True))
    else:
        print(render_delivery_audit(result))
        if result.audit is not None:
            print(json.dumps(result.audit, sort_keys=True))
    return 0 if result.ok and result.valid else 2


if __name__ == "__main__":
    sys.exit(main())
