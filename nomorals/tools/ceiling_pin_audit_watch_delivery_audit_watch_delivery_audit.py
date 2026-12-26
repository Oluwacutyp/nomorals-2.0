"""Ceiling-pin audit watch delivery audit watch delivery audit.

PR #180 is the delivery seam for the PR #170 audit watch: an
injected sender, strict authorization, masked/hashed recipient
refs with a spec-bound recipient-hash allowlist, dedupe /
cooldown suppression, and hash-chained planned / attempted /
acked / failed / dead-letter / suppressed receipts. This
successor audits that caller-owned delivery chain and sends
nothing: there is no sender parameter, no transport, no plan
or attempt path, and the CLI is verify-only.

The audit recomputes, rather than trusting, every binding the
seam issued:

* **hash recomputation** — the sealed spec hash, every receipt
  hash, every payload digest, every dedupe key, every delivery
  id, and every masked recipient (``sha256:<8>…<4>`` of the
  recipient hash) are re-derived; chain linkage (sequence,
  predecessor digest, monotonic caller-supplied clock) is
  re-walked receipt by receipt, and a recipient outside a
  non-empty spec allowlist is critical;
* **ack / nack / partial / retry / dead-letter completeness**
  — an attempted receipt with no outcome, a planned receipt
  never attempted, a failed receipt whose retry is pending or
  overdue at the caller-supplied as-of instant, a dead letter
  left unresolved, and a payload delivered to some
  channel/recipient pairs but not others (partial) are each
  named from a closed finding vocabulary with fixed
  severities, never rounded up to delivered;
* **dedupe / cooldown** — a second live plan for an acked
  dedupe key, a repeat plan inside the spec cooldown, a
  suppression with no prior delivery to suppress against, a
  suppression disposition that does not match the prior
  state, and a live delivery suppressed by a fixture ack are
  all named;
* **fixture-as-live is critical** — a fixture receipt claiming
  ``live``, received proof, or a live ack disposition, and a
  live receipt labelled fixture, are critical findings; an
  honest fixture delivery is named info and is never counted
  as live delivery. A payload naming an underlying
  fixture-as-live finding is named info and counted, so
  acking that alert cannot launder it into a clean underlying
  state;
* **secret refusal, no echo** — secret-shaped strings anywhere
  in the spec, chain, watch receipt, or supplied audit
  receipt refuse the whole audit by path only; the value never
  appears in a finding, digest, receipt, render, or blocker;
* **ack is not fixed** — ``ack_means_fixed`` other than
  ``false``, or an underlying outcome that drifted from the
  payload outcome, is critical;
* **hash receipt + verify** — the audit mints a hash-bound
  receipt (spec digest, audited receipt digests, chain head,
  finding codes, severity counts, completeness counts,
  verdict) and ``verify_delivery_audit_receipt`` recomputes
  that hash and, when the chain rides along, re-audits and
  compares the binding field by field.

Honesty bounds, named in every audit receipt: digests are
*unkeyed* sha256 (consistency, not authenticity), the clock
and as-of instant are caller-supplied, sender claims recorded
in the chain (ack, proof) are audited as claims, not proven
receipt by any far side, state is caller-owned, nothing is
persisted by the organ, the census is never written (census
1187 unchanged, ceiling None, baseline 16/171), and no
ceiling is ever raised. Even a clean verdict proves only that
the chain is internally consistent and complete under the
sealed spec — not that anything was received, and never that
the underlying audit-watch outcome is fixed.

CLI (verify only — there is no --send, --plan, --apply,
--write, or --out flag to pass)::

    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit \\
        --spec-json spec.json --chain-json chain.json \\
        [--watch-receipt-json watch.json] [--as-of 1767225600]
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit \\
        --spec-json spec.json --chain-json chain.json \\
        --audit-receipt-json audit.json

Exit 0 on a valid (clean or info-only) audit, exit 2 on a
major/critical verdict or a named refusal, with the closed
finding codes either way.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery import (
    CHANNELS,
    ERROR_KINDS,
    MODES,
    PROOF_LEVELS,
    RECEIPT_FIELDS,
    STATES,
    verify_delivery_chain,
    verify_delivery_spec,
    watch_digest_payload,
)

__all__ = [
    "AUDIT_FINDINGS",
    "AUDIT_RECEIPT_FIELDS",
    "AuditResult",
    "AuditVerdict",
    "audit_delivery_chain",
    "finding_severity",
    "is_known_audit_finding",
    "render_audit_result",
    "verify_delivery_audit_receipt",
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
    "delivery_audit_receipt")
MAX_AUDIT_RECEIPTS = 500

#: Closed finding vocabulary. Every code the audit can emit is
#: listed here with a fixed severity; a finding outside this
#: tuple is a bug, and the tests pin the vocabulary shut.
AUDIT_FINDINGS = (
    "chain_empty",
    "chain_not_a_list",
    "chain_too_large",
    "receipt_entry_not_object",
    "spec_invalid",
    "spec_hash_mismatch",
    "receipt_unknown_field",
    "receipt_missing_field",
    "receipt_hash_mismatch",
    "duplicate_receipt_hash",
    "chain_sequence_broken",
    "chain_broken_linkage",
    "chain_spec_mismatch",
    "chain_clock_regression",
    "receipt_in_future",
    "channel_outside_allowlist",
    "recipient_not_allowlisted",
    "recipient_masked_mismatch",
    "underlying_fixture_as_live_named",
    "payload_invalid",
    "payload_hash_mismatch",
    "payload_watch_mismatch",
    "watch_receipt_invalid",
    "dedupe_key_mismatch",
    "delivery_id_mismatch",
    "delivery_identity_drift",
    "transition_invalid",
    "terminal_state_reopened",
    "disposition_state_mismatch",
    "proof_level_unknown",
    "proof_regression",
    "received_without_ack",
    "acked_without_ack_ref",
    "ack_ref_on_non_acked",
    "error_kind_unknown",
    "error_on_non_failure",
    "retry_fields_on_non_failure",
    "attempt_invalid",
    "attempt_replay",
    "attempt_sequence_gap",
    "retry_time_mismatch",
    "retry_early_attempt",
    "retry_pending_named",
    "retry_overdue_unattempted",
    "dead_letter_unresolved",
    "dead_letter_disposition_mismatch",
    "planned_unattempted",
    "attempt_in_flight_unresolved",
    "partial_delivery_unresolved",
    "duplicate_acked_redelivery",
    "cooldown_violation",
    "suppressed_without_prior",
    "suppressed_disposition_mismatch",
    "suppressed_named",
    "fixture_suppressed_live",
    "fixture_as_live",
    "fixture_delivery_named",
    "ack_claimed_fixed",
    "underlying_outcome_drift",
    "honesty_mismatch",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
    "chain_verify_blocker",
)
_FINDING_SET = frozenset(AUDIT_FINDINGS)
_CRITICAL = frozenset({
    "spec_hash_mismatch",
    "receipt_hash_mismatch",
    "chain_broken_linkage",
    "chain_spec_mismatch",
    "payload_hash_mismatch",
    "payload_watch_mismatch",
    "dedupe_key_mismatch",
    "delivery_id_mismatch",
    "received_without_ack",
    "duplicate_acked_redelivery",
    "fixture_suppressed_live",
    "fixture_as_live",
    "ack_claimed_fixed",
    "underlying_outcome_drift",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
    "recipient_not_allowlisted",
})
_INFO = frozenset({
    "acked_without_ack_ref",
    "retry_pending_named",
    "suppressed_named",
    "fixture_delivery_named",
    "underlying_fixture_as_live_named",
})

AUDIT_RECEIPT_FIELDS = frozenset({
    "version", "kind", "spec_sha256", "watch_receipt_sha256",
    "audited_receipt_sha256s", "chain_head_sha256",
    "finding_codes", "severity_counts", "counts", "valid",
    "verdict", "as_of", "honesty", "receipt_sha256",
})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "audit": "read_only_no_sender_no_plan_no_attempt",
    "recipient_ref": "sha256_and_masked_only_raw_never_echoed",
    "built_in_send": False,
    "ack_means_fixed": False,
    "fixture_never_live": True,
    "sender_claims": "audited_as_claims_not_proven",
    "clock": "caller_supplied_as_of_not_proven",
    "state": "caller_owned_delivery_chain",
    "persisted_by_organ": False,
    "census_written": False,
    "ceiling_raised": False,
}

_DISPOSITION_STATES = {
    "planned": {"planned"},
    "suppressed_duplicate_acked": {"suppressed"},
    "suppressed_cooldown": {"suppressed"},
    "attempt_in_flight": {"attempted"},
    "acked_not_fixed": {"acked"},
    "fixture_acked_never_live": {"acked"},
    "failed_retry_scheduled": {"failed"},
    "dead_letter_exhausted": {"dead_letter"},
    "dead_letter_non_retryable": {"dead_letter"},
}
_TRANSITIONS = {
    None: {"planned", "suppressed"},
    "planned": {"attempted"},
    "attempted": {"acked", "failed", "dead_letter"},
    "failed": {"attempted"},
    "acked": set(),
    "dead_letter": set(),
    "suppressed": set(),
}
_TERMINAL = frozenset({"acked", "dead_letter", "suppressed"})
_PROOF_RANK = {name: i for i, name in enumerate(PROOF_LEVELS)}


def finding_severity(code: str) -> str:
    if code in _CRITICAL:
        return "critical"
    if code in _INFO:
        return "info"
    return "major"


def is_known_audit_finding(code: Any) -> bool:
    return isinstance(code, str) and code in _FINDING_SET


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


def _secret_path(value: Any, path: str) -> str | None:
    """First secret-shaped string's path, never its value."""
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
class AuditResult:
    ok: bool
    valid: bool
    verdict: str
    blockers: tuple[str, ...]
    findings: tuple[dict[str, Any], ...]
    counts: dict[str, Any]
    receipt: dict[str, Any] | None
    digest: str

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "valid": self.valid,
                "verdict": self.verdict,
                "blockers": list(self.blockers),
                "findings": copy.deepcopy(list(self.findings)),
                "finding_codes": sorted(
                    {f["code"] for f in self.findings}),
                "finding_vocabulary": list(AUDIT_FINDINGS),
                "counts": copy.deepcopy(self.counts),
                "receipt": copy.deepcopy(self.receipt),
                "digest": self.digest,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class AuditVerdict:
    ok: bool
    blockers: tuple[str, ...]
    verdict: str | None
    receipt_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "verdict": self.verdict,
                "receipt_sha256": self.receipt_sha256,
                "honesty": dict(HONESTY)}


def _blocked(blocker: str) -> AuditResult:
    return AuditResult(
        False, False, "blocked", (blocker,), (), {}, None,
        "Delivery audit: blocked; "
        f"{_escape(blocker)}; nothing audited, no external "
        "send claimed.")


def audit_delivery_chain(spec: Any, receipts: Any,
                         watch_receipt: Any = None,
                         as_of: Any = None,
                         prior_audit_receipt: Any = None
                         ) -> AuditResult:
    """Read-only audit of a PR #180 delivery chain.

    Recomputes the spec, receipt, payload, dedupe, and
    delivery-id hashes; re-walks linkage, transitions, proof
    ordering, retry timing, dedupe/cooldown, and fixture
    labelling; and names ack/nack/partial/retry/dead-letter
    completeness from the closed vocabulary. ``as_of`` is the
    caller-supplied instant retry-overdue and future-receipt
    checks are judged against (default: the chain head's
    recorded_at, so no wall clock is ever read). A supplied
    ``prior_audit_receipt`` is hash-verified and bound against
    this audit. Secret-shaped input refuses by path, un-echoed.
    """
    for label, payload in (("spec", spec),
                           ("receipts", receipts),
                           ("watch_receipt", watch_receipt),
                           ("prior_audit_receipt",
                            prior_audit_receipt)):
        if payload is None:
            continue
        found = _secret_path(
            payload.as_dict() if hasattr(payload, "as_dict")
            else payload, label)
        if found:
            return _blocked(
                f"secret_like_input_refused_at:{found}")
    if as_of is not None and not _is_count(as_of):
        return _blocked("as_of_invalid")
    if not isinstance(receipts, (list, tuple)):
        findings = [{"code": "chain_not_a_list",
                     "severity": "major", "receipt_index": None,
                     "detail_named": "chain is not a list"}]
        return _finish(spec, [], findings, {}, as_of,
                       watch_receipt, prior_audit_receipt)
    if len(receipts) > MAX_AUDIT_RECEIPTS:
        return _blocked("chain_too_large")
    spec_body = _as_body(spec) or {}
    findings: list[dict[str, Any]] = []

    def flag(code: str, index: Any = None,
             detail: str = "") -> None:
        assert code in _FINDING_SET, code
        findings.append({
            "code": code, "severity": finding_severity(code),
            "receipt_index": index,
            "detail_named": _escape(detail)})

    spec_blockers = verify_delivery_spec(spec)
    for blocker in spec_blockers:
        flag("spec_hash_mismatch"
             if blocker == "spec_hash_mismatch"
             else "spec_invalid", detail=blocker)
    expected_payload = None
    watch_sha = None
    if watch_receipt is not None:
        expected_payload, payload_blockers = \
            watch_digest_payload(watch_receipt)
        if payload_blockers or expected_payload is None:
            flag("watch_receipt_invalid",
                 detail="watch receipt does not hash-verify")
        else:
            watch_sha = expected_payload["watch_receipt_sha256"]
    bodies: list[dict[str, Any] | None] = []
    counts: dict[str, Any] = {
        "receipts": len(receipts), "deliveries": 0,
        "planned": 0, "attempted": 0, "acked": 0, "failed": 0,
        "dead_letter": 0, "suppressed": 0,
        "live_acked": 0, "fixture_acked": 0,
        "retry_pending": 0, "retry_overdue": 0,
        "partial_groups": 0, "channels": 0,
        "underlying_fixture_as_live": 0,
        "payload_dead_letters": 0}
    if not receipts:
        flag("chain_empty",
             detail="no receipts: completeness unverifiable")
    prev_sha: str | None = None
    prev_at: int | None = None
    seen_hashes: set[str] = set()
    by_delivery: dict[str, list[tuple[int, dict]]] = {}
    plans: list[tuple[int, dict]] = []
    acked_keys: dict[str, int] = {}
    fixture_acked_cross: set[tuple] = set()
    channels_seen: set[str] = set()
    for index, raw in enumerate(receipts):
        body = _as_body(raw)
        bodies.append(body)
        if body is None:
            flag("receipt_entry_not_object", index)
            continue
        for field in sorted(set(body) - RECEIPT_FIELDS):
            flag("receipt_unknown_field", index, field)
        for field in sorted(RECEIPT_FIELDS - set(body)):
            flag("receipt_missing_field", index, field)
        unsigned = {k: v for k, v in body.items()
                    if k != "receipt_sha256"}
        if body.get("receipt_sha256") != _canonical_sha(unsigned):
            flag("receipt_hash_mismatch", index,
                 "receipt hash does not recompute")
        receipt_sha = body.get("receipt_sha256")
        if _is_digest(receipt_sha):
            if receipt_sha in seen_hashes:
                flag("duplicate_receipt_hash", index)
            seen_hashes.add(receipt_sha)
        if body.get("sequence") != index + 1:
            flag("chain_sequence_broken", index)
        if body.get("prev_receipt_sha256") != prev_sha:
            flag("chain_broken_linkage", index)
        prev_sha = receipt_sha if _is_digest(receipt_sha) else None
        if body.get("spec_sha256") != spec_body.get("spec_sha256"):
            flag("chain_spec_mismatch", index)
        recorded = body.get("recorded_at")
        if _is_count(recorded):
            if prev_at is not None and recorded < prev_at:
                flag("chain_clock_regression", index)
            prev_at = recorded
            if as_of is not None and recorded > as_of:
                flag("receipt_in_future", index)
        channel = body.get("channel")
        if channel not in CHANNELS or channel not in \
                spec_body.get("channels", []):
            flag("channel_outside_allowlist", index,
                 str(channel))
        elif isinstance(channel, str):
            channels_seen.add(channel)
        recipient_sha = body.get("recipient_ref_sha256")
        if _is_digest(recipient_sha):
            expected_masked = (
                f"sha256:{recipient_sha[:8]}…"
                f"{recipient_sha[-4:]}")
            if body.get("recipient_masked") != expected_masked:
                flag("recipient_masked_mismatch", index,
                     "masked recipient does not re-derive "
                     "from recipient hash")
            allowlist = spec_body.get(
                "allowed_recipient_ref_sha256s")
            if isinstance(allowlist, list) and allowlist \
                    and recipient_sha not in allowlist:
                flag("recipient_not_allowlisted", index,
                     "recipient hash outside spec allowlist")
        payload = body.get("payload")
        if not isinstance(payload, dict) or not payload:
            flag("payload_invalid", index)
        else:
            if body.get("payload_sha256") != \
                    _canonical_sha(payload):
                flag("payload_hash_mismatch", index)
            if expected_payload is not None and body.get(
                    "watch_receipt_sha256") == watch_sha \
                    and payload != expected_payload:
                flag("payload_watch_mismatch", index,
                     "payload does not re-derive from the "
                     "supplied watch receipt")
            if body.get("underlying_outcome") != \
                    payload.get("outcome"):
                flag("underlying_outcome_drift", index)
            if payload.get("fixture_as_live_named") is True:
                counts["underlying_fixture_as_live"] += 1
                flag("underlying_fixture_as_live_named",
                     index,
                     "payload names underlying fixture-as-"
                     "live; ack does not fix it")
            dead = payload.get("dead_letters")
            if _is_count(dead):
                counts["payload_dead_letters"] = max(
                    counts["payload_dead_letters"], dead)
        if _is_digest(body.get("payload_sha256")) and \
                isinstance(channel, str) and _is_digest(
                    body.get("recipient_ref_sha256")) and \
                body.get("mode") in MODES:
            expected_dedupe = _canonical_sha({
                "payload_sha256": body["payload_sha256"],
                "channel": channel,
                "recipient_ref_sha256":
                    body["recipient_ref_sha256"],
                "mode": body["mode"]})
            if body.get("dedupe_key") != expected_dedupe:
                flag("dedupe_key_mismatch", index)
        state = body.get("state")
        if state in STATES:
            counts[state] += 1
        disposition = body.get("disposition")
        if state in _DISPOSITION_STATES.get(disposition, set()) \
                or disposition not in _DISPOSITION_STATES:
            if disposition not in _DISPOSITION_STATES:
                flag("disposition_state_mismatch", index,
                     str(disposition))
        elif state in STATES:
            flag("disposition_state_mismatch", index,
                 f"{disposition} on {state}")
        if state in ("planned", "suppressed"):
            expected_id = _canonical_sha({
                "dedupe_key": body.get("dedupe_key"),
                "planned_at": body.get("planned_at"),
                "prev_receipt_sha256":
                    body.get("prev_receipt_sha256")})
            if body.get("delivery_id") != expected_id:
                flag("delivery_id_mismatch", index)
            plans.append((index, body))
        # Fixture / live labelling and ack honesty.
        mode = body.get("mode")
        if mode == "fixture":
            if body.get("fixture") is not True or \
                    body.get("live") is not False or \
                    body.get("proof_level") == "received" or \
                    disposition == "acked_not_fixed":
                flag("fixture_as_live", index,
                     "fixture receipt claims live proof")
        elif mode == "live":
            if body.get("fixture") is not False or \
                    body.get("live") is not True or \
                    disposition == "fixture_acked_never_live":
                flag("fixture_as_live", index,
                     "live receipt labelled fixture")
        else:
            flag("fixture_as_live", index, "mode outside vocab")
        if body.get("ack_means_fixed") is not False:
            flag("ack_claimed_fixed", index)
        honesty = body.get("honesty")
        if not isinstance(honesty, dict) or \
                honesty.get("built_in_send") is not False or \
                honesty.get("ack_means_fixed") is not False or \
                honesty.get("fixture_never_live") is not True or \
                honesty.get("census_written") is not False or \
                honesty.get("ceiling_raised") is not False:
            flag("honesty_mismatch", index)
        proof = body.get("proof_level")
        if proof not in _PROOF_RANK:
            flag("proof_level_unknown", index, str(proof))
        if proof == "received" and (
                not _is_digest(body.get("ack_ref_sha256"))
                or mode != "live" or state != "acked"):
            flag("received_without_ack", index)
        if state == "acked":
            if not _is_digest(body.get("ack_ref_sha256")):
                flag("acked_without_ack_ref", index,
                     "handed_off claim, no ack ref hashed")
            if mode == "fixture":
                counts["fixture_acked"] += 1
                flag("fixture_delivery_named", index,
                     "fixture ack, never live delivery")
                fixture_acked_cross.add((
                    body.get("payload_sha256"), channel,
                    body.get("recipient_ref_sha256")))
            elif mode == "live":
                counts["live_acked"] += 1
            if _is_digest(body.get("dedupe_key")):
                acked_keys.setdefault(body["dedupe_key"], index)
        elif body.get("ack_ref_sha256") is not None:
            flag("ack_ref_on_non_acked", index)
        error_kind = body.get("error_kind")
        if state in ("failed", "dead_letter"):
            if error_kind not in ERROR_KINDS:
                flag("error_kind_unknown", index,
                     str(error_kind))
        elif error_kind is not None:
            flag("error_on_non_failure", index)
        if state != "failed" and (
                body.get("next_retry_at") is not None
                or body.get("retryable") is True):
            flag("retry_fields_on_non_failure", index)
        attempt = body.get("attempt")
        max_attempts = spec_body.get("max_attempts")
        if not _is_count(attempt) or (
                _is_count(max_attempts, 1)
                and attempt > max_attempts) or \
                body.get("max_attempts") != max_attempts:
            flag("attempt_invalid", index)
        delivery_id = body.get("delivery_id")
        if isinstance(delivery_id, str):
            by_delivery.setdefault(delivery_id, []).append(
                (index, body))
    counts["deliveries"] = len(by_delivery)
    counts["channels"] = len(channels_seen)
    # Per-delivery transitions, identity, proof, retry timing.
    final_states: dict[str, tuple[int, dict]] = {}
    for delivery_id, entries in by_delivery.items():
        prior_state = None
        prior_proof = -1
        identity = None
        attempts: list[int] = []
        for index, body in entries:
            state = body.get("state")
            if prior_state in _TERMINAL:
                flag("terminal_state_reopened", index,
                     f"{prior_state} then {state}")
            elif state not in _TRANSITIONS.get(prior_state, set()):
                flag("transition_invalid", index,
                     f"{prior_state} then {state}")
            proof = body.get("proof_level")
            if proof in _PROOF_RANK:
                if _PROOF_RANK[proof] < prior_proof:
                    flag("proof_regression", index)
                prior_proof = max(prior_proof, _PROOF_RANK[proof])
            current_identity = (
                body.get("mode"), body.get("channel"),
                body.get("recipient_ref_sha256"),
                body.get("recipient_masked"),
                body.get("payload_sha256"),
                body.get("dedupe_key"), body.get("planned_at"),
                body.get("watch_receipt_sha256"))
            if identity is None:
                identity = current_identity
            elif current_identity != identity:
                flag("delivery_identity_drift", index)
            if state == "attempted" and _is_count(
                    body.get("attempt"), 1):
                if body["attempt"] in attempts:
                    flag("attempt_replay", index)
                attempts.append(body["attempt"])
            prior_state = state if state in STATES else prior_state
            final_states[delivery_id] = (index, body)
        if attempts and attempts != list(
                range(1, max(attempts) + 1)):
            flag("attempt_sequence_gap", entries[0][0],
                 f"attempts {attempts}")
    # Retry timing + completeness of final states.
    effective_as_of = as_of if as_of is not None else prev_at
    for index, body in final_states.values():
        state = body.get("state")
        if state == "planned":
            flag("planned_unattempted", index,
                 "planned, never attempted")
        elif state == "attempted":
            flag("attempt_in_flight_unresolved", index,
                 "attempted with no ack/nack outcome")
        elif state == "dead_letter":
            flag("dead_letter_unresolved", index,
                 "dead letter needs operator action; ack "
                 "would not have meant fixed either")
            attempt = body.get("attempt")
            disposition = body.get("disposition")
            if disposition == "dead_letter_exhausted" and \
                    attempt != spec_body.get("max_attempts"):
                flag("dead_letter_disposition_mismatch", index,
                     "exhausted before max_attempts")
            if disposition == "dead_letter_non_retryable" and \
                    body.get("retryable") is True:
                flag("dead_letter_disposition_mismatch", index)
        elif state == "failed":
            counts["retry_pending"] += 1
            next_retry = body.get("next_retry_at")
            if effective_as_of is not None and _is_count(
                    next_retry) and effective_as_of >= next_retry:
                counts["retry_overdue"] += 1
                flag("retry_overdue_unattempted", index,
                     "retry due, no later attempt receipted")
            else:
                flag("retry_pending_named", index,
                     "bounded retry scheduled, not yet due")
        elif state == "suppressed":
            flag("suppressed_named", index,
                 str(body.get("disposition")))
    # Failed-receipt retry recomputation + early retries.
    entries_by_delivery = by_delivery
    for entries in entries_by_delivery.values():
        for pos, (index, body) in enumerate(entries):
            if body.get("state") == "failed":
                backoff = spec_body.get("backoff_seconds") or []
                attempt = body.get("attempt")
                expected_next = None
                if _is_count(attempt, 1) and \
                        attempt - 1 < len(backoff) and \
                        _is_count(body.get("recorded_at")):
                    expected_next = body["recorded_at"] + \
                        backoff[attempt - 1]
                if body.get("next_retry_at") != expected_next:
                    flag("retry_time_mismatch", index)
                if pos + 1 < len(entries):
                    nxt = entries[pos + 1][1]
                    if nxt.get("state") == "attempted" and \
                            _is_count(nxt.get("recorded_at")) \
                            and _is_count(
                                body.get("next_retry_at")) \
                            and nxt["recorded_at"] < \
                            body["next_retry_at"]:
                        flag("retry_early_attempt",
                             entries[pos + 1][0])
    # Dedupe / cooldown across plans.
    cooldown = spec_body.get("cooldown_seconds")
    cooldown = cooldown if _is_count(cooldown) else 0
    earlier_plans: list[tuple[int, dict]] = []
    for index, body in plans:
        key = body.get("dedupe_key")
        same = [(i, b) for i, b in earlier_plans
                if b.get("dedupe_key") == key]
        acked_before = key in acked_keys and \
            acked_keys[key] < index
        cross = (body.get("payload_sha256"),
                 body.get("channel"),
                 body.get("recipient_ref_sha256"))
        if body.get("state") == "planned":
            if acked_before:
                flag("duplicate_acked_redelivery", index,
                     "planned again after ack for same "
                     "dedupe key")
            elif same and cooldown and _is_count(
                    body.get("recorded_at")):
                planned_same = [
                    b["recorded_at"] for _, b in same
                    if _is_count(b.get("recorded_at"))
                    and b.get("state") == "planned"]
                if planned_same and body["recorded_at"] - \
                        max(planned_same) < cooldown:
                    flag("cooldown_violation", index)
        elif body.get("state") == "suppressed":
            if not same and not acked_before:
                flag("suppressed_without_prior", index)
            disposition = body.get("disposition")
            if disposition == "suppressed_duplicate_acked" \
                    and not acked_before:
                flag("suppressed_disposition_mismatch", index,
                     "claims acked duplicate, none acked")
            if disposition == "suppressed_cooldown" and \
                    acked_before:
                flag("suppressed_disposition_mismatch", index,
                     "acked duplicate named as cooldown")
            if body.get("mode") == "live" and not acked_before \
                    and cross in fixture_acked_cross:
                flag("fixture_suppressed_live", index,
                     "live delivery suppressed where only a "
                     "fixture ack exists")
        earlier_plans.append((index, body))
    # Partial: one payload, several channel/recipient pairs,
    # some acked and some not terminally acked.
    groups: dict[Any, list[tuple[int, dict]]] = {}
    for index, body in final_states.values():
        groups.setdefault(body.get("payload_sha256"),
                          []).append((index, body))
    for entries in groups.values():
        states = {b.get("state") for _, b in entries}
        if len(entries) > 1 and "acked" in states and \
                states - {"acked", "suppressed"}:
            counts["partial_groups"] += 1
            flag("partial_delivery_unresolved",
                 entries[0][0],
                 "some channel/recipient pairs acked, "
                 "others not; never rounded up")
    # The seam's own verify as a cross-check: any blocker it
    # raises that this audit has not already named in its own
    # vocabulary is surfaced, never swallowed.
    verdict = verify_delivery_chain(
        spec, [b for b in bodies if b is not None],
        watch_receipt)
    named_details = {f["detail_named"] for f in findings}
    for blocker in verdict.blockers:
        if blocker not in named_details:
            flag("chain_verify_blocker", detail=blocker)
    return _finish(spec, bodies, findings, counts,
                   effective_as_of, watch_receipt,
                   prior_audit_receipt, watch_sha)


def _finish(spec: Any, bodies: list, findings: list,
            counts: dict, as_of: Any, watch_receipt: Any,
            prior_audit_receipt: Any,
            watch_sha: str | None = None) -> AuditResult:
    spec_body = _as_body(spec) or {}
    if watch_sha is None and watch_receipt is not None:
        payload, blockers = watch_digest_payload(watch_receipt)
        if not blockers and payload is not None:
            watch_sha = payload["watch_receipt_sha256"]
    audited = [b.get("receipt_sha256") if isinstance(b, dict)
               else None for b in bodies]
    # Verify a supplied prior audit receipt against this audit.
    if prior_audit_receipt is not None:
        supplied = _as_body(prior_audit_receipt) or {}
        unsigned = {k: v for k, v in supplied.items()
                    if k != "receipt_sha256"}
        if supplied.get("kind") != AUDIT_KIND or \
                supplied.get("receipt_sha256") != \
                _canonical_sha(unsigned):
            findings.append({
                "code": "audit_receipt_hash_mismatch",
                "severity": "critical", "receipt_index": None,
                "detail_named": "supplied audit receipt hash "
                                "does not recompute"})
        elif supplied.get("audited_receipt_sha256s") != audited \
                or supplied.get("spec_sha256") != \
                spec_body.get("spec_sha256"):
            findings.append({
                "code": "audit_receipt_binding_mismatch",
                "severity": "critical", "receipt_index": None,
                "detail_named": "audit receipt binds a "
                                "different spec/chain"})
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 and \
        severity_counts["major"] == 0
    verdict_name = ("invalid" if severity_counts["critical"]
                    else "attention" if severity_counts["major"]
                    else "clean")
    codes = sorted({f["code"] for f in findings})
    receipt = {
        "version": AUDIT_VERSION, "kind": AUDIT_KIND,
        "spec_sha256": spec_body.get("spec_sha256"),
        "watch_receipt_sha256": watch_sha,
        "audited_receipt_sha256s": audited,
        "chain_head_sha256": audited[-1] if audited else None,
        "finding_codes": codes,
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "verdict": verdict_name, "as_of": as_of,
        "honesty": dict(HONESTY),
    }
    receipt["receipt_sha256"] = _canonical_sha(receipt)
    head = str(receipt["chain_head_sha256"] or "none")[:12]
    digest = _escape(
        f"Delivery audit: {verdict_name}; "
        f"{counts.get('receipts', 0)} receipts, "
        f"{counts.get('deliveries', 0)} deliveries "
        f"(live_acked={counts.get('live_acked', 0)} "
        f"fixture_acked={counts.get('fixture_acked', 0)} "
        f"dead_letter={counts.get('dead_letter', 0)} "
        f"retry_pending={counts.get('retry_pending', 0)} "
        f"retry_overdue={counts.get('retry_overdue', 0)} "
        f"partial_groups={counts.get('partial_groups', 0)}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head {head}; ack is not fixed; "
          "fixture is never live; read-only, no external "
          "send claimed.", 800)
    return AuditResult(True, valid, verdict_name, (),
                       tuple(findings), counts, receipt, digest)


def verify_delivery_audit_receipt(receipt: Any,
                                  spec: Any = None,
                                  receipts: Any = None,
                                  watch_receipt: Any = None,
                                  as_of: Any = None
                                  ) -> AuditVerdict:
    """Verify an audit receipt; re-audit when the chain rides.

    The receipt hash is recomputed over its canonical body.
    When ``spec`` and ``receipts`` are supplied the audit is
    re-run and the supplied receipt must bind the same spec,
    audited hashes, finding codes, counts, and verdict —
    a rehashed receipt claiming clean over a dirty chain
    refuses by field. Secret-shaped input refuses un-echoed.
    """
    for label, payload in (("receipt", receipt),
                           ("spec", spec),
                           ("receipts", receipts),
                           ("watch_receipt", watch_receipt)):
        if payload is None:
            continue
        found = _secret_path(
            payload.as_dict() if hasattr(payload, "as_dict")
            else payload, label)
        if found:
            return AuditVerdict(
                False,
                (f"secret_like_input_refused_at:{found}",),
                None, None)
    body = _as_body(receipt)
    if body is None:
        return AuditVerdict(False, ("audit_receipt_missing",),
                            None, None)
    blockers: list[str] = []
    for field in sorted(set(body) - AUDIT_RECEIPT_FIELDS):
        blockers.append(f"audit_receipt_unknown_field:{field}")
    for field in sorted(AUDIT_RECEIPT_FIELDS - set(body)):
        blockers.append(f"audit_receipt_missing_field:{field}")
    if body.get("version") != AUDIT_VERSION:
        blockers.append("audit_receipt_version_unknown")
    if body.get("kind") != AUDIT_KIND:
        blockers.append("audit_receipt_kind_unknown")
    if body.get("honesty") != HONESTY:
        blockers.append("audit_receipt_honesty_mismatch")
    codes = body.get("finding_codes")
    if not isinstance(codes, list) or any(
            not is_known_audit_finding(c) for c in codes or []):
        blockers.append("audit_receipt_finding_codes_invalid")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append("audit_receipt_hash_mismatch")
    if spec is not None and receipts is not None:
        rerun = audit_delivery_chain(
            spec, receipts, watch_receipt,
            as_of if as_of is not None else body.get("as_of"))
        if not rerun.ok or rerun.receipt is None:
            blockers.extend(rerun.blockers or
                            ("audit_rerun_blocked",))
        else:
            for field in ("spec_sha256",
                          "watch_receipt_sha256",
                          "audited_receipt_sha256s",
                          "chain_head_sha256", "finding_codes",
                          "severity_counts", "counts", "valid",
                          "verdict"):
                if body.get(field) != rerun.receipt.get(field):
                    blockers.append(
                        f"audit_receipt_mismatch:{field}")
    blockers = list(dict.fromkeys(blockers))
    return AuditVerdict(
        not blockers, tuple(blockers),
        body.get("verdict") if isinstance(
            body.get("verdict"), str) else None,
        body.get("receipt_sha256") if _is_digest(
            body.get("receipt_sha256")) else None)


def render_audit_result(result: AuditResult) -> str:
    receipt = result.receipt or {}
    lines = [
        "ceiling_pin_audit_watch_delivery_audit_watch_"
        "delivery_audit_verdict="
        f"{result.verdict}",
        f"valid={str(result.valid).lower()}",
        f"receipts={result.counts.get('receipts', 0)}",
        f"deliveries={result.counts.get('deliveries', 0)}",
        f"live_acked={result.counts.get('live_acked', 0)}",
        f"fixture_acked={result.counts.get('fixture_acked', 0)}",
        f"dead_letter={result.counts.get('dead_letter', 0)}",
        f"retry_overdue={result.counts.get('retry_overdue', 0)}",
        f"partial_groups={result.counts.get('partial_groups', 0)}",
        f"chain_head_sha256={receipt.get('chain_head_sha256')}",
        "ack_means_fixed=false",
        "fixture_never_live=true",
        "audit=read_only_no_sender_no_plan_no_attempt",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "persisted_by_organ=false",
        "real_census_written=false",
        "ceiling_raised=false",
        f"digest={result.digest}",
    ]
    lines += [f"finding={f['code']}:{f['severity']}"
              for f in result.findings]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit a ceiling-pin audit watch delivery "
                    "audit watch delivery "
                    "chain, read-only. There is no --send, "
                    "--plan, --apply, --write, or --out flag: "
                    "this organ verifies, it never delivers.")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--chain-json", required=True)
    parser.add_argument("--watch-receipt-json", default=None)
    parser.add_argument("--audit-receipt-json", default=None)
    parser.add_argument("--as-of", type=int, default=None)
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
    prior = _read(args.audit_receipt_json)
    if spec is None or chain is None:
        print("blocker=audit_input_unreadable")
        return 2
    result = audit_delivery_chain(spec, chain, watch,
                                  as_of=args.as_of,
                                  prior_audit_receipt=prior)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2,
                         sort_keys=True))
    else:
        print(render_audit_result(result))
        if result.receipt is not None:
            print(json.dumps(result.receipt, sort_keys=True))
    return 0 if result.ok and result.valid else 2


if __name__ == "__main__":
    sys.exit(main())
