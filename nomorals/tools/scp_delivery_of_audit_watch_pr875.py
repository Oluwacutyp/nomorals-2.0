"""Delivery-of-audit-watch over PR #875 audit-watch receipts.

PR #875 (head 2a04cc3923c0414a92f2ac2b9fe12e8d7c76a682)
is the read-only schema audit + audit-watch + watch-delivery
over PR #865 watch-delivery receipts; it deliberately deferred
delivery of its own audit-watch summary. This successor is that
alternating delivery layer: a sealed delivery spec, plan-only
and injected-sender attempt receipts over one hash-verified
PR #875 watch receipt, and exact chain verification (verify).
Audit of this delivery is owed next; ack/watch/audit/delivery
is never a fix.

Honesty, always: external_send_claimed=false,
fixed_claimed=false, gating_authorized=false in spec,
receipt, result, render and CLI. A sent/acked status
means only that an injected sender reported that outcome
for this payload hash; no built-in sender, socket or
external send exists here (receipt-only injected sender).
Fixture mode is never live (a fixture attempt never calls
the sender and never mints live proof), partial is never
acked, a finding named in the watch payload is never
cleared by an ack, and dirty/rung-down watch state is
delivered as a named alarm, never gated and never rounded
quiet.

Payload: summary-only derivation from the PR #875 watch
receipt (watch hash, audit_id, outcome, rung_down, closed
events with exact severities, finding codes, totals and
severity counts present-or-null never zero-filled,
chain_valid/blockers, modes, acked_keys). The inline watch
receipt/snapshot is never carried into a delivery receipt.
Delivery/dedupe keys re-derive from spec+payload+
channel+recipient; duplicate planned delivery of the
same key is suppressed named, cooldown suppresses named,
retry is bounded into dead_letter, caps refuse named
never clamp, recipient refs masked. Secret-shaped input
refuses named, never echoed. Unkeyed sha256 is
consistency, not authenticity.

Carry-forward honesty (not fixed here): PR #728's +26
tests stand at 24/26 with failures
test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send named, not claimed
fixed; this layer touches no PR #728 file and its own
forgery/CLI tests assert the non-no-op shapes (a
rehashed non-ok forgery refuses; CLI JSON names
sender_not_injected_named=true).

Census 1187 unchanged (no tool registered by this
module; same tool surface), delegated ceiling None
(exact pin owed from CI artifact, never blind-pinned
or raised), baseline 16/171 unchanged, ceilings never
raised.

CLI plan/verify only (no --send/--apply/--write):
--spec-json --watch-json --channel --recipient-ref
[--chain-json] [--now], or --verify-chain-json with
--spec-json. Sender is never injected by the CLI.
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

from nomorals.tools.scp_audit_watch_of_delivery_pr865 import (
    EVENTS as AUDIT_WATCH_EVENTS,
    FINDINGS as AUDIT_FINDINGS,
    HONESTY as WATCH_HONESTY,
    WATCH_FIELDS,
    WATCH_KIND,
)

__all__ = [
    "CHANNELS", "MODES", "STATES", "PROOF_LEVELS",
    "DELIVERY_BLOCKERS", "SpecResult", "DeliveryResult",
    "DeliveryVerdict", "make_delivery_spec",
    "verify_delivery_spec", "watch_digest_payload",
    "plan_delivery", "attempt_delivery",
    "verify_delivery_chain", "import_delivery_spec",
    "import_delivery_chain", "export_delivery_chain_json",
    "render_delivery_result", "is_known_delivery_blocker",
    "main",
]

_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SECRET_LIKE = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|bearer|"
    r"private[_-]?key|authorization)\s*[:=]|"
    r"\bsk-[A-Za-z0-9_-]{16,}|\bghp_[A-Za-z0-9]{20,}|"
    r"\bgithub_pat_[A-Za-z0-9_]{20,}|\bAKIA[0-9A-Z]{16}\b|"
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.",
    re.IGNORECASE)

SPEC_VERSION = 1
SPEC_KIND = "scp_delivery_of_audit_watch_pr875_spec"
RECEIPT_VERSION = 1
RECEIPT_KIND = "scp_delivery_of_audit_watch_pr875_receipt"
PAYLOAD_KIND = "scp_delivery_of_audit_watch_pr875_payload"
CHANNELS = ("chat", "email", "webhook", "sms", "pager")
MODES = ("live", "fixture")
STATES = ("planned", "attempted", "acked", "partial",
          "nack_failed", "dead_letter", "suppressed")
TERMINAL = frozenset({"acked", "dead_letter", "suppressed"})
PROOF_LEVELS = ("encoded", "handed_off", "received", "acked")
_PROOF_RANK = {n: i for i, n in enumerate(PROOF_LEVELS)}
SENDER_STATUSES = ("delivered", "handed_off", "received",
                   "acked", "partial", "nacked", "failed")
MAX_ATTEMPTS_CAP = 5
COOLDOWN_CAP_SECONDS = 604800
MAX_CHAIN_RECEIPTS = 500
MAX_RECIPIENTS = 64

SPEC_FIELDS = frozenset({
    "version", "kind", "delivery_id", "mode", "channels",
    "recipient_refs", "max_attempts", "cooldown_seconds",
    "honesty", "spec_sha256"})
PAYLOAD_FIELDS = frozenset({
    "kind", "watch_receipt_sha256", "audit_id",
    "outcome", "rung_down", "events",
    "finding_codes", "totals", "severity_counts",
    "chain_valid", "chain_blockers", "delivery_mode",
    "audit_mode", "acked_keys", "fixture_as_live_named",
    "ack_claimed_fixed_named", "forged_claim_named",
    "honesty"})
RECEIPT_FIELDS = frozenset({
    "version", "kind", "delivery_id", "spec_sha256",
    "sequence", "prev_receipt_sha256", "delivery_key",
    "dedupe_key", "channel", "recipient_ref",
    "recipient_masked", "mode", "state", "attempt",
    "proof_level", "ack_ref", "sender_status",
    "sender_result_sha256", "disposition", "cause",
    "payload", "payload_sha256", "created_at",
    "next_retry_at", "honesty", "receipt_sha256"})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "built_in_send": False,
    "external_send_claimed": False,
    "fixed_claimed": False,
    "gating_authorized": False,
    "ack_means_fixed": False,
    "watch_means_fixed": False,
    "fixture_never_live": True,
    "partial_never_acked": True,
    "finding_never_cleared_by_ack": True,
    "audit_means_fixed": False,
    "delivery_means_fixed": False,
    "dirty_watch_advisory_never_gated": True,
    "totals_present_or_null_never_zero_filled": True,
    "severity_counts_present_or_null_never_zero_filled": True,
    "delivery_keys_rederived_mismatch_refuses": True,
    "summary_only_no_inline_watch_receipt": True,
    "sender_result_hashed_never_inlined": True,
}

DELIVERY_BLOCKERS = frozenset({
    "secret_like_input_refused", "spec_missing",
    "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_honesty_mismatch", "delivery_id_malformed",
    "mode_unknown", "channels_invalid",
    "recipient_refs_invalid", "max_attempts_invalid",
    "cooldown_invalid", "watch_missing", "watch_not_a_dict",
    "watch_field_set_mismatch", "watch_hash_mismatch",
    "watch_honesty_mismatch", "watch_events_invalid",
    "watch_snapshot_invalid", "watch_totals_invalid",
    "channel_not_allowlisted", "recipient_not_allowlisted",
    "recipient_ref_malformed", "now_invalid",
    "chain_invalid", "chain_too_large",
    "sender_not_injected_named", "sender_not_callable",
    "not_authorized_named", "fixture_sender_never_called",
    "import_not_json", "import_duplicate_json_keys",
    "import_not_an_object", "receipt_hash_mismatch",
    "delivery_key_mismatch", "payload_hash_mismatch",
    "payload_invalid", "chain_link_mismatch",
    "chain_sequence_broken", "transition_invalid",
    "proof_regression", "forged_claim_present",
    "duplicate_acked_delivery", "cooldown_violation",
})
_PREFIXES = ("spec_unknown_field:", "spec_missing_field:",
             "receipt_unknown_field:", "receipt_missing_field:")


def is_known_delivery_blocker(blocker: Any) -> bool:
    return isinstance(blocker, str) and bool(blocker) and (
        blocker in DELIVERY_BLOCKERS or any(
            blocker.startswith(p) for p in _PREFIXES))


def _canonical_sha(body: Any) -> str | None:
    try:
        raw = json.dumps(body, sort_keys=True,
                         separators=(",", ":"),
                         ensure_ascii=False).encode()
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(raw).hexdigest()


def _as_body(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    receipt = getattr(value, "receipt", None)
    if isinstance(receipt, dict):
        return receipt
    spec = getattr(value, "spec", None)
    if isinstance(spec, dict):
        return spec
    return None


def _is_count(value: Any, minimum: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(
        value, bool) and value >= minimum


def _secret_shaped(value: Any) -> bool:
    if isinstance(value, str):
        return bool(_SECRET_LIKE.search(value))
    if isinstance(value, dict):
        return any(_secret_shaped(k) or _secret_shaped(v)
                   for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_secret_shaped(v) for v in value)
    return False


@dataclass(frozen=True)
class SpecResult:
    ok: bool
    blockers: tuple[str, ...]
    spec: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "spec": copy.deepcopy(self.spec),
                "sender_called": False,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class DeliveryResult:
    ok: bool
    blockers: tuple[str, ...]
    state: str | None
    receipt: dict[str, Any] | None
    sender_called: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "state": self.state,
                "receipt": copy.deepcopy(self.receipt),
                "sender_called": self.sender_called,
                "sender_not_injected_named":
                    "sender_not_injected_named" in self.blockers,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class DeliveryVerdict:
    ok: bool
    blockers: tuple[str, ...]
    counts: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "counts": copy.deepcopy(self.counts),
                "sender_called": False,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


def make_delivery_spec(delivery_id: Any, channels: Any,
                       recipient_refs: Any, mode: Any = "live",
                       max_attempts: Any = 3,
                       cooldown_seconds: Any = 0) -> SpecResult:
    """Sealed spec; caps refuse named, never clamp."""
    if _secret_shaped([delivery_id, channels, recipient_refs]):
        return SpecResult(False, ("secret_like_input_refused",))
    blockers: list[str] = []
    if not (isinstance(delivery_id, str)
            and _ID.match(delivery_id)):
        blockers.append("delivery_id_malformed")
    if mode not in MODES:
        blockers.append("mode_unknown")
    if not (isinstance(channels, (list, tuple)) and channels
            and len(set(channels)) == len(channels)
            and all(c in CHANNELS for c in channels)):
        blockers.append("channels_invalid")
    if not (isinstance(recipient_refs, (list, tuple))
            and 0 < len(recipient_refs) <= MAX_RECIPIENTS
            and len(set(recipient_refs)) == len(recipient_refs)
            and all(isinstance(r, str) and _HEX64.match(r)
                    for r in recipient_refs)):
        blockers.append("recipient_refs_invalid")
    if not (_is_count(max_attempts, 1)
            and max_attempts <= MAX_ATTEMPTS_CAP):
        blockers.append("max_attempts_invalid")
    if not (_is_count(cooldown_seconds)
            and cooldown_seconds <= COOLDOWN_CAP_SECONDS):
        blockers.append("cooldown_invalid")
    if blockers:
        return SpecResult(False, tuple(blockers))
    spec = {"version": SPEC_VERSION, "kind": SPEC_KIND,
            "delivery_id": delivery_id, "mode": mode,
            "channels": list(channels),
            "recipient_refs": list(recipient_refs),
            "max_attempts": max_attempts,
            "cooldown_seconds": cooldown_seconds,
            "honesty": dict(HONESTY)}
    spec["spec_sha256"] = _canonical_sha(spec)
    return SpecResult(True, (), spec)


def verify_delivery_spec(spec: Any) -> tuple[str, ...]:
    if spec is None:
        return ("spec_missing",)
    if _secret_shaped(spec):
        return ("secret_like_input_refused",)
    body = _as_body(spec)
    if body is None:
        return ("spec_not_a_dict",)
    blockers: list[str] = []
    for f in sorted(set(body) - SPEC_FIELDS):
        blockers.append(f"spec_unknown_field:{f}")
    for f in sorted(SPEC_FIELDS - set(body)):
        blockers.append(f"spec_missing_field:{f}")
    if body.get("version") != SPEC_VERSION:
        blockers.append("spec_version_unknown")
    if body.get("kind") != SPEC_KIND:
        blockers.append("spec_kind_unknown")
    if body.get("honesty") != HONESTY:
        blockers.append("spec_honesty_mismatch")
    rebuilt = make_delivery_spec(
        body.get("delivery_id"), body.get("channels"),
        body.get("recipient_refs"), body.get("mode"),
        body.get("max_attempts"), body.get("cooldown_seconds"))
    if not rebuilt.ok:
        blockers.extend(rebuilt.blockers)
    unsigned = {k: v for k, v in body.items()
                if k != "spec_sha256"}
    if body.get("spec_sha256") != _canonical_sha(unsigned):
        blockers.append("spec_hash_mismatch")
    return tuple(dict.fromkeys(blockers))


def watch_digest_payload(watch_receipt: Any
                         ) -> tuple[dict[str, Any] | None,
                                    tuple[str, ...]]:
    """Summary-only payload from a PR #875 watch receipt.

    Kind, hash, field set, honesty and closed events
    (exact severity + alert re-derived) are checked;
    snapshot totals/severity counts stay present-or-null
    (a zero beside a null, or any zero-filled total,
    refuses). A rung-down watch (snapshot null) still
    digests: the alarm is delivered named, never
    rounded quiet. Inline snapshot never carried.
    """
    if _secret_shaped(watch_receipt):
        return None, ("secret_like_input_refused",)
    body = _as_body(watch_receipt)
    if body is None:
        return None, ("watch_not_a_dict",)
    blockers: list[str] = []
    if set(body) != set(WATCH_FIELDS):
        blockers.append("watch_field_set_mismatch")
    if body.get("kind") != WATCH_KIND or \
            body.get("version") != 1:
        blockers.append("watch_field_set_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append("watch_hash_mismatch")
    if body.get("honesty") != WATCH_HONESTY:
        blockers.append("watch_honesty_mismatch")
    events = body.get("events")
    if not (isinstance(events, list) and events and all(
            isinstance(e, dict)
            and set(e) == {"event", "severity", "alert"}
            and e["event"] in AUDIT_WATCH_EVENTS
            and e["severity"] == AUDIT_WATCH_EVENTS[e["event"]]
            and e["alert"] is (e["severity"]
                               in ("high", "critical"))
            for e in events)):
        blockers.append("watch_events_invalid")
    snapshot = body.get("snapshot")
    if body.get("rung_down") is True:
        if snapshot is not None or \
                body.get("outcome") != "rung_down":
            blockers.append("watch_snapshot_invalid")
    elif not isinstance(snapshot, dict):
        blockers.append("watch_snapshot_invalid")
    if blockers:
        return None, tuple(dict.fromkeys(blockers))
    snap = snapshot if isinstance(snapshot, dict) else {}
    codes = snap.get("finding_codes", [])
    totals = snap.get("totals")
    severity = snap.get("severity_counts")
    def _present_or_null(value: Any) -> bool:
        return value is None or (isinstance(value, dict)
            and bool(value) and all(
                v is None or _is_count(v, 1)
                for v in value.values()))
    if snap and (not isinstance(codes, list) or any(
            c not in AUDIT_FINDINGS for c in codes)
            or not _present_or_null(totals)
            or not _present_or_null(severity)):
        return None, ("watch_totals_invalid",)
    payload = {
        "kind": PAYLOAD_KIND,
        "watch_receipt_sha256": body["receipt_sha256"],
        "audit_id": body.get("audit_id"),
        "outcome": body.get("outcome"),
        "rung_down": body.get("rung_down") is True,
        "events": copy.deepcopy(events),
        "finding_codes": list(codes),
        "totals": copy.deepcopy(totals),
        "severity_counts": copy.deepcopy(severity),
        "chain_valid": snap.get("chain_valid")
        if snap else None,
        "chain_blockers": list(snap.get("chain_blockers")
                               or []),
        "delivery_mode": snap.get("delivery_mode"),
        "audit_mode": snap.get("audit_mode"),
        "acked_keys": snap.get("acked_keys"),
        "fixture_as_live_named":
            "fixture_as_live" in codes,
        "ack_claimed_fixed_named":
            "ack_claimed_fixed_named" in codes,
        "forged_claim_named":
            "forged_claim_named" in codes,
        "honesty": dict(HONESTY),
    }
    return payload, ()


def _delivery_key(spec_sha: str, payload_sha: str,
                  channel: str, recipient_ref: str) -> str:
    return _canonical_sha({
        "spec_sha256": spec_sha, "payload_sha256": payload_sha,
        "channel": channel, "recipient_ref": recipient_ref})


def _chain_bodies(chain: Any) -> list[dict[str, Any]] | None:
    if chain is None:
        return []
    if not isinstance(chain, (list, tuple)) \
            or len(chain) > MAX_CHAIN_RECEIPTS:
        return None
    bodies = []
    for entry in chain:
        body = _as_body(entry)
        if body is None or set(body) != set(RECEIPT_FIELDS):
            return None
        bodies.append(body)
    return bodies


def _mint(spec: dict[str, Any], payload: dict[str, Any],
          channel: str, recipient_ref: str, state: str,
          attempt: int, proof: str, now: int,
          chain: list[dict[str, Any]], *,
          ack_ref: Any = None, sender_status: Any = None,
          sender_result_sha: Any = None,
          disposition: Any = None, cause: Any = None,
          next_retry_at: Any = None) -> dict[str, Any]:
    payload_sha = _canonical_sha(payload)
    key = _delivery_key(spec["spec_sha256"], payload_sha,
                        channel, recipient_ref)
    receipt = {
        "version": RECEIPT_VERSION, "kind": RECEIPT_KIND,
        "delivery_id": spec["delivery_id"],
        "spec_sha256": spec["spec_sha256"],
        "sequence": len(chain) + 1,
        "prev_receipt_sha256": chain[-1]["receipt_sha256"]
        if chain else None,
        "delivery_key": key, "dedupe_key": key,
        "channel": channel, "recipient_ref": recipient_ref,
        "recipient_masked": recipient_ref[:8] + "…",
        "mode": spec["mode"], "state": state,
        "attempt": attempt, "proof_level": proof,
        "ack_ref": ack_ref, "sender_status": sender_status,
        "sender_result_sha256": sender_result_sha,
        "disposition": disposition, "cause": cause,
        "payload": copy.deepcopy(payload),
        "payload_sha256": payload_sha, "created_at": now,
        "next_retry_at": next_retry_at,
        "honesty": dict(HONESTY),
    }
    receipt["receipt_sha256"] = _canonical_sha(receipt)
    return receipt


def _prepare(spec: Any, watch_receipt: Any, channel: Any,
             recipient_ref: Any, now: Any, chain: Any):
    if _secret_shaped([spec, watch_receipt, channel,
                       recipient_ref]):
        return None, ("secret_like_input_refused",)
    spec_blockers = verify_delivery_spec(spec)
    if spec_blockers:
        return None, spec_blockers
    spec_body = _as_body(spec)
    payload, blockers = watch_digest_payload(watch_receipt)
    if blockers:
        return None, blockers
    if channel not in spec_body["channels"]:
        return None, ("channel_not_allowlisted",)
    if not (isinstance(recipient_ref, str)
            and _HEX64.match(recipient_ref)):
        return None, ("recipient_ref_malformed",)
    if recipient_ref not in spec_body["recipient_refs"]:
        return None, ("recipient_not_allowlisted",)
    if not _is_count(now):
        return None, ("now_invalid",)
    bodies = _chain_bodies(chain)
    if bodies is None:
        return None, ("chain_invalid",)
    if bodies:
        verdict = verify_delivery_chain(spec_body, bodies)
        if not verdict.ok:
            return None, verdict.blockers
        if now < bodies[-1]["created_at"]:
            return None, ("now_invalid",)
    return (spec_body, payload, bodies), ()


def plan_delivery(spec: Any, watch_receipt: Any, channel: Any,
                  recipient_ref: Any, now: Any = None,
                  chain: Any = None) -> DeliveryResult:
    """Plan only: no sender called, nothing sent.

    Same delivery key already planned/acked in chain is
    suppressed named (dedupe); inside cooldown of the
    last attempt for the key is suppressed named.
    """
    prepared, blockers = _prepare(
        spec, watch_receipt, channel, recipient_ref, now, chain)
    if blockers:
        return DeliveryResult(False, blockers, None, None)
    spec_body, payload, bodies = prepared
    payload_sha = _canonical_sha(payload)
    key = _delivery_key(spec_body["spec_sha256"], payload_sha,
                        channel, recipient_ref)
    same = [b for b in bodies if b["delivery_key"] == key]
    if any(b["state"] in ("planned", "acked", "attempted")
           for b in same):
        receipt = _mint(spec_body, payload, channel,
                        recipient_ref, "suppressed", 0,
                        "encoded", now, bodies,
                        disposition="duplicate_suppressed",
                        cause="duplicate_delivery_key_named")
        return DeliveryResult(True, (), "suppressed", receipt)
    cooldown = spec_body["cooldown_seconds"]
    if cooldown and same and \
            now - same[-1]["created_at"] < cooldown:
        receipt = _mint(spec_body, payload, channel,
                        recipient_ref, "suppressed", 0,
                        "encoded", now, bodies,
                        disposition="cooldown_suppressed",
                        cause="cooldown_violation")
        return DeliveryResult(True, (), "suppressed", receipt)
    receipt = _mint(spec_body, payload, channel, recipient_ref,
                    "planned", 0, "encoded", now, bodies,
                    disposition="planned_only",
                    cause="sender_not_injected_named")
    return DeliveryResult(
        True, ("sender_not_injected_named",), "planned", receipt)


def attempt_delivery(spec: Any, watch_receipt: Any,
                     channel: Any, recipient_ref: Any,
                     now: Any = None, chain: Any = None,
                     sender: Any = None,
                     authorized: Any = False) -> DeliveryResult:
    """Attempt via injected sender only.

    No sender / non-callable / authorized is not exactly
    True (strict bool) / fixture mode: plan-only named,
    sender never called, nothing claimed sent. Sender
    receives summary payload + hash only; its result is
    hashed, never inlined; ack never means fixed.
    """
    prepared, blockers = _prepare(
        spec, watch_receipt, channel, recipient_ref, now, chain)
    if blockers:
        return DeliveryResult(False, blockers, None, None)
    spec_body, payload, bodies = prepared
    planned = plan_delivery(spec_body, watch_receipt, channel,
                            recipient_ref, now, bodies)
    if planned.state == "suppressed":
        return planned
    if spec_body["mode"] == "fixture":
        receipt = _mint(spec_body, payload, channel,
                        recipient_ref, "planned", 0, "encoded",
                        now, bodies, disposition="fixture_plan_only",
                        cause="fixture_sender_never_called")
        return DeliveryResult(
            True, ("fixture_sender_never_called",),
            "planned", receipt)
    if sender is None:
        return planned
    if not callable(sender):
        return DeliveryResult(
            True, ("sender_not_callable",), "planned",
            planned.receipt)
    if authorized is not True:
        return DeliveryResult(
            True, ("not_authorized_named",), "planned",
            planned.receipt)
    payload_sha = _canonical_sha(payload)
    key = _delivery_key(spec_body["spec_sha256"], payload_sha,
                        channel, recipient_ref)
    prior = [b for b in bodies if b["delivery_key"] == key]
    attempt = max([b["attempt"] for b in prior], default=0) + 1
    try:
        result = sender({"payload": copy.deepcopy(payload),
                         "payload_sha256": payload_sha,
                         "channel": channel,
                         "recipient_ref": recipient_ref,
                         "attempt": attempt})
    except Exception:
        result = None
    if not (isinstance(result, dict)
            and result.get("status") in SENDER_STATUSES) \
            or _secret_shaped(result):
        state = "dead_letter" \
            if attempt >= spec_body["max_attempts"] \
            else "nack_failed"
        receipt = _mint(
            spec_body, payload, channel, recipient_ref, state,
            attempt, "handed_off", now, bodies,
            sender_status=None, disposition="sender_rung_down",
            cause="sender_result_invalid_named",
            next_retry_at=None if state == "dead_letter"
            else now + spec_body["cooldown_seconds"])
        return DeliveryResult(True, (), state, receipt,
                              sender_called=True)
    status = result["status"]
    result_sha = _canonical_sha(result)
    ack_ref = result.get("ack_ref") \
        if isinstance(result.get("ack_ref"), str) \
        and _ID.match(result["ack_ref"]) else None
    if status == "acked" and ack_ref:
        state, proof = "acked", "acked"
    elif status in ("delivered", "received"):
        state, proof = "attempted", "received"
    elif status == "handed_off":
        state, proof = "attempted", "handed_off"
    elif status == "partial":
        state, proof = "partial", "received"
    elif attempt >= spec_body["max_attempts"]:
        state, proof = "dead_letter", "handed_off"
    else:
        state, proof = "nack_failed", "handed_off"
    receipt = _mint(
        spec_body, payload, channel, recipient_ref, state,
        attempt, proof, now, bodies,
        ack_ref=ack_ref if state == "acked" else None,
        sender_status=status, sender_result_sha=result_sha,
        disposition="sender_reported",
        cause="ack_is_not_fixed" if state == "acked" else None,
        next_retry_at=now + spec_body["cooldown_seconds"]
        if state in ("nack_failed", "partial") else None)
    return DeliveryResult(True, (), state, receipt,
                          sender_called=True)


_TRANSITIONS = {
    None: {"planned", "suppressed", "attempted", "acked",
           "partial", "nack_failed", "dead_letter"},
    "planned": {"planned", "suppressed", "attempted",
                "acked", "partial", "nack_failed",
                "dead_letter"},
    "attempted": {"attempted", "acked", "partial",
                  "nack_failed", "dead_letter", "suppressed"},
    "partial": {"attempted", "acked", "partial",
                "nack_failed", "dead_letter"},
    "nack_failed": {"attempted", "acked", "partial",
                    "nack_failed", "dead_letter", "planned"},
    "acked": {"suppressed"},
    "dead_letter": {"suppressed", "planned"},
    "suppressed": {"planned", "suppressed", "attempted",
                   "acked", "partial", "nack_failed",
                   "dead_letter"},
}


def verify_delivery_chain(spec: Any, receipts: Any
                          ) -> DeliveryVerdict:
    """Exact re-derivation; rehashed forgery refuses."""
    spec_blockers = verify_delivery_spec(spec)
    if spec_blockers:
        return DeliveryVerdict(False, spec_blockers, {})
    spec_body = _as_body(spec)
    bodies = _chain_bodies(receipts)
    if bodies is None:
        return DeliveryVerdict(False, ("chain_invalid",), {})
    blockers: list[str] = []
    counts = {s: 0 for s in STATES}
    counts["receipts"] = len(bodies)
    counts["sent_receipts"] = 0
    counts["plan_only_receipts"] = 0
    acked_keys: set[str] = set()
    last_state: dict[str, str] = {}
    last_proof: dict[str, int] = {}
    prev_sha = None
    for index, body in enumerate(bodies):
        if body.get("version") != RECEIPT_VERSION \
                or body.get("kind") != RECEIPT_KIND \
                or body.get("spec_sha256") != \
                spec_body["spec_sha256"] \
                or body.get("delivery_id") != \
                spec_body["delivery_id"] \
                or body.get("mode") != spec_body["mode"]:
            blockers.append("chain_link_mismatch")
        if body.get("sequence") != index + 1:
            blockers.append("chain_sequence_broken")
        if body.get("prev_receipt_sha256") != prev_sha:
            blockers.append("chain_link_mismatch")
        prev_sha = body.get("receipt_sha256")
        unsigned = {k: v for k, v in body.items()
                    if k != "receipt_sha256"}
        if body.get("receipt_sha256") != _canonical_sha(unsigned):
            blockers.append("receipt_hash_mismatch")
        if body.get("honesty") != HONESTY:
            blockers.append("forged_claim_present")
        payload = body.get("payload")
        if not isinstance(payload, dict) \
                or set(payload) != set(PAYLOAD_FIELDS) \
                or payload.get("kind") != PAYLOAD_KIND \
                or payload.get("honesty") != HONESTY:
            blockers.append("payload_invalid")
            continue
        if body.get("payload_sha256") != _canonical_sha(payload):
            blockers.append("payload_hash_mismatch")
        key = _delivery_key(spec_body["spec_sha256"],
                            body["payload_sha256"],
                            body.get("channel"),
                            body.get("recipient_ref"))
        if body.get("delivery_key") != key \
                or body.get("dedupe_key") != key:
            blockers.append("delivery_key_mismatch")
        if body.get("channel") not in spec_body["channels"]:
            blockers.append("channel_not_allowlisted")
        if body.get("recipient_ref") not in \
                spec_body["recipient_refs"]:
            blockers.append("recipient_not_allowlisted")
        state = body.get("state")
        if state not in STATES:
            blockers.append("transition_invalid")
            continue
        counts[state] += 1
        proof = body.get("proof_level")
        if proof not in PROOF_LEVELS:
            blockers.append("proof_regression")
            continue
        if state in ("planned", "suppressed"):
            counts["plan_only_receipts"] += 1
            if proof != "encoded" \
                    or body.get("sender_result_sha256") \
                    is not None:
                blockers.append("forged_claim_present")
        else:
            counts["sent_receipts"] += 1
        if spec_body["mode"] == "fixture" and (
                state not in ("planned", "suppressed")
                or proof != "encoded"):
            blockers.append("forged_claim_present")
        if state == "acked":
            if proof != "acked" or not body.get("ack_ref"):
                blockers.append("proof_regression")
            if key in acked_keys:
                blockers.append("duplicate_acked_delivery")
            acked_keys.add(key)
        if state == "partial" and proof == "acked":
            blockers.append("proof_regression")
        prior_state = last_state.get(key)
        if state not in _TRANSITIONS.get(prior_state, set()):
            blockers.append("transition_invalid")
        rank = _PROOF_RANK[proof]
        if rank < last_proof.get(key, 0) \
                and state not in ("planned", "suppressed"):
            blockers.append("proof_regression")
        last_state[key] = state
        last_proof[key] = max(rank, last_proof.get(key, 0))
    return DeliveryVerdict(
        not blockers, tuple(dict.fromkeys(blockers)), counts)


def _import_json(payload: Any):
    if isinstance(payload, (dict, list)):
        return payload, ()
    if not isinstance(payload, str):
        return None, ("import_not_json",)
    def hook(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("dup")
            obj[k] = v
        return obj
    try:
        return json.loads(payload, object_pairs_hook=hook), ()
    except ValueError as exc:
        if str(exc) == "dup":
            return None, ("import_duplicate_json_keys",)
        return None, ("import_not_json",)


def import_delivery_spec(payload: Any) -> SpecResult:
    value, blockers = _import_json(payload)
    if blockers:
        return SpecResult(False, blockers)
    if not isinstance(value, dict):
        return SpecResult(False, ("import_not_an_object",))
    blockers = verify_delivery_spec(value)
    return SpecResult(not blockers, blockers,
                      value if not blockers else None)


def import_delivery_chain(spec: Any, payload: Any
                          ) -> DeliveryVerdict:
    value, blockers = _import_json(payload)
    if blockers:
        return DeliveryVerdict(False, blockers, {})
    if not isinstance(value, list):
        return DeliveryVerdict(False, ("import_not_an_object",), {})
    return verify_delivery_chain(spec, value)


def export_delivery_chain_json(receipts: Any) -> str | None:
    bodies = _chain_bodies(receipts)
    if bodies is None or _secret_shaped(bodies):
        return None
    return json.dumps(bodies, sort_keys=True)


def render_delivery_result(result: DeliveryResult) -> str:
    receipt = result.receipt or {}
    payload = receipt.get("payload") or {}
    return (
        f"delivery-of-audit-watch state={result.state} "
        f"ok={result.ok} blockers={list(result.blockers)} "
        f"outcome={payload.get('outcome')} "
        f"rung_down={payload.get('rung_down')} "
        f"chain_valid={payload.get('chain_valid')} "
        f"totals={payload.get('totals')} "
        "external_send_claimed=false fixed_claimed=false "
        "gating_authorized=false ack/watch never fixed "
        "fixture never live")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Delivery-of-audit-watch plan/verify "
                    "only; sender never injected, no send.")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--watch-json")
    parser.add_argument("--channel")
    parser.add_argument("--recipient-ref")
    parser.add_argument("--chain-json")
    parser.add_argument("--verify-chain-json")
    parser.add_argument("--now", type=int)
    args = parser.parse_args(argv)
    spec = import_delivery_spec(args.spec_json)
    if args.verify_chain_json:
        verdict = import_delivery_chain(
            spec.spec, args.verify_chain_json) if spec.ok \
            else DeliveryVerdict(False, spec.blockers, {})
        out = verdict.as_dict()
        out["sender_not_injected_named"] = True
        print(json.dumps(out, sort_keys=True))
        return 0 if verdict.ok else 2
    watch, blockers = _import_json(args.watch_json or "")
    chain = []
    if args.chain_json:
        chain, chain_blockers = _import_json(args.chain_json)
        if chain_blockers:
            chain = None
    if not spec.ok or blockers or chain is None:
        out = DeliveryResult(
            False, spec.blockers or blockers
            or ("chain_invalid",), None, None).as_dict()
        out["sender_not_injected_named"] = True
        print(json.dumps(out, sort_keys=True))
        return 2
    result = plan_delivery(spec.spec, watch, args.channel,
                           args.recipient_ref, args.now, chain)
    out = result.as_dict()
    out["sender_not_injected_named"] = True
    out["render"] = render_delivery_result(result)
    print(json.dumps(out, sort_keys=True))
    return 0 if result.ok else 2


if __name__ == "__main__":
    sys.exit(main())
