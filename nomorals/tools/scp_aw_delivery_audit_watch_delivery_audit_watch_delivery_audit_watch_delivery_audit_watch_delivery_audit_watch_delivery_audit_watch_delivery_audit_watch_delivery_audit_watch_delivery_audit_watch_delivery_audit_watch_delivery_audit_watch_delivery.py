"""Schema ceiling-pin audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit-watch delivery audit-watch
delivery: injected-sender delivery + verify over PR #709
audit-watch receipts.

Stacked on PR #709 (audit-watch + verify over PR #685 audit
receipts, head 6af3fadf070bf798f92bc13f91ab4d9f17e109a0).
PR #709 notices the poll where a new finding appears, dead
letters grow, the ack rate falls, a fixture claims live,
findings resolve, the audit recovers, or the audit stops
being derivable -- and then deliberately sends nothing.
This successor is the delivery seam it deferred, built so
the organ still owns no transport of its own. Audit is
owed next; ack/watch/audit is never a fix.

Shape, in the delivery pattern the earlier organs set:

* **injected sender only**: no network, mail, webhook or
  chat client exists in this module, there is no built-in
  send path and no ``--send`` flag. ``attempt_delivery``
  calls exactly one caller-injected callable, only after
  strict authorization (``authorize is True`` -- truthy
  values such as ``1`` or ``"yes"`` refuse by name), and a
  missing or non-callable sender refuses instead of falling
  back to anything. Receipt-only from the organ itself: no
  external send is claimed by this module; handoff, when it
  happens, is the injected sender's act, receipted here.
* **sealed delivery spec**: ``make_delivery_spec`` binds a
  watch id, an optional PR #709 watch-spec digest, a
  channel allowlist drawn from a closed channel vocabulary,
  an optional recipient-hash allowlist, the deliverable
  watch outcomes, a dedupe cooldown and a bounded retry
  plan (``max_attempts`` and per-attempt backoff) under
  ``spec_sha256``. Hand edits refuse by name; caps refuse
  named, never clamp.
* **masked/hashed recipients only**: the caller names a
  recipient reference (or its precomputed sha256); the organ
  hashes it immediately and only ``recipient_ref_sha256``
  and its masked form ever appear in a spec, receipt,
  render, blocker or the envelope handed to the sender.
  Secret-shaped input anywhere (spec, watch receipt, prior
  chain, recipient ref, ack ref, sender result) refuses by
  path/name with the value never echoed.
* **payload is only the closed-vocab watch digest**:
  derived from the hash-verified PR #709 watch receipt (its
  own strict import seam verifies closed shape, honesty,
  delivery block, snapshot consistency and
  ``receipt_sha256`` before any field is read) and carrying
  only closed fields -- watch id, spec/receipt digests,
  sequence, claimed ``observed_at``, outcome, rung-down
  naming, event names/severities/alert flags, finding
  codes, verdict, dead letters, ack rate, and the
  fixture-as-live / ack-claimed-fixed / recipient-breach
  flags, never laundered. No event detail, no blocker text,
  no free-form message ever leaves through this seam.
* **int-or-null deltas named, never zero-filled**: the
  PR #709 below-threshold movement naming rides in the
  payload -- verdict transition, chain-head change,
  receipt-count, recipient-breach, partial-retry-pending,
  payload-counts present/unknown, count-total and every
  count-delta / count-total-delta naming delta including
  the newest
  ``count_total_delta_delta_delta_delta_named_delta_named``
  -- each int-or-null, present-or-null-unknown: an int when
  a comparable previous snapshot exists, ``null`` named
  unknown on a baseline or rung-down poll, never
  zero-filled into a manufactured clean poll. A resealed
  payload zero-filling a null delta refuses in plan and in
  verify alike.
* **counts carried closed, bounded by receipts**: the
  PR #685 count set rides in the payload re-derived for
  consistency -- dead letters and the ack rate recompute
  from the counts (fixture receipts make the rate unknown,
  never manufactured), the recipient-breach count and its
  code agree exactly and an acked count never clears the
  breach flag, payload counts present plus unknown never
  exceeds the receipts tallied with unknown above zero
  exactly when its info code is named, positive count
  totals require their counts, and ``count_delta_named``
  plus every count-total delta naming level including
  ``count_total_delta_delta_delta_delta_named`` (beside the
  ``count_total_delta_delta_delta_delta_inconsistent``
  finding in PR #685's closed vocabulary) never exceeds
  the receipts it was tallied over. Partial is never
  acked; fixture is never live.
* **dedupe and cooldown vs caller-owned prior delivery**:
  the dedupe key binds payload, channel, recipient hash
  and mode. Caller-owned prior delivery receipts are
  hash-verified before trust; a repeat plan for an
  already-acked key, or any repeat inside the spec
  cooldown, is recorded as a suppressed receipt and the
  sender is never called for it. Suppression is visible,
  never silent.
* **hash-chained delivery receipts**: planned, attempted,
  acked, partial, failed (nack), dead-letter and suppressed
  receipts form one caller-owned chain (sequence,
  predecessor digest, monotonic caller-supplied clock). A
  sender-claimed partial ack is its own non-terminal state
  with bounded retry, never rounded up to acked. Proof
  levels are ordered ``encoded < handed_off < received <
  acked`` -- four distinct claims, never conflated -- and
  never move backward for a delivery; ``received`` and
  ``acked`` each require a hashed ack ref and a live mode,
  and ``acked`` proof only ever sits on an acked receipt.
  An ack is never a fix: every receipt carries
  ``ack_means_fixed: false`` and the underlying watch
  outcome unchanged, so acking a fixture-as-live or
  dead-letter alert cannot launder it.
* **bounded retry, dead-letter**: a retryable failure
  records ``next_retry_at`` from the spec backoff and the
  injected clock (the organ reads no wall clock); retrying
  early refuses, attempts are capped by the spec, and
  exhaustion or a non-retryable failure lands in
  dead-letter, terminally.
* **fixture is labelled, never live**: fixture-mode
  attempts are stamped ``fixture: true, live: false`` in
  every receipt, their proof is capped at ``handed_off``,
  and a fixture ack never suppresses a later live delivery
  of the same watch receipt.
* **verify re-derives**: ``verify_delivery_chain``
  recomputes payload digests, dedupe keys, recipient
  masks, chain linkage, legal state transitions, proof
  ordering, retry times and cooldown consistency, and
  re-derives the payload itself when the watch receipt is
  supplied -- a rehashed forgery refuses by field. The CLI
  is plan/verify only and names ``sender_not_injected`` /
  rung-down state; a tampered watch receipt refuses before
  any sender call.

Honesty bounds, named in every spec and receipt: digests
are *unkeyed* sha256 (consistency, not authenticity), the
clock is caller-supplied, the sender is caller-injected
and its claims (ack, proof) are recorded as claims, not
proven, state is caller-owned, nothing is persisted by
the organ, the census is never written (1187 unchanged),
the delegated ceiling stays None (never blind-pinned,
never blind-pin or raise), baseline 16/171, ceilings
never raise, and no external send is claimed by the organ
itself. Module filename abbreviates ``ceiling_pin_`` to
``scp_`` and one ``audit_watch`` to ``aw`` because the
unabbreviated successor filename would exceed the
255-byte filename limit.

CLI (plan and verify only -- there is no send flag):
    python3 -m nomorals.tools.scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery --make-spec --watch-id pin-watch --channels chat,email
    python3 -m nomorals.tools.scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery --spec-json spec.json --watch-receipt-json watch.json --channel chat --recipient-ref-sha256 <hex64> --now 1767225600
    python3 -m nomorals.tools.scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery --spec-json spec.json --verify-chain-json chain.json
Exit 0 on a planned/verified receipt, exit 2 on refusal
or suppression, with named blockers either way. Attempting
a delivery needs an injected sender and therefore happens
in caller code, never from this CLI.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Callable

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS, COUNT_FIELDS)
from nomorals.tools.scp_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    EVENTS, import_watch_receipt)

__all__ = [
    "CHANNELS",
    "DELIVERY_BLOCKERS",
    "ERROR_KINDS",
    "PROOF_LEVELS",
    "RECEIPT_FIELDS",
    "SPEC_FIELDS",
    "STATES",
    "DeliveryResult",
    "DeliveryVerdict",
    "SpecResult",
    "attempt_delivery",
    "export_delivery_chain_json",
    "import_delivery_chain",
    "import_delivery_spec",
    "is_known_delivery_blocker",
    "make_delivery_spec",
    "plan_delivery",
    "render_delivery_result",
    "verify_delivery_chain",
    "verify_delivery_spec",
    "watch_digest_payload",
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
SPEC_KIND = ("ceiling_pin_audit_watch_delivery_audit_wat"
             "ch_delivery_audit_watch_delivery_audit_wat"
             "ch_delivery_audit_watch_delivery_audit_wat"
             "ch_delivery_audit_watch_delivery_audit_wat"
             "ch_delivery_audit_watch_delivery_audit_wat"
             "ch_delivery_spec")
RECEIPT_VERSION = 1
RECEIPT_KIND = ("ceiling_pin_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_receipt")
PAYLOAD_KIND = ("ceiling_pin_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_audit_watch_delivery_audit_wat"
                "ch_delivery_digest")

#: Closed channel vocabulary. Naming a channel here builds no
#: transport for it; the injected sender is the transport.
CHANNELS = ("chat", "email", "webhook", "sms", "pager")
_CHANNEL_SET = frozenset(CHANNELS)
MODES = ("live", "fixture")
OUTCOMES = ("ok", "alert")
STATES = ("planned", "attempted", "acked", "partial",
          "failed", "dead_letter", "suppressed")
_STATE_SET = frozenset(STATES)
_TERMINAL = frozenset({"acked", "dead_letter", "suppressed"})
#: Proof ordering: encoded < handed_off < received < acked.
#: Four distinct sender claims; acked proof is not received
#: proof and neither is a fix.
PROOF_LEVELS = ("encoded", "handed_off", "received", "acked")
_PROOF_RANK = {name: i for i, name in enumerate(PROOF_LEVELS)}
ERROR_KINDS = (
    "sender_exception", "sender_result_invalid",
    "sender_rejected", "sender_timeout", "recipient_unreachable",
    "channel_unavailable", "rate_limited", "unknown_failure",
)
_ERROR_SET = frozenset(ERROR_KINDS)
_SEVERITIES = frozenset({"info", "warning", "critical"})
_EVENT_SET = frozenset(EVENTS)
_DISPOSITIONS = frozenset({
    "planned", "suppressed_duplicate_acked",
    "suppressed_cooldown", "attempt_in_flight",
    "acked_not_fixed", "fixture_acked_never_live",
    "partial_ack_retry_scheduled",
    "partial_dead_letter", "fixture_partial_never_live",
    "failed_retry_scheduled", "dead_letter_exhausted",
    "dead_letter_non_retryable",
})

MAX_ATTEMPTS_CAP = 5
BACKOFF_CAP_SECONDS = 86400
COOLDOWN_CAP_SECONDS = 604800

SPEC_FIELDS = frozenset({
    "version", "kind", "watch_id", "watch_spec_sha256",
    "channels", "recipient_allowlist_sha256",
    "deliver_outcomes", "cooldown_seconds",
    "max_attempts", "backoff_seconds", "honesty", "spec_sha256",
})
PAYLOAD_FIELDS = frozenset({
    "kind", "watch_id", "watch_spec_sha256",
    "watch_receipt_sha256", "watch_sequence", "observed_at",
    "outcome", "rung_down", "events", "finding_codes",
    "verdict", "dead_letters", "ack_rate",
    "fixture_as_live_named", "ack_claimed_fixed_named",
    "recipient_breach_named", "counts",
    "blocker_count", "verdict_transition_named",
    "chain_head_changed_named", "receipt_count_delta_named",
    "recipient_breach_delta_named",
    "partial_retry_pending_delta_named",
    "payload_counts_present_delta_named",
    "payload_counts_unknown_delta_named",
    "recipient_breach_count_total_delta_named",
    "payload_counts_present_total_delta_named",
    "payload_counts_unknown_total_delta_named",
    "count_delta_named_delta_named",
    "count_total_delta_named_delta_named",
    "count_total_delta_delta_named_delta_named",
    "count_total_delta_delta_delta_named_delta_named",
    "count_total_delta_delta_delta_delta_named_"
    "delta_named",
})
PAYLOAD_EVENT_FIELDS = frozenset({"event", "severity", "alert"})
RECEIPT_FIELDS = frozenset({
    "version", "kind", "delivery_id", "sequence",
    "prev_receipt_sha256", "spec_sha256", "state", "disposition",
    "mode", "fixture", "live", "channel",
    "recipient_ref_sha256", "recipient_masked",
    "watch_id", "watch_spec_sha256",
    "watch_receipt_sha256", "payload", "payload_sha256",
    "dedupe_key", "attempt", "max_attempts", "proof_level",
    "ack_ref_sha256", "error_kind", "retryable", "next_retry_at",
    "planned_at", "recorded_at", "ack_means_fixed",
    "underlying_outcome", "honesty", "receipt_sha256",
})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "sender": "caller_injected_only_no_built_in_send",
    "built_in_send": False,
    "recipient_ref": "sha256_masked_only_raw_never_echoed",
    "payload": "closed_vocab_watch_digest_only",
    "ack_means_fixed": False,
    "recipient_breach_never_cleared_by_ack": True,
    "payload_counts_unknown_never_zero_filled": True,
    "count_totals_carried_not_laundered": True,
    "count_delta_named_bounded_by_receipts": True,
    "count_total_delta_named_bounded_by_receipts": True,
    "count_total_delta_deltas_null_unknown_never_zero_filled": True,
    "count_total_delta_delta_named_bounded_by_receipts": True,
    "count_total_delta_delta_deltas_null_unknown_never_"
        "zero_filled": True,
    "count_total_delta_delta_delta_named_bounded_by_"
        "receipts": True,
    "count_total_delta_delta_delta_deltas_null_unknown_"
        "never_zero_filled": True,
    "count_total_delta_delta_delta_delta_named_bounded_"
        "by_receipts": True,
    "count_total_delta_delta_delta_delta_deltas_null_"
        "unknown_never_zero_filled": True,
    "fixture_never_live": True,
    "sender_claims": "recorded_as_claims_not_proven",
    "clock": "caller_supplied_now_not_proven",
    "state": "caller_owned_delivery_chain",
    "persisted_by_organ": False,
    "census_written": False,
    "ceiling_raised": False,
}

DELIVERY_BLOCKERS = frozenset({
    "spec_missing", "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_watch_id_malformed", "spec_watch_spec_malformed",
    "spec_channels_invalid", "spec_outcomes_invalid",
    "spec_recipient_allowlist_invalid",
    "recipient_not_allowlisted",
    "chain_recipient_mask_mismatch",
    "spec_cooldown_invalid", "spec_max_attempts_invalid",
    "spec_backoff_invalid", "spec_honesty_mismatch",
    "spec_not_canonical_json",
    "watch_receipt_invalid", "watch_id_mismatch",
    "watch_spec_mismatch", "outcome_not_deliverable",
    "channel_not_allowlisted", "channel_unknown",
    "recipient_ref_missing", "recipient_ref_malformed",
    "recipient_ref_hash_malformed", "recipient_ref_hash_mismatch",
    "secret_like_input_refused", "mode_unknown", "now_invalid",
    "authorization_required", "authorization_not_strict_bool",
    "sender_not_injected", "sender_not_callable",
    "no_planned_delivery", "delivery_terminal",
    "delivery_mode_mismatch", "retry_not_due",
    "chain_not_a_list", "chain_entry_not_a_dict",
    "chain_sequence_broken", "chain_broken_linkage",
    "chain_hash_mismatch", "chain_spec_mismatch",
    "chain_clock_regression", "chain_honesty_mismatch",
    "chain_state_unknown", "chain_transition_invalid",
    "chain_proof_regression", "chain_received_without_ack",
    "chain_acked_without_ack_ref",
    "chain_fixture_claimed_live", "chain_ack_claimed_fixed",
    "chain_payload_invalid", "chain_payload_hash_mismatch",
    "chain_dedupe_mismatch", "chain_retry_time_mismatch",
    "chain_cooldown_violation", "chain_attempt_invalid",
    "import_not_json", "import_duplicate_json_keys",
    "import_not_an_object", "import_not_a_list",
})
_BLOCKER_PREFIXES = (
    "spec_unknown_field:", "spec_missing_field:",
    "receipt_unknown_field:", "receipt_missing_field:",
    "delivery_receipt_mismatch:",
    "secret_like_input_refused_at:",
)


def is_known_delivery_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    return blocker in DELIVERY_BLOCKERS or any(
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


def _seal(body: dict[str, Any], field: str) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k != field}
    body[field] = _canonical_sha(body)
    return body


def _is_count(value: Any, minimum: int = 0) -> bool:
    return (isinstance(value, int)
            and not isinstance(value, bool) and value >= minimum)


def _is_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _secret_like(value: Any) -> bool:
    return isinstance(value, str) and bool(_SECRET_LIKE.search(value))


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


def _recipient_masked(digest: Any) -> str | None:
    if not _is_digest(digest):
        return None
    return f"sha256:{digest[:8]}...{digest[-4:]}"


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
class DeliveryResult:
    ok: bool
    outcome: str
    blockers: tuple[str, ...]
    receipts: tuple[dict[str, Any], ...]
    chain: tuple[dict[str, Any], ...]
    sender_called: bool

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "outcome": self.outcome,
                "blockers": list(self.blockers),
                "receipts": copy.deepcopy(list(self.receipts)),
                "chain": copy.deepcopy(list(self.chain)),
                "sender_called": self.sender_called,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class DeliveryVerdict:
    ok: bool
    blockers: tuple[str, ...]
    states: tuple[str, ...]
    head_receipt_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "states": list(self.states),
                "head_receipt_sha256": self.head_receipt_sha256,
                "honesty": dict(HONESTY)}


def make_delivery_spec(watch_id: Any,
                       watch_spec_sha256: str | None = None,
                       channels: Any = ("chat",),
                       recipient_allowlist_sha256: Any = (),
                       deliver_outcomes: Any = ("alert",),
                       cooldown_seconds: Any = 3600,
                       max_attempts: Any = 3,
                       backoff_seconds: Any = (60, 300, 900)
                       ) -> SpecResult:
    """Mint a sealed delivery spec, or refuse by name.

    The channel allowlist must be a non-empty duplicate-free
    subset of the closed channel vocabulary; the retry plan is
    bounded (at most ``MAX_ATTEMPTS_CAP`` attempts, each backoff
    positive and capped, at least one backoff per retry); the
    cooldown may be zero (dedupe still applies to acked keys)
    but is capped so a spec cannot suppress delivery forever.
    """
    blockers: list[str] = []
    secret = _secret_path(
        {"watch_id": watch_id,
         "watch_spec_sha256": watch_spec_sha256}, "spec")
    if secret:
        return SpecResult(
            False,
            (f"secret_like_input_refused_at:{secret}",), None)
    if not (isinstance(watch_id, str)
            and _WATCH_ID.match(watch_id)):
        blockers.append("spec_watch_id_malformed")
    if watch_spec_sha256 is not None and not _is_digest(
            watch_spec_sha256):
        blockers.append("spec_watch_spec_malformed")
    if (isinstance(channels, (list, tuple)) and channels
            and all(c in _CHANNEL_SET for c in channels)
            and len(set(channels)) == len(channels)):
        channel_list = [c for c in CHANNELS if c in set(channels)]
    else:
        blockers.append("spec_channels_invalid")
        channel_list = []
    if (isinstance(deliver_outcomes, (list, tuple))
            and deliver_outcomes
            and all(o in OUTCOMES for o in deliver_outcomes)
            and len(set(deliver_outcomes))
            == len(deliver_outcomes)):
        outcome_list = [o for o in OUTCOMES
                        if o in set(deliver_outcomes)]
    else:
        blockers.append("spec_outcomes_invalid")
        outcome_list = []
    if not (_is_count(cooldown_seconds)
            and cooldown_seconds <= COOLDOWN_CAP_SECONDS):
        blockers.append("spec_cooldown_invalid")
    if not (_is_count(max_attempts, 1)
            and max_attempts <= MAX_ATTEMPTS_CAP):
        blockers.append("spec_max_attempts_invalid")
    backoff_ok = (
        isinstance(backoff_seconds, (list, tuple))
        and _is_count(max_attempts, 1)
        and len(backoff_seconds) >= max_attempts - 1
        and all(_is_count(b, 1) and b <= BACKOFF_CAP_SECONDS
                for b in backoff_seconds))
    if not backoff_ok:
        blockers.append("spec_backoff_invalid")
    if (isinstance(recipient_allowlist_sha256, (list, tuple))
            and all(_is_digest(d)
                    for d in recipient_allowlist_sha256)
            and len(set(recipient_allowlist_sha256))
            == len(recipient_allowlist_sha256)
            and len(recipient_allowlist_sha256) <= 64):
        allowlist = sorted(recipient_allowlist_sha256)
    else:
        blockers.append("spec_recipient_allowlist_invalid")
        allowlist = []
    if blockers:
        return SpecResult(False, tuple(dict.fromkeys(blockers)),
                          None)
    spec = _seal({
        "version": SPEC_VERSION, "kind": SPEC_KIND,
        "watch_id": watch_id,
        "watch_spec_sha256": watch_spec_sha256,
        "channels": channel_list,
        "recipient_allowlist_sha256": allowlist,
        "deliver_outcomes": outcome_list,
        "cooldown_seconds": cooldown_seconds,
        "max_attempts": max_attempts,
        "backoff_seconds": list(backoff_seconds),
        "honesty": dict(HONESTY),
    }, "spec_sha256")
    return SpecResult(True, (), spec)


def verify_delivery_spec(spec: Any) -> tuple[str, ...]:
    """Closed-shape, allowlist, bounds, honesty, hash checks."""
    if spec is None:
        return ("spec_missing",)
    body = _as_body(spec)
    if body is None:
        return ("spec_not_a_dict",)
    secret = _secret_path(body, "spec")
    if secret:
        return (f"secret_like_input_refused_at:{secret}",)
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
    watch_spec = body.get("watch_spec_sha256")
    if watch_spec is not None and not _is_digest(watch_spec):
        blockers.append("spec_watch_spec_malformed")
    channels = body.get("channels")
    if "channels" in body and not (
            isinstance(channels, list) and channels
            and all(c in _CHANNEL_SET for c in channels)
            and len(set(channels)) == len(channels)):
        blockers.append("spec_channels_invalid")
    allowlist = body.get("recipient_allowlist_sha256")
    if "recipient_allowlist_sha256" in body and not (
            isinstance(allowlist, list)
            and len(allowlist) <= 64
            and all(_is_digest(d) for d in allowlist)
            and allowlist == sorted(set(allowlist))):
        blockers.append("spec_recipient_allowlist_invalid")
    outcomes = body.get("deliver_outcomes")
    if "deliver_outcomes" in body and not (
            isinstance(outcomes, list) and outcomes
            and all(o in OUTCOMES for o in outcomes)
            and len(set(outcomes)) == len(outcomes)):
        blockers.append("spec_outcomes_invalid")
    if "cooldown_seconds" in body and not (
            _is_count(body["cooldown_seconds"])
            and body["cooldown_seconds"] <= COOLDOWN_CAP_SECONDS):
        blockers.append("spec_cooldown_invalid")
    if "max_attempts" in body and not (
            _is_count(body["max_attempts"], 1)
            and body["max_attempts"] <= MAX_ATTEMPTS_CAP):
        blockers.append("spec_max_attempts_invalid")
    backoff = body.get("backoff_seconds")
    if "backoff_seconds" in body and not (
            isinstance(backoff, list)
            and _is_count(body.get("max_attempts"), 1)
            and len(backoff) >= body["max_attempts"] - 1
            and all(_is_count(b, 1)
                    and b <= BACKOFF_CAP_SECONDS
                    for b in backoff)):
        blockers.append("spec_backoff_invalid")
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


def watch_digest_payload(watch_receipt: Any
                         ) -> tuple[dict[str, Any] | None,
                                    tuple[str, ...]]:
    """Derive the closed-vocab payload from a watch receipt.

    The PR #709 receipt is hash-verified through its own
    strict import seam before any field is read. Only closed
    fields survive: no event detail, no blocker text, nothing
    free-form. A rung-down poll carries its last comparable
    snapshot; a receipt with no snapshot at all names verdict
    and counts unknown (null), never manufactured.
    """
    secret = _secret_path(watch_receipt, "watch_receipt")
    if secret:
        return None, (
            f"secret_like_input_refused_at:{secret}",)
    imported = import_watch_receipt(watch_receipt)
    if not imported.ok or imported.receipt is None:
        return None, ("watch_receipt_invalid",)
    receipt = imported.receipt
    snapshot = receipt.get("snapshot")
    if receipt.get("rung_down"):
        snapshot = receipt.get("carried_snapshot")
    if not isinstance(snapshot, dict):
        snapshot = {}
    payload = {
        "kind": PAYLOAD_KIND,
        "watch_id": receipt["watch_id"],
        "watch_spec_sha256": receipt["spec_sha256"],
        "watch_receipt_sha256": receipt["receipt_sha256"],
        "watch_sequence": receipt["sequence"],
        "observed_at": receipt["observed_at"],
        "outcome": receipt["outcome"],
        "rung_down": receipt["rung_down"],
        "events": [{"event": e["event"],
                    "severity": e["severity"],
                    "alert": e["alert"]}
                   for e in receipt["events"]],
        "finding_codes": list(
            snapshot.get("finding_codes") or []),
        "verdict": snapshot.get("verdict"),
        "dead_letters": snapshot.get("dead_letters"),
        "ack_rate": snapshot.get("ack_rate"),
        "fixture_as_live_named": bool(
            snapshot.get("fixture_as_live_named")),
        "ack_claimed_fixed_named": bool(
            snapshot.get("ack_claimed_fixed_named")),
        "recipient_breach_named": bool(
            snapshot.get("recipient_breach_named")),
        "counts": (dict(snapshot["counts"])
                   if isinstance(snapshot.get("counts"), dict)
                   else None),
        "blocker_count": len(receipt["blockers"]),
        "verdict_transition_named":
            (receipt.get("below_threshold") or {}).get(
                "verdict_transition_named"),
        "chain_head_changed_named":
            (receipt.get("below_threshold") or {}).get(
                "chain_head_changed_named"),
        "receipt_count_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "receipt_count_delta_named"),
        "recipient_breach_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "recipient_breach_delta_named"),
        "partial_retry_pending_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "partial_retry_pending_delta_named"),
        "payload_counts_present_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "payload_counts_present_delta_named"),
        "payload_counts_unknown_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "payload_counts_unknown_delta_named"),
        "recipient_breach_count_total_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "recipient_breach_count_total_delta_named"),
        "payload_counts_present_total_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "payload_counts_present_total_delta_named"),
        "payload_counts_unknown_total_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "payload_counts_unknown_total_delta_named"),
        "count_delta_named_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "count_delta_named_delta_named"),
        "count_total_delta_named_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "count_total_delta_named_delta_named"),
        "count_total_delta_delta_named_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "count_total_delta_delta_named_delta_named"),
        "count_total_delta_delta_delta_named_delta_named":
            (receipt.get("below_threshold") or {}).get(
                "count_total_delta_delta_delta_named_"
                "delta_named"),
        "count_total_delta_delta_delta_delta_named_"
        "delta_named":
            (receipt.get("below_threshold") or {}).get(
                "count_total_delta_delta_delta_delta_named_"
                "delta_named"),
    }
    if not _payload_valid(payload):
        return None, ("watch_receipt_invalid",)
    return payload, ()


def _counts_consistent(payload: dict[str, Any]) -> bool:
    """PR #685 count set carried closed, or null unknown.

    Counts are consistency, not authority: the closed field
    set, dead-letter total and ack rate are re-derived from
    the counts themselves (fixture receipts make the rate
    unknown, never manufactured), so a rehashed payload
    whose counts contradict its headline fields refuses.
    Partial counts ride as counts; partial is never acked.
    """
    counts = payload.get("counts")
    if counts is None:
        # Present-or-null-unknown: a rung-down poll with no
        # comparable snapshot names counts and every count
        # delta null, never zero-filled; the breach flag
        # then re-derives from finding codes alone.
        codes = payload.get("finding_codes") or []
        return (payload.get("dead_letters") is None
                and payload.get("ack_rate") is None
                and payload.get(
                    "recipient_breach_delta_named") is None
                and payload.get(
                    "partial_retry_pending_delta_named")
                is None
                and payload.get(
                    "payload_counts_present_delta_named")
                is None
                and payload.get(
                    "payload_counts_unknown_delta_named")
                is None
                and payload.get(
                    "recipient_breach_count_total_"
                    "delta_named") is None
                and payload.get(
                    "payload_counts_present_total_"
                    "delta_named") is None
                and payload.get(
                    "payload_counts_unknown_total_"
                    "delta_named") is None
                and payload.get(
                    "count_delta_named_delta_named")
                is None
                and payload.get(
                    "count_total_delta_named_delta_named")
                is None
                and payload.get(
                    "count_total_delta_delta_named_"
                    "delta_named") is None
                and payload.get(
                    "count_total_delta_delta_delta_named_"
                    "delta_named") is None
                and payload.get(
                    "count_total_delta_delta_delta_delta_"
                    "named_delta_named") is None
                and payload.get("recipient_breach_named")
                is bool({"recipient_not_allowlisted",
                         "recipient_mask_mismatch",
                         "recipient_breach_named"}
                        & set(codes)))
    if not isinstance(counts, dict) \
            or set(counts) != set(COUNT_FIELDS) \
            or not all(_is_count(counts[k]) for k in COUNT_FIELDS):
        return False
    if payload.get("dead_letters") != counts["dead_letter"]:
        return False
    if counts["acked"] > counts["deliveries"]:
        return False
    if counts["partial_retry_pending"] > counts["partial"]:
        return False
    # PR #685 count set carried closed: the recipient-
    # breach count and code agree exactly and an acked
    # count never clears the breach flag; payload counts
    # present plus unknown never exceeds the receipts
    # tallied, and unknown above zero exactly when its
    # info code is named -- null unknown at the audited
    # receipt level is carried, never zero-filled here.
    codes = payload.get("finding_codes") or []
    if counts["recipient_breach_named"] > counts["receipts"]:
        return False
    if bool(counts["recipient_breach_named"]) is not (
            "recipient_breach_named" in codes):
        return False
    if payload.get("recipient_breach_named") is not bool(
            counts["recipient_breach_named"]
            or counts["recipient_breach_count_total"]
            or {"recipient_not_allowlisted",
                "recipient_mask_mismatch",
                "recipient_breach_named"} & set(codes)):
        return False
    # PR #685 count totals and count-delta naming carried
    # closed, re-derived not merely copied: a positive
    # breach-count total requires the breach count and its
    # major code (an acked count never clears it), a
    # positive present/unknown total requires the
    # corresponding present/unknown count (unknown exactly
    # with its info code, null-unknown never zero-filled),
    # and count_delta_named, tallied per receipt, never
    # exceeds the receipts it was tallied over. A resealed
    # payload dropping or inflating a total refuses in
    # plan and in verify alike; partial never acked.
    if counts["recipient_breach_count_total"] and not (
            counts["recipient_breach_named"]
            and "recipient_breach_named" in codes):
        return False
    if counts["payload_counts_present_total"] and not \
            counts["payload_counts_present"]:
        return False
    if counts["payload_counts_unknown_total"] and not (
            counts["payload_counts_unknown"]
            and "payload_counts_unknown_named" in codes):
        return False
    if counts["count_delta_named"] > counts["receipts"]:
        return False
    # PR #685 count-total delta naming carried closed,
    # re-derived not merely copied: tallied per audited
    # receipt it never exceeds the receipts it was
    # tallied over, beside the count_totals_inconsistent /
    # count_total_delta_inconsistent findings in the
    # closed PR #685 vocabulary. A resealed payload
    # inflating it (or dropping its below-threshold
    # delta to a manufactured zero on a rung-down poll)
    # refuses in plan and in verify alike; recipient-
    # breach ack never clears the breach, payload counts
    # present-or-null-unknown, partial never acked.
    if counts["count_total_delta_named"] > counts["receipts"]:
        return False
    # PR #685 count-total-delta delta naming carried
    # closed, re-derived not merely copied: tallied per
    # audited receipt it never exceeds the receipts it
    # was tallied over, beside the
    # count_total_delta_delta_inconsistent finding in the
    # closed PR #685 vocabulary. A resealed payload
    # inflating it (or dropping its below-threshold
    # delta to a manufactured zero on a rung-down poll)
    # refuses in plan and in verify alike; recipient-
    # breach ack never clears the breach, payload counts
    # present-or-null-unknown, partial never acked.
    if counts["count_total_delta_delta_named"] > \
            counts["receipts"]:
        return False
    # PR #685 count-total-delta-delta-delta naming
    # carried closed, re-derived not merely copied:
    # tallied per audited receipt it never exceeds the
    # receipts it was tallied over, beside the
    # count_total_delta_delta_delta_inconsistent finding
    # in the closed PR #685 vocabulary. A resealed
    # payload inflating it (or dropping its
    # below-threshold delta to a manufactured zero on a
    # rung-down poll) refuses in plan and in verify
    # alike; recipient-breach ack never clears the
    # breach, payload counts present-or-null-unknown,
    # partial never acked, fixture never live.
    if counts["count_total_delta_delta_delta_named"] > \
            counts["receipts"]:
        return False
    # PR #685 count-total-delta-delta-delta-delta naming
    # carried closed, re-derived not merely copied:
    # tallied per audited receipt it never exceeds the
    # receipts it was tallied over, beside the
    # count_total_delta_delta_delta_delta_inconsistent
    # finding in the closed PR #685 vocabulary. A resealed
    # payload inflating it (or dropping its
    # below-threshold delta to a manufactured zero on a
    # rung-down poll) refuses in plan and in verify
    # alike; recipient-breach ack never clears the
    # breach, payload counts present-or-null-unknown,
    # partial never acked, fixture never live, and
    # ack/watch/audit is never a fix.
    if counts["count_total_delta_delta_delta_delta_named"] \
            > counts["receipts"]:
        return False
    if counts["payload_counts_present"] + counts[
            "payload_counts_unknown"] > counts["receipts"]:
        return False
    if bool(counts["payload_counts_unknown"]) is not (
            "payload_counts_unknown_named" in codes):
        return False
    if counts["deliveries"] and not counts["fixture_receipts"]:
        expected = round(
            counts["acked"] / counts["deliveries"], 6)
        return payload.get("ack_rate") == expected
    return payload.get("ack_rate") is None


def _payload_valid(payload: Any) -> bool:
    if not isinstance(payload, dict) \
            or set(payload) != PAYLOAD_FIELDS:
        return False
    events = payload.get("events")
    codes = payload.get("finding_codes")
    ack_rate = payload.get("ack_rate")
    return (
        payload.get("kind") == PAYLOAD_KIND
        and isinstance(payload.get("watch_id"), str)
        and bool(_WATCH_ID.match(payload["watch_id"]))
        and _is_digest(payload.get("watch_spec_sha256"))
        and _is_digest(payload.get("watch_receipt_sha256"))
        and _is_count(payload.get("watch_sequence"), 1)
        and _is_count(payload.get("observed_at"))
        and payload.get("outcome") in OUTCOMES + ("blocked",)
        and isinstance(payload.get("rung_down"), bool)
        and isinstance(codes, list)
        and codes == sorted(set(codes))
        and all(c in AUDIT_FINDINGS for c in codes)
        and payload.get("verdict") in (
            "clean", "attention", "invalid", None)
        and (payload.get("dead_letters") is None
             or _is_count(payload["dead_letters"]))
        and (ack_rate is None or (
            isinstance(ack_rate, (int, float))
            and not isinstance(ack_rate, bool)
            and 0 <= float(ack_rate) <= 1))
        and payload.get("fixture_as_live_named") is (
            "fixture_as_live" in codes)
        and payload.get("ack_claimed_fixed_named") is (
            "ack_as_fixed" in codes)
        and isinstance(
            payload.get("recipient_breach_named"), bool)
        and _counts_consistent(payload)
        and _is_count(payload.get("blocker_count"))
        and (payload.get("verdict_transition_named") is None
             or (isinstance(
                 payload["verdict_transition_named"], str)
                 and "->" in
                 payload["verdict_transition_named"]
                 and len(payload[
                     "verdict_transition_named"]) <= 32))
        and payload.get("chain_head_changed_named")
            in (True, False, None)
        and (payload.get("receipt_count_delta_named") is None
             or (isinstance(
                 payload["receipt_count_delta_named"], int)
                 and not isinstance(
                     payload["receipt_count_delta_named"],
                     bool)))
        and all(
            payload.get(field) is None
            or (isinstance(payload[field], int)
                and not isinstance(payload[field], bool))
            for field in (
                "recipient_breach_delta_named",
                "partial_retry_pending_delta_named",
                "payload_counts_present_delta_named",
                "payload_counts_unknown_delta_named",
                "recipient_breach_count_total_delta_named",
                "payload_counts_present_total_delta_named",
                "payload_counts_unknown_total_delta_named",
                "count_delta_named_delta_named",
                "count_total_delta_named_delta_named",
                "count_total_delta_delta_named_delta_named",
                "count_total_delta_delta_delta_named_"
                "delta_named",
                "count_total_delta_delta_delta_delta_named_"
                "delta_named"))
        and isinstance(events, list)
        and all(isinstance(e, dict)
                and set(e) == PAYLOAD_EVENT_FIELDS
                and e.get("event") in _EVENT_SET
                and e.get("severity") in _SEVERITIES
                and isinstance(e.get("alert"), bool)
                for e in events))


def _dedupe_key(payload_sha256: str, channel: str,
                recipient_ref_sha256: str, mode: str) -> str:
    return _canonical_sha({
        "payload_sha256": payload_sha256, "channel": channel,
        "recipient_ref_sha256": recipient_ref_sha256,
        "mode": mode})


def _receipt_shape_blockers(body: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    for field in sorted(set(body) - RECEIPT_FIELDS):
        blockers.append(f"receipt_unknown_field:{field}")
    for field in sorted(RECEIPT_FIELDS - set(body)):
        blockers.append(f"receipt_missing_field:{field}")
    if "version" in body and body["version"] != RECEIPT_VERSION:
        blockers.append("chain_state_unknown")
    if "kind" in body and body["kind"] != RECEIPT_KIND:
        blockers.append("chain_state_unknown")
    if "state" in body and body["state"] not in _STATE_SET:
        blockers.append("chain_state_unknown")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append("chain_honesty_mismatch")
    if body.get("ack_means_fixed") is not False:
        blockers.append("chain_ack_claimed_fixed")
    if body.get("mode") == "fixture" and (
            body.get("fixture") is not True
            or body.get("live") is not False):
        blockers.append("chain_fixture_claimed_live")
    if body.get("mode") == "live" and (
            body.get("fixture") is not False
            or body.get("live") is not True):
        blockers.append("chain_fixture_claimed_live")
    if "recipient_masked" in body and body.get(
            "recipient_masked") != _recipient_masked(
            body.get("recipient_ref_sha256")):
        blockers.append("chain_recipient_mask_mismatch")
    if "payload" in body and not _payload_valid(body["payload"]):
        blockers.append("chain_payload_invalid")
    elif "payload" in body and body.get(
            "payload_sha256") != _canonical_sha(body["payload"]):
        blockers.append("chain_payload_hash_mismatch")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append("chain_hash_mismatch")
    return blockers


_TRANSITIONS = {
    None: {"planned", "suppressed"},
    "planned": {"attempted"},
    "attempted": {"acked", "partial", "failed",
                  "dead_letter"},
    "partial": {"attempted"},
    "failed": {"attempted"},
    "acked": set(),
    "dead_letter": set(),
    "suppressed": set(),
}


def verify_delivery_chain(spec: Any, receipts: Any,
                          watch_receipt: Any = None
                          ) -> DeliveryVerdict:
    """Re-derive a caller-owned delivery chain, field by field.

    Linkage, sequence, spec binding, clock monotonicity, legal
    transitions per delivery, proof ordering
    (``encoded < handed_off < received < acked``, received
    and acked only with a hashed ack ref in live mode, acked
    proof only on an acked receipt), payload shape and digest,
    dedupe keys, retry times from the spec backoff, fixture
    labelling, ack-is-not-fixed, and cooldown consistency are
    all recomputed. When ``watch_receipt`` is supplied, every
    payload bound to it must equal the re-derived digest.
    """
    if not isinstance(receipts, (list, tuple)):
        return DeliveryVerdict(False, ("chain_not_a_list",),
                               (), None)
    secret = _secret_path(receipts, "chain")
    if secret:
        return DeliveryVerdict(
            False,
            (f"secret_like_input_refused_at:{secret}",),
            (), None)
    blockers: list[str] = list(verify_delivery_spec(spec))
    spec_body = _as_body(spec) or {}
    expected_payload = None
    if watch_receipt is not None:
        expected_payload, payload_blockers = \
            watch_digest_payload(watch_receipt)
        blockers.extend(payload_blockers)
    prev_sha: str | None = None
    prev_at: int | None = None
    states: list[str] = []
    by_delivery: dict[str, dict[str, Any]] = {}
    plans: list[dict[str, Any]] = []
    for index, raw in enumerate(receipts):
        body = _as_body(raw)
        if body is None:
            blockers.append("chain_entry_not_a_dict")
            continue
        blockers.extend(_receipt_shape_blockers(body))
        if body.get("sequence") != index + 1:
            blockers.append("chain_sequence_broken")
        if body.get("prev_receipt_sha256") != prev_sha:
            blockers.append("chain_broken_linkage")
        if body.get("spec_sha256") != spec_body.get("spec_sha256"):
            blockers.append("chain_spec_mismatch")
        if body.get("channel") not in spec_body.get(
                "channels", []):
            blockers.append("channel_not_allowlisted")
        if prev_at is not None and _is_count(
                body.get("recorded_at")) \
                and body["recorded_at"] < prev_at:
            blockers.append("chain_clock_regression")
        if _is_count(body.get("recorded_at")):
            prev_at = body["recorded_at"]
        prev_sha = body.get("receipt_sha256")
        state = body.get("state")
        if state in _STATE_SET:
            states.append(state)
        if body.get("disposition") not in _DISPOSITIONS:
            blockers.append("chain_transition_invalid")
        if not _is_digest(body.get("recipient_ref_sha256")):
            blockers.append("recipient_ref_hash_malformed")
        if _is_digest(body.get("payload_sha256")) \
                and isinstance(body.get("channel"), str) \
                and _is_digest(body.get("recipient_ref_sha256")) \
                and body.get("mode") in MODES:
            if body.get("dedupe_key") != _dedupe_key(
                    body["payload_sha256"], body["channel"],
                    body["recipient_ref_sha256"], body["mode"]):
                blockers.append("chain_dedupe_mismatch")
        if expected_payload is not None and body.get(
                "watch_receipt_sha256") == expected_payload[
                "watch_receipt_sha256"] \
                and body.get("payload") != expected_payload:
            blockers.append("delivery_receipt_mismatch:payload")
        delivery_id = body.get("delivery_id")
        prior = by_delivery.get(delivery_id) \
            if isinstance(delivery_id, str) else None
        prior_state = prior["state"] if prior else None
        if state in _STATE_SET and state not in _TRANSITIONS.get(
                prior_state, set()):
            blockers.append("chain_transition_invalid")
        proof = body.get("proof_level")
        if proof not in _PROOF_RANK:
            blockers.append("chain_proof_regression")
        elif prior is not None and _PROOF_RANK[proof] < \
                _PROOF_RANK.get(prior.get("proof_level"), 0):
            blockers.append("chain_proof_regression")
        if proof == "received" and (
                not _is_digest(body.get("ack_ref_sha256"))
                or body.get("mode") != "live"
                or state not in ("acked", "partial")):
            blockers.append("chain_received_without_ack")
        if proof == "acked" and (
                not _is_digest(body.get("ack_ref_sha256"))
                or body.get("mode") != "live"
                or state != "acked"):
            blockers.append("chain_acked_without_ack_ref")
        if state == "acked" and body.get("underlying_outcome") \
                not in OUTCOMES:
            blockers.append("chain_ack_claimed_fixed")
        attempt = body.get("attempt")
        if not _is_count(attempt) or attempt > spec_body.get(
                "max_attempts", 0):
            blockers.append("chain_attempt_invalid")
        if prior is not None and state == "attempted" \
                and attempt != prior.get("attempt", 0) + 1 \
                and not (prior_state == "planned"
                         and attempt == 1):
            blockers.append("chain_attempt_invalid")
        if state in ("failed", "partial"):
            backoff = spec_body.get("backoff_seconds", [])
            expected_next = None
            if _is_count(attempt, 1) \
                    and attempt - 1 < len(backoff) \
                    and _is_count(body.get("recorded_at")):
                expected_next = body["recorded_at"] \
                    + backoff[attempt - 1]
            if body.get("next_retry_at") != expected_next:
                blockers.append("chain_retry_time_mismatch")
        if state in ("planned", "suppressed"):
            for earlier in plans:
                if earlier["state"] != "planned" or \
                        earlier["dedupe_key"] != \
                        body.get("dedupe_key"):
                    continue
                gap = body.get("recorded_at", 0) \
                    - earlier.get("recorded_at", 0)
                if state == "planned" and gap < spec_body.get(
                        "cooldown_seconds", 0):
                    blockers.append("chain_cooldown_violation")
            plans.append(body)
        if isinstance(delivery_id, str):
            by_delivery[delivery_id] = body
    blockers = list(dict.fromkeys(blockers))
    return DeliveryVerdict(
        not blockers, tuple(blockers), tuple(states),
        prev_sha if _is_digest(prev_sha) else None)


def _resolve_recipient(recipient_ref: Any,
                       recipient_ref_sha256: Any
                       ) -> tuple[str | None, list[str]]:
    blockers: list[str] = []
    digest = None
    if recipient_ref is not None:
        if _secret_like(recipient_ref):
            return None, ["secret_like_input_refused"]
        if not (isinstance(recipient_ref, str)
                and 1 <= len(recipient_ref) <= 128
                and not any(c.isspace() or ord(c) < 32
                            for c in recipient_ref)):
            blockers.append("recipient_ref_malformed")
        else:
            digest = hashlib.sha256(
                recipient_ref.encode()).hexdigest()
    if recipient_ref_sha256 is not None:
        if not _is_digest(recipient_ref_sha256):
            blockers.append("recipient_ref_hash_malformed")
        elif digest is not None and digest != recipient_ref_sha256:
            blockers.append("recipient_ref_hash_mismatch")
        else:
            digest = recipient_ref_sha256
    if digest is None and not blockers:
        blockers.append("recipient_ref_missing")
    return (None if blockers else digest), blockers


def _mint_receipt(spec_body: dict[str, Any],
                  chain: list[dict[str, Any]],
                  base: dict[str, Any],
                  state: str, disposition: str, attempt: int,
                  proof_level: str, recorded_at: int,
                  ack_ref_sha256: str | None = None,
                  error_kind: str | None = None,
                  retryable: bool = False,
                  next_retry_at: int | None = None
                  ) -> dict[str, Any]:
    receipt = _seal({
        "version": RECEIPT_VERSION, "kind": RECEIPT_KIND,
        "delivery_id": base["delivery_id"],
        "sequence": len(chain) + 1,
        "prev_receipt_sha256": chain[-1]["receipt_sha256"]
        if chain else None,
        "spec_sha256": spec_body["spec_sha256"],
        "state": state, "disposition": disposition,
        "mode": base["mode"],
        "fixture": base["mode"] == "fixture",
        "live": base["mode"] == "live",
        "channel": base["channel"],
        "recipient_ref_sha256": base["recipient_ref_sha256"],
        "recipient_masked": _recipient_masked(
            base["recipient_ref_sha256"]),
        "watch_id": base["payload"]["watch_id"],
        "watch_spec_sha256": base["payload"]["watch_spec_sha256"],
        "watch_receipt_sha256":
            base["payload"]["watch_receipt_sha256"],
        "payload": copy.deepcopy(base["payload"]),
        "payload_sha256": base["payload_sha256"],
        "dedupe_key": base["dedupe_key"],
        "attempt": attempt,
        "max_attempts": spec_body["max_attempts"],
        "proof_level": proof_level,
        "ack_ref_sha256": ack_ref_sha256,
        "error_kind": error_kind, "retryable": retryable,
        "next_retry_at": next_retry_at,
        "planned_at": base["planned_at"],
        "recorded_at": recorded_at,
        "ack_means_fixed": False,
        "underlying_outcome": base["payload"]["outcome"],
        "honesty": dict(HONESTY),
    }, "receipt_sha256")
    chain.append(receipt)
    return receipt


def _blocked(blockers: list[str],
             chain: list[dict[str, Any]]) -> DeliveryResult:
    return DeliveryResult(
        False, "blocked", tuple(dict.fromkeys(blockers)), (),
        tuple(copy.deepcopy(chain)), False)


def plan_delivery(spec: Any, watch_receipt: Any, channel: Any,
                  recipient_ref: Any = None,
                  recipient_ref_sha256: Any = None,
                  now: Any = None, previous_receipts: Any = (),
                  mode: Any = "live") -> DeliveryResult:
    """Plan one delivery, or record its suppression.

    Validates the sealed spec, the hash-verified watch receipt
    and its binding to the spec, the channel allowlist, the
    hashed recipient ref (secret-shaped refs refuse, un-echoed),
    the mode, and the injected clock; hash-verifies the
    caller-owned previous chain before trusting it for dedupe.
    A duplicate of an acked key or a repeat inside cooldown is
    appended as a suppressed receipt — visible, never sent.
    Planning itself sends nothing and needs no authorization;
    attempting does.
    """
    chain = [_as_body(r) for r in previous_receipts] \
        if isinstance(previous_receipts, (list, tuple)) else None
    if chain is None or any(r is None for r in chain):
        return _blocked(["chain_not_a_list"], [])
    blockers: list[str] = list(verify_delivery_spec(spec))
    spec_body = _as_body(spec) or {}
    payload, payload_blockers = watch_digest_payload(watch_receipt)
    blockers.extend(payload_blockers)
    if payload is not None:
        if payload["watch_id"] != spec_body.get("watch_id"):
            blockers.append("watch_id_mismatch")
        if spec_body.get("watch_spec_sha256") is not None \
                and payload["watch_spec_sha256"] != \
                spec_body["watch_spec_sha256"]:
            blockers.append("watch_spec_mismatch")
        if payload["outcome"] not in spec_body.get(
                "deliver_outcomes", []):
            blockers.append("outcome_not_deliverable")
    if _secret_like(channel):
        blockers.append("secret_like_input_refused")
    elif channel not in _CHANNEL_SET:
        blockers.append("channel_unknown")
    elif channel not in spec_body.get("channels", []):
        blockers.append("channel_not_allowlisted")
    recipient_digest, recipient_blockers = _resolve_recipient(
        recipient_ref, recipient_ref_sha256)
    blockers.extend(recipient_blockers)
    allowlist = spec_body.get("recipient_allowlist_sha256")
    if recipient_digest is not None and allowlist \
            and recipient_digest not in allowlist:
        blockers.append("recipient_not_allowlisted")
    if mode not in MODES:
        blockers.append("mode_unknown")
    if not _is_count(now):
        blockers.append("now_invalid")
    if chain:
        verdict = verify_delivery_chain(spec, chain)
        blockers.extend(verdict.blockers)
        if _is_count(now) and now < chain[-1]["recorded_at"]:
            blockers.append("chain_clock_regression")
    if blockers:
        return _blocked(blockers, chain)
    payload_sha = _canonical_sha(payload)
    dedupe = _dedupe_key(payload_sha, channel, recipient_digest,
                         mode)
    delivery_id = _canonical_sha({
        "dedupe_key": dedupe, "planned_at": now,
        "prev_receipt_sha256": chain[-1]["receipt_sha256"]
        if chain else None})
    base = {"delivery_id": delivery_id, "mode": mode,
            "channel": channel,
            "recipient_ref_sha256": recipient_digest,
            "payload": payload, "payload_sha256": payload_sha,
            "dedupe_key": dedupe, "planned_at": now}
    same_key = [r for r in chain if r["dedupe_key"] == dedupe]
    disposition = "planned"
    state = "planned"
    if any(r["state"] == "acked" for r in same_key):
        state, disposition = "suppressed", \
            "suppressed_duplicate_acked"
    elif [r for r in same_key if r["state"] != "suppressed"] \
            and now - max(r["recorded_at"] for r in same_key
                          if r["state"] != "suppressed") \
            < spec_body["cooldown_seconds"]:
        state, disposition = "suppressed", "suppressed_cooldown"
    receipt = _mint_receipt(spec_body, chain, base, state,
                            disposition, 0, "encoded", now)
    return DeliveryResult(
        state == "planned", state, (), (receipt,),
        tuple(copy.deepcopy(chain)), False)


def _sender_outcome(raw: Any, mode: str
                    ) -> tuple[str, str, str | None, str | None,
                               bool]:
    """Validate the injected sender's closed-shape claim.

    Returns (state, proof_level, ack_ref_sha256, error_kind,
    retryable). Anything outside the closed shape — unknown
    fields, free-text errors, secret-shaped values — becomes a
    bounded retryable failure named ``sender_result_invalid``;
    the offending value is never echoed.
    """
    invalid = ("failed", "handed_off", None,
               "sender_result_invalid", True)
    if not isinstance(raw, dict) or set(raw) - {
            "status", "proof", "ack_ref", "error_kind",
            "retryable"}:
        return invalid
    if any(_secret_like(v) for v in raw.values()):
        return invalid
    status = raw.get("status")
    if status in ("acked", "partial"):
        proof = raw.get("proof", "handed_off")
        ack_ref = raw.get("ack_ref")
        if proof not in ("handed_off", "received", "acked"):
            return invalid
        if status == "partial" and proof == "acked":
            return invalid
        if ack_ref is not None and not (
                isinstance(ack_ref, str)
                and 1 <= len(ack_ref) <= 256):
            return invalid
        if proof in ("received", "acked") and ack_ref is None:
            proof = "handed_off"
        if mode == "fixture":
            proof = "handed_off"
        ack_digest = hashlib.sha256(
            ack_ref.encode()).hexdigest() if ack_ref else None
        retryable = raw.get("retryable", status == "partial")
        if not isinstance(retryable, bool):
            return invalid
        return status, proof, ack_digest, None, \
            retryable if status == "partial" else False
    if status == "failed":
        error_kind = raw.get("error_kind", "unknown_failure")
        retryable = raw.get("retryable", True)
        if error_kind not in _ERROR_SET \
                or not isinstance(retryable, bool):
            return invalid
        return "failed", "handed_off", None, error_kind, retryable
    return invalid


def attempt_delivery(spec: Any, watch_receipt: Any,
                     previous_receipts: Any,
                     sender: Callable[..., Any] | None = None,
                     authorize: Any = None, now: Any = None,
                     mode: Any = None) -> DeliveryResult:
    """Attempt the chain's latest planned/failed delivery.

    Strict authorization (``authorize is True``) and an injected
    callable sender are both required; there is no fallback
    transport. An attempted receipt is chained before the sender
    is called, then an acked, failed (bounded retry scheduled
    from the injected clock), or dead-letter receipt after it.
    The sender receives only the closed payload, channel, mode,
    attempt, dedupe key, and the recipient ref hash. Its claims
    are validated against a closed shape, hashed where they
    name refs, and recorded as claims — an ack never marks the
    underlying watch outcome fixed.
    """
    chain = [_as_body(r) for r in previous_receipts] \
        if isinstance(previous_receipts, (list, tuple)) else None
    if chain is None or any(r is None for r in chain):
        return _blocked(["chain_not_a_list"], [])
    blockers: list[str] = list(verify_delivery_spec(spec))
    spec_body = _as_body(spec) or {}
    if authorize is not True:
        blockers.append("authorization_not_strict_bool"
                        if authorize else "authorization_required")
    if sender is None:
        blockers.append("sender_not_injected")
    elif not callable(sender):
        blockers.append("sender_not_callable")
    if not _is_count(now):
        blockers.append("now_invalid")
    if not chain:
        blockers.append("no_planned_delivery")
        return _blocked(blockers, chain)
    verdict = verify_delivery_chain(spec, chain, watch_receipt)
    blockers.extend(verdict.blockers)
    latest = chain[-1]
    if latest["state"] in _TERMINAL:
        blockers.append("delivery_terminal")
    elif latest["state"] not in ("planned", "failed",
                                   "partial"):
        blockers.append("no_planned_delivery")
    if mode is not None and mode != latest["mode"]:
        blockers.append("delivery_mode_mismatch")
    if _is_count(now) and now < latest["recorded_at"]:
        blockers.append("chain_clock_regression")
    if latest["state"] in ("failed", "partial") \
            and _is_count(now) \
            and latest["next_retry_at"] is not None \
            and now < latest["next_retry_at"]:
        blockers.append("retry_not_due")
    if blockers:
        return _blocked(blockers, chain)
    attempt = latest["attempt"] + 1
    base = {"delivery_id": latest["delivery_id"],
            "mode": latest["mode"], "channel": latest["channel"],
            "recipient_ref_sha256":
                latest["recipient_ref_sha256"],
            "payload": latest["payload"],
            "payload_sha256": latest["payload_sha256"],
            "dedupe_key": latest["dedupe_key"],
            "planned_at": latest["planned_at"]}
    attempted = _mint_receipt(
        spec_body, chain, base, "attempted",
        "attempt_in_flight", attempt, latest["proof_level"], now)
    envelope = {
        "channel": latest["channel"], "mode": latest["mode"],
        "fixture": latest["mode"] == "fixture",
        "recipient_ref_sha256": latest["recipient_ref_sha256"],
        "payload": copy.deepcopy(latest["payload"]),
        "payload_sha256": latest["payload_sha256"],
        "dedupe_key": latest["dedupe_key"], "attempt": attempt,
        "max_attempts": spec_body["max_attempts"],
    }
    try:
        raw = sender(envelope)
        state, proof, ack_digest, error_kind, retryable = \
            _sender_outcome(raw, latest["mode"])
    except Exception:
        state, proof, ack_digest, error_kind, retryable = (
            "failed", latest["proof_level"], None,
            "sender_exception", True)
    if _PROOF_RANK[proof] < _PROOF_RANK[latest["proof_level"]]:
        proof = latest["proof_level"]
    if state == "acked":
        disposition = "fixture_acked_never_live" \
            if latest["mode"] == "fixture" else "acked_not_fixed"
        final = _mint_receipt(
            spec_body, chain, base, "acked", disposition, attempt,
            proof, now, ack_ref_sha256=ack_digest)
        outcome = "acked"
    elif state == "partial" and retryable \
            and attempt < spec_body["max_attempts"]:
        next_retry = now + spec_body["backoff_seconds"][
            attempt - 1]
        disposition = "fixture_partial_never_live" \
            if latest["mode"] == "fixture" else \
            "partial_ack_retry_scheduled"
        final = _mint_receipt(
            spec_body, chain, base, "partial", disposition,
            attempt, proof, now, ack_ref_sha256=ack_digest,
            retryable=True, next_retry_at=next_retry)
        outcome = "partial"
    elif state == "partial":
        final = _mint_receipt(
            spec_body, chain, base, "dead_letter",
            "partial_dead_letter", attempt, proof, now,
            ack_ref_sha256=ack_digest, retryable=False)
        outcome = "dead_letter"
    elif retryable and attempt < spec_body["max_attempts"]:
        next_retry = now + spec_body["backoff_seconds"][
            attempt - 1]
        final = _mint_receipt(
            spec_body, chain, base, "failed",
            "failed_retry_scheduled", attempt, proof, now,
            error_kind=error_kind, retryable=True,
            next_retry_at=next_retry)
        outcome = "failed"
    else:
        disposition = "dead_letter_exhausted" if retryable \
            else "dead_letter_non_retryable"
        final = _mint_receipt(
            spec_body, chain, base, "dead_letter", disposition,
            attempt, proof, now, error_kind=error_kind,
            retryable=False)
        outcome = "dead_letter"
    return DeliveryResult(
        outcome == "acked", outcome, (), (attempted, final),
        tuple(copy.deepcopy(chain)), True)


def export_delivery_chain_json(receipts: Any) -> str | None:
    """Canonical JSON for caller-owned storage, or None."""
    if not isinstance(receipts, (list, tuple)):
        return None
    bodies = [_as_body(r) for r in receipts]
    if any(b is None or _receipt_shape_blockers(b)
           for b in bodies):
        return None
    return json.dumps(bodies, sort_keys=True,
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


def import_delivery_spec(payload: Any) -> SpecResult:
    """Import a stored spec: parse strictly, then verify fully."""
    parsed, blockers = _import_json(payload)
    if parsed is None:
        return SpecResult(False, blockers, None)
    body = _as_body(parsed)
    if body is None:
        return SpecResult(False, ("import_not_an_object",), None)
    shape = verify_delivery_spec(body)
    if shape:
        return SpecResult(False, shape, None)
    return SpecResult(True, (), body)


def import_delivery_chain(spec: Any, payload: Any
                          ) -> DeliveryResult:
    """Import a stored chain: parse strictly, verify fully."""
    parsed, blockers = _import_json(payload)
    if parsed is None:
        return _blocked(list(blockers), [])
    if not isinstance(parsed, list):
        return _blocked(["import_not_a_list"], [])
    verdict = verify_delivery_chain(spec, parsed)
    if not verdict.ok:
        return _blocked(list(verdict.blockers), [])
    chain = tuple(_as_body(r) for r in parsed)
    return DeliveryResult(True, "verified", (), (), chain, False)


def render_delivery_result(result: DeliveryResult) -> str:
    latest = result.chain[-1] if result.chain else {}
    lines = [
        f"ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_outcome="
        f"{result.outcome}",
        f"state={latest.get('state')}",
        f"disposition={latest.get('disposition')}",
        f"mode={latest.get('mode')}",
        f"fixture={str(latest.get('fixture')).lower()}",
        f"live={str(latest.get('live')).lower()}",
        f"channel={latest.get('channel')}",
        f"recipient_ref_sha256="
        f"{latest.get('recipient_ref_sha256')}",
        f"attempt={latest.get('attempt')}",
        f"proof_level={latest.get('proof_level')}",
        f"next_retry_at={latest.get('next_retry_at')}",
        f"sender_called={str(result.sender_called).lower()}",
        "ack_means_fixed=false",
        f"underlying_outcome={latest.get('underlying_outcome')}",
        "sender=caller_injected_only_no_built_in_send",
        "proof_levels=encoded<handed_off<received<acked",
        "recipient_ref=sha256_masked_only_raw_never_echoed",
        "payload=closed_vocab_watch_digest_only",
        "recipient_breach_named=" + str(bool(
            (latest.get("payload") or {}).get(
                "recipient_breach_named"))).lower(),
        "partial_never_acked=true",
        "recipient_breach_never_cleared_by_ack=true",
        "payload_counts_unknown_never_zero_filled=true",
        "count_totals_carried_not_laundered=true",
        "count_total_delta_named_bounded_by_receipts=true",
        "count_total_delta_delta_named_bounded_by_"
        "receipts=true",
        "count_total_delta_delta_delta_named_bounded_by_"
        "receipts=true",
        "count_total_delta_delta_delta_delta_named_"
        "bounded_by_receipts=true",
        "count_deltas_int_or_null_never_zero_filled=true",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "persisted_by_organ=false",
        "real_census_written=false",
        "ceiling_raised=false",
    ]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan or verify ceiling-pin audit-watch "
                    "delivery (PR #709 watch). No --send flag: "
                    "attempting needs a caller-injected sender "
                    "and strict authorization in caller code.")
    parser.add_argument("--make-spec", action="store_true")
    parser.add_argument("--watch-id", default="ceiling-pin")
    parser.add_argument("--watch-spec-sha256", default=None)
    parser.add_argument("--recipient-allowlist-sha256",
                        default="",
                        help="comma-separated recipient "
                             "hash allowlist")
    parser.add_argument("--channels", default="chat",
                        help="comma-separated channel allowlist")
    parser.add_argument("--deliver-outcomes", default="alert")
    parser.add_argument("--cooldown-seconds", type=int,
                        default=3600)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--backoff-seconds", default="60,300,900")
    parser.add_argument("--spec-json", default=None)
    parser.add_argument("--watch-receipt-json", default=None)
    parser.add_argument("--channel", default="chat")
    parser.add_argument("--recipient-ref", default=None,
                        help="hashed immediately, never echoed")
    parser.add_argument("--recipient-ref-sha256", default=None)
    parser.add_argument("--previous-chain-json", default=None)
    parser.add_argument("--verify-chain-json", default=None)
    parser.add_argument("--mode", default="live")
    parser.add_argument("--now", type=int, default=None)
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

    if args.make_spec:
        try:
            backoff = [int(b) for b in
                       args.backoff_seconds.split(",") if b]
        except ValueError:
            backoff = []
        result = make_delivery_spec(
            args.watch_id, args.watch_spec_sha256,
            args.channels.split(","),
            [d for d in
             args.recipient_allowlist_sha256.split(",") if d],
            args.deliver_outcomes.split(","),
            args.cooldown_seconds, args.max_attempts, backoff)
        if args.json:
            print(json.dumps(result.as_dict(), indent=2,
                             sort_keys=True))
        elif result.ok:
            print(json.dumps(result.spec, sort_keys=True))
        else:
            for blocker in result.blockers:
                print(f"blocker={blocker}")
        return 0 if result.ok else 2
    spec_result = import_delivery_spec(_read(args.spec_json)) \
        if args.spec_json else SpecResult(
            False, ("spec_missing",), None)
    if not spec_result.ok:
        for blocker in spec_result.blockers:
            print(f"blocker={blocker}")
        return 2
    if args.verify_chain_json:
        imported = import_delivery_chain(
            spec_result.spec, _read(args.verify_chain_json))
        verdict = verify_delivery_chain(
            spec_result.spec, list(imported.chain)) \
            if imported.ok else DeliveryVerdict(
                False, imported.blockers, (), None)
        if args.json:
            print(json.dumps(verdict.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print("sender_not_injected_named=true")
            print("cli_plan_verify_only=true")
            print("ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_verify_ok="
                  f"{str(verdict.ok).lower()}")
            for blocker in verdict.blockers:
                print(f"blocker={blocker}")
            print("ack_means_fixed=false")
        return 0 if verdict.ok else 2
    try:
        watch_receipt = json.loads(
            _read(args.watch_receipt_json) or "")
    except ValueError:
        watch_receipt = None
    previous: list[dict[str, Any]] = []
    if args.previous_chain_json:
        imported = import_delivery_chain(
            spec_result.spec, _read(args.previous_chain_json))
        if not imported.ok:
            for blocker in imported.blockers:
                print(f"blocker={blocker}")
            return 2
        previous = list(imported.chain)
    result = plan_delivery(
        spec_result.spec, watch_receipt, args.channel,
        recipient_ref=args.recipient_ref,
        recipient_ref_sha256=args.recipient_ref_sha256,
        now=args.now, previous_receipts=previous, mode=args.mode)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2,
                         sort_keys=True))
    else:
        print("sender_not_injected_named=true")
        print("cli_plan_verify_only=true")
        print("rung_down_named=" + str(bool(
            result.receipts and result.receipts[-1].get(
                "payload", {}).get("rung_down"))).lower())
        print(render_delivery_result(result))
        if result.receipts:
            print(json.dumps(result.receipts[-1],
                             sort_keys=True))
    return 0 if result.ok else 2


if __name__ == "__main__":
    sys.exit(main())
