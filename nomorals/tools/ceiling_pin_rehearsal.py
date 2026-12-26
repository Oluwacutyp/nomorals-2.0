"""Rehearse a ceiling-pin apply: prove it on a copy, never the tree.

PR #99 gates *whether* a delegated-ceiling pin may land and PR #112
builds the deterministic execution plan (exact one-line census edit,
reverse rollback patch, ``plan_sha256`` binding every input). This
successor organ closes the gap between plan and pin commit: given
that plan, the census source, and the measurement artifact, it
*rehearses* the apply end to end — on an in-memory / temp-copy census
only — and issues a digested receipt proving the pin commit would do
exactly what the plan says:

* the plan itself is re-verified, not trusted: ``plan_sha256`` is
  recomputed over the canonical plan body, so a hand-edited plan
  (a raised ``ceiling_after``, a swapped patch, a flipped ``ok``)
  refuses as ``plan_hash_mismatch`` before anything is rehearsed;
* drift is named: census source or artifact bytes that no longer
  hash to the digests the plan bound refuse as
  ``census_drift_since_plan`` / ``artifact_drift_since_plan``, a
  moved head as ``stale_head_rehearsal_refused``, and a pin above
  the measured residual, the baseline, or the current ceiling as
  ``pin_above_measured_residual`` / ``pin_above_baseline`` /
  ``ceiling_raise_refused`` — ceilings only shrink, in rehearsal too;
* the plan's own unified patch is *applied* to a temp copy of the
  census (context lines verified, not assumed), the copy is
  re-parsed, and the rehearsed ceiling must equal the measured
  residual exactly (or stay at/below it for an idempotent no-op);
* every other ``SCHEMA_HANDLER_CEILING`` pin is recounted before and
  after: only the rehearsed category may move, and the census tool
  count must still match the plan's expected census;
* the fresh measurement the pin commit would dispatch is simulated:
  workflow, ref, expected tool census, expected residual, the
  ``delegated_ceiling_pin=pinned`` artifact line, and whether the
  fresh run would pass at the rehearsed ceiling — a no-op pinned
  below today's residual honestly reports that the residual must
  shrink to the ceiling before that verify can pass. A supplied
  fresh artifact is checked against those expectations by name;
* the rollback patch is applied to the rehearsed copy and must
  restore the original census **byte-identically** (sha256 equal),
  or the rehearsal refuses as ``rollback_not_byte_identical``.

Safety shape, by construction: the real census is only ever read.
The apply happens on a ``tempfile`` copy that is deleted with the
rehearsal; there is deliberately no ``--apply`` flag and no code
path that writes ``tests/registry_census.py``. The receipt hash
binds plan, census, artifact, rehearsed copy, rollback result,
recount, fresh-measurement expectations, and outcome, so the pin
commit can cite exactly what was rehearsed.

CLI (the day the exact-head artifact lands)::

    python3 -m nomorals.tools.ceiling_pin_rehearsal \
        registry-measurement.txt \
        --census tests/registry_census.py \
        --expected-head <40-hex> --current-head <40-hex> \
        --run-id <id> --run-head <40-hex> \
        --run-status completed --run-conclusion success \
        --baseline 16 --expected-tools 1187 \
        --dispatch-ref <pin-branch>

Add ``--plan-json plan.json`` to rehearse a saved PR #112 plan
instead of building one from the same inputs. Exit 0 with an ``ok``
rehearsal receipt, exit 2 with named blockers.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from typing import Any

from nomorals.tools.ceiling_pin import (
    DEFAULT_CATEGORY,
    CeilingPinError,
    parse_measurement_artifact,
)
from nomorals.tools.ceiling_pin_execution import (
    CENSUS_PATH,
    MEASUREMENT_WORKFLOW,
    build_ceiling_pin_execution_plan,
)
from nomorals.tools.schema_handler_guard import SCHEMA_HANDLER_CATEGORIES

__all__ = [
    "CeilingPinRehearsalReceipt",
    "rehearse_ceiling_pin_apply",
    "main",
    "render_receipt",
]

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_ACTIONS = ("pin_exact_measured_residual", "noop_already_pinned")


@dataclass(frozen=True)
class CeilingPinRehearsalReceipt:
    ok: bool
    action: str
    blockers: tuple[str, ...]
    category: str | None
    plan_sha256: str | None
    census_source_sha256: str | None
    artifact_sha256: str | None
    rehearsed_census_sha256: str | None
    rollback_census_sha256: str | None
    rollback_byte_identical: bool
    temp_copy_used: bool
    real_census_written: bool
    current_ceiling: int | None
    rehearsed_ceiling: int | None
    measured_tools: int | None
    measured_params: int | None
    census_line_number: int | None
    recount: dict[str, Any]
    fresh_measurement: dict[str, Any]
    steps: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        body = {
            "ok": self.ok,
            "action": self.action,
            "blockers": list(self.blockers),
            "category": self.category,
            "plan_sha256": self.plan_sha256,
            "census_source_sha256": self.census_source_sha256,
            "artifact_sha256": self.artifact_sha256,
            "rehearsed_census_sha256": self.rehearsed_census_sha256,
            "rollback_census_sha256": self.rollback_census_sha256,
            "rollback_byte_identical": self.rollback_byte_identical,
            "temp_copy_used": self.temp_copy_used,
            "real_census_written": self.real_census_written,
            "current_ceiling": self.current_ceiling,
            "rehearsed_ceiling": self.rehearsed_ceiling,
            "measured_tools": self.measured_tools,
            "measured_params": self.measured_params,
            "census_line_number": self.census_line_number,
            "recount": self.recount,
            "fresh_measurement": self.fresh_measurement,
            "steps": [dict(step) for step in self.steps],
        }
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
        body["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
        return body


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _plan_body(plan: Any, blockers: list[str]) -> dict[str, Any]:
    """Normalize a plan object/dict and re-verify its hash."""
    if plan is None:
        blockers.append("plan_missing")
        return {}
    if hasattr(plan, "as_dict"):
        plan = plan.as_dict()
    if not isinstance(plan, dict):
        blockers.append("plan_not_a_dict")
        return {}
    claimed = plan.get("plan_sha256")
    body = {k: v for k, v in plan.items() if k != "plan_sha256"}
    try:
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
    except (TypeError, ValueError):
        blockers.append("plan_not_canonical_json")
        return dict(plan)
    if not isinstance(claimed, str) \
            or hashlib.sha256(canonical).hexdigest() != claimed:
        # Any hand edit after PR #112 digested the plan — a raised
        # ceiling, a swapped patch, a flipped ok — lands here.
        blockers.append("plan_hash_mismatch")
    return dict(plan)


def _parse_census(source: str | None, blockers: list[str],
                  prefix: str) -> dict[str, Any]:
    """Ceiling dict + tool census from census source, by AST only."""
    out: dict[str, Any] = {"ceilings": {}, "tool_census": None,
                           "line_numbers": {}}
    if not isinstance(source, str) or not source.strip():
        blockers.append(f"{prefix}_source_missing")
        return out
    try:
        tree = ast.parse(source)
    except SyntaxError:
        blockers.append(f"{prefix}_source_malformed:syntax")
        return out
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 \
                or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if name == "TOOL_CENSUS" and isinstance(node.value,
                                                ast.Constant) \
                and _is_count(node.value.value):
            out["tool_census"] = node.value.value
        if name != "SCHEMA_HANDLER_CEILING":
            continue
        if out["ceilings"]:
            blockers.append(f"{prefix}_ceiling_duplicate_assignment")
            continue
        if not isinstance(node.value, ast.Dict):
            blockers.append(f"{prefix}_ceiling_malformed:not_a_dict")
            continue
        for key, value in zip(node.value.keys, node.value.values):
            if not isinstance(key, ast.Constant) \
                    or not isinstance(key.value, str):
                blockers.append(f"{prefix}_ceiling_malformed:key")
                continue
            if isinstance(value, ast.Constant) and value.value is None:
                out["ceilings"][key.value] = None
            elif isinstance(value, ast.Constant) \
                    and _is_count(value.value):
                out["ceilings"][key.value] = value.value
            else:
                blockers.append(
                    f"{prefix}_ceiling_malformed:{key.value}")
                continue
            out["line_numbers"][key.value] = value.lineno
    if not out["ceilings"]:
        blockers.append(f"{prefix}_ceiling_not_found")
    return out


def _apply_unified_patch(source: str, patch: str,
                         blockers: list[str], label: str) -> str | None:
    """Apply a unified diff verifying every context/removal line.

    The rehearsal applies the plan's patch text itself — not a
    re-derived edit — so a patch that does not describe this census
    refuses by name instead of being silently corrected.
    """
    if not patch:
        return source
    lines = source.splitlines(keepends=True)
    out: list[str] = []
    cursor = 0
    patch_lines = patch.splitlines(keepends=True)
    i = 0
    while i < len(patch_lines):
        line = patch_lines[i]
        if line.startswith(("--- ", "+++ ")):
            i += 1
            continue
        match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@",
                         line)
        if not match:
            blockers.append(f"{label}_patch_malformed")
            return None
        start = int(match.group(1)) - 1
        if start < cursor or start > len(lines):
            blockers.append(f"{label}_patch_hunk_out_of_range")
            return None
        out.extend(lines[cursor:start])
        cursor = start
        i += 1
        while i < len(patch_lines) \
                and not patch_lines[i].startswith("@@ "):
            entry = patch_lines[i]
            tag, text = entry[:1], entry[1:]
            if tag == " ":
                if cursor >= len(lines) or lines[cursor] != text:
                    blockers.append(f"{label}_patch_context_mismatch")
                    return None
                out.append(text)
                cursor += 1
            elif tag == "-":
                if cursor >= len(lines) or lines[cursor] != text:
                    blockers.append(f"{label}_patch_context_mismatch")
                    return None
                cursor += 1
            elif tag == "+":
                out.append(text)
            elif tag == "\\":
                pass  # "\ No newline at end of file" marker
            else:
                blockers.append(f"{label}_patch_malformed")
                return None
            i += 1
    out.extend(lines[cursor:])
    return "".join(out)


def _diff(source: str, edited: str) -> str:
    if source == edited:
        return ""
    return "".join(difflib.unified_diff(
        source.splitlines(keepends=True),
        edited.splitlines(keepends=True),
        fromfile=f"a/{CENSUS_PATH}", tofile=f"b/{CENSUS_PATH}", n=3))


def _recount(before: dict[str, Any], after: dict[str, Any],
             category: str | None) -> dict[str, Any]:
    b, a = before["ceilings"], after["ceilings"]
    changed = sorted(k for k in set(b) | set(a) if b.get(k) != a.get(k))
    return {
        "categories_before": len(b),
        "categories_after": len(a),
        "pinned_before": sum(1 for v in b.values() if v is not None),
        "pinned_after": sum(1 for v in a.values() if v is not None),
        "unpinned_before": sorted(k for k, v in b.items()
                                  if v is None),
        "unpinned_after": sorted(k for k, v in a.items() if v is None),
        "changed_categories": changed,
        "only_rehearsed_category_changed":
            changed in ([], [category]),
        "other_pins_unchanged": all(
            b.get(k) == a.get(k) for k in set(b) | set(a)
            if k != category),
        "tool_census_before": before["tool_census"],
        "tool_census_after": after["tool_census"],
    }


def rehearse_ceiling_pin_apply(
        plan: Any,
        *,
        census_source: str | None,
        artifact_text: str | None,
        current_head: str | None = None,
        fresh_artifact_text: str | None = None,
        fresh_head: str | None = None) -> CeilingPinRehearsalReceipt:
    """Rehearse ``plan``'s census edit on a temp copy; never the tree.

    Every input must still be the input the plan bound: plan hash,
    census digest, artifact digest, heads, residual, and both patch
    previews are re-verified, the patch is applied to a temp copy
    and re-parsed, pins are recounted, the fresh measurement is
    simulated, and the rollback patch must restore the original
    census byte-identically. Any disagreement is a named blocker.
    """
    blockers: list[str] = []
    body = _plan_body(plan, blockers)
    category = body.get("category")
    action = body.get("action")
    if body.get("ok") is not True:
        blockers.append("plan_not_ok")
    if body.get("blockers"):
        blockers.append("plan_blockers_present")
    if action not in _ACTIONS:
        blockers.append(f"plan_action_unknown:{action}")
    if category not in SCHEMA_HANDLER_CATEGORIES:
        blockers.append(f"unknown_category:{category}")
        category = None
    ceiling_after = body.get("ceiling_after")
    measured = body.get("measured_tools")
    current = body.get("current_ceiling")
    baseline = body.get("baseline")
    if not _is_count(ceiling_after):
        blockers.append("ceiling_after_not_a_count")
    if not _is_count(measured):
        blockers.append("measured_tools_not_a_count")
    if _is_count(ceiling_after) and _is_count(measured) \
            and ceiling_after > measured:
        blockers.append("pin_above_measured_residual")
    if _is_count(ceiling_after) and _is_count(baseline) \
            and ceiling_after > baseline:
        blockers.append("pin_above_baseline")
    if _is_count(ceiling_after) and _is_count(current) \
            and ceiling_after > current:
        blockers.append("ceiling_raise_refused")
    if action == "pin_exact_measured_residual" \
            and _is_count(ceiling_after) and _is_count(measured) \
            and ceiling_after != measured:
        blockers.append("pin_not_exact_measured_residual")
    expected_head = body.get("expected_head")
    plan_current = body.get("current_head")
    if not expected_head or not _HEX40.match(str(expected_head)) \
            or plan_current != expected_head:
        blockers.append("stale_head_rehearsal_refused")
    if current_head is not None and current_head != expected_head:
        blockers.append("stale_head_rehearsal_refused")

    # Census drift: the source rehearsed must be the source planned.
    census_sha = _sha(census_source) \
        if isinstance(census_source, str) and census_source else None
    if census_sha != body.get("census_source_sha256"):
        blockers.append("census_drift_since_plan")
    before = _parse_census(census_source, blockers, "census")
    if category is not None and before["ceilings"]:
        if category not in before["ceilings"]:
            blockers.append(f"census_ceiling_category_missing:{category}")
        elif before["ceilings"][category] != current:
            blockers.append("census_current_ceiling_mismatch")
    expected_tools = body.get("expected_tools")
    if before["tool_census"] is not None \
            and _is_count(expected_tools) \
            and before["tool_census"] != expected_tools:
        blockers.append("census_tool_count_mismatch_expected")

    # Artifact drift/tamper: bytes and residual must match the plan.
    artifact_sha = None
    measured_params = body.get("measured_params")
    if artifact_text is None:
        blockers.append("missing_artifact")
    else:
        artifact_sha = _sha(artifact_text)
        if artifact_sha != body.get("artifact_sha256"):
            blockers.append("artifact_drift_since_plan")
        try:
            artifact = parse_measurement_artifact(artifact_text)
            if category is not None:
                if artifact.category_tools.get(category) != measured:
                    blockers.append("artifact_residual_mismatch_plan")
                if artifact.category_params.get(category) \
                        != measured_params:
                    blockers.append("artifact_params_mismatch_plan")
            if artifact.provenance.get("head_sha") != expected_head:
                blockers.append("artifact_provenance_head_mismatch")
            if artifact.provenance.get("run_id") != str(body.get("run_id")):
                blockers.append("artifact_provenance_run_mismatch")
        except CeilingPinError as exc:
            blockers.extend(exc.blockers)
            blockers.append("artifact_tamper_or_forgery_suspected")

    # Before/after line shape against the actual census source.
    line_number = body.get("census_line_number")
    if isinstance(census_source, str) and _is_count(line_number) \
            and line_number >= 1:
        lines = census_source.splitlines()
        actual = lines[line_number - 1] \
            if line_number <= len(lines) else None
        if actual != body.get("before_line"):
            blockers.append("census_before_line_mismatch")
    elif action in _ACTIONS:
        blockers.append("census_line_number_missing")

    # Rehearse on a temp copy only: apply patch, re-parse, recount,
    # roll back, prove byte-identity. The real census is never opened
    # for writing anywhere in this module.
    rehearsed_sha = rollback_sha = None
    rehearsed_ceiling = None
    rollback_identical = False
    temp_used = False
    after = {"ceilings": {}, "tool_census": None, "line_numbers": {}}
    patch = body.get("patch_preview") or ""
    rollback_patch = body.get("rollback_patch_preview") or ""
    if action == "noop_already_pinned" and (patch or rollback_patch):
        blockers.append("noop_plan_carries_patch")
    if action == "pin_exact_measured_residual" and not patch:
        blockers.append("pin_plan_missing_patch")
    if isinstance(census_source, str) and census_source:
        edited = _apply_unified_patch(
            census_source, patch, blockers, "apply")
        if edited is not None:
            if _diff(census_source, edited) != patch:
                blockers.append("patch_preview_mismatch")
            if _diff(edited, census_source) != rollback_patch:
                blockers.append("rollback_patch_preview_mismatch")
            try:
                with tempfile.TemporaryDirectory(
                        prefix="ceiling-pin-rehearsal-") as tmp:
                    copy_path = os.path.join(tmp, "registry_census.py")
                    with open(copy_path, "w", encoding="utf-8",
                              newline="") as fh:
                        fh.write(edited)
                    temp_used = True
                    with open(copy_path, encoding="utf-8",
                              newline="") as fh:
                        rehearsed = fh.read()
                    restored = _apply_unified_patch(
                        rehearsed, rollback_patch, blockers, "rollback")
                    if restored is not None:
                        with open(copy_path, "w", encoding="utf-8",
                                  newline="") as fh:
                            fh.write(restored)
                        with open(copy_path, encoding="utf-8",
                                  newline="") as fh:
                            restored = fh.read()
            except OSError:
                blockers.append("temp_copy_rehearsal_failed")
                rehearsed = restored = None
            if rehearsed is not None:
                rehearsed_sha = _sha(rehearsed)
                after = _parse_census(rehearsed, blockers, "rehearsed")
                if category is not None:
                    rehearsed_ceiling = after["ceilings"].get(category)
                if rehearsed_ceiling != ceiling_after:
                    blockers.append("rehearsed_ceiling_mismatch_plan")
                if action == "pin_exact_measured_residual" \
                        and rehearsed_ceiling != measured:
                    blockers.append(
                        "rehearsed_ceiling_not_measured_residual")
                if _is_count(rehearsed_ceiling) \
                        and _is_count(current) \
                        and rehearsed_ceiling > current:
                    blockers.append("ceiling_raise_refused")
                changed_lines = [
                    i for i, (a, b) in enumerate(zip(
                        census_source.splitlines(),
                        rehearsed.splitlines())) if a != b]
                expected_changed = [line_number - 1] \
                    if patch and _is_count(line_number) else []
                if changed_lines != expected_changed:
                    blockers.append("rehearsal_changed_unexpected_lines")
            if restored is not None:
                rollback_sha = _sha(restored)
                rollback_identical = restored == census_source
                if not rollback_identical:
                    blockers.append("rollback_not_byte_identical")
    recount = _recount(before, after, category)
    if after["ceilings"] and not recount["other_pins_unchanged"]:
        blockers.append("recount_other_pins_moved")
    if after["ceilings"] \
            and not recount["only_rehearsed_category_changed"]:
        blockers.append("recount_unexpected_categories_changed")
    if after["tool_census"] is not None \
            and after["tool_census"] != before["tool_census"]:
        blockers.append("recount_tool_census_moved")

    # Simulate the fresh measurement the pin commit would dispatch.
    fresh: dict[str, Any] = {
        "workflow": MEASUREMENT_WORKFLOW,
        "ref": body.get("dispatch_ref"),
        "exact_head_of_pin_commit_required": True,
        "expected_tools": expected_tools,
        "expected_category_tools": measured,
        "expected_category_params": measured_params,
        "expected_ceiling": ceiling_after,
        "expected_artifact_lines": [
            "delegated_ceiling_pin=pinned",
            "delegated_ceiling_pin_execution=idempotent-check",
            "delegated_ceiling_pin_rehearsal=idempotent-rehearsal",
        ],
        "verify_status": (
            "pass_expected"
            if _is_count(measured) and _is_count(ceiling_after)
            and measured <= ceiling_after
            else "residual_must_shrink_to_ceiling_before_verify"),
        "fresh_artifact_checked": fresh_artifact_text is not None,
    }
    if fresh_artifact_text is not None:
        try:
            fresh_art = parse_measurement_artifact(fresh_artifact_text)
            fresh["fresh_artifact_sha256"] = fresh_art.sha256
            if fresh_head is not None \
                    and fresh_art.provenance.get("head_sha") != fresh_head:
                blockers.append("fresh_artifact_provenance_mismatch")
            if category is not None:
                fresh_measured = fresh_art.category_tools.get(category)
                fresh["fresh_measured_tools"] = fresh_measured
                if not _is_count(fresh_measured) \
                        or not _is_count(ceiling_after) \
                        or fresh_measured > ceiling_after:
                    blockers.append(
                        "fresh_measurement_disagrees_with_pin")
            if _is_count(expected_tools) \
                    and fresh_art.tools != expected_tools:
                blockers.append("fresh_measurement_tool_census_moved")
        except CeilingPinError as exc:
            blockers.extend(
                f"fresh_{b}" for b in exc.blockers)

    blockers = list(dict.fromkeys(blockers))
    ok = not blockers
    step_defs = [
        ("verify_plan_hash", "plan_sha256_recomputed"),
        ("verify_no_drift", "census_and_artifact_digests_match_plan"),
        ("apply_patch_to_temp_copy", "context_verified_unified_patch"),
        ("reparse_rehearsed_census", "ceiling_equals_measured_residual"),
        ("recount_pins", "only_rehearsed_category_moves"),
        ("simulate_fresh_measurement", "expectations_and_verify_status"),
        ("rollback_temp_copy", "byte_identical_original_restored"),
    ]
    steps = tuple(
        {"order": i + 1, "id": step_id,
         "status": "passed" if ok else "blocked", "detail": detail}
        for i, (step_id, detail) in enumerate(step_defs))
    return CeilingPinRehearsalReceipt(
        ok=ok, action=action if action in _ACTIONS else "blocked",
        blockers=tuple(blockers), category=category,
        plan_sha256=body.get("plan_sha256")
        if isinstance(body.get("plan_sha256"), str) else None,
        census_source_sha256=census_sha,
        artifact_sha256=artifact_sha,
        rehearsed_census_sha256=rehearsed_sha,
        rollback_census_sha256=rollback_sha,
        rollback_byte_identical=rollback_identical,
        temp_copy_used=temp_used, real_census_written=False,
        current_ceiling=current if _is_count(current) else None,
        rehearsed_ceiling=rehearsed_ceiling,
        measured_tools=measured if _is_count(measured) else None,
        measured_params=measured_params
        if _is_count(measured_params) else None,
        census_line_number=line_number if _is_count(line_number)
        else None,
        recount=recount, fresh_measurement=fresh, steps=steps)


def render_receipt(receipt: CeilingPinRehearsalReceipt) -> str:
    body = receipt.as_dict()
    lines = [
        f"ceiling_pin_rehearsal_ok={str(body['ok']).lower()}",
        f"action={body['action']}",
        f"category={body['category']}",
        f"current_ceiling={body['current_ceiling']}",
        f"rehearsed_ceiling={body['rehearsed_ceiling']}",
        f"measured_tools={body['measured_tools']}",
        f"rollback_byte_identical="
        f"{str(body['rollback_byte_identical']).lower()}",
        f"temp_copy_used={str(body['temp_copy_used']).lower()}",
        f"real_census_written="
        f"{str(body['real_census_written']).lower()}",
        f"plan_sha256={body['plan_sha256']}",
        f"census_source_sha256={body['census_source_sha256']}",
        f"artifact_sha256={body['artifact_sha256']}",
        f"rehearsed_census_sha256={body['rehearsed_census_sha256']}",
        f"rollback_census_sha256={body['rollback_census_sha256']}",
        f"receipt_sha256={body['receipt_sha256']}",
        f"recount_changed_categories="
        f"{','.join(body['recount']['changed_categories'])}",
        f"fresh_measurement_verify="
        f"{body['fresh_measurement']['verify_status']}",
    ]
    lines += [f"blocker={b}" for b in body["blockers"]]
    lines += [f"step={s['order']}:{s['id']}:{s['status']}"
              for s in body["steps"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rehearse a ceiling-pin apply on a temp copy "
                    "of the census. Never writes the real census; "
                    "there is no --apply.")
    parser.add_argument("artifact", help="registry-measurement.txt path")
    parser.add_argument("--census", default=CENSUS_PATH)
    parser.add_argument("--category", default=DEFAULT_CATEGORY)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--current-head", required=True)
    parser.add_argument("--run-id", type=int, default=None)
    parser.add_argument("--run-head", default=None)
    parser.add_argument("--run-status", default=None)
    parser.add_argument("--run-conclusion", default=None)
    parser.add_argument("--baseline", type=int, default=None)
    parser.add_argument("--expected-tools", type=int, default=None)
    parser.add_argument("--dispatch-ref", required=True)
    parser.add_argument("--plan-json", default=None,
                        help="saved PR #112 plan JSON to rehearse "
                             "instead of building one")
    parser.add_argument("--fresh-artifact", default=None)
    parser.add_argument("--fresh-head", default=None)
    parser.add_argument("--authorized", action="store_true")
    parser.add_argument("--no-dry-run", action="store_true")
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

    text, census = _read(args.artifact), _read(args.census)
    plan: Any = None
    if args.plan_json:
        raw = _read(args.plan_json)
        try:
            plan = json.loads(raw) if raw is not None else None
        except ValueError:
            plan = None
    else:
        run = None
        if args.run_status is not None or args.run_head is not None:
            run = {"id": args.run_id, "head_sha": args.run_head,
                   "status": args.run_status,
                   "conclusion": args.run_conclusion}
        plan = build_ceiling_pin_execution_plan(
            text, census_source=census,
            expected_head=args.expected_head,
            current_head=args.current_head, run=run,
            dispatch_ref=args.dispatch_ref, category=args.category,
            baseline=args.baseline, expected_tools=args.expected_tools,
            authorized=args.authorized, dry_run=not args.no_dry_run)
    receipt = rehearse_ceiling_pin_apply(
        plan, census_source=census, artifact_text=text,
        current_head=args.current_head,
        fresh_artifact_text=_read(args.fresh_artifact),
        fresh_head=args.fresh_head)
    if args.json:
        print(json.dumps(receipt.as_dict(), indent=2, sort_keys=True))
    else:
        print(render_receipt(receipt))
    return 0 if receipt.ok else 2


if __name__ == "__main__":
    sys.exit(main())
