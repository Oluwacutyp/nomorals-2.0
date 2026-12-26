"""Schema ceiling-pin delivery audit + audit-watch + verify
over PR #770 delivery receipts (stacked on PR #770).

PR #770 (head 08785a9c7135cde5c06e4780dd4ad3a4f66c5f36)
is the injected-sender delivery-of-audit-watch seam over
PR #747 audit-watch receipts; it deliberately deferred
audit of its own delivery. This successor is that audit,
plus the audit-watch observation layer over the audit it
mints, plus verify for both -- one read-only organ, no
sender ever called, nothing sent, receipt-only, caller
keeps every chain. Delivery of this audit-watch is owed
next; ack/watch/audit/delivery is never a fix.

Audit: sealed spec, payload, delivery/dedupe key,
recipient mask, receipt hash, chain linkage/sequence
recomputed (delivery-key mismatch critical); sent vs
plan-only recounted from state+proof (sent = sender
outcome/proof beyond encoded, plan-only = planned/
suppressed encoded with no ack ref; a plan-only receipt
carrying sender proof/ack ref is forged, critical);
duplicate delivery keys counted across distinct
delivery ids (same-delivery planned->acked sharing a
key is one delivery); present-or-null totals never
zero-filled (empty chain sent/plan-only totals null,
payload totals null while any payload counts unknown,
partial sums never presented as totals);
ack/nack/partial/retry/dead-letter completeness,
dedupe/cooldown, proof ordering encoded < handed_off <
received < acked distinct. Forged external-send /
fixed / gating / fixture-live claims critical;
external_send_claimed=false, fixed_claimed=false and
gating_authorized=false always, in honesty, renders,
CLI and result dicts. Fixture never live, ack/watch
never fixed, partial never acked.

PR #770 payload audited not merely carried: breach
re-derives (ack never clears it), payload counts
present-or-null bounded by receipts, every count-total
naming level including count_total_delta_delta_delta_
delta_delta_named bounded by receipts, and every
below-threshold delta including count_total_delta_
delta_delta_delta_delta_named_delta_named rides
int-or-null present-or-null-unknown -- null on
baseline/rung-down, never zero-filled; non-int/bool/
delta-beside-null flags count_total_delta_delta_delta_
delta_delta_delta_inconsistent and tallies the x6
naming level. Secret-shaped input refuses named,
never echoed.

Audit-watch: sealed watch spec (caps refuse named,
never clamp; zero thresholds -- ack_rate_floor=0 and
dead_letter_threshold=0 -- are valid and sealed by
spec hash, hand edits refuse), observe a hash-verified
audit into a watch receipt with closed events, snapshot
counts/totals carried closed, below-threshold deltas
int-or-null (null baseline or rung-down, never
zero-filled), rung-down named with carried snapshot
and null deltas, forged/fixture/ack/breach naming
never laundered. Verify re-derives audit and watch
exactly, refusing rehashed forgery. Unkeyed sha256
consistency, not authenticity. Census 1187 unchanged,
delegated ceiling None (never blind-pinned, exact pin
owed from CI artifact), baseline 16/171, ceilings
never raised; no tool registered by this module.
Filename abbreviates ceiling_pin_ to scp_ and three
audit_watch segments to aw (255-byte limit).

CLI audit/verify/observe only (no --send/--apply/
--write/--plan): --spec-json --chain-json
[--watch-receipt-json] [--audit-json] [--now], or
--watch-spec-json --observe-audit-json
[--previous-watch-json] [--verify-watch-json].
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

from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    COUNT_FIELDS as PAYLOAD_COUNT_FIELDS)
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery import (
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
    "AUDIT_WATCH_EVENTS",
    "WATCH_BLOCKERS",
    "WatchResult",
    "WatchVerdict",
    "make_audit_watch_spec",
    "verify_audit_watch_spec",
    "observe_delivery_audit",
    "verify_audit_watch",
    "import_audit_watch_receipt",
    "export_audit_watch_json",
    "render_audit_watch",
    "is_known_watch_blocker",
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
    "ceiling_pin_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_receipt")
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
    "count_total_delta_delta_delta_delta_delta_inconsistent",
    "count_total_delta_delta_delta_delta_delta_delta_"
    "inconsistent",
    "external_send_claim_forged",
    "fixed_claim_forged",
    "gating_claim_forged",
    "fixture_live_claim_forged",
    "delivery_key_mismatch",
    "duplicate_delivery_key_named",
    "plan_only_sender_claim_forged",
    "sent_plan_only_recount_mismatch",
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
    "external_send_claim_forged",
    "fixed_claim_forged",
    "gating_claim_forged",
    "fixture_live_claim_forged",
    "delivery_key_mismatch",
    "plan_only_sender_claim_forged",
})
_INFO_FINDINGS = frozenset({
    "duplicate_delivery_key_named",
    "chain_empty_named",
    "failed_retry_pending_named",
    "partial_retry_pending_named",
    "payload_counts_unknown_named",
})

AUDIT_FIELDS = frozenset({
    "version", "kind", "spec_sha256", "watch_receipt_sha256",
    "chain_head_receipt_sha256", "receipt_count", "counts",
    "finding_codes", "severity_counts", "verdict", "valid",
    "as_of", "totals", "honesty", "audit_sha256",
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
    "count_total_delta_delta_delta_delta_delta_named",
    "count_total_delta_delta_delta_delta_delta_delta_named",
    "sent_receipts", "plan_only_receipts",
    "duplicate_delivery_keys", "duplicate_dedupe_keys",
    "external_send_claim_forged_named",
    "fixed_claim_forged_named",
    "gating_claim_forged_named",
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
    "count_total_delta_delta_delta_delta_delta_null_"
        "unknown_never_zero_filled": True,
    "count_total_delta_delta_delta_delta_delta_named_"
        "bounded_by_receipts": True,
    "external_send_claimed": False,
    "fixed_claimed": False,
    "gating_authorized": False,
    "sent_vs_plan_only_recounted_from_receipts": True,
    "totals_present_or_null_never_zero_filled": True,
    "delivery_keys_rederived_mismatch_critical": True,
    "duplicate_delivery_keys_counted": True,
    "forged_external_fixed_gating_fixture_live_critical":
        True,
    "zero_thresholds_sealed_and_valid": True,
    "count_total_delta_delta_delta_delta_delta_delta_"
        "null_unknown_never_zero_filled": True,
    "count_total_delta_delta_delta_delta_delta_delta_"
        "named_bounded_by_receipts": True,
    "audit_watch": "read_only_observation_no_sender_called",
    "watch_means_fixed": False,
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
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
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
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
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
    allowlist = spec_body.get("recipient_allowlist_sha256")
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
                flag("delivery_key_mismatch", index)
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
            # PR #685 naming audited, not merely carried:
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
            # PR #770: breach flag re-derives from codes,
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
            # PR #770 below-threshold count deltas: int-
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
            # PR #770 count-total deltas audited the same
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
            # PR #770 count-total-delta delta audited, not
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
            # PR #770 count-total-delta-delta delta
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
            # PR #770 count-total-delta-delta-delta delta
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
            # PR #770 count-total-delta-delta-delta-delta
            # delta audited, not merely carried: its
            # below-threshold movement rides int-or-null,
            # null beside null counts, never zero-filled;
            # non-integer/bool/delta-beside-null flags by
            # name and tallies as the next naming level,
            # bounded by receipts in the counts check.
            # Ack never clears breach, partial never
            # acked, fixture never live, audit/watch
            # never fixed, no sender called.
            ctdddd_delta = payload.get(
                "count_total_delta_delta_delta_delta_"
                "named_delta_named")
            if ctdddd_delta is not None and (
                    not isinstance(ctdddd_delta, int)
                    or isinstance(ctdddd_delta, bool)):
                flag("count_total_delta_delta_delta_"
                     "delta_delta_inconsistent", index)
            elif _pc is None and ctdddd_delta is not None:
                flag("count_total_delta_delta_delta_"
                     "delta_delta_inconsistent", index)
            elif ctdddd_delta is not None:
                counts["count_total_delta_delta_delta_"
                       "delta_delta_named"] += 1
            # PR #770 count-total-delta x5 delta audited,
            # not merely carried: int-or-null, null beside
            # null counts, never zero-filled; non-int/bool/
            # delta-beside-null flags and tallies x6 naming,
            # bounded by receipts. Ack never clears breach,
            # partial never acked, fixture never live,
            # audit/watch never fixed, no sender called.
            ctddddd_delta = payload.get(
                "count_total_delta_delta_delta_delta_"
                "delta_named_delta_named")
            if ctddddd_delta is not None and (
                    not isinstance(ctddddd_delta, int)
                    or isinstance(ctddddd_delta, bool)):
                flag("count_total_delta_delta_delta_"
                     "delta_delta_delta_inconsistent", index)
            elif _pc is None and ctddddd_delta is not None:
                flag("count_total_delta_delta_delta_"
                     "delta_delta_delta_inconsistent", index)
            elif ctddddd_delta is not None:
                counts["count_total_delta_delta_delta_"
                       "delta_delta_delta_named"] += 1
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
                # PR #770 count totals re-derived: a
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
                        > pcounts["receipts"]) or (
                        pcounts[
                            "count_total_delta_delta_delta_"
                            "delta_named"]
                        > pcounts["receipts"]) or (
                        pcounts[
                            "count_total_delta_delta_delta_"
                            "delta_delta_named"]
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
        # Sent vs plan-only recount from state+proof, never
        # trusted from a claimed verdict: sent means a
        # sender outcome/proof beyond encoded; plan-only
        # means planned/suppressed, encoded, no ack ref.
        # A plan-only receipt carrying sender proof/ack
        # ref is a forged sender claim, critical.
        _sent = state in ("acked", "partial", "failed",
                          "dead_letter") or proof in (
                              "handed_off", "received",
                              "acked")
        _plan_only = state in ("planned", "suppressed") \
            and proof == "encoded" \
            and body.get("ack_ref_sha256") is None
        if _sent:
            counts["sent_receipts"] += 1
        if _plan_only:
            counts["plan_only_receipts"] += 1
        if state in ("planned", "suppressed") and (
                proof != "encoded"
                or body.get("ack_ref_sha256") is not None):
            flag("plan_only_sender_claim_forged", index)
        # Forged honesty claims are critical, re-derived
        # from the receipt itself: external send, fixed,
        # gating and fixture-live may never be claimed.
        _hon = body.get("honesty")
        _hon = _hon if isinstance(_hon, dict) else {}
        if _hon.get("external_send_claimed") is not False \
                or body.get("external_send_claimed") \
                not in (None, False):
            counts["external_send_claim_forged_named"] += 1
            flag("external_send_claim_forged", index)
        if _hon.get("fixed_claimed") is not False \
                or body.get("fixed_claimed") \
                not in (None, False):
            counts["fixed_claim_forged_named"] += 1
            flag("fixed_claim_forged", index)
        if _hon.get("gating_authorized") \
                not in (None, False) \
                or body.get("gating_authorized") \
                not in (None, False):
            counts["gating_claim_forged_named"] += 1
            flag("gating_claim_forged", index)
        if body.get("mode") == "fixture" and (
                body.get("live") is not False
                or _hon.get("fixture_never_live")
                is not True):
            flag("fixture_live_claim_forged", index)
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
    # Duplicate delivery keys counted: one dedupe key
    # spanning distinct delivery ids is counted (extra
    # deliveries), named info; duplicate acked remains
    # critical above. Same-delivery planned->acked rows
    # sharing a key are one delivery, not a duplicate.
    _key_deliveries: dict[str, set[str]] = {}
    _key_rows: dict[str, int] = {}
    for _b in bodies:
        if isinstance(_b, dict) and isinstance(
                _b.get("dedupe_key"), str):
            _key_rows[_b["dedupe_key"]] = \
                _key_rows.get(_b["dedupe_key"], 0) + 1
            if isinstance(_b.get("delivery_id"), str):
                _key_deliveries.setdefault(
                    _b["dedupe_key"], set()).add(
                        _b["delivery_id"])
    counts["duplicate_delivery_keys"] = sum(
        len(v) - 1 for v in _key_deliveries.values()
        if len(v) > 1)
    counts["duplicate_dedupe_keys"] = sum(
        n - 1 for n in _key_rows.values() if n > 1)
    if counts["duplicate_delivery_keys"]:
        flag("duplicate_delivery_key_named")
    if counts["sent_receipts"] + \
            counts["plan_only_receipts"] > len(bodies):
        flag("sent_plan_only_recount_mismatch")
    # Present-or-null totals, never zero-filled: an empty
    # chain has unknown (null) sent/plan-only totals, and
    # payload totals are null while any payload counts
    # are unknown -- a partial sum is never presented
    # as a total, and absence is never manufactured 0.
    _payload_known = bool(bodies) and not counts[
        "payload_counts_unknown"]
    totals = {
        "sent_total": counts["sent_receipts"]
            if bodies else None,
        "plan_only_total": counts["plan_only_receipts"]
            if bodies else None,
        "duplicate_delivery_keys_total":
            counts["duplicate_delivery_keys"]
            if bodies else None,
        "payload_counts_present_total":
            counts["payload_counts_present_total"]
            if _payload_known else None,
        "payload_counts_unknown_total":
            counts["payload_counts_unknown_total"]
            if _payload_known else None,
        "recipient_breach_count_total":
            counts["recipient_breach_count_total"]
            if _payload_known else None,
    }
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
        "as_of": as_of, "totals": totals,
        "honesty": dict(HONESTY),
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
        "count_total_delta_delta_delta_delta_delta_named="
        f"{counts.get('count_total_delta_delta_delta_delta_delta_named')}",
        "count_total_delta_delta_delta_delta_delta_delta_named="
        f"{counts.get('count_total_delta_delta_delta_delta_delta_delta_named')}",
        f"sent_receipts={counts.get('sent_receipts')}",
        f"plan_only_receipts={counts.get('plan_only_receipts')}",
        "duplicate_delivery_keys="
        f"{counts.get('duplicate_delivery_keys')}",
        "sent_total="
        f"{(audit.get('totals') or {}).get('sent_total')}",
        "plan_only_total="
        f"{(audit.get('totals') or {}).get('plan_only_total')}",
        "totals_present_or_null_never_zero_filled=true",
        "external_send_claimed=false",
        "fixed_claimed=false",
        "gating_authorized=false",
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
        "count_total_delta_delta_delta_delta_delta_null_"
        "unknown_never_zero_filled=true",
        "count_total_delta_delta_delta_delta_delta_named_"
        "bounded_by_receipts=true",
        "audit_watch=read_only_observation_no_sender_called",
        "watch_means_fixed=false",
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


# ---- Audit-watch layer over the audit receipts above ----
# Read-only observation: no sender, no socket, nothing
# sent. A watch receipt notices movement; it never fixes
# the underlying delivery, and ack/watch/audit != fixed.

WATCH_SPEC_KIND = (
    "ceiling_pin_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_spec")
WATCH_KIND = (
    "ceiling_pin_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_receipt")
_WATCH_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "verdict_transition",
    "new_finding", "finding_resolved",
    "dead_letter_growth", "ack_rate_below_floor",
    "fixture_as_live_named", "ack_claimed_fixed_named",
    "recipient_breach_named", "audit_recovered",
    "audit_rung_down",
    "count_total_delta_delta_delta_delta_delta_delta_movement",
)
_EVENT_SEVERITY = {
    "baseline": "info", "no_change": "info",
    "finding_resolved": "info", "audit_recovered": "info",
    "verdict_transition": "warning",
    "new_finding": "warning",
    "dead_letter_growth": "warning",
    "ack_rate_below_floor": "warning",
    "recipient_breach_named": "warning",
    "count_total_delta_delta_delta_delta_delta_delta_"
    "movement": "info",
    "fixture_as_live_named": "critical",
    "ack_claimed_fixed_named": "critical",
    "audit_rung_down": "critical",
}
WATCH_SPEC_FIELDS = frozenset({
    "version", "kind", "watch_id", "ack_rate_floor",
    "dead_letter_threshold", "honesty", "spec_sha256"})
WATCH_FIELDS = frozenset({
    "version", "kind", "watch_id", "spec_sha256",
    "sequence", "prev_receipt_sha256", "observed_at",
    "outcome", "rung_down", "events", "snapshot",
    "carried_snapshot", "below_threshold", "blockers",
    "honesty", "receipt_sha256"})
_SNAPSHOT_FIELDS = frozenset({
    "audit_sha256", "verdict", "valid", "finding_codes",
    "counts", "dead_letters", "ack_rate",
    "fixture_as_live_named", "ack_claimed_fixed_named",
    "recipient_breach_named", "totals",
    "forged_claim_named"})
_DELTA_SOURCES = {
    "receipt_count_delta_named": "receipts",
    "recipient_breach_delta_named":
        "recipient_breach_named",
    "partial_retry_pending_delta_named":
        "partial_retry_pending",
    "payload_counts_present_delta_named":
        "payload_counts_present",
    "payload_counts_unknown_delta_named":
        "payload_counts_unknown",
    "recipient_breach_count_total_delta_named":
        "recipient_breach_count_total",
    "payload_counts_present_total_delta_named":
        "payload_counts_present_total",
    "payload_counts_unknown_total_delta_named":
        "payload_counts_unknown_total",
    "count_delta_named_delta_named": "count_delta_named",
    "count_total_delta_named_delta_named":
        "count_total_delta_named",
    "count_total_delta_delta_named_delta_named":
        "count_total_delta_delta_named",
    "count_total_delta_delta_delta_named_delta_named":
        "count_total_delta_delta_delta_named",
    "count_total_delta_delta_delta_delta_named_"
    "delta_named":
        "count_total_delta_delta_delta_delta_named",
    "count_total_delta_delta_delta_delta_delta_named_"
    "delta_named":
        "count_total_delta_delta_delta_delta_delta_named",
    "count_total_delta_delta_delta_delta_delta_delta_"
    "named_delta_named":
        "count_total_delta_delta_delta_delta_delta_"
        "delta_named",
    "sent_delta_named": "sent_receipts",
    "plan_only_delta_named": "plan_only_receipts",
    "duplicate_delivery_keys_delta_named":
        "duplicate_delivery_keys",
}
WATCH_BLOCKERS = frozenset({
    "secret_like_input_refused", "watch_spec_missing",
    "watch_spec_not_a_dict", "watch_spec_version_unknown",
    "watch_spec_kind_unknown", "watch_spec_hash_mismatch",
    "watch_id_malformed", "ack_rate_floor_invalid",
    "dead_letter_threshold_invalid",
    "watch_spec_honesty_mismatch",
    "watch_spec_not_canonical_json", "now_invalid",
    "previous_watch_invalid", "previous_watch_mismatch",
    "watch_missing", "watch_not_a_dict",
    "watch_version_unknown", "watch_kind_unknown",
    "watch_hash_mismatch", "watch_rederive_mismatch",
    "watch_honesty_mismatch", "import_not_json",
    "import_duplicate_json_keys", "import_not_an_object",
})
_WATCH_PREFIXES = ("watch_unknown_field:",
                   "watch_missing_field:",
                   "watch_spec_unknown_field:",
                   "watch_spec_missing_field:")


def is_known_watch_blocker(blocker: Any) -> bool:
    return isinstance(blocker, str) and bool(blocker) and (
        blocker in WATCH_BLOCKERS or any(
            blocker.startswith(p) for p in _WATCH_PREFIXES))


@dataclass(frozen=True)
class WatchResult:
    ok: bool
    blockers: tuple[str, ...]
    outcome: str | None
    receipt: dict[str, Any] | None
    spec: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok,
                "blockers": list(self.blockers),
                "outcome": self.outcome,
                "receipt": copy.deepcopy(self.receipt),
                "spec": copy.deepcopy(self.spec),
                "sender_called": False,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class WatchVerdict:
    ok: bool
    blockers: tuple[str, ...]
    outcome: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok,
                "blockers": list(self.blockers),
                "outcome": self.outcome,
                "sender_called": False,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


def make_audit_watch_spec(watch_id: Any,
                          ack_rate_floor: Any = None,
                          dead_letter_threshold: Any = 0
                          ) -> WatchResult:
    """Sealed watch spec; caps refuse named, never clamp."""
    if _secret_shaped(watch_id):
        return WatchResult(False,
                           ("secret_like_input_refused",),
                           None, None)
    blockers: list[str] = []
    if not (isinstance(watch_id, str)
            and _WATCH_ID.match(watch_id)):
        blockers.append("watch_id_malformed")
    if ack_rate_floor is not None and not (
            isinstance(ack_rate_floor, (int, float))
            and not isinstance(ack_rate_floor, bool)
            and 0 <= ack_rate_floor <= 1):
        blockers.append("ack_rate_floor_invalid")
    if not (_is_count(dead_letter_threshold)
            and dead_letter_threshold <= 500):
        blockers.append("dead_letter_threshold_invalid")
    if blockers:
        return WatchResult(False, tuple(blockers), None, None)
    spec = {"version": 1, "kind": WATCH_SPEC_KIND,
            "watch_id": watch_id,
            "ack_rate_floor": ack_rate_floor,
            "dead_letter_threshold": dead_letter_threshold,
            "honesty": dict(HONESTY)}
    spec["spec_sha256"] = _canonical_sha(spec)
    return WatchResult(True, (), None, None, spec)


def verify_audit_watch_spec(spec: Any) -> tuple[str, ...]:
    if spec is None:
        return ("watch_spec_missing",)
    if _secret_shaped(spec):
        return ("secret_like_input_refused",)
    body = _as_body(spec)
    if body is None:
        return ("watch_spec_not_a_dict",)
    blockers: list[str] = []
    for f in sorted(set(body) - WATCH_SPEC_FIELDS):
        blockers.append(f"watch_spec_unknown_field:{f}")
    for f in sorted(WATCH_SPEC_FIELDS - set(body)):
        blockers.append(f"watch_spec_missing_field:{f}")
    if body.get("version") != 1:
        blockers.append("watch_spec_version_unknown")
    if body.get("kind") != WATCH_SPEC_KIND:
        blockers.append("watch_spec_kind_unknown")
    if not (isinstance(body.get("watch_id"), str)
            and _WATCH_ID.match(body["watch_id"])):
        blockers.append("watch_id_malformed")
    floor = body.get("ack_rate_floor")
    if floor is not None and not (
            isinstance(floor, (int, float))
            and not isinstance(floor, bool)
            and 0 <= floor <= 1):
        blockers.append("ack_rate_floor_invalid")
    if not (_is_count(body.get("dead_letter_threshold"))
            and body["dead_letter_threshold"] <= 500):
        blockers.append("dead_letter_threshold_invalid")
    if body.get("honesty") != HONESTY:
        blockers.append("watch_spec_honesty_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "spec_sha256"}
    if _canonical_sha(unsigned) is None:
        blockers.append("watch_spec_not_canonical_json")
    elif body.get("spec_sha256") != _canonical_sha(unsigned):
        blockers.append("watch_spec_hash_mismatch")
    return tuple(dict.fromkeys(blockers))


def _snapshot(audit: Any) -> dict[str, Any] | None:
    body = _as_body(audit)
    if body is None or _audit_shape_blockers(body):
        return None
    counts = body.get("counts")
    codes = body.get("finding_codes")
    if not isinstance(counts, dict) \
            or set(counts) != set(COUNT_FIELDS) \
            or not all(_is_count(counts[k])
                       for k in COUNT_FIELDS) \
            or not isinstance(codes, list) \
            or not all(c in _FINDING_SET for c in codes) \
            or body.get("verdict") not in (
                "clean", "attention", "invalid") \
            or not isinstance(body.get("valid"), bool):
        return None
    # Bounded naming, re-derived: no naming level may
    # exceed the receipts tallied (resealed inflation
    # rung-downs the watch, never laundered clean).
    for name in COUNT_FIELDS:
        if name.endswith("_named") and counts[name] > \
                counts["receipts"]:
            return None
    totals = body.get("totals")
    if not isinstance(totals, dict) or set(totals) != {
            "sent_total", "plan_only_total",
            "duplicate_delivery_keys_total",
            "payload_counts_present_total",
            "payload_counts_unknown_total",
            "recipient_breach_count_total"} or not all(
                v is None or _is_count(v)
                for v in totals.values()):
        return None
    ack_rate = (round(counts["acked"]
                      / counts["deliveries"], 6)
                if counts["deliveries"]
                and not counts["fixture_receipts"]
                else None)
    return {
        "audit_sha256": body["audit_sha256"],
        "verdict": body["verdict"], "valid": body["valid"],
        "finding_codes": list(codes),
        "counts": dict(counts),
        "dead_letters": counts["dead_letter"],
        "ack_rate": ack_rate,
        "fixture_as_live_named":
            "fixture_as_live" in codes,
        "ack_claimed_fixed_named":
            "ack_as_fixed" in codes,
        "recipient_breach_named":
            counts["recipient_breach_named"] > 0
            or "recipient_breach_named" in codes,
        "totals": dict(totals),
        "forged_claim_named": bool({
            "external_send_claim_forged",
            "fixed_claim_forged", "gating_claim_forged",
            "fixture_live_claim_forged",
            "fixture_as_live", "ack_as_fixed"} & set(codes)),
    }


def _watch_shape_blockers(body: dict[str, Any]
                          ) -> list[str]:
    blockers: list[str] = []
    for f in sorted(set(body) - WATCH_FIELDS):
        blockers.append(f"watch_unknown_field:{f}")
    for f in sorted(WATCH_FIELDS - set(body)):
        blockers.append(f"watch_missing_field:{f}")
    if body.get("version") != 1:
        blockers.append("watch_version_unknown")
    if body.get("kind") != WATCH_KIND:
        blockers.append("watch_kind_unknown")
    if body.get("honesty") != HONESTY:
        blockers.append("watch_honesty_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append("watch_hash_mismatch")
    return blockers


def observe_delivery_audit(spec: Any, audit: Any,
                           previous_receipt: Any = None,
                           observed_at: Any = None
                           ) -> WatchResult:
    """Observe one audit receipt; mint a watch receipt.

    Invalid audit shape is a rung-down receipt (carried
    snapshot, null deltas, alert), never a manufactured
    clean poll. Spec/clock/previous/secret refuse named.
    """
    if _secret_shaped(spec) or _secret_shaped(audit) \
            or _secret_shaped(previous_receipt):
        return WatchResult(False,
                           ("secret_like_input_refused",),
                           None, None)
    spec_blockers = verify_audit_watch_spec(spec)
    if spec_blockers:
        return WatchResult(False, spec_blockers, None, None)
    if not _is_count(observed_at):
        return WatchResult(False, ("now_invalid",), None, None)
    spec_body = _as_body(spec)
    previous = None
    if previous_receipt is not None:
        previous = _as_body(previous_receipt)
        if previous is None or _watch_shape_blockers(previous):
            return WatchResult(
                False, ("previous_watch_invalid",), None, None)
        if previous.get("watch_id") != spec_body["watch_id"] \
                or previous.get("spec_sha256") != \
                spec_body["spec_sha256"] \
                or not _is_count(previous.get("sequence"), 1) \
                or observed_at < previous.get(
                    "observed_at", 0):
            return WatchResult(
                False, ("previous_watch_mismatch",), None, None)
    prev_snapshot = None
    if previous is not None:
        prev_snapshot = previous.get("snapshot") or \
            previous.get("carried_snapshot")
        if prev_snapshot is not None and (
                not isinstance(prev_snapshot, dict)
                or set(prev_snapshot) != _SNAPSHOT_FIELDS):
            return WatchResult(
                False, ("previous_watch_invalid",), None, None)
    snapshot = _snapshot(audit)
    rung_down = snapshot is None
    events: list[dict[str, Any]] = []

    def event(name: str) -> None:
        entry = {"event": name,
                 "severity": _EVENT_SEVERITY[name],
                 "alert": _EVENT_SEVERITY[name] != "info"}
        if entry not in events:
            events.append(entry)

    below: dict[str, Any] = {
        "verdict_transition_named": None,
        "chain_head_changed_named": None}
    for delta in _DELTA_SOURCES:
        below[delta] = None
    if rung_down:
        event("audit_rung_down")
    elif previous is None or prev_snapshot is None:
        event("baseline")
        if snapshot["fixture_as_live_named"]:
            event("fixture_as_live_named")
        if snapshot["ack_claimed_fixed_named"]:
            event("ack_claimed_fixed_named")
        if snapshot["recipient_breach_named"]:
            event("recipient_breach_named")
    else:
        prev_counts = prev_snapshot["counts"]
        cur_counts = snapshot["counts"]
        for delta, source in _DELTA_SOURCES.items():
            below[delta] = cur_counts[source] - \
                prev_counts[source]
        below["verdict_transition_named"] = (
            snapshot["verdict"] != prev_snapshot["verdict"])
        below["chain_head_changed_named"] = (
            snapshot["audit_sha256"]
            != prev_snapshot["audit_sha256"])
        if previous.get("rung_down"):
            event("audit_recovered")
        if below["verdict_transition_named"]:
            event("verdict_transition")
        new_codes = set(snapshot["finding_codes"]) - \
            set(prev_snapshot["finding_codes"])
        gone_codes = set(prev_snapshot["finding_codes"]) - \
            set(snapshot["finding_codes"])
        if new_codes:
            event("new_finding")
        if gone_codes:
            event("finding_resolved")
        if snapshot["dead_letters"] > \
                prev_snapshot["dead_letters"] \
                and snapshot["dead_letters"] > \
                spec_body["dead_letter_threshold"]:
            event("dead_letter_growth")
        floor = spec_body["ack_rate_floor"]
        if floor is not None and snapshot["ack_rate"] \
                is not None and snapshot["ack_rate"] < floor:
            event("ack_rate_below_floor")
        if snapshot["fixture_as_live_named"]:
            event("fixture_as_live_named")
        if snapshot["ack_claimed_fixed_named"]:
            event("ack_claimed_fixed_named")
        if snapshot["recipient_breach_named"]:
            event("recipient_breach_named")
        if below["count_total_delta_delta_delta_delta_"
                 "delta_delta_named_delta_named"]:
            event("count_total_delta_delta_delta_delta_"
                  "delta_delta_movement")
        if not events:
            event("no_change")
    outcome = "alert" if any(e["alert"] for e in events) \
        else "ok"
    receipt = {
        "version": 1, "kind": WATCH_KIND,
        "watch_id": spec_body["watch_id"],
        "spec_sha256": spec_body["spec_sha256"],
        "sequence": (previous["sequence"] + 1
                     if previous else 1),
        "prev_receipt_sha256":
            previous["receipt_sha256"] if previous else None,
        "observed_at": observed_at, "outcome": outcome,
        "rung_down": rung_down, "events": events,
        "snapshot": snapshot,
        "carried_snapshot": prev_snapshot if rung_down
        else None,
        "below_threshold": below,
        "blockers": ["audit_rung_down_named"]
        if rung_down else [],
        "honesty": dict(HONESTY),
    }
    receipt["receipt_sha256"] = _canonical_sha(receipt)
    return WatchResult(True, (), outcome, receipt)


def verify_audit_watch(receipt: Any, spec: Any, audit: Any,
                       previous_receipt: Any = None
                       ) -> WatchVerdict:
    """Exact re-derivation; rehashed forgery refuses."""
    if _secret_shaped(receipt) or _secret_shaped(spec) \
            or _secret_shaped(audit) \
            or _secret_shaped(previous_receipt):
        return WatchVerdict(
            False, ("secret_like_input_refused",), None)
    if receipt is None:
        return WatchVerdict(False, ("watch_missing",), None)
    body = _as_body(receipt)
    if body is None:
        return WatchVerdict(
            False, ("watch_not_a_dict",), None)
    blockers = _watch_shape_blockers(body)
    derived = observe_delivery_audit(
        spec, audit, previous_receipt=previous_receipt,
        observed_at=body.get("observed_at"))
    if not derived.ok:
        blockers.extend(derived.blockers)
    elif derived.receipt != body:
        blockers.append("watch_rederive_mismatch")
    blockers = list(dict.fromkeys(blockers))
    return WatchVerdict(
        not blockers, tuple(blockers),
        body.get("outcome") if isinstance(
            body.get("outcome"), str) else None)


def export_audit_watch_json(receipt: Any) -> str | None:
    body = _as_body(receipt)
    if body is None or _secret_shaped(body) \
            or _watch_shape_blockers(body):
        return None
    return json.dumps(body, sort_keys=True,
                      separators=(",", ":"))


def import_audit_watch_receipt(payload: Any) -> WatchResult:
    if _secret_shaped(payload):
        return WatchResult(
            False, ("secret_like_input_refused",), None, None)
    parsed, blockers = _import_json(payload)
    if parsed is None:
        return WatchResult(False, blockers, None, None)
    body = _as_body(parsed)
    if body is None:
        return WatchResult(
            False, ("import_not_an_object",), None, None)
    if _secret_shaped(body):
        return WatchResult(
            False, ("secret_like_input_refused",), None, None)
    shape = _watch_shape_blockers(body)
    if shape:
        return WatchResult(False, tuple(shape), None, None)
    return WatchResult(True, (), body.get("outcome"), body)


def render_audit_watch(result: WatchResult) -> str:
    receipt = result.receipt or {}
    below = receipt.get("below_threshold") or {}
    lines = [
        f"audit_watch_outcome={result.outcome}",
        f"rung_down={str(receipt.get('rung_down')).lower()}",
        "count_total_delta_delta_delta_delta_delta_"
        "delta_named_delta_named="
        f"{below.get('count_total_delta_delta_delta_delta_delta_delta_named_delta_named')}",
        f"sent_delta_named={below.get('sent_delta_named')}",
        "plan_only_delta_named="
        f"{below.get('plan_only_delta_named')}",
        "external_send_claimed=false",
        "fixed_claimed=false",
        "gating_authorized=false",
        "deltas_int_or_null_never_zero_filled=true",
        "sender_called=false",
        "ack_means_fixed=false",
        "watch_means_fixed=false",
        "fixture_never_live=true",
        "hash_honesty="
        "unkeyed_sha256_consistency_not_authenticity",
        "persisted_by_organ=false",
        "ceiling_raised=false",
    ]
    lines += [f"event={e['event']}:{e['severity']}"
              for e in receipt.get("events", [])]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)




def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Delivery audit + audit-watch + verify "
                    "over PR #770 receipts. Audit/observe/"
                    "verify only: no --send, --apply, "
                    "--write or --plan flag; no sender is "
                    "called and nothing is sent.")
    parser.add_argument("--spec-json", default=None)
    parser.add_argument("--chain-json", default=None)
    parser.add_argument("--watch-receipt-json", default=None)
    parser.add_argument("--audit-json", default=None)
    parser.add_argument("--watch-spec-json", default=None)
    parser.add_argument("--observe-audit-json", default=None)
    parser.add_argument("--previous-watch-json", default=None)
    parser.add_argument("--verify-watch-json", default=None)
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

    if args.watch_spec_json or args.observe_audit_json \
            or args.verify_watch_json:
        wspec = _read(args.watch_spec_json)
        audit = _read(args.observe_audit_json)
        previous = _read(args.previous_watch_json)
        if args.verify_watch_json:
            verdict = verify_audit_watch(
                _read(args.verify_watch_json), wspec, audit,
                previous_receipt=previous)
            if args.json:
                print(json.dumps(verdict.as_dict(),
                                 indent=2, sort_keys=True))
            else:
                print("audit_watch_verify_ok="
                      f"{str(verdict.ok).lower()}")
                print(f"outcome={verdict.outcome}")
                for blocker in verdict.blockers:
                    print(f"blocker={blocker}")
                print("sender_called=false")
                print("ack_means_fixed=false")
                print("watch_means_fixed=false")
            return 0 if verdict.ok else 2
        result = observe_delivery_audit(
            wspec, audit, previous_receipt=previous,
            observed_at=args.now)
        if args.json:
            print(json.dumps(result.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print(render_audit_watch(result))
            if result.receipt is not None:
                print(json.dumps(result.receipt,
                                 sort_keys=True))
        return 0 if result.ok else 2
    if not args.spec_json or not args.chain_json:
        parser.error("--spec-json and --chain-json are "
                     "required for audit/verify")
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
            print("delivery_audit_verify_ok="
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
