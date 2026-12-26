"""Ceiling-pin audit watch: named events over the audit-trail ledger.

PR #135 seals the PR #128 audit chain into a persistent append-only
ledger, but a sealed ledger nobody watches is only evidence after
the fact: nothing notices the moment a stored copy is truncated,
replayed, rolled back, left stale, or quietly stops advancing.
This successor organ is the watch over that ledger:

* **a sealed watch spec**: ``make_watch_spec`` binds a watch id, an
  optional plan digest, thresholds (``stale_after_seconds``,
  ``burst_new_entries``), and the enabled event set into one
  closed-shape spec under ``spec_sha256``. Hand edits, unknown
  fields, unknown events, and non-positive thresholds refuse by
  name; the spec a receipt was issued under is the spec it is
  verified against, never a silently swapped one;
* **caller-owned state, hash-verified**: the watch keeps no state
  of its own. Each observation takes the caller's previous watch
  receipt, verifies its closed shape and recomputes its
  ``receipt_sha256`` before trusting a single field of it, and
  returns the next receipt for the caller to store. A tampered,
  rehashed-but-inconsistent, wrong-spec, or clock-regressed
  previous receipt refuses the observation by name and returns
  the previous state unchanged — the watch never advances on
  unverified state;
* **eight named events, derived not asserted**: ``baseline``
  (first verified observation), ``no_change``, ``new_entry``
  (exact-prefix extension, burst threshold named when crossed),
  ``replay_attempt`` (a previously seen or shorter ledger
  re-presented after the trail advanced), ``tamper_detected``
  (envelope/plan/honesty break in the PR #135 ledger),
  ``chain_break`` (PR #128 chain break or rewritten history that
  is no longer an exact-prefix extension of the last good
  state), ``stale_trail`` (no advance within the spec's stale
  threshold, measured from the last advance, not the last look),
  and ``recovered`` (a valid exact-prefix ledger again after an
  alerting observation). Events outside the spec's enabled set
  are still recorded, with ``alert: false`` — suppression is
  visible in the receipt, never silent;
* **last-good state only moves forward**: an invalid, replayed,
  or rewritten ledger never replaces the last verified state in
  the receipt; it is carried forward unchanged so recovery is
  measured against the last good trail, not against the attack;
* **delivery is receipt-only**: this organ sends nothing. There
  is no network, mail, webhook, or chat path in this module, no
  ``--send``, ``--apply``, ``--write``, or ``--out`` flag, and
  every receipt carries ``delivery.mode = receipt_only`` with
  ``external_send: false`` and ``delivered_by_organ: false``.
  Handing the receipt to a human or another system is the
  caller's act, and the receipt says so;
* **verify re-derives**: ``verify_watch_receipt`` does not trust
  the receipt's own claims — it re-runs the observation from
  spec + previous receipt + ledger + ``observed_at`` and
  compares every field, so a rehashed forgery (events softened,
  outcome flipped, last-good rolled back) refuses by field name.
  ``verify_watch_chain`` checks a stored receipt sequence's
  linkage, sequence, spec binding, and clock monotonicity.

Honesty bounds, named in every spec and receipt: the digests are
*unkeyed* sha256 — consistency, not authenticity; anyone who can
recompute a hash can mint a self-consistent spec, receipt, or
ledger, and only comparing digests against copies held through a
trusted channel (which this organ deliberately does not invent)
detects wholesale replacement. The clock is caller-supplied
(``observed_at``); the organ reads no wall clock, so a caller
lying about time can manufacture or hide staleness, and the
receipt binds the claimed time rather than proving it. State is
caller-owned and grows with the trail (entry and seen-ledger
digests are carried so prefix and replay checks stay exact);
nothing is persisted or delivered by the organ, the census is
never written, and no ceiling is ever raised.

CLI::

    python3 -m nomorals.tools.ceiling_pin_audit_watch \
        --make-spec --watch-id ceiling-pin --stale-after-seconds 86400
    python3 -m nomorals.tools.ceiling_pin_audit_watch \
        --spec-json spec.json --ledger-json ledger.json \
        --observed-at 1767225600 \
        --previous-receipt-json watch-receipt.json
    python3 -m nomorals.tools.ceiling_pin_audit_watch \
        --spec-json spec.json --ledger-json ledger.json \
        --verify-receipt-json watch-receipt.json

Exit 0 when the observation outcome is ``ok``, exit 2 when it
alerts or is blocked, with named events/blockers either way. The
next receipt is printed (``--json`` for the machine form);
storing and delivering it are the caller's acts, never this
organ's.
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

from nomorals.tools.ceiling_pin_audit_trail import (
    is_known_ledger_blocker,
    ledger_digest,
    verify_ledger,
)

__all__ = [
    "EVENTS",
    "RECEIPT_FIELDS",
    "SPEC_FIELDS",
    "WATCH_BLOCKERS",
    "SpecResult",
    "WatchResult",
    "WatchVerdict",
    "export_watch_receipt_json",
    "import_watch_receipt",
    "import_watch_spec",
    "is_known_watch_blocker",
    "make_watch_spec",
    "observe_ledger",
    "render_watch_result",
    "verify_watch_chain",
    "verify_watch_receipt",
    "verify_watch_spec",
    "main",
]

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_WATCH_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

SPEC_VERSION = 1
SPEC_KIND = "ceiling_pin_audit_watch_spec"
RECEIPT_VERSION = 1
RECEIPT_KIND = "ceiling_pin_audit_watch_receipt"

#: The closed event vocabulary, in canonical receipt order.
EVENTS = (
    "baseline", "no_change", "new_entry", "replay_attempt",
    "tamper_detected", "chain_break", "stale_trail", "recovered",
)
_EVENT_SET = frozenset(EVENTS)
_SEVERITY = {
    "baseline": "info", "no_change": "info", "new_entry": "info",
    "replay_attempt": "critical", "tamper_detected": "critical",
    "chain_break": "critical", "stale_trail": "warning",
    "recovered": "info",
}
_OUTCOMES = frozenset({"ok", "alert", "blocked"})

SPEC_FIELDS = frozenset({
    "version", "kind", "watch_id", "plan_sha256", "thresholds",
    "events_enabled", "honesty", "spec_sha256",
})
THRESHOLD_FIELDS = frozenset({
    "stale_after_seconds", "burst_new_entries",
})
RECEIPT_FIELDS = frozenset({
    "version", "kind", "watch_id", "spec_sha256", "sequence",
    "prev_receipt_sha256", "observed_at", "plan_sha256",
    "observed_ledger_sha256", "observed_length",
    "observed_head_audit_sha256", "ledger_ok",
    "last_good_ledger_sha256", "last_good_length",
    "last_good_head_audit_sha256", "last_advance_at",
    "entry_audit_sha256s", "seen_ledger_sha256s", "events",
    "outcome", "blockers", "delivery", "honesty",
    "receipt_sha256",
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

#: Closed vocabulary of blockers this organ may emit. Ledger-level
#: blockers from PR #135 (and PR #128 through it) pass through
#: under their own names; the names here are the watch layer's own.
WATCH_BLOCKERS = frozenset({
    "spec_missing", "spec_not_a_dict", "spec_version_unknown",
    "spec_kind_unknown", "spec_hash_mismatch",
    "spec_watch_id_malformed", "spec_plan_malformed",
    "spec_thresholds_not_a_dict", "spec_events_enabled_invalid",
    "spec_honesty_mismatch", "spec_not_canonical_json",
    "prev_receipt_not_a_dict", "prev_receipt_version_unknown",
    "prev_receipt_kind_unknown", "prev_receipt_hash_mismatch",
    "prev_receipt_spec_mismatch", "prev_receipt_watch_mismatch",
    "prev_receipt_honesty_mismatch",
    "prev_receipt_delivery_mismatch",
    "prev_receipt_events_invalid", "prev_receipt_outcome_unknown",
    "prev_receipt_state_invalid",
    "observed_at_invalid", "watch_clock_regression",
    "watch_plan_mismatch",
    "receipt_missing", "receipt_not_a_dict",
    "receipt_version_unknown", "receipt_kind_unknown",
    "receipt_hash_mismatch", "receipt_honesty_mismatch",
    "receipt_delivery_mismatch", "receipt_events_invalid",
    "receipt_outcome_unknown", "receipt_state_invalid",
    "receipt_not_rederivable",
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
)


def is_known_watch_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    if blocker in WATCH_BLOCKERS:
        return True
    if any(blocker.startswith(p) for p in _WATCH_BLOCKER_PREFIXES):
        return True
    return is_known_ledger_blocker(blocker)


def _canonical_sha(body: dict[str, Any]) -> str | None:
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

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "outcome": self.outcome,
                "blockers": list(self.blockers),
                "events": copy.deepcopy(list(self.events)),
                "receipt": copy.deepcopy(self.receipt),
                "state_advanced": self.state_advanced,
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


def make_watch_spec(watch_id: Any,
                    plan_sha256: str | None = None,
                    stale_after_seconds: Any = 86400,
                    burst_new_entries: Any = 10,
                    events_enabled: Any = None) -> SpecResult:
    """Mint a sealed watch spec, or refuse by name.

    Thresholds must be positive counts — a zero stale threshold
    would alert on every look and a zero burst threshold on every
    entry, which is a broken watch, not a strict one. The enabled
    event set defaults to all eight events; naming a subset is
    allowed, and suppressed events still appear in receipts with
    ``alert: false`` so the suppression itself is auditable.
    """
    blockers: list[str] = []
    if not (isinstance(watch_id, str)
            and _WATCH_ID.match(watch_id)):
        blockers.append("spec_watch_id_malformed")
    if plan_sha256 is not None and not _is_digest(plan_sha256):
        blockers.append("spec_plan_malformed")
    thresholds = {"stale_after_seconds": stale_after_seconds,
                  "burst_new_entries": burst_new_entries}
    for name, value in thresholds.items():
        if not _is_count(value, 1):
            blockers.append(f"spec_threshold_invalid:{name}")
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
    if blockers:
        return SpecResult(False, tuple(dict.fromkeys(blockers)),
                          None)
    spec = _seal({
        "version": SPEC_VERSION, "kind": SPEC_KIND,
        "watch_id": watch_id, "plan_sha256": plan_sha256,
        "thresholds": thresholds, "events_enabled": enabled,
        "honesty": dict(HONESTY),
    }, "spec_sha256")
    return SpecResult(True, (), spec)


def verify_watch_spec(spec: Any) -> tuple[str, ...]:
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
    plan = body.get("plan_sha256")
    if plan is not None and not _is_digest(plan):
        blockers.append("spec_plan_malformed")
    thresholds = body.get("thresholds")
    if "thresholds" in body:
        if not isinstance(thresholds, dict):
            blockers.append("spec_thresholds_not_a_dict")
        else:
            for name in sorted(set(thresholds) - THRESHOLD_FIELDS):
                blockers.append(f"spec_threshold_unknown:{name}")
            for name in sorted(THRESHOLD_FIELDS - set(thresholds)):
                blockers.append(f"spec_threshold_missing:{name}")
            for name in sorted(THRESHOLD_FIELDS & set(thresholds)):
                if not _is_count(thresholds[name], 1):
                    blockers.append(
                        f"spec_threshold_invalid:{name}")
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


def _receipt_shape_blockers(body: dict[str, Any],
                            prefix: str) -> list[str]:
    """Shape/hash/honesty/delivery/state checks for one receipt.

    ``prefix`` is ``prev_receipt`` for caller state being trusted
    and ``receipt`` for a receipt being verified; the checks are
    identical, only the names differ, so a refusal says which
    side of the seam broke.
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
        and _is_count(body.get("observed_length"))
        and _is_count(body.get("last_good_length"))
        and isinstance(body.get("ledger_ok"), bool)
        and isinstance(body.get("blockers"), list)
        and all(is_known_watch_blocker(b)
                for b in body.get("blockers", []))
        and isinstance(body.get("entry_audit_sha256s"), list)
        and all(_is_digest(d) for d in
                body.get("entry_audit_sha256s", []))
        and len(body.get("entry_audit_sha256s", []))
        == body.get("last_good_length")
        and isinstance(body.get("seen_ledger_sha256s"), list)
        and all(_is_digest(d) for d in
                body.get("seen_ledger_sha256s", []))
        and (body.get("last_advance_at") is None
             or _is_count(body.get("last_advance_at"))))
    if not state_ok:
        blockers.append(f"{prefix}_state_invalid")
    unsigned = {k: v for k, v in body.items()
                if k != "receipt_sha256"}
    if body.get("receipt_sha256") != _canonical_sha(unsigned):
        blockers.append(f"{prefix}_hash_mismatch")
    return blockers


def _event(name: str, enabled: set[str],
           detail: dict[str, Any],
           severity: str | None = None) -> dict[str, Any]:
    severity = severity or _SEVERITY[name]
    return {"event": name, "severity": severity,
            "alert": name in enabled
            and severity in ("warning", "critical"),
            "detail": detail}


def observe_ledger(spec: Any, ledger: Any, observed_at: Any,
                   previous_receipt: Any = None) -> WatchResult:
    """Observe one ledger under one spec; return the next receipt.

    The previous receipt (caller-owned state) is hash-verified
    before any field of it is trusted; a broken spec, broken
    previous state, malformed ``observed_at``, or a regressed
    clock blocks the observation and returns the previous state
    unchanged. Otherwise events are derived by comparing the
    PR #135-verified ledger against the last good state, the
    last-good state advances only on an exact-prefix extension,
    and the sealed receipt is the caller's to store and deliver
    — this organ persists and sends nothing.
    """
    prev = _as_body(previous_receipt) \
        if previous_receipt is not None else None
    blockers: list[str] = list(verify_watch_spec(spec))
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
    blockers = list(dict.fromkeys(blockers))
    if blockers:
        return WatchResult(False, "blocked", tuple(blockers), (),
                           prev, False)

    enabled = set(spec_body["events_enabled"])
    thresholds = spec_body["thresholds"]
    verdict = verify_ledger(ledger)
    ledger_body = _as_body(ledger) or {}
    claimed_digest = ledger_digest(ledger)
    entries = ledger_body.get("entries")
    entry_digests = [e.get("audit_sha256") for e in entries] \
        if isinstance(entries, list) and all(
            isinstance(e, dict) for e in entries) else []
    plan_mismatch = (
        spec_body.get("plan_sha256") is not None
        and verdict.plan_sha256 is not None
        and verdict.plan_sha256 != spec_body["plan_sha256"])
    ledger_ok = verdict.ok and not plan_mismatch
    obs_blockers = list(verdict.blockers)
    if plan_mismatch:
        obs_blockers.append("watch_plan_mismatch")

    if prev is None:
        prev_entries: list[str] = []
        prev_good_digest = None
        prev_good_length = 0
        prev_good_head = None
        prev_seen: list[str] = []
        last_advance_at = None
        sequence = 1
        prev_receipt_sha = None
    else:
        prev_entries = list(prev["entry_audit_sha256s"])
        prev_good_digest = prev["last_good_ledger_sha256"]
        prev_good_length = prev["last_good_length"]
        prev_good_head = prev["last_good_head_audit_sha256"]
        prev_seen = list(prev["seen_ledger_sha256s"])
        last_advance_at = prev["last_advance_at"]
        sequence = prev["sequence"] + 1
        prev_receipt_sha = prev["receipt_sha256"]

    events: list[dict[str, Any]] = []
    good_digest, good_length, good_head = (
        prev_good_digest, prev_good_length, prev_good_head)
    good_entries, seen = prev_entries, prev_seen
    advanced = False

    if not ledger_ok:
        chain = [b for b in verdict.blockers
                 if b.startswith("audit_chain_")]
        envelope = [b for b in obs_blockers
                    if not b.startswith("audit_chain_")]
        if envelope:
            events.append(_event("tamper_detected", enabled,
                                 {"blockers": envelope}))
        if chain:
            events.append(_event("chain_break", enabled,
                                 {"blockers": chain}))
    elif prev is None:
        events.append(_event("baseline", enabled, {
            "length": verdict.length,
            "head_audit_sha256": verdict.head_audit_sha256}))
        good_digest, good_length = claimed_digest, verdict.length
        good_head = verdict.head_audit_sha256
        good_entries = entry_digests
        seen = [claimed_digest] if claimed_digest else []
        last_advance_at = observed_at
        advanced = True
    else:
        prefix = entry_digests[:len(prev_entries)] == prev_entries
        replay = (
            claimed_digest in prev_seen
            and claimed_digest != prev_good_digest) or (
            verdict.length < prev_good_length)
        if replay:
            events.append(_event("replay_attempt", enabled, {
                "observed_length": verdict.length,
                "last_good_length": prev_good_length,
                "previously_seen": claimed_digest in prev_seen}))
            if not prefix:
                events.append(_event("chain_break", enabled, {
                    "reason": "not_exact_prefix_extension"}))
        elif not prefix:
            events.append(_event("chain_break", enabled, {
                "reason": "history_rewritten",
                "observed_length": verdict.length,
                "last_good_length": prev_good_length}))
        elif verdict.length > prev_good_length:
            new_count = verdict.length - prev_good_length
            burst = new_count >= thresholds["burst_new_entries"]
            events.append(_event("new_entry", enabled, {
                "new_entries": new_count,
                "sequences": list(range(
                    prev_good_length + 1, verdict.length + 1)),
                "burst_threshold": thresholds["burst_new_entries"],
                "burst_threshold_exceeded": burst},
                severity="warning" if burst else None))
            good_digest, good_length = claimed_digest, verdict.length
            good_head = verdict.head_audit_sha256
            good_entries = entry_digests
            if claimed_digest not in seen:
                seen = seen + [claimed_digest]
            last_advance_at = observed_at
            advanced = True
        else:
            events.append(_event("no_change", enabled, {
                "length": verdict.length,
                "head_audit_sha256": verdict.head_audit_sha256}))
            if last_advance_at is not None and (
                    observed_at - last_advance_at
                    >= thresholds["stale_after_seconds"]):
                events.append(_event("stale_trail", enabled, {
                    "seconds_since_advance":
                        observed_at - last_advance_at,
                    "stale_after_seconds":
                        thresholds["stale_after_seconds"]}))
        if prev["outcome"] == "alert" and not any(
                e["event"] in ("replay_attempt", "chain_break")
                for e in events):
            events.append(_event("recovered", enabled, {
                "previous_outcome": prev["outcome"],
                "previous_events": [e["event"]
                                    for e in prev["events"]]}))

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
        "plan_sha256": verdict.plan_sha256,
        "observed_ledger_sha256": claimed_digest,
        "observed_length": verdict.length,
        "observed_head_audit_sha256": verdict.head_audit_sha256,
        "ledger_ok": ledger_ok,
        "last_good_ledger_sha256": good_digest,
        "last_good_length": good_length,
        "last_good_head_audit_sha256": good_head,
        "last_advance_at": last_advance_at,
        "entry_audit_sha256s": good_entries,
        "seen_ledger_sha256s": seen,
        "events": events, "outcome": outcome,
        "blockers": list(dict.fromkeys(obs_blockers)),
        "delivery": dict(DELIVERY), "honesty": dict(HONESTY),
    }, "receipt_sha256")
    return WatchResult(outcome == "ok", outcome,
                       tuple(receipt["blockers"]),
                       tuple(events), receipt, advanced)


def verify_watch_receipt(spec: Any, ledger: Any, receipt: Any,
                         previous_receipt: Any = None
                         ) -> WatchVerdict:
    """Re-derive one receipt from spec + previous + ledger.

    Shape, honesty, delivery, and the receipt self-hash are
    checked first; then the observation is re-run at the
    receipt's claimed ``observed_at`` and every field compared,
    so a rehashed forgery — softened events, flipped outcome,
    rolled-back last-good state, invented delivery — refuses as
    ``watch_receipt_mismatch:<field>``.
    """
    if receipt is None:
        return WatchVerdict(False, ("receipt_missing",), None,
                            (), None)
    body = _as_body(receipt)
    if body is None:
        return WatchVerdict(False, ("receipt_not_a_dict",), None,
                            (), None)
    blockers = _receipt_shape_blockers(body, "receipt")
    blockers.extend(verify_watch_spec(spec))
    spec_body = _as_body(spec) or {}
    if body.get("spec_sha256") != spec_body.get("spec_sha256"):
        blockers.append("watch_receipt_mismatch:spec_sha256")
    rederived = observe_ledger(spec, ledger,
                               body.get("observed_at"),
                               previous_receipt)
    if rederived.receipt is None or not rederived.state_advanced \
            and rederived.outcome == "blocked":
        blockers.append("receipt_not_rederivable")
        blockers.extend(rederived.blockers)
    else:
        for field in sorted(RECEIPT_FIELDS - {"receipt_sha256"}):
            if body.get(field) != rederived.receipt.get(field):
                blockers.append(f"watch_receipt_mismatch:{field}")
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


def verify_watch_chain(spec: Any,
                       receipts: Any) -> WatchVerdict:
    """Verify a stored receipt sequence's linkage and clock.

    Each receipt is shape/hash/honesty/delivery checked, bound
    to the spec, sequenced from 1, linked to its predecessor's
    digest, and non-regressing in ``observed_at``. Ledger-level
    re-derivation is ``verify_watch_receipt``'s job, one ledger
    per receipt; this checks the state chain the caller stored.
    """
    if not isinstance(receipts, (list, tuple)):
        return WatchVerdict(False, ("watch_chain_not_a_list",),
                            None, (), None)
    blockers: list[str] = list(verify_watch_spec(spec))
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


def _import_json(payload: Any) -> tuple[dict[str, Any] | None,
                                        tuple[str, ...]]:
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
    values for one field is a smuggled second state. The parsed
    receipt must pass the full shape/hash/honesty/delivery
    checks before it may be trusted as previous state.
    """
    body, blockers = _import_json(payload)
    if body is None:
        return WatchResult(False, "blocked", blockers, (),
                           None, False)
    shape = _receipt_shape_blockers(body, "receipt")
    if shape:
        return WatchResult(False, "blocked", tuple(shape), (),
                           None, False)
    return WatchResult(True, body["outcome"], (),
                       tuple(body["events"]), body, False)


def import_watch_spec(payload: Any) -> SpecResult:
    """Import a stored spec: parse strictly, then verify fully."""
    body, blockers = _import_json(payload)
    if body is None:
        return SpecResult(False, blockers, None)
    shape = verify_watch_spec(body)
    if shape:
        return SpecResult(False, shape, None)
    return SpecResult(True, (), body)


def render_watch_result(result: WatchResult) -> str:
    receipt = result.receipt or {}
    lines = [
        f"ceiling_pin_audit_watch_outcome={result.outcome}",
        f"watch_id={receipt.get('watch_id')}",
        f"watch_sequence={receipt.get('sequence')}",
        f"observed_at={receipt.get('observed_at')}",
        f"ledger_ok={str(receipt.get('ledger_ok')).lower()}",
        f"last_good_length={receipt.get('last_good_length')}",
        f"receipt_sha256={receipt.get('receipt_sha256')}",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "state=caller_owned_previous_receipt",
        "delivery=receipt_only_no_external_send",
        "external_send=false",
        "delivered_by_organ=false",
        "persisted_by_organ=false",
        "real_census_written=false",
        "ceiling_raised=false",
    ]
    lines += [f"event={e['event']} severity={e['severity']} "
              f"alert={str(e['alert']).lower()}"
              for e in result.events]
    lines += [f"blocker={b}" for b in result.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Watch the ceiling-pin audit-trail ledger "
                    "under a sealed spec and print the next "
                    "receipt. Receipt-only: there is no --send, "
                    "--apply, --write, or --out flag — storing "
                    "and delivering the receipt are the "
                    "caller's acts.")
    parser.add_argument("--make-spec", action="store_true",
                        help="mint a sealed watch spec")
    parser.add_argument("--watch-id", default="ceiling-pin")
    parser.add_argument("--plan-sha256", default=None)
    parser.add_argument("--stale-after-seconds", type=int,
                        default=86400)
    parser.add_argument("--burst-new-entries", type=int,
                        default=10)
    parser.add_argument("--events", default=None,
                        help="comma-separated enabled events")
    parser.add_argument("--spec-json", default=None)
    parser.add_argument("--ledger-json", default=None)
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

    if args.make_spec:
        result = make_watch_spec(
            args.watch_id, args.plan_sha256,
            args.stale_after_seconds, args.burst_new_entries,
            args.events.split(",") if args.events else None)
        if args.json:
            print(json.dumps(result.as_dict(), indent=2,
                             sort_keys=True))
        elif result.ok:
            print(json.dumps(result.spec, sort_keys=True))
        else:
            for blocker in result.blockers:
                print(f"blocker={blocker}")
        return 0 if result.ok else 2
    spec_result = import_watch_spec(_read(args.spec_json)) \
        if args.spec_json else SpecResult(
            False, ("spec_missing",), None)
    if not spec_result.ok:
        for blocker in spec_result.blockers:
            print(f"blocker={blocker}")
        return 2
    try:
        ledger = json.loads(_read(args.ledger_json) or "")
    except ValueError:
        ledger = None
    previous = None
    if args.previous_receipt_json:
        imported = import_watch_receipt(
            _read(args.previous_receipt_json))
        if not imported.ok:
            for blocker in imported.blockers:
                print(f"blocker={blocker}")
            return 2
        previous = imported.receipt
    if args.verify_receipt_json:
        imported = import_watch_receipt(
            _read(args.verify_receipt_json))
        if imported.receipt is None:
            for blocker in imported.blockers:
                print(f"blocker={blocker}")
            return 2
        verdict = verify_watch_receipt(
            spec_result.spec, ledger, imported.receipt, previous)
        if args.json:
            print(json.dumps(verdict.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print("ceiling_pin_audit_watch_verify_ok="
                  f"{str(verdict.ok).lower()}")
            for blocker in verdict.blockers:
                print(f"blocker={blocker}")
            print("delivery=receipt_only_no_external_send")
        return 0 if verdict.ok else 2
    if args.observed_at is None:
        parser.print_usage(sys.stderr)
        return 2
    result = observe_ledger(spec_result.spec, ledger,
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
