"""Audit + audit-watch + watch-delivery over PR #915.

PR #915 (head 48bef2d12ecbeb5095502b37ed82adc18f1ba0a2)
is the sealed-spec delivery-of-audit-watch over PR #897
audit-watch receipts; it deliberately deferred audit of its
own delivery. This successor is that layer: a sealed audit
spec, a read-only audit recounting PR #915 delivery
receipts through the PR #915 predecessor verify (totals
present-or-null, never zero-filled; closed findings at
sealed zero thresholds; dirty is advisory, never gated),
a watch diffing sealed previous/current audit snapshots
(verify re-derives its events, refusing a forged no_change
even when rehashed), and delivery of the watch summary
through an injected sender only under strict-bool
authorize exactly True. Delivery of this audit-watch is
owed next; ack/watch/audit/delivery is never a fix.

Honesty, always: external_send_claimed=false,
fixed_claimed=false, gating_authorized=false in spec,
audit, watch, delivery receipt, result, render and CLI.
No built-in sender, socket or external send exists here;
a sent/acked state means only that an injected sender
reported that outcome for this watch hash. Fixture mode
is never live (a fixture attempt never calls the sender
and never mints live proof), partial is never acked, a
rung-down or forged-claim event named in a delivery
receipt payload is never cleared by an ack, and
dirty/rung-down/dead-letter state is named, never gated
and never rounded quiet. Receipts are summary-only:
delivery receipts are hashed, never inlined into an
audit; the watch receipt is hashed, never inlined into
its delivery receipt; sender results are hashed, never
inlined. Recipients are masked. Dedupe/cooldown
suppression is named, retry is bounded by the sealed
max_attempts cap into dead_letter, caps refuse named
never clamp, secret-shaped input refuses named and is
never echoed. Unkeyed sha256 is consistency, not
authenticity.

Carry-forward honesty (not fixed here): PR #728's +26
tests stand at 24/26 with failures
test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send named, not claimed
fixed; this layer touches no PR #728 file and its own
forgery/CLI tests assert the non-no-op shapes.

Census 1187 unchanged (no tool registered by this
module), delegated ceiling None (exact pin owed from
CI artifact, never blind-pinned or raised), baseline
16/171 unchanged, ceilings never raised.

CLI audit/watch/plan/verify only (no --send/--apply/
--write): --spec-json with --delivery-spec-json and
--chain-json audits; --current-audit-json with optional
--previous-audit-json watches; --plan-watch-json with
--channel/--recipient-ref plans watch delivery;
--verify-audit-json / --verify-watch-json /
--verify-delivery-json verify. Sender is never injected
by the CLI; JSON names sender_not_injected_named=true.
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

from nomorals.tools.scp_delivery_of_audit_watch_pr897 import (
    CHANNELS, MODES, STATES,
    verify_delivery_spec as _verify915_spec,
    verify_delivery_chain as _verify915_chain)

__all__ = [
    "CHANNELS", "MODES", "STATES", "FINDINGS", "EVENTS",
    "BLOCKERS", "SpecResult", "AuditResult", "WatchResult",
    "DeliveryResult", "Verdict", "make_audit_spec",
    "verify_audit_spec", "audit_delivery", "verify_audit",
    "watch_audit", "verify_watch", "plan_watch_delivery",
    "attempt_watch_delivery", "verify_watch_delivery_chain",
    "import_audit_spec", "export_receipt_json",
    "render_result", "is_known_blocker", "main"]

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

SPEC_KIND = "scp_audit_watch_of_delivery_pr915_spec"
AUDIT_KIND = "scp_audit_watch_of_delivery_pr915_audit"
WATCH_KIND = "scp_audit_watch_of_delivery_pr915_watch"
DELIVERY_KIND = "scp_audit_watch_of_delivery_pr915_delivery"
SENDER_STATUSES = ("delivered", "handed_off", "received",
                   "acked", "partial", "nacked", "failed")
PROOF_LEVELS = ("encoded", "handed_off", "received", "acked")
MAX_ATTEMPTS_CAP = 5
COOLDOWN_CAP_SECONDS = 604800
MAX_CHAIN_RECEIPTS = 500
MAX_RECIPIENTS = 64
THRESHOLDS = {"critical": 0, "high": 0, "medium": 0, "low": 0}

FINDINGS = {
    "empty_delivery_chain": "high",
    "delivery_chain_invalid": "critical",
    "duplicate_acked_delivery": "critical",
    "totals_recount_mismatch": "critical",
    "zero_filled_total": "critical",
    "claimed_totals_invalid": "high",
    "dead_letter_present": "high",
    "sender_rung_down_present": "medium",
    "partial_present": "medium",
    "suppressed_present": "low",
    "rung_down_watch_present": "medium",
    "recipient_breach_named": "high",
    "fixture_as_live": "critical",
    "ack_claimed_fixed_named": "critical",
    "forged_claim_named": "critical",
    "fixture_mode_named": "low",
}
EVENTS = {
    "baseline": "low", "no_change": "low",
    "new_finding": "high", "finding_resolved": "low",
    "finding_growth": "high", "critical_present": "critical",
    "recovered": "low", "rung_down": "medium",
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "forged_claim_present": "critical",
}
HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "built_in_send": False,
    "external_send_claimed": False,
    "fixed_claimed": False,
    "gating_authorized": False,
    "ack_means_fixed": False,
    "watch_means_fixed": False,
    "audit_means_fixed": False,
    "fixture_never_live": True,
    "partial_never_acked": True,
    "recipient_breach_never_cleared_by_ack": True,
    "dirty_advisory_never_gated": True,
    "totals_present_or_null_never_zero_filled": True,
    "keys_rederived_mismatch_refuses": True,
    "summary_only_no_inline_receipts": True,
    "sender_result_hashed_never_inlined": True,
    "recipient_masked": True,
}
SPEC_FIELDS = frozenset({
    "version", "kind", "audit_id", "mode", "channels",
    "recipient_refs", "max_attempts", "cooldown_seconds",
    "thresholds", "honesty", "spec_sha256"})
AUDIT_FIELDS = frozenset({
    "version", "kind", "audit_id", "spec_sha256",
    "delivery_spec_sha256", "delivery_chain_sha256",
    "snapshot", "findings", "verdict", "valid",
    "created_at", "honesty", "receipt_sha256"})
WATCH_FIELDS = frozenset({
    "version", "kind", "audit_id", "spec_sha256",
    "previous_audit_sha256", "current_audit_sha256",
    "snapshot", "carried_snapshot", "events", "outcome",
    "rung_down", "created_at", "honesty", "receipt_sha256"})
DELIVERY_FIELDS = frozenset({
    "version", "kind", "audit_id", "spec_sha256",
    "sequence", "prev_receipt_sha256", "delivery_key",
    "dedupe_key", "channel", "recipient_ref",
    "recipient_masked", "mode", "state", "attempt",
    "proof_level", "ack_ref", "sender_status",
    "sender_result_sha256", "disposition", "cause",
    "watch_receipt_sha256", "watch_outcome", "event_names",
    "payload_sha256", "created_at", "next_retry_at",
    "honesty", "receipt_sha256"})
BLOCKERS = frozenset({
    "secret_like_input_refused", "spec_missing",
    "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_honesty_mismatch", "spec_thresholds_mismatch",
    "audit_id_malformed", "mode_unknown",
    "channels_invalid", "recipient_refs_invalid",
    "max_attempts_invalid", "cooldown_invalid",
    "delivery_spec_invalid", "chain_invalid",
    "chain_too_large", "now_invalid",
    "audit_missing", "audit_not_a_dict",
    "audit_field_set_mismatch", "audit_hash_mismatch",
    "audit_honesty_mismatch", "audit_rederive_mismatch",
    "watch_missing", "watch_not_a_dict",
    "watch_field_set_mismatch", "watch_hash_mismatch",
    "watch_honesty_mismatch", "watch_events_mismatch",
    "channel_not_allowlisted", "recipient_not_allowlisted",
    "recipient_ref_malformed", "sender_not_injected_named",
    "sender_not_callable", "not_authorized_named",
    "fixture_sender_never_called", "import_not_json",
    "import_duplicate_json_keys", "import_not_an_object",
    "receipt_hash_mismatch", "delivery_key_mismatch",
    "payload_hash_mismatch", "chain_link_mismatch",
    "chain_sequence_broken", "transition_invalid",
    "proof_regression", "forged_claim_present",
    "duplicate_acked_delivery"})
_PREFIXES = ("spec_unknown_field:", "spec_missing_field:",
             "receipt_unknown_field:", "receipt_missing_field:")


def is_known_blocker(blocker: Any) -> bool:
    return isinstance(blocker, str) and bool(blocker) and (
        blocker in BLOCKERS or any(
            blocker.startswith(p) for p in _PREFIXES))


def _sha(body: Any) -> str | None:
    try:
        raw = json.dumps(body, sort_keys=True,
                         separators=(",", ":"),
                         ensure_ascii=False).encode()
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(raw).hexdigest()


def _body(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    for attr in ("receipt", "spec", "audit", "watch"):
        inner = getattr(value, attr, None)
        if isinstance(inner, dict):
            return inner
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


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in body.items()
            if k != "receipt_sha256"}
    body["receipt_sha256"] = _sha(body)
    return body


@dataclass(frozen=True)
class SpecResult:
    ok: bool
    blockers: tuple[str, ...]
    spec: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "spec": copy.deepcopy(self.spec),
                "sender_called": False,
                "sender_not_injected_named": True,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class AuditResult:
    ok: bool
    blockers: tuple[str, ...]
    receipt: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "receipt": copy.deepcopy(self.receipt),
                "verdict": (self.receipt or {}).get("verdict"),
                "sender_called": False,
                "sender_not_injected_named": True,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class WatchResult:
    ok: bool
    blockers: tuple[str, ...]
    receipt: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "receipt": copy.deepcopy(self.receipt),
                "outcome": (self.receipt or {}).get("outcome"),
                "sender_called": False,
                "sender_not_injected_named": True,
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
class Verdict:
    ok: bool
    blockers: tuple[str, ...]
    counts: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "counts": copy.deepcopy(self.counts),
                "sender_called": False,
                "sender_not_injected_named": True,
                "external_send_claimed": False,
                "fixed_claimed": False,
                "gating_authorized": False,
                "honesty": dict(HONESTY)}


def make_audit_spec(audit_id: Any, channels: Any,
                    recipient_refs: Any, mode: Any = "live",
                    max_attempts: Any = 3,
                    cooldown_seconds: Any = 0) -> SpecResult:
    """Sealed spec; caps refuse named, never clamp."""
    if _secret_shaped([audit_id, channels, recipient_refs]):
        return SpecResult(False, ("secret_like_input_refused",))
    blockers: list[str] = []
    if not (isinstance(audit_id, str) and _ID.match(audit_id)):
        blockers.append("audit_id_malformed")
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
    spec = {"version": 1, "kind": SPEC_KIND,
            "audit_id": audit_id, "mode": mode,
            "channels": list(channels),
            "recipient_refs": list(recipient_refs),
            "max_attempts": max_attempts,
            "cooldown_seconds": cooldown_seconds,
            "thresholds": dict(THRESHOLDS),
            "honesty": dict(HONESTY)}
    spec["spec_sha256"] = _sha(spec)
    return SpecResult(True, (), spec)


def verify_audit_spec(spec: Any) -> tuple[str, ...]:
    if spec is None:
        return ("spec_missing",)
    if _secret_shaped(spec):
        return ("secret_like_input_refused",)
    body = _body(spec)
    if body is None:
        return ("spec_not_a_dict",)
    blockers: list[str] = []
    for f in sorted(set(body) - SPEC_FIELDS):
        blockers.append(f"spec_unknown_field:{f}")
    for f in sorted(SPEC_FIELDS - set(body)):
        blockers.append(f"spec_missing_field:{f}")
    if body.get("version") != 1:
        blockers.append("spec_version_unknown")
    if body.get("kind") != SPEC_KIND:
        blockers.append("spec_kind_unknown")
    if body.get("honesty") != HONESTY:
        blockers.append("spec_honesty_mismatch")
    if body.get("thresholds") != THRESHOLDS:
        blockers.append("spec_thresholds_mismatch")
    rebuilt = make_audit_spec(
        body.get("audit_id"), body.get("channels"),
        body.get("recipient_refs"), body.get("mode"),
        body.get("max_attempts"), body.get("cooldown_seconds"))
    if not rebuilt.ok:
        blockers.extend(rebuilt.blockers)
    unsigned = {k: v for k, v in body.items()
                if k != "spec_sha256"}
    if body.get("spec_sha256") != _sha(unsigned):
        blockers.append("spec_hash_mismatch")
    return tuple(dict.fromkeys(blockers))


def _chain_bodies(chain: Any) -> list[dict[str, Any]] | None:
    if chain is None:
        return []
    if not isinstance(chain, (list, tuple)):
        return None
    if len(chain) > MAX_CHAIN_RECEIPTS:
        return None
    bodies = []
    for entry in chain:
        body = _body(entry)
        if body is None:
            return None
        bodies.append(body)
    return bodies


def _audit_snapshot(spec: dict[str, Any],
                    delivery_spec: dict[str, Any],
                    bodies: list[dict[str, Any]],
                    claimed_totals: Any):
    """Recount + closed findings; totals present-or-null."""
    verdict = _verify915_chain(delivery_spec, bodies)
    totals: dict[str, Any] = {"receipts": len(bodies) or None}
    for state in STATES:
        n = sum(1 for b in bodies if b.get("state") == state)
        totals[state] = n or None
    totals["sent_receipts"] = sum(
        1 for b in bodies if b.get("state") in (
            "attempted", "acked", "partial",
            "nack_failed", "dead_letter")) or None
    totals["plan_only_receipts"] = sum(
        1 for b in bodies if b.get("state") in (
            "planned", "suppressed")) or None
    findings: set[str] = set()
    if not bodies:
        findings.add("empty_delivery_chain")
    if not verdict.ok:
        findings.add("delivery_chain_invalid")
        if "duplicate_acked_delivery" in verdict.blockers:
            findings.add("duplicate_acked_delivery")
        if "forged_claim_present" in verdict.blockers:
            findings.add("forged_claim_named")
    if totals["dead_letter"]:
        findings.add("dead_letter_present")
    if totals["partial"]:
        findings.add("partial_present")
    if totals["suppressed"]:
        findings.add("suppressed_present")
    for b in bodies:
        if b.get("disposition") == "sender_rung_down":
            findings.add("sender_rung_down_present")
        payload = b.get("payload") \
            if isinstance(b.get("payload"), dict) else {}
        events = [e.get("event") for e in
                  payload.get("events") or []
                  if isinstance(e, dict)]
        if "rung_down" in events or \
                payload.get("outcome") == "rung_down" or \
                payload.get("rung_down") is True:
            findings.add("rung_down_watch_present")
        if "fixture_as_live" in events or \
                payload.get("fixture_as_live_named"):
            findings.add("fixture_as_live")
        if "ack_counted_as_fixed" in events or \
                payload.get("ack_claimed_fixed_named"):
            findings.add("ack_claimed_fixed_named")
        if "forged_claim_present" in events or \
                payload.get("forged_claim_named"):
            findings.add("forged_claim_named")
        if b.get("cause") == "ack_is_not_fixed" and \
                b.get("state") != "acked":
            findings.add("ack_claimed_fixed_named")
    if delivery_spec.get("mode") == "fixture":
        findings.add("fixture_mode_named")
        if totals["sent_receipts"]:
            findings.add("fixture_as_live")
    if claimed_totals is not None:
        if not isinstance(claimed_totals, dict) or not all(
                k in totals and (v is None or _is_count(v))
                for k, v in claimed_totals.items()):
            findings.add("claimed_totals_invalid")
        else:
            for k, v in claimed_totals.items():
                if v == 0 and totals[k] is None:
                    findings.add("zero_filled_total")
                elif v != totals[k]:
                    findings.add("totals_recount_mismatch")
    codes = sorted(findings)
    severity_counts: dict[str, Any] = {}
    for sev in THRESHOLDS:
        n = sum(1 for c in codes if FINDINGS[c] == sev)
        severity_counts[sev] = n or None
    dirty = any((severity_counts[s] or 0) > THRESHOLDS[s]
                for s in THRESHOLDS)
    snapshot = {
        "totals": totals,
        "finding_codes": codes,
        "severity_counts": severity_counts,
        "delivery_mode": delivery_spec.get("mode"),
        "audit_mode": spec["mode"],
        "chain_valid": verdict.ok,
        "chain_blockers": list(verdict.blockers),
        "acked_keys": len({b.get("delivery_key")
                           for b in bodies
                           if b.get("state") == "acked"}),
    }
    return snapshot, codes, dirty, verdict


def audit_delivery(spec: Any, delivery_spec: Any,
                   receipts: Any, claimed_totals: Any = None,
                   now: Any = None) -> AuditResult:
    """Read-only audit; dirty advisory, never gated."""
    if _secret_shaped([spec, delivery_spec, receipts,
                       claimed_totals]):
        return AuditResult(False, ("secret_like_input_refused",))
    blockers = verify_audit_spec(spec)
    if blockers:
        return AuditResult(False, blockers)
    if _verify915_spec(delivery_spec):
        return AuditResult(False, ("delivery_spec_invalid",))
    if not _is_count(now):
        return AuditResult(False, ("now_invalid",))
    bodies = _chain_bodies(receipts)
    if bodies is None:
        return AuditResult(False, ("chain_invalid",))
    spec_body, dspec = _body(spec), _body(delivery_spec)
    snapshot, codes, dirty, verdict = _audit_snapshot(
        spec_body, dspec, bodies, claimed_totals)
    receipt = _seal({
        "version": 1, "kind": AUDIT_KIND,
        "audit_id": spec_body["audit_id"],
        "spec_sha256": spec_body["spec_sha256"],
        "delivery_spec_sha256": dspec["spec_sha256"],
        "delivery_chain_sha256": _sha(
            [b.get("receipt_sha256") for b in bodies]),
        "snapshot": snapshot,
        "findings": [{"code": c, "severity": FINDINGS[c]}
                     for c in codes],
        "verdict": "dirty" if dirty else "clean",
        "valid": verdict.ok,
        "created_at": now, "honesty": dict(HONESTY)})
    return AuditResult(True, (), receipt)


def _check_receipt(body: Any, fields: frozenset, kind: str,
                   prefix: str) -> tuple[str, ...]:
    if body is None:
        return (f"{prefix}_missing",)
    if _secret_shaped(body):
        return ("secret_like_input_refused",)
    parsed = _body(body)
    if parsed is None:
        return (f"{prefix}_not_a_dict",)
    blockers: list[str] = []
    if set(parsed) != set(fields):
        blockers.append(f"{prefix}_field_set_mismatch")
    if parsed.get("kind") != kind or parsed.get("version") != 1:
        blockers.append(f"{prefix}_field_set_mismatch")
    unsigned = {k: v for k, v in parsed.items()
                if k != "receipt_sha256"}
    if parsed.get("receipt_sha256") != _sha(unsigned):
        blockers.append(f"{prefix}_hash_mismatch")
    if parsed.get("honesty") != HONESTY:
        blockers.append(f"{prefix}_honesty_mismatch")
    return tuple(dict.fromkeys(blockers))


def verify_audit(spec: Any, audit_receipt: Any,
                 delivery_spec: Any, receipts: Any,
                 claimed_totals: Any = None) -> Verdict:
    """Re-derive the audit; rehashed forgery refuses."""
    blockers = list(verify_audit_spec(spec))
    blockers.extend(_check_receipt(
        audit_receipt, AUDIT_FIELDS, AUDIT_KIND, "audit"))
    if blockers:
        return Verdict(False, tuple(dict.fromkeys(blockers)), {})
    body = _body(audit_receipt)
    rebuilt = audit_delivery(spec, delivery_spec, receipts,
                             claimed_totals,
                             now=body.get("created_at"))
    if not rebuilt.ok:
        return Verdict(False, rebuilt.blockers, {})
    if rebuilt.receipt != body:
        return Verdict(False, ("audit_rederive_mismatch",),
                       {"verdict": body.get("verdict")})
    return Verdict(True, (), {
        "verdict": body["verdict"], "valid": body["valid"],
        "findings": len(body["findings"])})


def _watch_events(previous: dict[str, Any] | None,
                  current: dict[str, Any]) -> list[dict[str, Any]]:
    cur_codes = set(current["finding_codes"])
    events: list[str] = []
    if previous is None:
        events.append("baseline")
    else:
        prev_codes = set(previous["finding_codes"])
        if cur_codes == prev_codes and \
                current["totals"] == previous["totals"]:
            events.append("no_change")
        if cur_codes - prev_codes:
            events.append("new_finding")
        if prev_codes - cur_codes:
            events.append("finding_resolved")
        if len(cur_codes) > len(prev_codes):
            events.append("finding_growth")
        if prev_codes and not cur_codes:
            events.append("recovered")
    if any(FINDINGS[c] == "critical" for c in cur_codes):
        events.append("critical_present")
    if "fixture_as_live" in cur_codes:
        events.append("fixture_as_live")
    if "ack_claimed_fixed_named" in cur_codes:
        events.append("ack_counted_as_fixed")
    if "forged_claim_named" in cur_codes:
        events.append("forged_claim_present")
    if cur_codes & {"dead_letter_present",
                    "sender_rung_down_present",
                    "rung_down_watch_present",
                    "empty_delivery_chain"}:
        events.append("rung_down")
    return [{"event": e, "severity": EVENTS[e],
             "alert": EVENTS[e] in ("high", "critical")}
            for e in dict.fromkeys(events)]


def watch_audit(spec: Any, previous_audit: Any,
                current_audit: Any,
                now: Any = None) -> WatchResult:
    """Watch diffing sealed audit snapshots; summary only."""
    blockers = list(verify_audit_spec(spec))
    if current_audit is None:
        # Rung-down watch: named, never rounded quiet.
        if blockers:
            return WatchResult(False, tuple(blockers))
        if not _is_count(now):
            return WatchResult(False, ("now_invalid",))
        spec_body = _body(spec)
        snapshot = None
        events = [{"event": "rung_down", "severity": "medium",
                   "alert": False}]
        receipt = _seal({
            "version": 1, "kind": WATCH_KIND,
            "audit_id": spec_body["audit_id"],
            "spec_sha256": spec_body["spec_sha256"],
            "previous_audit_sha256": None,
            "current_audit_sha256": None,
            "snapshot": snapshot, "carried_snapshot": None,
            "events": events, "outcome": "rung_down",
            "rung_down": True, "created_at": now,
            "honesty": dict(HONESTY)})
        return WatchResult(True, (), receipt)
    blockers.extend(_check_receipt(
        current_audit, AUDIT_FIELDS, AUDIT_KIND, "audit"))
    prev_body = None
    if previous_audit is not None:
        blockers.extend(_check_receipt(
            previous_audit, AUDIT_FIELDS, AUDIT_KIND, "audit"))
        prev_body = _body(previous_audit)
    if blockers:
        return WatchResult(False, tuple(dict.fromkeys(blockers)))
    if not _is_count(now):
        return WatchResult(False, ("now_invalid",))
    spec_body, cur = _body(spec), _body(current_audit)
    if cur.get("spec_sha256") != spec_body["spec_sha256"] or (
            prev_body and prev_body.get("spec_sha256")
            != spec_body["spec_sha256"]):
        return WatchResult(False, ("audit_rederive_mismatch",))
    prev_snap = prev_body["snapshot"] if prev_body else None
    events = _watch_events(prev_snap, cur["snapshot"])
    outcome = "alert" if any(e["alert"] for e in events) \
        else "quiet"
    receipt = _seal({
        "version": 1, "kind": WATCH_KIND,
        "audit_id": spec_body["audit_id"],
        "spec_sha256": spec_body["spec_sha256"],
        "previous_audit_sha256":
            prev_body["receipt_sha256"] if prev_body else None,
        "current_audit_sha256": cur["receipt_sha256"],
        "snapshot": copy.deepcopy(cur["snapshot"]),
        "carried_snapshot": copy.deepcopy(prev_snap),
        "events": events, "outcome": outcome,
        "rung_down": False, "created_at": now,
        "honesty": dict(HONESTY)})
    return WatchResult(True, (), receipt)


def verify_watch(spec: Any, watch_receipt: Any,
                 previous_audit: Any = None,
                 current_audit: Any = None) -> Verdict:
    """Re-derive watch events from sealed snapshots."""
    blockers = list(verify_audit_spec(spec))
    blockers.extend(_check_receipt(
        watch_receipt, WATCH_FIELDS, WATCH_KIND, "watch"))
    if blockers:
        return Verdict(False, tuple(dict.fromkeys(blockers)), {})
    body = _body(watch_receipt)
    if current_audit is not None or previous_audit is not None:
        rebuilt = watch_audit(spec, previous_audit,
                              current_audit,
                              now=body.get("created_at"))
        if not rebuilt.ok or rebuilt.receipt != body:
            return Verdict(False, ("watch_events_mismatch",), {})
        return Verdict(True, (), {"outcome": body["outcome"]})
    # Snapshot-only re-derivation (receipt-only verify).
    if body.get("rung_down") is True:
        expected = [{"event": "rung_down",
                     "severity": "medium", "alert": False}]
        if body.get("snapshot") is not None or \
                body.get("events") != expected or \
                body.get("outcome") != "rung_down":
            return Verdict(False, ("watch_events_mismatch",), {})
        return Verdict(True, (), {"outcome": "rung_down"})
    snapshot = body.get("snapshot")
    if not isinstance(snapshot, dict) or \
            not isinstance(snapshot.get("finding_codes"), list) \
            or any(c not in FINDINGS
                   for c in snapshot["finding_codes"]):
        return Verdict(False, ("watch_events_mismatch",), {})
    carried = body.get("carried_snapshot")
    if carried is not None and (
            not isinstance(carried, dict)
            or any(c not in FINDINGS
                   for c in carried.get("finding_codes", []))):
        return Verdict(False, ("watch_events_mismatch",), {})
    expected = _watch_events(carried, snapshot)
    outcome = "alert" if any(e["alert"] for e in expected) \
        else "quiet"
    if body.get("events") != expected or \
            body.get("outcome") != outcome:
        return Verdict(False, ("watch_events_mismatch",), {})
    return Verdict(True, (), {"outcome": outcome})


def _delivery_key(spec_sha: str, watch_sha: str,
                  channel: str, recipient_ref: str) -> str:
    return _sha({"spec_sha256": spec_sha,
                 "watch_receipt_sha256": watch_sha,
                 "channel": channel,
                 "recipient_ref": recipient_ref})


def _payload_sha(watch: dict[str, Any]) -> str:
    return _sha({"watch_receipt_sha256":
                 watch["receipt_sha256"],
                 "outcome": watch.get("outcome"),
                 "event_names": [e["event"]
                                 for e in watch["events"]]})


def _mint(spec: dict[str, Any], watch: dict[str, Any],
          channel: str, recipient_ref: str, state: str,
          attempt: int, proof: str, now: int,
          chain: list[dict[str, Any]], **kw: Any):
    key = _delivery_key(spec["spec_sha256"],
                        watch["receipt_sha256"], channel,
                        recipient_ref)
    return _seal({
        "version": 1, "kind": DELIVERY_KIND,
        "audit_id": spec["audit_id"],
        "spec_sha256": spec["spec_sha256"],
        "sequence": len(chain) + 1,
        "prev_receipt_sha256": chain[-1]["receipt_sha256"]
        if chain else None,
        "delivery_key": key, "dedupe_key": key,
        "channel": channel, "recipient_ref": recipient_ref,
        "recipient_masked": recipient_ref[:8] + "…",
        "mode": spec["mode"], "state": state,
        "attempt": attempt, "proof_level": proof,
        "ack_ref": kw.get("ack_ref"),
        "sender_status": kw.get("sender_status"),
        "sender_result_sha256": kw.get("sender_result_sha"),
        "disposition": kw.get("disposition"),
        "cause": kw.get("cause"),
        "watch_receipt_sha256": watch["receipt_sha256"],
        "watch_outcome": watch.get("outcome"),
        "event_names": [e["event"] for e in watch["events"]],
        "payload_sha256": _payload_sha(watch),
        "created_at": now,
        "next_retry_at": kw.get("next_retry_at"),
        "honesty": dict(HONESTY)})


def _prepare(spec: Any, watch_receipt: Any, channel: Any,
             recipient_ref: Any, now: Any, chain: Any):
    if _secret_shaped([spec, watch_receipt, channel,
                       recipient_ref]):
        return None, ("secret_like_input_refused",)
    blockers = verify_audit_spec(spec)
    if blockers:
        return None, blockers
    verdict = verify_watch(spec, watch_receipt)
    if not verdict.ok:
        return None, verdict.blockers
    spec_body, watch = _body(spec), _body(watch_receipt)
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
    if bodies is None or any(
            set(b) != set(DELIVERY_FIELDS) for b in bodies):
        return None, ("chain_invalid",)
    if bodies:
        chain_verdict = verify_watch_delivery_chain(
            spec_body, bodies)
        if not chain_verdict.ok:
            return None, chain_verdict.blockers
        if now < bodies[-1]["created_at"]:
            return None, ("now_invalid",)
    return (spec_body, watch, bodies), ()


def plan_watch_delivery(spec: Any, watch_receipt: Any,
                        channel: Any, recipient_ref: Any,
                        now: Any = None,
                        chain: Any = None) -> DeliveryResult:
    """Plan only; dedupe/cooldown suppression named."""
    prepared, blockers = _prepare(
        spec, watch_receipt, channel, recipient_ref, now, chain)
    if blockers:
        return DeliveryResult(False, blockers, None, None)
    spec_body, watch, bodies = prepared
    key = _delivery_key(spec_body["spec_sha256"],
                        watch["receipt_sha256"], channel,
                        recipient_ref)
    same = [b for b in bodies if b["delivery_key"] == key]
    if any(b["state"] in ("planned", "acked", "attempted")
           for b in same):
        receipt = _mint(spec_body, watch, channel,
                        recipient_ref, "suppressed", 0,
                        "encoded", now, bodies,
                        disposition="duplicate_suppressed",
                        cause="duplicate_delivery_key_named")
        return DeliveryResult(True, (), "suppressed", receipt)
    cooldown = spec_body["cooldown_seconds"]
    if cooldown and same and \
            now - same[-1]["created_at"] < cooldown:
        receipt = _mint(spec_body, watch, channel,
                        recipient_ref, "suppressed", 0,
                        "encoded", now, bodies,
                        disposition="cooldown_suppressed",
                        cause="cooldown_violation")
        return DeliveryResult(True, (), "suppressed", receipt)
    receipt = _mint(spec_body, watch, channel, recipient_ref,
                    "planned", 0, "encoded", now, bodies,
                    disposition="planned_only",
                    cause="sender_not_injected_named")
    return DeliveryResult(
        True, ("sender_not_injected_named",), "planned", receipt)


def attempt_watch_delivery(spec: Any, watch_receipt: Any,
                           channel: Any, recipient_ref: Any,
                           now: Any = None, chain: Any = None,
                           sender: Any = None,
                           authorized: Any = False
                           ) -> DeliveryResult:
    """Injected sender only, strict-bool authorize.

    No sender / non-callable / authorized is not exactly
    True / fixture: plan-only named, sender never called.
    Sender receives the watch summary hash + event names
    only; its result is hashed, never inlined; ack never
    means fixed; retry bounds into dead_letter.
    """
    prepared, blockers = _prepare(
        spec, watch_receipt, channel, recipient_ref, now, chain)
    if blockers:
        return DeliveryResult(False, blockers, None, None)
    spec_body, watch, bodies = prepared
    planned = plan_watch_delivery(
        spec_body, watch, channel, recipient_ref, now, bodies)
    if planned.state == "suppressed":
        return planned
    if spec_body["mode"] == "fixture":
        receipt = _mint(spec_body, watch, channel,
                        recipient_ref, "planned", 0, "encoded",
                        now, bodies,
                        disposition="fixture_plan_only",
                        cause="fixture_sender_never_called")
        return DeliveryResult(
            True, ("fixture_sender_never_called",),
            "planned", receipt)
    if sender is None:
        return planned
    if not callable(sender):
        return DeliveryResult(True, ("sender_not_callable",),
                              "planned", planned.receipt)
    if authorized is not True:
        return DeliveryResult(True, ("not_authorized_named",),
                              "planned", planned.receipt)
    key = _delivery_key(spec_body["spec_sha256"],
                        watch["receipt_sha256"], channel,
                        recipient_ref)
    prior = [b for b in bodies if b["delivery_key"] == key]
    attempt = max([b["attempt"] for b in prior], default=0) + 1
    try:
        result = sender({
            "watch_receipt_sha256": watch["receipt_sha256"],
            "watch_outcome": watch.get("outcome"),
            "event_names": [e["event"]
                            for e in watch["events"]],
            "payload_sha256": _payload_sha(watch),
            "channel": channel,
            "recipient_masked": recipient_ref[:8] + "…",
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
            spec_body, watch, channel, recipient_ref, state,
            attempt, "handed_off", now, bodies,
            disposition="sender_rung_down",
            cause="sender_result_invalid_named",
            next_retry_at=None if state == "dead_letter"
            else now + spec_body["cooldown_seconds"])
        return DeliveryResult(True, (), state, receipt,
                              sender_called=True)
    status = result["status"]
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
        spec_body, watch, channel, recipient_ref, state,
        attempt, proof, now, bodies,
        ack_ref=ack_ref if state == "acked" else None,
        sender_status=status, sender_result_sha=_sha(result),
        disposition="sender_reported",
        cause="ack_is_not_fixed" if state == "acked" else None,
        next_retry_at=now + spec_body["cooldown_seconds"]
        if state in ("nack_failed", "partial") else None)
    return DeliveryResult(True, (), state, receipt,
                          sender_called=True)


_TRANSITIONS = {
    None: set(STATES),
    "planned": set(STATES),
    "attempted": {"attempted", "acked", "partial",
                  "nack_failed", "dead_letter", "suppressed"},
    "partial": {"attempted", "acked", "partial",
                "nack_failed", "dead_letter"},
    "nack_failed": {"attempted", "acked", "partial",
                    "nack_failed", "dead_letter", "planned",
                    "suppressed"},
    "acked": {"suppressed"},
    "dead_letter": {"suppressed", "planned"},
    "suppressed": set(STATES),
}
_PROOF_RANK = {n: i for i, n in enumerate(PROOF_LEVELS)}


def verify_watch_delivery_chain(spec: Any, receipts: Any
                                ) -> Verdict:
    """Exact re-derivation; rehashed forgery refuses."""
    blockers = list(verify_audit_spec(spec))
    if blockers:
        return Verdict(False, tuple(blockers), {})
    spec_body = _body(spec)
    bodies = _chain_bodies(receipts)
    if bodies is None or any(
            set(b) != set(DELIVERY_FIELDS) for b in bodies):
        return Verdict(False, ("chain_invalid",), {})
    counts = {s: 0 for s in STATES}
    counts["receipts"] = len(bodies)
    acked_keys: set[str] = set()
    last_state: dict[str, str] = {}
    last_proof: dict[str, int] = {}
    prev_sha = None
    for index, body in enumerate(bodies):
        if body.get("kind") != DELIVERY_KIND or \
                body.get("spec_sha256") != \
                spec_body["spec_sha256"] or \
                body.get("audit_id") != spec_body["audit_id"] \
                or body.get("mode") != spec_body["mode"]:
            blockers.append("chain_link_mismatch")
        if body.get("sequence") != index + 1:
            blockers.append("chain_sequence_broken")
        if body.get("prev_receipt_sha256") != prev_sha:
            blockers.append("chain_link_mismatch")
        prev_sha = body.get("receipt_sha256")
        unsigned = {k: v for k, v in body.items()
                    if k != "receipt_sha256"}
        if body.get("receipt_sha256") != _sha(unsigned):
            blockers.append("receipt_hash_mismatch")
        if body.get("honesty") != HONESTY:
            blockers.append("forged_claim_present")
        key = _delivery_key(spec_body["spec_sha256"],
                            body.get("watch_receipt_sha256"),
                            body.get("channel"),
                            body.get("recipient_ref"))
        if body.get("delivery_key") != key or \
                body.get("dedupe_key") != key:
            blockers.append("delivery_key_mismatch")
        expected_payload = _sha({
            "watch_receipt_sha256":
                body.get("watch_receipt_sha256"),
            "outcome": body.get("watch_outcome"),
            "event_names": body.get("event_names")})
        if body.get("payload_sha256") != expected_payload:
            blockers.append("payload_hash_mismatch")
        if any(e not in EVENTS
               for e in body.get("event_names") or []):
            blockers.append("forged_claim_present")
        if body.get("channel") not in spec_body["channels"]:
            blockers.append("channel_not_allowlisted")
        if body.get("recipient_ref") not in \
                spec_body["recipient_refs"]:
            blockers.append("recipient_not_allowlisted")
        if body.get("recipient_masked") != \
                str(body.get("recipient_ref"))[:8] + "…":
            blockers.append("forged_claim_present")
        state = body.get("state")
        if state not in STATES:
            blockers.append("transition_invalid")
            continue
        counts[state] += 1
        proof = body.get("proof_level")
        if proof not in PROOF_LEVELS:
            blockers.append("proof_regression")
            continue
        if state in ("planned", "suppressed") and (
                proof != "encoded"
                or body.get("sender_result_sha256") is not None):
            blockers.append("forged_claim_present")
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
        if state not in _TRANSITIONS.get(
                last_state.get(key), set()):
            blockers.append("transition_invalid")
        rank = _PROOF_RANK[proof]
        if rank < last_proof.get(key, 0) and \
                state not in ("planned", "suppressed"):
            blockers.append("proof_regression")
        last_state[key] = state
        last_proof[key] = max(rank, last_proof.get(key, 0))
    return Verdict(not blockers,
                   tuple(dict.fromkeys(blockers)), counts)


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


def import_audit_spec(payload: Any) -> SpecResult:
    value, blockers = _import_json(payload)
    if blockers:
        return SpecResult(False, blockers)
    if not isinstance(value, dict):
        return SpecResult(False, ("import_not_an_object",))
    blockers = verify_audit_spec(value)
    return SpecResult(not blockers, blockers,
                      value if not blockers else None)


def export_receipt_json(receipt: Any) -> str | None:
    body = _body(receipt)
    if body is None or _secret_shaped(body):
        return None
    return json.dumps(body, sort_keys=True)


def render_result(result: Any) -> str:
    receipt = getattr(result, "receipt", None) or {}
    return (
        f"audit-watch-of-delivery-pr915 ok={result.ok} "
        f"blockers={list(result.blockers)} "
        f"verdict={receipt.get('verdict')} "
        f"outcome={receipt.get('outcome')} "
        f"state={receipt.get('state')} "
        "external_send_claimed=false fixed_claimed=false "
        "gating_authorized=false ack/watch/audit never fixed "
        "fixture never live")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit/watch/plan/verify only; sender "
                    "never injected, no send.")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--delivery-spec-json")
    parser.add_argument("--chain-json")
    parser.add_argument("--claimed-json")
    parser.add_argument("--previous-audit-json")
    parser.add_argument("--current-audit-json")
    parser.add_argument("--plan-watch-json")
    parser.add_argument("--channel")
    parser.add_argument("--recipient-ref")
    parser.add_argument("--delivery-chain-json")
    parser.add_argument("--verify-audit-json")
    parser.add_argument("--verify-watch-json")
    parser.add_argument("--verify-delivery-json")
    parser.add_argument("--now", type=int)
    args = parser.parse_args(argv)
    spec = import_audit_spec(args.spec_json)
    def load(raw):
        if raw is None:
            return None, ()
        return _import_json(raw)
    def emit(result):
        out = result.as_dict()
        out["sender_not_injected_named"] = True
        out["render"] = render_result(result)
        print(json.dumps(out, sort_keys=True))
        return 0 if result.ok else 2
    if not spec.ok:
        return emit(AuditResult(False, spec.blockers))
    if args.verify_watch_json:
        watch, b = load(args.verify_watch_json)
        return emit(Verdict(False, b, {}) if b else
                    verify_watch(spec.spec, watch))
    if args.verify_delivery_json:
        chain, b = load(args.verify_delivery_json)
        return emit(Verdict(False, b, {}) if b else
                    verify_watch_delivery_chain(spec.spec, chain))
    if args.plan_watch_json:
        watch, b = load(args.plan_watch_json)
        chain, b2 = load(args.delivery_chain_json)
        if b or b2:
            return emit(DeliveryResult(
                False, b or b2, None, None))
        return emit(plan_watch_delivery(
            spec.spec, watch, args.channel,
            args.recipient_ref, args.now, chain))
    if args.current_audit_json or args.previous_audit_json:
        prev, b = load(args.previous_audit_json)
        cur, b2 = load(args.current_audit_json)
        if b or b2:
            return emit(WatchResult(False, b or b2))
        return emit(watch_audit(spec.spec, prev, cur,
                                now=args.now))
    dspec, b = load(args.delivery_spec_json)
    chain, b2 = load(args.chain_json)
    claimed, b3 = load(args.claimed_json)
    if b or b2 or b3:
        return emit(AuditResult(False, b or b2 or b3))
    if args.verify_audit_json:
        audit, b4 = load(args.verify_audit_json)
        if b4:
            return emit(Verdict(False, b4, {}))
        return emit(verify_audit(spec.spec, audit, dspec,
                                 chain, claimed))
    return emit(audit_delivery(spec.spec, dspec, chain,
                               claimed, now=args.now))


if __name__ == "__main__":
    sys.exit(main())
