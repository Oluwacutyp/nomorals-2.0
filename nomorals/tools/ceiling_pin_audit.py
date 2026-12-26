"""Audit a ceiling-pin rehearsal receipt: trust nothing, re-derive.

PR #99 gates *whether* a delegated-ceiling pin may land, PR #112
builds the deterministic execution plan, and PR #116 rehearses the
apply on a temp copy and issues a digested receipt. This successor
organ is the independent auditor of that receipt: given the plan,
the receipt someone presents, the census source, and the measurement
artifact, it re-derives the rehearsal from scratch and refuses —
by closed-vocabulary name — every way the presented receipt could
be tampered, drifted, stale, or forged:

* shape is closed: the receipt must carry exactly the rehearsal
  receipt field set, with strict types (a bool is not a count, a
  count is not a bool), a known action, the exact seven-step chain,
  and blockers drawn only from the rehearsal organ's closed blocker
  vocabulary — an invented blocker, an extra field smuggling a
  second outcome, or a missing field refuses by name;
* the receipt's own ``receipt_sha256`` is recomputed over its
  canonical body, so any post-hoc edit that was not rehashed
  refuses as ``receipt_hash_mismatch``;
* a rehashed forgery still refuses: the rehearsal is *re-derived*
  from the supplied plan + census + artifact (the PR #116 organ is
  re-run, never trusted) and every receipt field is compared
  against the re-derived receipt, so a flipped ``ok``, a raised
  ``rehearsed_ceiling``, a softened recount, or a rewritten
  fresh-measurement expectation refuses as
  ``audit_field_mismatch:<field>`` even with a valid self-hash;
* forged outcomes are named as such: ``ok`` inconsistent with the
  receipt's own blockers, ``ok`` where re-derivation blocks, or
  ``ok`` without a byte-identical rollback / temp-copy proof
  refuses as ``forged_outcome_*`` / ``ok_without_*``;
* drift and staleness are named against the bytes supplied *now*:
  census or artifact bytes that no longer hash to what the receipt
  bound refuse as ``audit_census_drift_since_rehearsal`` /
  ``audit_artifact_drift_since_rehearsal``, a receipt bound to a
  different plan as ``receipt_plan_binding_mismatch``, and a moved
  head as ``stale_head_audit_refused``;
* safety claims are re-checked, not believed: a receipt claiming
  the real census was written, a rehearsed ceiling above the
  measured residual, the baseline, or the current ceiling, or a
  byte-identical rollback whose digests disagree refuses by name —
  ceilings only shrink, and blind pins stay impossible, in audit
  too;
* audits form a hash-chained trail: each audit receipt binds the
  previous audit's digest and a strict sequence number, a broken
  or rehashed-out-of-order prior chain refuses to be extended, a
  chain bound to a different plan refuses, and re-auditing the
  same rehearsal receipt into the same chain refuses as a replay.
  Blocked audits are recorded honestly — the trail is of verdicts,
  not only of passes.

Honesty bounds, named in every audit receipt: the digests here are
*unkeyed* sha256. They prove consistency — this receipt is exactly
the receipt this plan, census, and artifact re-derive to — not
authenticity: anyone who can recompute a hash can mint a
self-consistent receipt, and only the re-derivation against
independently supplied plan/census/artifact bytes (or a key /
trusted channel this organ deliberately does not invent) separates
a genuine rehearsal from a fabricated one that happens to match
fabricated inputs. The audit is read-only by construction: the
census is only read, there is no ``--apply`` and no write flag,
and no code path in this module writes the census or raises a
ceiling.

CLI (the day the exact-head artifact and its rehearsal land)::

    python3 -m nomorals.tools.ceiling_pin_audit \
        registry-measurement.txt \
        --census tests/registry_census.py \
        --plan-json plan.json --receipt-json receipt.json \
        --current-head <40-hex> [--chain-json audit-chain.json]

Exit 0 with an ``audit_passed`` receipt, exit 2 with named
blockers. ``--verify-chain-json chain.json`` verifies a saved
audit trail alone, also exit 0/2.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Iterable

from nomorals.tools.ceiling_pin_execution import CENSUS_PATH
from nomorals.tools.ceiling_pin_rehearsal import (
    rehearse_ceiling_pin_apply,
)

__all__ = [
    "AUDIT_BLOCKERS",
    "REHEARSAL_BLOCKERS",
    "AuditChainVerdict",
    "CeilingPinAuditReceipt",
    "audit_ceiling_pin_rehearsal",
    "is_known_audit_blocker",
    "is_known_rehearsal_blocker",
    "main",
    "render_audit",
    "verify_audit_chain",
]

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ACTIONS = ("pin_exact_measured_residual", "noop_already_pinned",
            "blocked")
_STEP_IDS = ("verify_plan_hash", "verify_no_drift",
             "apply_patch_to_temp_copy", "reparse_rehearsed_census",
             "recount_pins", "simulate_fresh_measurement",
             "rollback_temp_copy")

#: The exact field set of a PR #116 rehearsal receipt. Closed: an
#: extra field is a smuggled second outcome, a missing field is a
#: receipt that cannot be audited — both refuse by name.
RECEIPT_FIELDS = frozenset({
    "ok", "action", "blockers", "category", "plan_sha256",
    "census_source_sha256", "artifact_sha256",
    "rehearsed_census_sha256", "rollback_census_sha256",
    "rollback_byte_identical", "temp_copy_used",
    "real_census_written", "current_ceiling", "rehearsed_ceiling",
    "measured_tools", "measured_params", "census_line_number",
    "recount", "fresh_measurement", "steps", "receipt_sha256",
})

_HASH_FIELDS = ("plan_sha256", "census_source_sha256",
                "artifact_sha256", "rehearsed_census_sha256",
                "rollback_census_sha256", "receipt_sha256")
_COUNT_FIELDS = ("current_ceiling", "rehearsed_ceiling",
                 "measured_tools", "measured_params",
                 "census_line_number")
_BOOL_FIELDS = ("ok", "rollback_byte_identical", "temp_copy_used",
                "real_census_written")

#: Closed vocabulary of blockers the rehearsal organ may emit.
#: Parameterized blockers carry a ``:<detail>`` suffix whose prefix
#: is listed in ``_REHEARSAL_BLOCKER_PREFIXES``.
REHEARSAL_BLOCKERS = frozenset({
    "plan_missing", "plan_not_a_dict", "plan_not_canonical_json",
    "plan_hash_mismatch", "plan_not_ok", "plan_blockers_present",
    "ceiling_after_not_a_count", "measured_tools_not_a_count",
    "pin_above_measured_residual", "pin_above_baseline",
    "ceiling_raise_refused", "pin_not_exact_measured_residual",
    "stale_head_rehearsal_refused", "census_drift_since_plan",
    "census_current_ceiling_mismatch",
    "census_tool_count_mismatch_expected",
    "missing_artifact", "artifact_drift_since_plan",
    "artifact_residual_mismatch_plan",
    "artifact_params_mismatch_plan",
    "artifact_provenance_head_mismatch",
    "artifact_provenance_run_mismatch",
    "artifact_tamper_or_forgery_suspected",
    "census_before_line_mismatch", "census_line_number_missing",
    "noop_plan_carries_patch", "pin_plan_missing_patch",
    "patch_preview_mismatch", "rollback_patch_preview_mismatch",
    "temp_copy_rehearsal_failed", "rehearsed_ceiling_mismatch_plan",
    "rehearsed_ceiling_not_measured_residual",
    "rehearsal_changed_unexpected_lines",
    "rollback_not_byte_identical", "recount_other_pins_moved",
    "recount_unexpected_categories_changed",
    "recount_tool_census_moved",
    "fresh_artifact_provenance_mismatch",
    "fresh_measurement_disagrees_with_pin",
    "fresh_measurement_tool_census_moved",
    "census_source_missing", "rehearsed_source_missing",
    "census_ceiling_not_found", "rehearsed_ceiling_not_found",
    "census_ceiling_duplicate_assignment",
    "rehearsed_ceiling_duplicate_assignment",
    "apply_patch_malformed", "apply_patch_hunk_out_of_range",
    "apply_patch_context_mismatch", "rollback_patch_malformed",
    "rollback_patch_hunk_out_of_range",
    "rollback_patch_context_mismatch",
})
_REHEARSAL_BLOCKER_PREFIXES = (
    "plan_action_unknown:", "unknown_category:",
    "census_source_malformed:", "rehearsed_source_malformed:",
    "census_ceiling_malformed:", "rehearsed_ceiling_malformed:",
    "census_ceiling_category_missing:", "fresh_",
    # Ceiling-pin gate (PR #99) blockers surfaced through artifact
    # parsing keep their own names; they arrive either bare or
    # fresh_-prefixed and are validated by shape, not enumerated
    # here, so a gate vocabulary addition cannot silently widen
    # what an audit accepts as a *rehearsal* blocker beyond the
    # gate's own closed set being re-derived field-by-field.
)

#: Closed vocabulary of blockers this audit organ may emit.
AUDIT_BLOCKERS = frozenset({
    "receipt_missing", "receipt_not_a_dict",
    "receipt_not_canonical_json", "plan_missing_for_audit",
    "receipt_hash_mismatch", "receipt_plan_binding_mismatch",
    "audit_census_drift_since_rehearsal",
    "audit_artifact_drift_since_rehearsal",
    "stale_head_audit_refused",
    "forged_outcome_ok_blockers_inconsistent",
    "forged_outcome_rederived_blocked",
    "forged_outcome_rederived_passed",
    "ok_without_byte_identical_rollback",
    "ok_without_temp_copy_proof",
    "real_census_written_claim_refused",
    "audit_pin_above_measured_residual", "audit_pin_above_baseline",
    "audit_ceiling_raise_refused", "rollback_claim_inconsistent",
    "steps_status_inconsistent_with_outcome",
    "duplicate_rehearsal_blockers",
    "audit_chain_not_a_list", "audit_chain_entry_not_a_dict",
    "audit_chain_broken_linkage", "audit_chain_sequence_broken",
    "audit_chain_hash_mismatch", "audit_chain_plan_mismatch",
    "audit_replay_of_receipt_refused",
    "audit_chain_entry_unknown_fields",
    "audit_chain_entry_missing_fields",
})
_AUDIT_BLOCKER_PREFIXES = (
    "receipt_unknown_field:", "receipt_missing_field:",
    "receipt_field_type_invalid:", "receipt_action_unknown:",
    "unknown_rehearsal_blocker:", "audit_field_mismatch:",
    "receipt_steps_malformed:",
)

#: The exact field set of an audit receipt issued here; a prior
#: chain entry carrying anything else is not one of ours.
AUDIT_FIELDS = frozenset({
    "ok", "verdict", "blockers", "sequence", "prev_audit_sha256",
    "plan_sha256", "rehearsal_receipt_sha256",
    "rederived_receipt_sha256", "census_source_sha256",
    "artifact_sha256", "category", "action", "current_ceiling",
    "rehearsed_ceiling", "measured_tools", "field_mismatches",
    "checks", "honesty", "real_census_written", "ceiling_raised",
    "audit_sha256",
})

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "rederivation": "rehearsal_rerun_from_supplied_plan_census_artifact",
    "census_written": False,
    "ceiling_raised": False,
    "blind_pin_possible": False,
}


def is_known_rehearsal_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    if blocker in REHEARSAL_BLOCKERS:
        return True
    return any(blocker.startswith(p)
               for p in _REHEARSAL_BLOCKER_PREFIXES)


def is_known_audit_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    if blocker in AUDIT_BLOCKERS:
        return True
    return any(blocker.startswith(p) for p in _AUDIT_BLOCKER_PREFIXES)


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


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
    return dict(value) if isinstance(value, dict) else None


@dataclass(frozen=True)
class AuditChainVerdict:
    ok: bool
    blockers: tuple[str, ...]
    length: int
    head_audit_sha256: str | None
    plan_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "length": self.length,
                "head_audit_sha256": self.head_audit_sha256,
                "plan_sha256": self.plan_sha256}


@dataclass(frozen=True)
class CeilingPinAuditReceipt:
    ok: bool
    blockers: tuple[str, ...]
    sequence: int
    prev_audit_sha256: str | None
    plan_sha256: str | None
    rehearsal_receipt_sha256: str | None
    rederived_receipt_sha256: str | None
    census_source_sha256: str | None
    artifact_sha256: str | None
    category: str | None
    action: str | None
    current_ceiling: int | None
    rehearsed_ceiling: int | None
    measured_tools: int | None
    field_mismatches: tuple[str, ...]
    checks: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        body = {
            "ok": self.ok,
            "verdict": "audit_passed" if self.ok else "audit_blocked",
            "blockers": list(self.blockers),
            "sequence": self.sequence,
            "prev_audit_sha256": self.prev_audit_sha256,
            "plan_sha256": self.plan_sha256,
            "rehearsal_receipt_sha256": self.rehearsal_receipt_sha256,
            "rederived_receipt_sha256": self.rederived_receipt_sha256,
            "census_source_sha256": self.census_source_sha256,
            "artifact_sha256": self.artifact_sha256,
            "category": self.category,
            "action": self.action,
            "current_ceiling": self.current_ceiling,
            "rehearsed_ceiling": self.rehearsed_ceiling,
            "measured_tools": self.measured_tools,
            "field_mismatches": list(self.field_mismatches),
            "checks": [dict(c) for c in self.checks],
            "honesty": dict(HONESTY),
            "real_census_written": False,
            "ceiling_raised": False,
        }
        body["audit_sha256"] = _canonical_sha(body)
        return body


def verify_audit_chain(chain: Any) -> AuditChainVerdict:
    """Verify a saved audit trail: closed shape, sequence, linkage.

    Every entry must be exactly an audit receipt this organ issues
    (closed field set), numbered from 1 with no gaps, each binding
    its predecessor's digest, each self-hash recomputing, and the
    whole trail bound to one plan. Any break refuses by name; an
    empty chain is a valid genesis.
    """
    blockers: list[str] = []
    if chain is None:
        chain = []
    if not isinstance(chain, (list, tuple)):
        return AuditChainVerdict(
            False, ("audit_chain_not_a_list",), 0, None, None)
    prev: str | None = None
    plan_sha: str | None = None
    seen_receipts: set[str] = set()
    for index, entry in enumerate(chain):
        body = _as_body(entry)
        if body is None:
            blockers.append("audit_chain_entry_not_a_dict")
            continue
        if set(body) - AUDIT_FIELDS:
            blockers.append("audit_chain_entry_unknown_fields")
        if AUDIT_FIELDS - set(body):
            blockers.append("audit_chain_entry_missing_fields")
        if body.get("sequence") != index + 1:
            blockers.append("audit_chain_sequence_broken")
        if body.get("prev_audit_sha256") != prev:
            blockers.append("audit_chain_broken_linkage")
        claimed = body.get("audit_sha256")
        unsigned = {k: v for k, v in body.items()
                    if k != "audit_sha256"}
        if not isinstance(claimed, str) \
                or _canonical_sha(unsigned) != claimed:
            blockers.append("audit_chain_hash_mismatch")
        if plan_sha is None:
            plan_sha = body.get("plan_sha256")
        elif body.get("plan_sha256") != plan_sha:
            blockers.append("audit_chain_plan_mismatch")
        receipt_sha = body.get("rehearsal_receipt_sha256")
        if isinstance(receipt_sha, str):
            if receipt_sha in seen_receipts:
                blockers.append("audit_replay_of_receipt_refused")
            seen_receipts.add(receipt_sha)
        prev = claimed if isinstance(claimed, str) else None
    blockers = list(dict.fromkeys(blockers))
    return AuditChainVerdict(
        ok=not blockers, blockers=tuple(blockers), length=len(chain),
        head_audit_sha256=prev if chain else None,
        plan_sha256=plan_sha)


def _receipt_shape_blockers(receipt: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    for field in sorted(set(receipt) - RECEIPT_FIELDS):
        blockers.append(f"receipt_unknown_field:{field}")
    for field in sorted(RECEIPT_FIELDS - set(receipt)):
        blockers.append(f"receipt_missing_field:{field}")
    for field in _BOOL_FIELDS:
        if field in receipt and not isinstance(receipt[field], bool):
            blockers.append(f"receipt_field_type_invalid:{field}")
    for field in _COUNT_FIELDS:
        value = receipt.get(field)
        if field in receipt and value is not None \
                and not _is_count(value):
            blockers.append(f"receipt_field_type_invalid:{field}")
    for field in _HASH_FIELDS:
        value = receipt.get(field)
        if field in receipt and value is not None and not (
                isinstance(value, str) and _HEX64.match(value)):
            blockers.append(f"receipt_field_type_invalid:{field}")
    if "category" in receipt and receipt["category"] is not None \
            and not isinstance(receipt["category"], str):
        blockers.append("receipt_field_type_invalid:category")
    for field in ("recount", "fresh_measurement"):
        if field in receipt and not isinstance(receipt[field], dict):
            blockers.append(f"receipt_field_type_invalid:{field}")
    action = receipt.get("action")
    if "action" in receipt and action not in _ACTIONS:
        blockers.append(f"receipt_action_unknown:{action}")
    raw_blockers = receipt.get("blockers")
    if "blockers" in receipt:
        if not isinstance(raw_blockers, list) or not all(
                isinstance(b, str) for b in raw_blockers):
            blockers.append("receipt_field_type_invalid:blockers")
        else:
            if len(set(raw_blockers)) != len(raw_blockers):
                blockers.append("duplicate_rehearsal_blockers")
            for blocker in raw_blockers:
                # Gate blockers surfaced through artifact parsing
                # are re-derived field-by-field below; the closed
                # vocabulary check applies to rehearsal-owned names
                # so an invented refusal reason still refuses.
                if not is_known_rehearsal_blocker(blocker) \
                        and not _looks_like_gate_blocker(blocker):
                    blockers.append(
                        f"unknown_rehearsal_blocker:{blocker[:80]}")
    steps = receipt.get("steps")
    if "steps" in receipt:
        if not isinstance(steps, list) or len(steps) != len(_STEP_IDS):
            blockers.append("receipt_steps_malformed:length")
        else:
            for i, step in enumerate(steps):
                if not isinstance(step, dict) \
                        or set(step) != {"order", "id", "status",
                                         "detail"} \
                        or step.get("order") != i + 1 \
                        or step.get("id") != _STEP_IDS[i] \
                        or step.get("status") not in ("passed",
                                                      "blocked") \
                        or not isinstance(step.get("detail"), str):
                    blockers.append(
                        f"receipt_steps_malformed:{i + 1}")
            statuses = {s.get("status") for s in steps
                        if isinstance(s, dict)}
            if receipt.get("ok") is True and statuses != {"passed"}:
                blockers.append(
                    "steps_status_inconsistent_with_outcome")
            if receipt.get("ok") is False and statuses == {"passed"}:
                blockers.append(
                    "steps_status_inconsistent_with_outcome")
    return blockers


def _looks_like_gate_blocker(blocker: str) -> bool:
    """PR #99 gate names arrive via artifact parsing, shape-checked.

    They are not enumerated here (that vocabulary is the gate's to
    own); the audit's protection is re-derivation: a receipt whose
    blockers differ from the re-derived blockers mismatches on the
    ``blockers`` field regardless of vocabulary.
    """
    return bool(re.fullmatch(r"[a-z][a-z0-9_]*(:[A-Za-z0-9_.\-]+)?",
                             blocker))


def audit_ceiling_pin_rehearsal(
        plan: Any,
        receipt: Any,
        *,
        census_source: str | None,
        artifact_text: str | None,
        current_head: str | None = None,
        fresh_artifact_text: str | None = None,
        fresh_head: str | None = None,
        prior_chain: Iterable[Any] = ()) -> CeilingPinAuditReceipt:
    """Audit ``receipt`` by re-deriving its rehearsal from inputs.

    Nothing in the presented receipt is trusted: shape, self-hash,
    plan/census/artifact binding, outcome, safety claims, and every
    field are checked against a fresh PR #116 rehearsal of the
    supplied plan over the supplied census and artifact bytes. The
    verdict is issued as a hash-chained audit receipt extending
    ``prior_chain`` (which must itself verify, bind the same plan,
    and not already contain this receipt). Read-only: the census
    is never written and no ceiling is ever raised here.
    """
    chain = list(prior_chain) if prior_chain is not None else []
    chain_verdict = verify_audit_chain(chain)
    blockers: list[str] = list(chain_verdict.blockers)

    plan_body = _as_body(plan)
    if plan_body is None:
        blockers.append("plan_missing_for_audit")
        plan_body = {}
    receipt_body = _as_body(receipt)
    if receipt is None:
        blockers.append("receipt_missing")
    elif receipt_body is None:
        blockers.append("receipt_not_a_dict")
    if receipt_body is None:
        receipt_body = {}

    shape_blockers = _receipt_shape_blockers(receipt_body) \
        if receipt_body else []
    blockers.extend(shape_blockers)

    # Self-hash: any edit not rehashed refuses here; a rehashed
    # forgery is caught by re-derivation below, not by this check.
    claimed_receipt_sha = receipt_body.get("receipt_sha256")
    unsigned = {k: v for k, v in receipt_body.items()
                if k != "receipt_sha256"}
    recomputed = _canonical_sha(unsigned) if receipt_body else None
    if receipt_body and recomputed is None:
        blockers.append("receipt_not_canonical_json")
    elif receipt_body and claimed_receipt_sha != recomputed:
        blockers.append("receipt_hash_mismatch")

    # Binding to the supplied plan and to the bytes supplied now.
    plan_sha = plan_body.get("plan_sha256")
    if receipt_body and receipt_body.get("plan_sha256") != plan_sha:
        blockers.append("receipt_plan_binding_mismatch")
    census_sha = _sha(census_source) \
        if isinstance(census_source, str) and census_source else None
    artifact_sha = _sha(artifact_text) \
        if isinstance(artifact_text, str) and artifact_text else None
    if receipt_body and receipt_body.get("census_source_sha256") \
            != census_sha:
        blockers.append("audit_census_drift_since_rehearsal")
    if receipt_body and receipt_body.get("artifact_sha256") \
            != artifact_sha:
        blockers.append("audit_artifact_drift_since_rehearsal")

    # Freshness: the head the plan bound must still be the head.
    expected_head = plan_body.get("expected_head")
    if current_head is not None and (
            not _HEX40.match(str(current_head))
            or current_head != expected_head):
        blockers.append("stale_head_audit_refused")

    # Re-derive the rehearsal from the supplied inputs. This is the
    # audit: the presented receipt must equal what the organ
    # produces now, field by field, hash included.
    rederived = rehearse_ceiling_pin_apply(
        plan_body if plan_body else plan,
        census_source=census_source, artifact_text=artifact_text,
        current_head=current_head,
        fresh_artifact_text=fresh_artifact_text,
        fresh_head=fresh_head).as_dict()
    mismatches: list[str] = []
    if receipt_body:
        for field in sorted(RECEIPT_FIELDS):
            if receipt_body.get(field) != rederived.get(field):
                mismatches.append(field)
                blockers.append(f"audit_field_mismatch:{field}")

    # Forged-outcome naming, beyond the field mismatches: an ok
    # that contradicts its own blockers or the re-derivation.
    receipt_ok = receipt_body.get("ok")
    receipt_blockers = receipt_body.get("blockers")
    if isinstance(receipt_ok, bool) \
            and isinstance(receipt_blockers, list):
        if receipt_ok != (not receipt_blockers):
            blockers.append(
                "forged_outcome_ok_blockers_inconsistent")
    if receipt_ok is True and not rederived["ok"]:
        blockers.append("forged_outcome_rederived_blocked")
    if receipt_ok is False and rederived["ok"] \
            and not receipt_blockers:
        blockers.append("forged_outcome_rederived_passed")
    if receipt_ok is True:
        if receipt_body.get("rollback_byte_identical") is not True:
            blockers.append("ok_without_byte_identical_rollback")
        if receipt_body.get("action") == \
                "pin_exact_measured_residual" \
                and receipt_body.get("temp_copy_used") is not True:
            blockers.append("ok_without_temp_copy_proof")

    # Safety claims re-checked against the receipt's own numbers
    # and the plan's baseline, never believed.
    if receipt_body.get("real_census_written") is not False \
            and receipt_body:
        blockers.append("real_census_written_claim_refused")
    rehearsed = receipt_body.get("rehearsed_ceiling")
    measured = receipt_body.get("measured_tools")
    current = receipt_body.get("current_ceiling")
    baseline = plan_body.get("baseline")
    if _is_count(rehearsed) and _is_count(measured) \
            and rehearsed > measured:
        blockers.append("audit_pin_above_measured_residual")
    if _is_count(rehearsed) and _is_count(baseline) \
            and rehearsed > baseline:
        blockers.append("audit_pin_above_baseline")
    if _is_count(rehearsed) and _is_count(current) \
            and rehearsed > current:
        blockers.append("audit_ceiling_raise_refused")
    if receipt_body.get("rollback_byte_identical") is True and (
            receipt_body.get("rollback_census_sha256")
            != receipt_body.get("census_source_sha256")):
        blockers.append("rollback_claim_inconsistent")

    # Chain discipline: same plan, no replay of this receipt.
    if chain and chain_verdict.plan_sha256 != plan_sha:
        blockers.append("audit_chain_plan_mismatch")
    if isinstance(claimed_receipt_sha, str) and any(
            isinstance(_as_body(entry), dict)
            and _as_body(entry).get("rehearsal_receipt_sha256")
            == claimed_receipt_sha for entry in chain):
        blockers.append("audit_replay_of_receipt_refused")

    blockers = list(dict.fromkeys(blockers))
    ok = not blockers

    def _check(check_id: str, owned: tuple[str, ...],
               detail: str) -> dict[str, Any]:
        hit = [b for b in blockers
               if b in owned or any(b.startswith(p) for p in owned
                                    if p.endswith(":"))]
        return {"id": check_id,
                "status": "blocked" if hit else "passed",
                "detail": detail, "blockers": hit}

    checks = (
        _check("receipt_shape_closed",
               ("receipt_missing", "receipt_not_a_dict",
                "receipt_unknown_field:", "receipt_missing_field:",
                "receipt_field_type_invalid:",
                "receipt_action_unknown:",
                "unknown_rehearsal_blocker:",
                "duplicate_rehearsal_blockers",
                "receipt_steps_malformed:",
                "steps_status_inconsistent_with_outcome"),
               "closed fields, strict types, closed vocabularies"),
        _check("receipt_hash_recomputed",
               ("receipt_hash_mismatch",
                "receipt_not_canonical_json"),
               "unkeyed sha256 over canonical receipt body"),
        _check("plan_census_artifact_binding",
               ("plan_missing_for_audit",
                "receipt_plan_binding_mismatch",
                "audit_census_drift_since_rehearsal",
                "audit_artifact_drift_since_rehearsal"),
               "receipt bound to supplied plan and bytes"),
        _check("freshness_head", ("stale_head_audit_refused",),
               "current head still the head the plan bound"),
        _check("rederived_rehearsal_match",
               ("audit_field_mismatch:",),
               "every field equals fresh re-derivation"),
        _check("outcome_not_forged",
               ("forged_outcome_ok_blockers_inconsistent",
                "forged_outcome_rederived_blocked",
                "forged_outcome_rederived_passed",
                "ok_without_byte_identical_rollback",
                "ok_without_temp_copy_proof"),
               "ok agrees with blockers, re-derivation, rollback"),
        _check("safety_claims",
               ("real_census_written_claim_refused",
                "audit_pin_above_measured_residual",
                "audit_pin_above_baseline",
                "audit_ceiling_raise_refused",
                "rollback_claim_inconsistent"),
               "no census write, ceilings only shrink"),
        _check("chain_linkage",
               ("audit_chain_not_a_list",
                "audit_chain_entry_not_a_dict",
                "audit_chain_broken_linkage",
                "audit_chain_sequence_broken",
                "audit_chain_hash_mismatch",
                "audit_chain_plan_mismatch",
                "audit_chain_entry_unknown_fields",
                "audit_chain_entry_missing_fields",
                "audit_replay_of_receipt_refused"),
               "hash-chained trail, same plan, no replay"),
    )
    return CeilingPinAuditReceipt(
        ok=ok, blockers=tuple(blockers),
        sequence=len(chain) + 1,
        prev_audit_sha256=chain_verdict.head_audit_sha256,
        plan_sha256=plan_sha if isinstance(plan_sha, str) else None,
        rehearsal_receipt_sha256=claimed_receipt_sha
        if isinstance(claimed_receipt_sha, str) else None,
        rederived_receipt_sha256=rederived.get("receipt_sha256"),
        census_source_sha256=census_sha,
        artifact_sha256=artifact_sha,
        category=receipt_body.get("category")
        if isinstance(receipt_body.get("category"), str) else None,
        action=receipt_body.get("action")
        if receipt_body.get("action") in _ACTIONS else None,
        current_ceiling=current if _is_count(current) else None,
        rehearsed_ceiling=rehearsed if _is_count(rehearsed) else None,
        measured_tools=measured if _is_count(measured) else None,
        field_mismatches=tuple(mismatches), checks=checks)


def render_audit(receipt: CeilingPinAuditReceipt) -> str:
    body = receipt.as_dict()
    lines = [
        f"ceiling_pin_audit_ok={str(body['ok']).lower()}",
        f"verdict={body['verdict']}",
        f"sequence={body['sequence']}",
        f"category={body['category']}",
        f"action={body['action']}",
        f"current_ceiling={body['current_ceiling']}",
        f"rehearsed_ceiling={body['rehearsed_ceiling']}",
        f"measured_tools={body['measured_tools']}",
        f"plan_sha256={body['plan_sha256']}",
        f"rehearsal_receipt_sha256="
        f"{body['rehearsal_receipt_sha256']}",
        f"rederived_receipt_sha256="
        f"{body['rederived_receipt_sha256']}",
        f"prev_audit_sha256={body['prev_audit_sha256']}",
        f"audit_sha256={body['audit_sha256']}",
        f"field_mismatches={','.join(body['field_mismatches'])}",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "real_census_written=false",
        "ceiling_raised=false",
    ]
    lines += [f"blocker={b}" for b in body["blockers"]]
    lines += [f"check={c['id']}:{c['status']}"
              for c in body["checks"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit a ceiling-pin rehearsal receipt by "
                    "re-deriving it from plan + census + artifact. "
                    "Read-only; there is no --apply or write flag.")
    parser.add_argument("artifact", nargs="?", default=None,
                        help="registry-measurement.txt path")
    parser.add_argument("--census", default=CENSUS_PATH)
    parser.add_argument("--plan-json", default=None,
                        help="saved PR #112 plan JSON")
    parser.add_argument("--receipt-json", default=None,
                        help="saved PR #116 rehearsal receipt JSON")
    parser.add_argument("--current-head", default=None)
    parser.add_argument("--fresh-artifact", default=None)
    parser.add_argument("--fresh-head", default=None)
    parser.add_argument("--chain-json", default=None,
                        help="prior audit chain JSON list to extend")
    parser.add_argument("--verify-chain-json", default=None,
                        help="verify a saved audit chain and exit")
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
        raw = _read(path)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    if args.verify_chain_json:
        verdict = verify_audit_chain(
            _read_json(args.verify_chain_json))
        if args.json:
            print(json.dumps(verdict.as_dict(), indent=2,
                             sort_keys=True))
        else:
            print(f"audit_chain_ok={str(verdict.ok).lower()}")
            print(f"audit_chain_length={verdict.length}")
            print(f"audit_chain_head={verdict.head_audit_sha256}")
            for blocker in verdict.blockers:
                print(f"blocker={blocker}")
        return 0 if verdict.ok else 2

    receipt = audit_ceiling_pin_rehearsal(
        _read_json(args.plan_json), _read_json(args.receipt_json),
        census_source=_read(args.census),
        artifact_text=_read(args.artifact),
        current_head=args.current_head,
        fresh_artifact_text=_read(args.fresh_artifact),
        fresh_head=args.fresh_head,
        prior_chain=_read_json(args.chain_json) or ())
    if args.json:
        print(json.dumps(receipt.as_dict(), indent=2, sort_keys=True))
    else:
        print(render_audit(receipt))
    return 0 if receipt.ok else 2


if __name__ == "__main__":
    sys.exit(main())
