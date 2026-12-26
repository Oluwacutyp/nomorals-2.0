"""Ceiling-pin delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit watch: watch over PR #643 audit.

Stacked on PR #643 (read-only delivery audit + verify over the
PR #630 injected-sender delivery chain). A single audit is
evidence after the fact; this successor notices the poll where
a new finding appears, dead letters grow, the ack rate falls
through a sealed floor or by a sealed drop, a fixture starts
claiming live, findings resolve, the audit recovers, or the
audit itself stops being derivable (rung_down, never reported
as no_change).

Shape, in the audit-watch pattern the earlier organs set:

* **sealed thresholds**: ``make_delivery_audit_watch_spec``
  binds watch id, optional delivery-spec digest, thresholds
  (``ack_rate_floor``, ``ack_rate_drop``,
  ``dead_letter_growth``, ``new_finding_severities``) and the
  enabled event set under ``spec_sha256``. Hand edits, unknown
  fields/events and out-of-range thresholds refuse by name;
  caps refuse named, never clamp.
* **previous receipt hash-verified strict**: caller-owned
  state only. The previous watch receipt's closed shape,
  ``receipt_sha256``, spec binding and carried snapshot
  internal consistency (finding severities, verdict, ack
  rate, dead letters, fixture/ack-claimed-fixed/recipient
  flags all re-derived) are verified before any field is
  trusted. Tampered, rehashed-but-inconsistent, wrong-spec or
  clock-regressed previous state refuses by name and does not
  advance.
* **nine closed events**: ``baseline``, ``no_change``,
  ``new_finding``, ``finding_resolved``,
  ``dead_letter_growth``, ``ack_rate_drop``,
  ``fixture_as_live`` (critical, alarmed every poll while
  present, never counted as live), ``recovered`` and
  ``rung_down`` (current audit not hash-verifiable/derivable;
  comparison not claimed, last comparable snapshot carried).
  Disabled events are still recorded with ``alert: false``;
  suppression is visible, never silent. Below-severity new
  findings are named in the receipt, never dropped.
* **current audit supplied or derived**: a PR #643 audit
  receipt/result (hash-verified strict, snapshot consistency
  re-derived, delivery-spec digest checked against the spec)
  or delivery spec + chain (+ optional PR #591 watch receipt)
  re-audited read-only by PR #643's own audit.
* **partial/proof/movement counts carried**: the PR #643
  count fields (`partial`, `partial_retry_pending`,
  `proof_acked`, `below_threshold_movement_named`) ride
  in every snapshot under the closed count set, and
  `partial_retry_pending_named` keeps its info severity;
  a partial ack is never rounded up to acked and proof
  `encoded != handed_off != received != acked` stays
  distinct in the sealed honesty block.
* **recipient-breach count carried, never laundered**:
  PR #643 carries the ``recipient_breach_named`` count and
  the ``recipient_breach_flag_mismatch`` /
  ``payload_counts_inconsistent`` findings. The snapshot
  breach flag is re-derived from both the count and the
  recipient finding codes, the count is bounded by the
  receipt count, and breach / partial-retry-pending
  deltas ride in ``below_threshold`` -- a resealed audit
  or previous receipt that drops the naming refuses or
  is named as movement, never silently cleaned up.
* **payload counts watched, unknown never zero-filled**:
  PR #643 carries the ``payload_counts_present`` /
  ``payload_counts_unknown`` counts, the
  ``payload_counts_unknown_named`` info finding and the
  ``recipient_breach_named`` finding code beside the
  breach count. The snapshot re-derives all of it: present
  plus unknown never exceeds the receipt count (an
  inconsistent payload is neither), unknown above zero
  exactly when its info code is named, breach count above
  zero exactly when its major code is named, and present /
  unknown deltas ride in ``below_threshold`` -- a resealed
  audit or previous receipt that drops the naming, zero-
  fills an unknown, or launders a breach through ack
  refuses or is named as movement, never silently cleaned
  up. Partial counts are never acked.
* **count totals and count-delta naming watched**:
  PR #643 added ``recipient_breach_count_total``,
  ``payload_counts_present_total``,
  ``payload_counts_unknown_total`` and
  ``count_delta_named`` beside the breach flag/count/code
  and payload-counts bound/code findings. The snapshot
  re-derives them: a positive breach-count total requires
  the breach count and its major code (ack never clears
  it), a positive present/unknown total requires the
  corresponding present/unknown count (unknown exactly
  with its info code, null-unknown never zero-filled),
  ``count_delta_named`` never exceeds the receipts it was
  tallied over, and all four totals/delta counts ride in
  ``below_threshold`` as named deltas (null when there is
  no comparable previous snapshot, never zero-filled) --
  a resealed audit or previous receipt dropping or
  inflating the naming refuses or is named as movement,
  never silently cleaned up. Partial counts are never
  acked, and ``ack_as_fixed`` stays critical.
* **count-total delta naming watched**: PR #643 added
  ``count_total_delta_named`` beside the count totals and
  the ``count_totals_inconsistent`` /
  ``count_total_delta_inconsistent`` findings. The snapshot
  re-derives it: tallied per audited receipt, it never
  exceeds the receipts it was tallied over, its movement
  rides ``below_threshold`` as
  ``count_total_delta_named_delta_named`` (null when there
  is no comparable previous snapshot, present-or-null-
  unknown, never zero-filled), and a resealed audit or
  previous receipt inflating it refuses strict instead of
  being silently cleaned up. Recipient-breach flag/count/
  total and payload-count present/unknown totals stay
  re-derived exactly as PR #591 watched them; ack never
  clears a breach, partial is never acked, and
  ``ack_as_fixed`` / fixture-as-live stay critical every
  poll.
* **count-total-delta delta naming watched**: PR #643
  added ``count_total_delta_delta_named`` beside the
  count-total delta naming and the
  ``count_total_delta_delta_inconsistent`` finding. The
  snapshot re-derives it: tallied per audited receipt, it
  never exceeds the receipts it was tallied over, its
  movement rides ``below_threshold`` as
  ``count_total_delta_delta_named_delta_named`` (null when
  there is no comparable previous snapshot, present-or-
  null-unknown, never zero-filled), and a resealed audit
  or previous receipt inflating it refuses strict instead
  of being silently cleaned up. Recipient-breach flag/
  count/total, payload-count present/unknown totals and
  count-total delta naming stay re-derived exactly as
  PR #591 watched them; ack never clears a breach,
  partial is never acked, and ``ack_as_fixed`` /
  fixture-as-live stay critical every poll.
* **count-total-delta-delta-delta naming watched**:
  PR #643 added ``count_total_delta_delta_delta_named``
  beside the count-total-delta-delta naming and the
  ``count_total_delta_delta_delta_inconsistent`` finding.
  The snapshot re-derives it: tallied per audited receipt,
  it never exceeds the receipts it was tallied over, its
  movement rides ``below_threshold`` as
  ``count_total_delta_delta_delta_named_delta_named``
  (null when there is no comparable previous snapshot,
  int-or-null, present-or-null-unknown, never
  zero-filled), and a resealed audit or previous receipt
  inflating it refuses strict / rung-down instead of being
  silently cleaned up. Recipient-breach flag/count/total,
  payload counts present-or-null-unknown, count totals and
  count-total-delta-delta naming stay re-derived exactly
  as PR #591 watched them; ack/watch never clears a
  breach and never means fixed, partial is never acked,
  and ``ack_as_fixed`` / fixture-as-live stay critical
  every poll (fixture is never live).
* **ack rate honesty**: PR #643 counts do not separate live
  from fixture acked receipts, so ``ack_rate`` is
  ``acked / deliveries`` only when ``fixture_receipts`` is
  zero; with any fixture receipt present, or zero deliveries,
  it is ``null`` named unknown -- fixture acks never raise
  it and no 0/1 is manufactured. Ack is never fixed.
* **movement under threshold still named**: the
  receipt's ``below_threshold`` carries the verdict
  transition, chain-head change and receipt-count
  delta, so a ``no_change`` poll never hides movement
  that merely stayed under a sealed threshold.
* **secret refusal, no echo**: secret-shaped strings anywhere
  refuse by path only; the value never reaches an event,
  receipt, render or blocker, and state does not advance.
* **receipt-only**: no sender parameter, no socket, no
  ``--send``/``--plan``/``--apply``/``--write``/``--out``;
  every receipt carries ``delivery.mode = receipt_only``.
* **verify re-derives**: verification re-runs the observation
  from spec + previous receipt + current audit (or chain) at
  the receipt's ``observed_at`` and compares every field, so
  a rehashed forgery refuses by field name. Chain verify
  checks linkage, sequence, spec binding and clock order.

Unkeyed sha256 is consistency, not authenticity. Census 1187
unchanged, ceiling None, baseline 16/171; no tool registered,
nothing persisted or sent, clock caller-supplied.

CLI (watch / verify only):
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch --spec-json spec.json --audit-receipt-json audit.json --observed-at 1767225600 [--previous-receipt-json prev.json] [--json]
    ... --spec-json spec.json --delivery-spec-json dspec.json --chain-json chain.json --observed-at 1767225600
    ... --spec-json spec.json --audit-receipt-json audit.json --verify-receipt-json watch.json
Exit 0 outcome ok / verify passes; exit 2 alert, blocked or
verify refuses, with named events/blockers either way.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FIELDS,
    AUDIT_FINDINGS,
    AUDIT_KIND,
    COUNT_FIELDS,
    CRITICAL_FINDINGS,
    HONESTY as AUDIT_HONESTY,
    audit_delivery_chain,
)

__all__ = [
    "EVENTS", "RECEIPT_FIELDS", "SNAPSHOT_FIELDS", "SPEC_FIELDS",
    "WATCH_BLOCKERS", "SpecResult", "WatchResult", "WatchVerdict",
    "export_watch_receipt_json", "import_watch_receipt",
    "import_watch_spec", "is_known_watch_blocker",
    "make_delivery_audit_watch_spec", "observe_delivery_audit",
    "observe_delivery_chain_audit", "render_watch_result",
    "verify_delivery_audit_watch_chain",
    "verify_delivery_audit_watch_chain_receipt",
    "verify_delivery_audit_watch_receipt",
    "verify_delivery_audit_watch_spec", "main",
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
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_"
             "delivery_audit_watch_spec")
RECEIPT_VERSION = 1
RECEIPT_KIND = ("ceiling_pin_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_"
                "delivery_audit_watch_receipt")
MAX_COUNT = 100_000
MAX_DEAD_LETTER_GROWTH = 1_000
MAX_WATCH_CHAIN = 500

EVENTS = ("baseline", "no_change", "new_finding",
          "finding_resolved", "dead_letter_growth",
          "ack_rate_drop", "fixture_as_live", "recovered",
          "rung_down")
_EVENT_SET = frozenset(EVENTS)
_SEVERITY = {"baseline": "info", "no_change": "info",
             "new_finding": "warning",
             "finding_resolved": "info",
             "dead_letter_growth": "warning",
             "ack_rate_drop": "warning",
             "fixture_as_live": "critical",
             "recovered": "info", "rung_down": "warning"}
_ALERT_EVENTS = frozenset({"new_finding", "dead_letter_growth",
                           "ack_rate_drop", "fixture_as_live",
                           "rung_down"})
_SEVERITIES = ("critical", "major", "info")
_INFO_FINDINGS = frozenset({"chain_empty_named",
                            "failed_retry_pending_named",
                            "partial_retry_pending_named",
                            "payload_counts_unknown_named"})
_RECIPIENT_CODES = frozenset({"recipient_not_allowlisted",
                              "recipient_mask_mismatch",
                              "recipient_breach_named"})

SPEC_FIELDS = frozenset({"version", "kind", "watch_id",
                         "delivery_spec_sha256", "thresholds",
                         "events_enabled", "honesty",
                         "spec_sha256"})
THRESHOLD_FIELDS = frozenset({"ack_rate_floor", "ack_rate_drop",
                              "dead_letter_growth",
                              "new_finding_severities"})
RECEIPT_FIELDS = frozenset({
    "version", "kind", "watch_id", "spec_sha256", "sequence",
    "prev_receipt_sha256", "observed_at", "current_source",
    "snapshot", "carried_snapshot", "rung_down", "rung_error",
    "below_threshold", "events", "outcome", "blockers",
    "delivery", "honesty", "receipt_sha256"})
SNAPSHOT_FIELDS = frozenset({
    "audit_sha256", "delivery_spec_sha256",
    "watch_receipt_sha256", "chain_head_receipt_sha256",
    "receipt_count", "finding_codes", "finding_severities",
    "severity_counts", "counts", "valid", "verdict", "as_of",
    "ack_rate", "ack_rate_denominator_named",
    "ack_rate_unknown_named", "dead_letters",
    "fixture_as_live_named", "ack_claimed_fixed_named",
    "recipient_breach_named"})
EVENT_FIELDS = frozenset({"event", "severity", "alert", "detail"})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "state": "caller_owned_previous_receipt",
    "persisted_by_organ": False,
    "delivery": "receipt_only_no_external_send",
    "external_send": False, "delivered_by_organ": False,
    "built_in_send": False, "ack_means_fixed": False,
    "fixture_never_live": True,
    "partial_never_acked": True,
    "recipient_breach_never_cleared_by_ack": True,
    "payload_counts_unknown_never_zero_filled": True,
    "count_totals_watched_not_laundered": True,
    "count_total_delta_named_bounded_by_receipts": True,
    "count_total_delta_deltas_null_unknown_never_zero_filled": True,
    "count_total_delta_delta_named_bounded_by_receipts": True,
    "count_total_delta_delta_deltas_null_unknown_never_"
        "zero_filled": True,
    "count_total_delta_delta_delta_named_bounded_by_"
        "receipts": True,
    "count_total_delta_delta_delta_deltas_null_unknown_"
        "never_zero_filled": True,
    "count_delta_named_bounded_by_receipts": True,
    "ack_as_fixed_critical": True,
    "proof_levels_distinct":
        "encoded!=handed_off!=received!=acked",
    "clock": "caller_supplied_observed_at_not_proven",
    "census_written": False, "ceiling_raised": False,
}
DELIVERY = {"mode": "receipt_only", "external_send": False,
            "delivered_by_organ": False, "channel": None,
            "caller_must_deliver": True}

WATCH_BLOCKERS = frozenset({
    "spec_missing", "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_watch_id_malformed", "spec_delivery_spec_malformed",
    "spec_thresholds_not_a_dict", "spec_events_enabled_invalid",
    "spec_honesty_mismatch", "spec_not_canonical_json",
    "prev_receipt_not_a_dict", "prev_receipt_version_unknown",
    "prev_receipt_kind_unknown", "prev_receipt_hash_mismatch",
    "prev_receipt_spec_mismatch", "prev_receipt_watch_mismatch",
    "prev_receipt_honesty_mismatch",
    "prev_receipt_delivery_mismatch",
    "prev_receipt_events_invalid", "prev_receipt_outcome_unknown",
    "prev_receipt_state_invalid", "prev_receipt_snapshot_invalid",
    "observed_at_invalid", "watch_clock_regression",
    "audit_input_missing", "receipt_missing",
    "receipt_not_a_dict", "receipt_version_unknown",
    "receipt_kind_unknown", "receipt_hash_mismatch",
    "receipt_honesty_mismatch", "receipt_delivery_mismatch",
    "receipt_events_invalid", "receipt_outcome_unknown",
    "receipt_state_invalid", "receipt_snapshot_invalid",
    "receipt_not_rederivable", "watch_chain_not_a_list",
    "watch_chain_too_large_refused_not_truncated",
    "watch_chain_entry_not_a_dict",
    "watch_chain_sequence_broken", "watch_chain_broken_linkage",
    "watch_chain_hash_mismatch", "watch_chain_spec_mismatch",
    "watch_chain_clock_regression", "watch_chain_honesty_mismatch",
    "import_not_json", "import_duplicate_json_keys",
    "import_not_an_object",
})
_BLOCKER_PREFIXES = (
    "spec_unknown_field:", "spec_missing_field:",
    "spec_threshold_unknown:", "spec_threshold_missing:",
    "spec_threshold_invalid:", "prev_receipt_unknown_field:",
    "prev_receipt_missing_field:", "receipt_unknown_field:",
    "receipt_missing_field:", "watch_receipt_mismatch:",
    "secret_like_input_refused_at:")


def is_known_watch_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    return blocker in WATCH_BLOCKERS or any(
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
    if isinstance(value, dict) and isinstance(
            value.get("audit"), dict) and "finding_codes" in value:
        value = value["audit"]
    return copy.deepcopy(value) if isinstance(value, dict) else None


def _seal(body: dict[str, Any], field: str) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k != field}
    body[field] = _canonical_sha(body)
    return body


def _is_count(value: Any, minimum: int = 0) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and minimum <= value <= MAX_COUNT)


def _is_epoch(value: Any) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= 4_102_444_800)


def _is_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _is_rate(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0 <= float(value) <= 1)


def _secret_path(value: Any, path: str) -> str | None:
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
    text = "".join(ch for ch in str(value)[:cap]
                   if ch >= " " or ch == "\t")
    return html.escape(text, quote=True)


def _finding_severity(code: str) -> str:
    if code in CRITICAL_FINDINGS:
        return "critical"
    if code in _INFO_FINDINGS:
        return "info"
    return "major"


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
    blockers: tuple[str, ...]
    outcome: str | None
    events: tuple[dict[str, Any], ...]
    receipt: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "outcome": self.outcome,
                "events": copy.deepcopy(list(self.events)),
                "event_names": [e["event"] for e in self.events],
                "receipt": copy.deepcopy(self.receipt),
                "sender_called": False,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class WatchVerdict:
    ok: bool
    blockers: tuple[str, ...]
    outcome: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "outcome": self.outcome, "sender_called": False,
                "honesty": dict(HONESTY)}


def _threshold_blockers(thresholds: Any) -> list[str]:
    if not isinstance(thresholds, dict):
        return ["spec_thresholds_not_a_dict"]
    blockers = [f"spec_threshold_unknown:{k}"
                for k in sorted(set(thresholds) - THRESHOLD_FIELDS)]
    blockers += [f"spec_threshold_missing:{k}"
                 for k in sorted(THRESHOLD_FIELDS - set(thresholds))]
    for name in ("ack_rate_floor", "ack_rate_drop"):
        if name in thresholds and not _is_rate(thresholds[name]):
            blockers.append(f"spec_threshold_invalid:{name}")
    growth = thresholds.get("dead_letter_growth")
    if "dead_letter_growth" in thresholds and not (
            isinstance(growth, int)
            and not isinstance(growth, bool)
            and 1 <= growth <= MAX_DEAD_LETTER_GROWTH):
        blockers.append("spec_threshold_invalid:dead_letter_growth")
    severities = thresholds.get("new_finding_severities")
    if "new_finding_severities" in thresholds and not (
            isinstance(severities, list) and severities
            and len(set(severities)) == len(severities)
            and all(s in _SEVERITIES for s in severities)):
        blockers.append(
            "spec_threshold_invalid:new_finding_severities")
    return blockers


def make_delivery_audit_watch_spec(
        watch_id: Any, delivery_spec_sha256: Any = None,
        ack_rate_floor: Any = 0, ack_rate_drop: Any = 0.2,
        dead_letter_growth: Any = 1,
        new_finding_severities: Any = ("critical", "major"),
        events_enabled: Any = EVENTS) -> SpecResult:
    """Mint the sealed watch spec; invalid input refuses named."""
    for label, value in (("watch_id", watch_id),
                         ("delivery_spec_sha256",
                          delivery_spec_sha256)):
        path = _secret_path(value, label)
        if path:
            return SpecResult(
                False, (f"secret_like_input_refused_at:{path}",),
                None)
    thresholds = {
        "ack_rate_floor": ack_rate_floor,
        "ack_rate_drop": ack_rate_drop,
        "dead_letter_growth": dead_letter_growth,
        "new_finding_severities": (
            list(new_finding_severities)
            if isinstance(new_finding_severities, (list, tuple))
            else new_finding_severities)}
    blockers = _threshold_blockers(thresholds)
    if not (isinstance(watch_id, str)
            and _WATCH_ID.match(watch_id)):
        blockers.append("spec_watch_id_malformed")
    if delivery_spec_sha256 is not None and not _is_digest(
            delivery_spec_sha256):
        blockers.append("spec_delivery_spec_malformed")
    enabled = (list(events_enabled)
               if isinstance(events_enabled, (list, tuple))
               else events_enabled)
    if not (isinstance(enabled, list) and enabled
            and len(set(enabled)) == len(enabled)
            and all(e in _EVENT_SET for e in enabled)):
        blockers.append("spec_events_enabled_invalid")
        enabled = []
    if blockers:
        return SpecResult(False, tuple(dict.fromkeys(blockers)),
                          None)
    spec = _seal({
        "version": SPEC_VERSION, "kind": SPEC_KIND,
        "watch_id": watch_id,
        "delivery_spec_sha256": delivery_spec_sha256,
        "thresholds": thresholds,
        "events_enabled": [e for e in EVENTS if e in enabled],
        "honesty": dict(HONESTY)}, "spec_sha256")
    if spec["spec_sha256"] is None:
        return SpecResult(False, ("spec_not_canonical_json",), None)
    return SpecResult(True, (), spec)


def verify_delivery_audit_watch_spec(spec: Any) -> tuple[str, ...]:
    if spec is None:
        return ("spec_missing",)
    body = _as_body(spec)
    if body is None:
        return ("spec_not_a_dict",)
    path = _secret_path(body, "spec")
    if path:
        return (f"secret_like_input_refused_at:{path}",)
    blockers = [f"spec_unknown_field:{k}"
                for k in sorted(set(body) - SPEC_FIELDS)]
    blockers += [f"spec_missing_field:{k}"
                 for k in sorted(SPEC_FIELDS - set(body))]
    if "version" in body and body["version"] != SPEC_VERSION:
        blockers.append("spec_version_unknown")
    if "kind" in body and body["kind"] != SPEC_KIND:
        blockers.append("spec_kind_unknown")
    if "watch_id" in body and not (
            isinstance(body["watch_id"], str)
            and _WATCH_ID.match(body["watch_id"])):
        blockers.append("spec_watch_id_malformed")
    digest = body.get("delivery_spec_sha256")
    if digest is not None and not _is_digest(digest):
        blockers.append("spec_delivery_spec_malformed")
    if "thresholds" in body:
        blockers += _threshold_blockers(body["thresholds"])
    enabled = body.get("events_enabled")
    if "events_enabled" in body and not (
            isinstance(enabled, list) and enabled
            and len(set(enabled)) == len(enabled)
            and all(e in _EVENT_SET for e in enabled)
            and enabled == [e for e in EVENTS if e in enabled]):
        blockers.append("spec_events_enabled_invalid")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append("spec_honesty_mismatch")
    unsigned = {k: v for k, v in body.items() if k != "spec_sha256"}
    if body.get("spec_sha256") != _canonical_sha(unsigned):
        blockers.append("spec_hash_mismatch")
    return tuple(dict.fromkeys(blockers))


def _snapshot_error(snapshot: Any) -> str | None:
    """None when a carried snapshot is internally consistent."""
    if not isinstance(snapshot, dict) \
            or set(snapshot) != SNAPSHOT_FIELDS:
        return "snapshot_fields_invalid"
    codes = snapshot["finding_codes"]
    if not (isinstance(codes, list)
            and codes == sorted(set(codes))
            and all(c in AUDIT_FINDINGS for c in codes)):
        return "snapshot_finding_codes_invalid"
    severities = {c: _finding_severity(c) for c in codes}
    if snapshot["finding_severities"] != severities:
        return "snapshot_finding_severities_inconsistent"
    severity_counts = snapshot["severity_counts"]
    if not (isinstance(severity_counts, dict)
            and set(severity_counts) == set(_SEVERITIES)
            and all(_is_count(severity_counts[s])
                    for s in _SEVERITIES)):
        return "snapshot_severity_counts_invalid"
    for severity in _SEVERITIES:
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if severity_counts[severity] < derived:
            return "snapshot_severity_counts_inconsistent"
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    if snapshot["verdict"] != verdict or snapshot["valid"] is not (
            verdict == "clean"):
        return "snapshot_verdict_inconsistent"
    counts = snapshot["counts"]
    if not (isinstance(counts, dict)
            and set(counts) == set(COUNT_FIELDS)
            and all(_is_count(counts[k]) for k in COUNT_FIELDS)):
        return "snapshot_counts_invalid"
    if snapshot["dead_letters"] != counts["dead_letter"]:
        return "snapshot_dead_letters_inconsistent"
    if snapshot["fixture_as_live_named"] is not (
            "fixture_as_live" in codes):
        return "snapshot_fixture_flag_inconsistent"
    if snapshot["ack_claimed_fixed_named"] is not (
            "ack_as_fixed" in codes):
        return "snapshot_ack_fixed_flag_inconsistent"
    # PR #643 delta: breach naming is carried in the
    # counts, not only in finding codes. The flag must
    # agree with both, and the per-receipt count cannot
    # exceed the receipt count it was tallied over.
    if counts["recipient_breach_named"] > counts["receipts"]:
        return "snapshot_counts_invalid"
    if snapshot["recipient_breach_named"] is not bool(
            counts["recipient_breach_named"]
            or counts["recipient_breach_count_total"]
            or (_RECIPIENT_CODES & set(codes))):
        return "snapshot_recipient_flag_inconsistent"
    # PR #643 delta: breach count and code agree exactly
    # (ack never clears a named breach), and payload
    # counts present/unknown are re-derived, not trusted:
    # present + unknown <= receipts (an inconsistent
    # payload is counted neither way), unknown > 0 exactly
    # when its info code is named, never zero-filled.
    if bool(counts["recipient_breach_named"]) is not (
            "recipient_breach_named" in codes):
        return "snapshot_recipient_flag_inconsistent"
    if counts["payload_counts_present"] + counts[
            "payload_counts_unknown"] > counts["receipts"]:
        return "snapshot_counts_invalid"
    if bool(counts["payload_counts_unknown"]) is not (
            "payload_counts_unknown_named" in codes):
        return "snapshot_payload_counts_inconsistent"
    # PR #643 delta: count totals and count-delta naming
    # are watched, not merely carried. A positive total
    # requires its count (and, for breach/unknown, its
    # code); a zero count beside a positive total is a
    # resealed inconsistency, never zero-filled or
    # laundered through ack. count_delta_named is tallied
    # per receipt and cannot exceed the receipt count.
    if counts["recipient_breach_count_total"] and not (
            counts["recipient_breach_named"]
            and "recipient_breach_named" in codes):
        return "snapshot_recipient_flag_inconsistent"
    if counts["payload_counts_present_total"] and not \
            counts["payload_counts_present"]:
        return "snapshot_payload_counts_inconsistent"
    if counts["payload_counts_unknown_total"] and not (
            counts["payload_counts_unknown"]
            and "payload_counts_unknown_named" in codes):
        return "snapshot_payload_counts_inconsistent"
    if counts["count_delta_named"] > counts["receipts"]:
        return "snapshot_counts_invalid"
    # PR #643 delta: count-total delta naming is watched,
    # not merely carried. Tallied per audited receipt, it
    # cannot exceed the receipt count; a resealed snapshot
    # (current or previous, both pass through here)
    # inflating it refuses strict, never zero-filled or
    # laundered through ack.
    if counts["count_total_delta_named"] > counts["receipts"]:
        return "snapshot_counts_invalid"
    # PR #643 delta: count-total-delta delta naming is
    # watched, not merely carried. Tallied per audited
    # receipt, it cannot exceed the receipt count; a
    # resealed snapshot (current or previous, both pass
    # through here) inflating it refuses strict, never
    # zero-filled or laundered through ack.
    if counts["count_total_delta_delta_named"] > \
            counts["receipts"]:
        return "snapshot_counts_invalid"
    # PR #643 delta: count-total-delta-delta-delta naming
    # is watched, not merely carried. Tallied per audited
    # receipt, it cannot exceed the receipt count; a
    # resealed snapshot (current or previous, both pass
    # through here) inflating it refuses strict, never
    # zero-filled or laundered through ack/watch.
    if counts["count_total_delta_delta_delta_named"] > \
            counts["receipts"]:
        return "snapshot_counts_invalid"
    deliveries = counts["deliveries"]
    expected_rate = None
    if deliveries and counts["fixture_receipts"] == 0:
        if counts["acked"] > deliveries:
            return "snapshot_ack_rate_inconsistent"
        expected_rate = round(counts["acked"] / deliveries, 6)
    if snapshot["ack_rate"] != expected_rate:
        return "snapshot_ack_rate_inconsistent"
    if snapshot["ack_rate_unknown_named"] is not (
            expected_rate is None):
        return "snapshot_ack_rate_unknown_inconsistent"
    if snapshot["ack_rate_denominator_named"] != deliveries:
        return "snapshot_ack_rate_denominator_inconsistent"
    if not _is_count(snapshot["receipt_count"]) \
            or not _is_epoch(snapshot["as_of"]):
        return "snapshot_counts_invalid"
    for field in ("audit_sha256", "delivery_spec_sha256",
                  "watch_receipt_sha256",
                  "chain_head_receipt_sha256"):
        if snapshot[field] is not None and not _is_digest(
                snapshot[field]):
            return "snapshot_digest_invalid"
    if snapshot["audit_sha256"] is None:
        return "snapshot_digest_invalid"
    return None


def _audit_snapshot(audit: Any) -> tuple[dict | None, str | None]:
    """Hash-verified strict PR #643 audit -> snapshot or error."""
    body = _as_body(audit)
    if body is None:
        return None, "audit_not_a_dict"
    if set(body) != AUDIT_FIELDS:
        return None, "audit_fields_invalid"
    if body["version"] != 1 or body["kind"] != AUDIT_KIND:
        return None, "audit_kind_unknown"
    if body["honesty"] != AUDIT_HONESTY:
        return None, "audit_honesty_mismatch"
    unsigned = {k: v for k, v in body.items() if k != "audit_sha256"}
    if body["audit_sha256"] != _canonical_sha(unsigned):
        return None, "audit_hash_mismatch"
    codes = body["finding_codes"]
    counts = body["counts"]
    if not isinstance(codes, list) or not isinstance(counts, dict):
        return None, "audit_snapshot_unusable"
    deliveries = counts.get("deliveries", 0)
    ack_rate = None
    if isinstance(deliveries, int) and deliveries \
            and counts.get("fixture_receipts") == 0 \
            and isinstance(counts.get("acked"), int) \
            and counts["acked"] <= deliveries:
        ack_rate = round(counts["acked"] / deliveries, 6)
    snapshot = {
        "audit_sha256": body["audit_sha256"],
        "delivery_spec_sha256": body["spec_sha256"],
        "watch_receipt_sha256": body["watch_receipt_sha256"],
        "chain_head_receipt_sha256":
            body["chain_head_receipt_sha256"],
        "receipt_count": body["receipt_count"],
        "finding_codes": codes,
        "finding_severities": {
            c: _finding_severity(c) for c in codes
            if isinstance(c, str)},
        "severity_counts": body["severity_counts"],
        "counts": counts, "valid": body["valid"],
        "verdict": body["verdict"], "as_of": body["as_of"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": deliveries,
        "ack_rate_unknown_named": ack_rate is None,
        "dead_letters": counts.get("dead_letter"),
        "fixture_as_live_named": "fixture_as_live" in codes,
        "ack_claimed_fixed_named": "ack_as_fixed" in codes,
        "recipient_breach_named": bool(
            counts.get("recipient_breach_named")
            or counts.get("recipient_breach_count_total")
            or (_RECIPIENT_CODES & set(codes))),
    }
    error = _snapshot_error(snapshot)
    return (None, error) if error else (snapshot, None)


def _receipt_blockers(body: dict[str, Any], prefix: str) -> list[str]:
    blockers = [f"{prefix}_unknown_field:{k}"
                for k in sorted(set(body) - RECEIPT_FIELDS)]
    blockers += [f"{prefix}_missing_field:{k}"
                 for k in sorted(RECEIPT_FIELDS - set(body))]
    if "version" in body and body["version"] != RECEIPT_VERSION:
        blockers.append(f"{prefix}_version_unknown")
    if "kind" in body and body["kind"] != RECEIPT_KIND:
        blockers.append(f"{prefix}_kind_unknown")
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append(f"{prefix}_honesty_mismatch")
    if "delivery" in body and body["delivery"] != DELIVERY:
        blockers.append(f"{prefix}_delivery_mismatch")
    events = body.get("events")
    if "events" in body and not (
            isinstance(events, list) and all(
                isinstance(e, dict) and set(e) == EVENT_FIELDS
                and e["event"] in _EVENT_SET
                and e["severity"] == _SEVERITY[e["event"]]
                and isinstance(e["alert"], bool)
                and isinstance(e["detail"], dict)
                for e in events)):
        blockers.append(f"{prefix}_events_invalid")
    if "outcome" in body and body["outcome"] not in (
            "ok", "alert", "blocked"):
        blockers.append(f"{prefix}_outcome_unknown")
    if not _is_count(body.get("sequence"), 1) \
            or not _is_epoch(body.get("observed_at")) \
            or not isinstance(body.get("rung_down"), bool) \
            or not isinstance(body.get("blockers"), list):
        blockers.append(f"{prefix}_state_invalid")
    for field in ("snapshot", "carried_snapshot"):
        value = body.get(field)
        if value is not None and _snapshot_error(value):
            blockers.append(f"{prefix}_snapshot_invalid")
    if body.get("rung_down") is False \
            and body.get("snapshot") is None:
        blockers.append(f"{prefix}_snapshot_invalid")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append(f"{prefix}_hash_mismatch")
    return list(dict.fromkeys(blockers))


def _event(name: str, enabled: set[str],
           detail: dict[str, Any]) -> dict[str, Any]:
    return {"event": name, "severity": _SEVERITY[name],
            "alert": name in enabled, "detail": detail}


def _observe(spec: Any, current: dict[str, Any] | None,
             rung_error: str | None, current_source: str,
             previous_receipt: Any,
             observed_at: Any) -> WatchResult:
    spec_blockers = verify_delivery_audit_watch_spec(spec)
    if spec_blockers:
        return WatchResult(False, spec_blockers, "blocked", (),
                           None)
    spec_body = _as_body(spec)
    if not _is_epoch(observed_at):
        return WatchResult(False, ("observed_at_invalid",),
                           "blocked", (), None)
    prev = None
    prev_snapshot = None
    prev_rung_down = False
    sequence = 1
    prev_sha = None
    if previous_receipt is not None:
        prev = _as_body(previous_receipt)
        if prev is None:
            return WatchResult(
                False, ("prev_receipt_not_a_dict",), "blocked",
                (), None)
        blockers = _receipt_blockers(prev, "prev_receipt")
        if prev.get("spec_sha256") != spec_body["spec_sha256"]:
            blockers.append("prev_receipt_spec_mismatch")
        if prev.get("watch_id") != spec_body["watch_id"]:
            blockers.append("prev_receipt_watch_mismatch")
        if _is_epoch(prev.get("observed_at")) \
                and observed_at < prev["observed_at"]:
            blockers.append("watch_clock_regression")
        if blockers:
            # Never advance on unverified state.
            return WatchResult(
                False, tuple(dict.fromkeys(blockers)), "blocked",
                (), prev)
        sequence = prev["sequence"] + 1
        prev_sha = prev["receipt_sha256"]
        prev_rung_down = prev["rung_down"]
        prev_snapshot = (prev["carried_snapshot"]
                         if prev_rung_down else prev["snapshot"])
    thresholds = spec_body["thresholds"]
    enabled = set(spec_body["events_enabled"])
    events: list[dict[str, Any]] = []
    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None,
             "verdict_transition_named": None,
             "chain_head_changed_named": None,
             "receipt_count_delta_named": None,
             "recipient_breach_delta_named": None,
             "partial_retry_pending_delta_named": None,
             "payload_counts_present_delta_named": None,
             "payload_counts_unknown_delta_named": None,
             "recipient_breach_count_total_delta_named": None,
             "payload_counts_present_total_delta_named": None,
             "payload_counts_unknown_total_delta_named": None,
             "count_delta_named_delta_named": None,
             "count_total_delta_named_delta_named": None,
             "count_total_delta_delta_named_delta_named":
                 None,
             "count_total_delta_delta_delta_named_"
                 "delta_named": None}
    snapshot = None
    carried = None
    if rung_error is not None:
        events.append(_event("rung_down", enabled, {
            "error": rung_error, "current_source": current_source,
            "comparison_claimed_named": False,
            "previous_snapshot_carried_named":
                prev_snapshot is not None,
            "previous_verdict_named":
                (prev_snapshot or {}).get("verdict")}))
        carried = prev_snapshot
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if prev_snapshot is None:
            if prev_rung_down:
                events.append(_event("recovered", enabled, {
                    "reasons_named": ["previous_rung_down"],
                    "current_verdict": current["verdict"]}))
            else:
                events.append(_event("baseline", enabled, {
                    "previous_present_named": prev is not None,
                    "current_verdict": current["verdict"],
                    "current_finding_codes":
                        current["finding_codes"]}))
            if fixture_now:
                events.append(_event("fixture_as_live", enabled, {
                    "previously_present_named": False,
                    "detail": "fixture claimed live; never "
                              "counted as live delivery"}))
            if floor_breach:
                events.append(_event("ack_rate_drop", enabled, {
                    "triggers_named": ["ack_rate_floor"],
                    "previous_ack_rate": None,
                    "current_ack_rate": ack_rate,
                    "ack_rate_floor":
                        thresholds["ack_rate_floor"]}))
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved = sorted(prev_codes - curr_codes)
            firing = [c for c in new_codes
                      if current["finding_severities"][c]
                      in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes if c not in firing]
            dead_delta = (current["dead_letters"]
                          - prev_snapshot["dead_letters"])
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot["ack_rate"]
            ack_delta = (round(prev_rate - ack_rate, 6)
                         if prev_rate is not None
                         and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            below["verdict_transition_named"] = (
                None if prev_snapshot["verdict"]
                == current["verdict"] else
                prev_snapshot["verdict"] + "->"
                + current["verdict"])
            below["chain_head_changed_named"] = (
                prev_snapshot["chain_head_receipt_sha256"]
                != current["chain_head_receipt_sha256"])
            below["receipt_count_delta_named"] = (
                current["receipt_count"]
                - prev_snapshot["receipt_count"])
            # PR #643 movement under threshold still named:
            # breach and partial-retry-pending count deltas
            # ride below_threshold so a no_change poll never
            # hides either growing under a sealed threshold.
            below["recipient_breach_delta_named"] = (
                current["counts"]["recipient_breach_named"]
                - prev_snapshot["counts"]
                ["recipient_breach_named"])
            below["partial_retry_pending_delta_named"] = (
                current["counts"]["partial_retry_pending"]
                - prev_snapshot["counts"]
                ["partial_retry_pending"])
            # PR #643 movement under threshold still named:
            # payload-counts present/unknown deltas ride
            # below_threshold so a poll sliding from present
            # counts to unknown (or back) is never hidden
            # behind no_change or zero-filled.
            below["payload_counts_present_delta_named"] = (
                current["counts"]["payload_counts_present"]
                - prev_snapshot["counts"]
                ["payload_counts_present"])
            below["payload_counts_unknown_delta_named"] = (
                current["counts"]["payload_counts_unknown"]
                - prev_snapshot["counts"]
                ["payload_counts_unknown"])
            # PR #643 movement under threshold still named:
            # breach/payload count totals and count-delta
            # naming deltas ride below_threshold so growth
            # in a total (or in delta naming itself) is
            # never hidden behind no_change; with no
            # comparable previous snapshot they stay null,
            # unknown named, never zero-filled.
            for _field, _key in (
                    ("recipient_breach_count_total",
                     "recipient_breach_count_total_delta_named"),
                    ("payload_counts_present_total",
                     "payload_counts_present_total_delta_named"),
                    ("payload_counts_unknown_total",
                     "payload_counts_unknown_total_delta_named"),
                    ("count_delta_named",
                     "count_delta_named_delta_named"),
                    ("count_total_delta_named",
                     "count_total_delta_named_delta_named"),
                    ("count_total_delta_delta_named",
                     "count_total_delta_delta_named_"
                     "delta_named"),
                    ("count_total_delta_delta_delta_named",
                     "count_total_delta_delta_delta_named_"
                     "delta_named")):
                below[_key] = (
                    current["counts"][_field]
                    - prev_snapshot["counts"][_field])
            prev_fixture = prev_snapshot["fixture_as_live_named"]
            reasons = []
            if prev_rung_down:
                reasons.append("previous_rung_down")
            if prev_snapshot["verdict"] != "clean" \
                    and current["verdict"] == "clean":
                reasons.append("verdict_clean_after_"
                               + prev_snapshot["verdict"])
            if prev_fixture and not fixture_now:
                reasons.append("fixture_as_live_cleared")
            if reasons:
                events.append(_event("recovered", enabled, {
                    "reasons_named": reasons,
                    "previous_verdict": prev_snapshot["verdict"],
                    "current_verdict": current["verdict"]}))
            if fixture_now:
                events.append(_event("fixture_as_live", enabled, {
                    "previously_present_named": prev_fixture,
                    "detail": "alarmed every poll while present; "
                              "never live delivery"}))
            if firing:
                events.append(_event("new_finding", enabled, {
                    "finding_codes": firing,
                    "finding_severities": {
                        c: current["finding_severities"][c]
                        for c in firing}}))
            if resolved:
                events.append(_event("finding_resolved", enabled,
                                     {"finding_codes": resolved}))
            if dead_delta >= thresholds["dead_letter_growth"]:
                events.append(_event("dead_letter_growth",
                                     enabled, {
                    "previous_dead_letters":
                        prev_snapshot["dead_letters"],
                    "current_dead_letters":
                        current["dead_letters"],
                    "dead_letter_delta": dead_delta,
                    "dead_letter_growth_threshold":
                        thresholds["dead_letter_growth"]}))
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                events.append(_event("ack_rate_drop", enabled, {
                    "triggers_named": [
                        n for n, f in (("ack_rate_drop", drop_fires),
                                       ("ack_rate_floor",
                                        floor_breach)) if f],
                    "previous_ack_rate": prev_rate,
                    "current_ack_rate": ack_rate,
                    "ack_rate_delta": ack_delta,
                    "ack_rate_drop_threshold":
                        thresholds["ack_rate_drop"],
                    "ack_rate_floor":
                        thresholds["ack_rate_floor"],
                    "ack_rate_unknown_named":
                        current["ack_rate_unknown_named"]}))
            if not events:
                events.append(_event("no_change", enabled, {
                    "current_verdict": current["verdict"],
                    "finding_codes_unchanged_named":
                        prev_codes == curr_codes,
                    "below_threshold_named": dict(below),
                    "ack_rate_unknown_named":
                        current["ack_rate_unknown_named"]}))
    outcome = ("alert" if any(e["alert"] and e["event"]
                              in _ALERT_EVENTS for e in events)
               else "ok")
    receipt = _seal({
        "version": RECEIPT_VERSION, "kind": RECEIPT_KIND,
        "watch_id": spec_body["watch_id"],
        "spec_sha256": spec_body["spec_sha256"],
        "sequence": sequence, "prev_receipt_sha256": prev_sha,
        "observed_at": observed_at,
        "current_source": current_source, "snapshot": snapshot,
        "carried_snapshot": carried,
        "rung_down": rung_error is not None,
        "rung_error": rung_error, "below_threshold": below,
        "events": events, "outcome": outcome, "blockers": [],
        "delivery": dict(DELIVERY), "honesty": dict(HONESTY)},
        "receipt_sha256")
    return WatchResult(True, (), outcome, tuple(events), receipt)


def _secret_blocker(pairs: list) -> str | None:
    for label, value in pairs:
        if value is None:
            continue
        path = _secret_path(value, label)
        if path:
            return f"secret_like_input_refused_at:{path}"
    return None


def observe_delivery_audit(spec: Any, audit_receipt: Any = None,
                           previous_receipt: Any = None,
                           observed_at: Any = None) -> WatchResult:
    """One poll over a supplied PR #643 audit receipt/result."""
    blocker = _secret_blocker([("spec", spec),
                               ("audit_receipt", audit_receipt),
                               ("previous_receipt",
                                previous_receipt)])
    if blocker:
        return WatchResult(False, (blocker,), "blocked", (),
                           _as_body(previous_receipt))
    if audit_receipt is None:
        return WatchResult(False, ("audit_input_missing",),
                           "blocked", (),
                           _as_body(previous_receipt))
    snapshot, error = _audit_snapshot(audit_receipt)
    spec_body = _as_body(spec) or {}
    bound = spec_body.get("delivery_spec_sha256")
    if snapshot is not None and bound is not None \
            and snapshot["delivery_spec_sha256"] != bound:
        snapshot, error = None, "audit_delivery_spec_mismatch"
    return _observe(spec, snapshot, error, "audit_receipt_supplied",
                    previous_receipt, observed_at)


def observe_delivery_chain_audit(
        spec: Any, delivery_spec: Any, chain: Any,
        watch_receipt: Any = None, previous_receipt: Any = None,
        observed_at: Any = None, now: Any = None) -> WatchResult:
    """One poll deriving the audit by re-running PR #643 audit."""
    blocker = _secret_blocker([("spec", spec),
                               ("delivery_spec", delivery_spec),
                               ("chain", chain),
                               ("watch_receipt", watch_receipt),
                               ("previous_receipt",
                                previous_receipt)])
    if blocker:
        return WatchResult(False, (blocker,), "blocked", (),
                           _as_body(previous_receipt))
    derived = audit_delivery_chain(
        delivery_spec, chain, watch_receipt=watch_receipt, now=now)
    if not derived.ok:
        return _observe(
            spec, None,
            "audit_derivation_failed_named:"
            + ",".join(derived.blockers),
            "derived_from_delivery_chain", previous_receipt,
            observed_at)
    snapshot, error = _audit_snapshot(derived.audit)
    spec_body = _as_body(spec) or {}
    bound = spec_body.get("delivery_spec_sha256")
    if snapshot is not None and bound is not None \
            and snapshot["delivery_spec_sha256"] != bound:
        snapshot, error = None, "audit_delivery_spec_mismatch"
    return _observe(spec, snapshot, error,
                    "derived_from_delivery_chain",
                    previous_receipt, observed_at)


def _verify(spec: Any, receipt: Any,
            rederived: WatchResult) -> WatchVerdict:
    blocker = _secret_blocker([("spec", spec),
                               ("receipt", receipt)])
    if blocker:
        return WatchVerdict(False, (blocker,), None)
    if receipt is None:
        return WatchVerdict(False, ("receipt_missing",), None)
    body = _as_body(receipt)
    if body is None:
        return WatchVerdict(False, ("receipt_not_a_dict",), None)
    blockers = _receipt_blockers(body, "receipt")
    if not rederived.ok or rederived.receipt is None:
        blockers += list(rederived.blockers) or \
            ["receipt_not_rederivable"]
    elif body != rederived.receipt:
        for field in sorted(set(body) | set(rederived.receipt)):
            if body.get(field) != rederived.receipt.get(field):
                blockers.append(f"watch_receipt_mismatch:{field}")
    blockers = list(dict.fromkeys(blockers))
    return WatchVerdict(not blockers, tuple(blockers),
                        body.get("outcome")
                        if isinstance(body.get("outcome"), str)
                        else None)


def verify_delivery_audit_watch_receipt(
        spec: Any, receipt: Any, audit_receipt: Any = None,
        previous_receipt: Any = None) -> WatchVerdict:
    """Verify by exact re-derivation from the supplied audit."""
    body = _as_body(receipt) or {}
    return _verify(spec, receipt, observe_delivery_audit(
        spec, audit_receipt, previous_receipt,
        body.get("observed_at")))


def verify_delivery_audit_watch_chain_receipt(
        spec: Any, receipt: Any, delivery_spec: Any, chain: Any,
        watch_receipt: Any = None,
        previous_receipt: Any = None,
        now: Any = None) -> WatchVerdict:
    body = _as_body(receipt) or {}
    return _verify(spec, receipt, observe_delivery_chain_audit(
        spec, delivery_spec, chain, watch_receipt,
        previous_receipt, body.get("observed_at"), now=now))


def verify_delivery_audit_watch_chain(
        spec: Any, receipts: Any) -> WatchVerdict:
    """Linkage/sequence/spec/clock check over stored receipts."""
    blocker = _secret_blocker([("spec", spec),
                               ("receipts", receipts)])
    if blocker:
        return WatchVerdict(False, (blocker,), None)
    spec_blockers = verify_delivery_audit_watch_spec(spec)
    if spec_blockers:
        return WatchVerdict(False, spec_blockers, None)
    if not isinstance(receipts, (list, tuple)):
        return WatchVerdict(False, ("watch_chain_not_a_list",),
                            None)
    if len(receipts) > MAX_WATCH_CHAIN:
        return WatchVerdict(
            False,
            ("watch_chain_too_large_refused_not_truncated",), None)
    spec_body = _as_body(spec)
    blockers: list[str] = []
    prev = None
    for index, entry in enumerate(receipts):
        body = _as_body(entry)
        if body is None:
            blockers.append("watch_chain_entry_not_a_dict")
            continue
        if _receipt_blockers(body, "receipt"):
            blockers.append("watch_chain_hash_mismatch")
        if body.get("honesty") != HONESTY:
            blockers.append("watch_chain_honesty_mismatch")
        if body.get("spec_sha256") != spec_body["spec_sha256"]:
            blockers.append("watch_chain_spec_mismatch")
        if body.get("sequence") != index + 1:
            blockers.append("watch_chain_sequence_broken")
        expected_prev = prev["receipt_sha256"] if prev else None
        if body.get("prev_receipt_sha256") != expected_prev:
            blockers.append("watch_chain_broken_linkage")
        if prev and _is_epoch(body.get("observed_at")) \
                and body["observed_at"] < prev["observed_at"]:
            blockers.append("watch_chain_clock_regression")
        prev = body
    blockers = list(dict.fromkeys(blockers))
    return WatchVerdict(not blockers, tuple(blockers),
                        prev.get("outcome") if prev else None)


def export_watch_receipt_json(receipt: Any) -> str | None:
    body = _as_body(receipt)
    if body is None or _secret_path(body, "receipt") \
            or _receipt_blockers(body, "receipt"):
        return None
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _import_json(payload: Any) -> tuple[Any, tuple[str, ...]]:
    if isinstance(payload, (dict, list)):
        return payload, ()
    if not isinstance(payload, (str, bytes)):
        return None, ("import_not_json",)
    def no_dupes(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate")
            obj[key] = value
        return obj
    try:
        return json.loads(payload, object_pairs_hook=no_dupes), ()
    except ValueError as exc:
        if str(exc) == "duplicate":
            return None, ("import_duplicate_json_keys",)
        return None, ("import_not_json",)


def import_watch_receipt(payload: Any) -> WatchResult:
    obj, blockers = _import_json(payload)
    if blockers:
        return WatchResult(False, blockers, "blocked", (), None)
    if not isinstance(obj, dict):
        return WatchResult(False, ("import_not_an_object",),
                           "blocked", (), None)
    path = _secret_path(obj, "receipt")
    if path:
        return WatchResult(
            False, (f"secret_like_input_refused_at:{path}",),
            "blocked", (), None)
    errors = _receipt_blockers(obj, "receipt")
    if errors:
        return WatchResult(False, tuple(errors), "blocked", (),
                           None)
    return WatchResult(True, (), obj["outcome"],
                       tuple(obj["events"]), obj)


def import_watch_spec(payload: Any) -> SpecResult:
    obj, blockers = _import_json(payload)
    if blockers:
        return SpecResult(False, blockers, None)
    if not isinstance(obj, dict):
        return SpecResult(False, ("import_not_an_object",), None)
    errors = verify_delivery_audit_watch_spec(obj)
    return SpecResult(not errors, errors, obj if not errors else None)


def render_watch_result(result: WatchResult) -> str:
    lines = [f"outcome={_escape(result.outcome)}",
             f"ok={str(result.ok).lower()}",
             "sender_called=false", "ack_means_fixed=false",
             "fixture_never_live=true",
             "recipient_breach_never_cleared_by_ack=true",
             "payload_counts_unknown_never_zero_filled=true",
             "count_totals_watched_not_laundered=true",
             "count_total_delta_named_bounded_by_receipts=true",
             "count_total_delta_delta_named_bounded_by_"
             "receipts=true",
             "count_total_delta_delta_delta_named_bounded_"
             "by_receipts=true",
             "count_total_delta_delta_delta_deltas_null_"
             "unknown_never_zero_filled=true",
             "ack_as_fixed_critical=true",
             "delivery=receipt_only_no_external_send"]
    for event in result.events:
        lines.append(
            f"event={_escape(event['event'])} "
            f"severity={_escape(event['severity'])} "
            f"alert={str(event['alert']).lower()}")
    for blocker in result.blockers:
        lines.append(f"blocker={_escape(blocker)}")
    if result.receipt:
        lines.append("receipt_sha256="
                     + _escape(result.receipt["receipt_sha256"]))
        lines.append(f"sequence={result.receipt['sequence']}")
    return "\n".join(lines)


def _load_json_file(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ceiling-pin delivery audit watch "
                    "(watch/verify only, receipt-only)")
    parser.add_argument("--spec-json", required=True)
    parser.add_argument("--audit-receipt-json")
    parser.add_argument("--delivery-spec-json")
    parser.add_argument("--chain-json")
    parser.add_argument("--watch-receipt-json")
    parser.add_argument("--previous-receipt-json")
    parser.add_argument("--verify-receipt-json")
    parser.add_argument("--observed-at", type=int)
    parser.add_argument("--now", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        spec = _load_json_file(args.spec_json)
        previous = (_load_json_file(args.previous_receipt_json)
                    if args.previous_receipt_json else None)
        audit = (_load_json_file(args.audit_receipt_json)
                 if args.audit_receipt_json else None)
        if args.verify_receipt_json:
            receipt = _load_json_file(args.verify_receipt_json)
            if args.chain_json:
                verdict = verify_delivery_audit_watch_chain_receipt(
                    spec, receipt,
                    _load_json_file(args.delivery_spec_json),
                    _load_json_file(args.chain_json),
                    _load_json_file(args.watch_receipt_json)
                    if args.watch_receipt_json else None,
                    previous, now=args.now)
            else:
                verdict = verify_delivery_audit_watch_receipt(
                    spec, receipt, audit, previous)
            print(json.dumps(verdict.as_dict(), sort_keys=True)
                  if args.json else
                  f"verify_ok={str(verdict.ok).lower()} "
                  f"blockers={','.join(verdict.blockers)}")
            return 0 if verdict.ok else 2
        if args.observed_at is None:
            parser.error("--observed-at is required for watch")
        if args.chain_json:
            result = observe_delivery_chain_audit(
                spec, _load_json_file(args.delivery_spec_json),
                _load_json_file(args.chain_json),
                _load_json_file(args.watch_receipt_json)
                if args.watch_receipt_json else None,
                previous, args.observed_at, now=args.now)
        else:
            result = observe_delivery_audit(
                spec, audit, previous, args.observed_at)
    except (OSError, ValueError) as exc:
        print(f"blocked=input_unreadable:{type(exc).__name__}",
              file=sys.stderr)
        return 2
    print(json.dumps(result.as_dict(), sort_keys=True)
          if args.json else render_watch_result(result))
    return 0 if result.ok and result.outcome == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
