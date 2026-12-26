"""Execution prep for a ratchet-ceiling pin: plan, never blind-pin.

PR #99 (``nomorals/tools/ceiling_pin.py``) gates *whether* a pin may
land: a strict artifact parse, a successful run bound to the exact
head, a pin at/below the measured residual and the baseline, never
raising a pinned ceiling. This module is the successor organ: given
that artifact, its run metadata, and the current census source, it
produces the deterministic execution plan/receipt that would pin
exactly the measured residual — and nothing else:

* fetch the ``registry-measurement`` artifact from the named run;
* verify provenance (in-artifact head/run lines are *required*
  here, stricter than the pin gate, so a forged artifact that only
  the caller's run metadata vouches for is refused by name);
* validate the pin through ``ceiling_pin`` (the proposed value is
  read from the artifact, never supplied, so a blind pin has no
  input to arrive through);
* compute the exact census edit: one line of
  ``tests/registry_census.py``, shown as a before/after patch
  preview, re-parsed and verified to change only that line;
* recount, dispatch a fresh measurement on the pin branch, verify
  the fresh artifact, and roll back by the exact reverse patch if
  it disagrees.

Safety shape, by construction:

* **Dry-run by default.** ``dry_run=True`` yields a preview plan.
  ``dry_run=False`` additionally requires ``authorized`` to be the
  strict bool ``True`` — ``1``, ``"true"``, or any truthy forgery
  is a named blocker, and even an executable plan is only a plan:
  this module never writes a file, never pins, never dispatches.
  The pin lands as a reviewed commit executing the plan.
* **Never without the artifact, never above it, never raising.**
  Missing/tampered/forged artifacts, stale or wrong heads, queued
  or red runs, and pins above the measured residual or baseline
  are named blockers. A ceiling already pinned at or below the
  measured residual is an idempotent no-op, not a raise to exact.
* **The plan hash binds its inputs.** Artifact digest, census
  source digest, run, heads, baseline, census size, dispatch ref,
  authorization and dry-run flags, steps, and patch previews all
  feed ``plan_sha256``; changing any input changes the plan.

CLI (the day the exact-head artifact lands)::

    python3 -m nomorals.tools.ceiling_pin_execution \
        registry-measurement.txt \
        --census tests/registry_census.py \
        --expected-head <40-hex> --current-head <40-hex> \
        --run-id <id> --run-head <40-hex> \
        --run-status completed --run-conclusion success \
        --baseline 16 --expected-tools 1187 \
        --dispatch-ref <pin-branch>

Exit 0 with an ``ok`` (dry-run) plan, exit 2 with named blockers.
Add ``--authorized --no-dry-run`` to mark the plan executable;
there is deliberately no ``--apply``.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from nomorals.tools.ceiling_pin import (
    DEFAULT_CATEGORY,
    CeilingPinError,
    parse_measurement_artifact,
    validate_ceiling_pin,
)
from nomorals.tools.schema_handler_guard import SCHEMA_HANDLER_CATEGORIES

__all__ = [
    "CeilingPinExecutionPlan",
    "build_ceiling_pin_execution_plan",
    "main",
    "render_plan",
]

CENSUS_PATH = "tests/registry_census.py"
ARTIFACT_NAME = "registry-measurement"
MEASUREMENT_WORKFLOW = "measurement.yml"

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_DERIVE = object()
_TAMPER_PREFIXES = (
    "artifact_", "duplicate_artifact_key:", "malformed_artifact",
    "stale_artifact_provenance_head", "missing_artifact_key:",
)


@dataclass(frozen=True)
class CeilingPinExecutionPlan:
    ok: bool
    executable: bool
    action: str
    blockers: tuple[str, ...]
    category: str
    measured_tools: int | None
    measured_params: int | None
    current_ceiling: int | None
    ceiling_after: int | None
    baseline: int | None
    expected_tools: int | None
    expected_head: str | None
    current_head: str | None
    run_id: Any
    dispatch_ref: str | None
    authorized: bool | None
    dry_run: bool | None
    artifact_sha256: str | None
    census_source_sha256: str | None
    validation_receipt_sha256: str | None
    census_path: str
    census_line_number: int | None
    before_line: str | None
    after_line: str | None
    patch_preview: str
    rollback_patch_preview: str
    steps: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        body = {
            "ok": self.ok,
            "executable": self.executable,
            "action": self.action,
            "blockers": list(self.blockers),
            "category": self.category,
            "measured_tools": self.measured_tools,
            "measured_params": self.measured_params,
            "current_ceiling": self.current_ceiling,
            "ceiling_after": self.ceiling_after,
            "baseline": self.baseline,
            "expected_tools": self.expected_tools,
            "expected_head": self.expected_head,
            "current_head": self.current_head,
            "run_id": self.run_id,
            "dispatch_ref": self.dispatch_ref,
            "authorized": self.authorized,
            "dry_run": self.dry_run,
            "artifact_sha256": self.artifact_sha256,
            "census_source_sha256": self.census_source_sha256,
            "validation_receipt_sha256":
                self.validation_receipt_sha256,
            "census_path": self.census_path,
            "census_line_number": self.census_line_number,
            "before_line": self.before_line,
            "after_line": self.after_line,
            "patch_preview": self.patch_preview,
            "rollback_patch_preview": self.rollback_patch_preview,
            "steps": [dict(step) for step in self.steps],
        }
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
        body["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
        return body


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0


def _parse_census_ceiling(source: str | None, category: str,
                          blockers: list[str]
                          ) -> tuple[int | None, int | None, str | None]:
    """(current ceiling, 1-based line, exact line) from census source.

    The ceiling is read from the source that would be edited, never
    trusted from the caller alone: a caller-supplied current ceiling
    that disagrees with the source is a stale/forged input, and a
    source whose ceiling line is not the exact one-line shape the
    patch preview rewrites is refused rather than regex-guessed.
    """
    if not isinstance(source, str) or not source.strip():
        blockers.append("census_source_missing")
        return None, None, None
    try:
        tree = ast.parse(source)
    except SyntaxError:
        blockers.append("census_source_malformed:syntax")
        return None, None, None
    assigns = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name)
                and t.id == "SCHEMA_HANDLER_CEILING"
                for t in node.targets)]
    if not assigns:
        blockers.append("census_ceiling_not_found")
        return None, None, None
    if len(assigns) > 1:
        blockers.append("census_ceiling_duplicate_assignment")
        return None, None, None
    value = assigns[0].value
    if not isinstance(value, ast.Dict):
        blockers.append("census_ceiling_malformed:not_a_dict_literal")
        return None, None, None
    hits = [(k, v) for k, v in zip(value.keys, value.values)
            if isinstance(k, ast.Constant) and k.value == category]
    if not hits:
        blockers.append(f"census_ceiling_category_missing:{category}")
        return None, None, None
    if len(hits) > 1:
        blockers.append(f"census_ceiling_category_duplicate:{category}")
        return None, None, None
    _, node = hits[0]
    if isinstance(node, ast.Constant) and node.value is None:
        current: int | None = None
    elif isinstance(node, ast.Constant) and _is_count(node.value):
        current = node.value
    else:
        blockers.append("census_ceiling_malformed:not_none_or_count")
        return None, None, None
    lines = source.splitlines()
    line_number = node.lineno
    line = lines[line_number - 1] if 0 < line_number <= len(lines) \
        else ""
    expected = re.compile(
        r'^(\s*)"' + re.escape(category)
        + r'": (None|\d+),(\s*(?:#.*)?)$')
    if not expected.match(line):
        blockers.append("census_ceiling_line_shape_unexpected")
        return None, None, None
    return current, line_number, line


def _patch(source: str, edited: str) -> str:
    if source == edited:
        return ""
    return "".join(difflib.unified_diff(
        source.splitlines(keepends=True),
        edited.splitlines(keepends=True),
        fromfile=f"a/{CENSUS_PATH}", tofile=f"b/{CENSUS_PATH}", n=3))


def _steps(*, ok: bool, dry_run: bool | None, action: str,
           run_id: Any, dispatch_ref: str | None,
           category: str, ceiling_after: int | None,
           expected_tools: int | None,
           validation_receipt_sha256: str | None
           ) -> tuple[dict[str, Any], ...]:
    noop = action == "noop_already_pinned"

    def status(ready: str) -> str:
        return ready if ok else "blocked"

    raw = [
        ("fetch_artifact", status("ready"), {
            "artifact_name": ARTIFACT_NAME,
            "run_id": run_id,
            "file": "registry-measurement.txt",
        }),
        ("verify_run_provenance", status("ready"), {
            "requires": ["run_completed", "run_success",
                         "run_head_is_expected_head",
                         "artifact_provenance_head_and_run"],
        }),
        ("validate_pin", status("ready"), {
            "gate": "nomorals.tools.ceiling_pin.validate_ceiling_pin",
            "proposed_source": "measured_residual_from_artifact",
            "validation_receipt_sha256": validation_receipt_sha256,
        }),
        ("authorize_execution",
         status("preview_only" if dry_run else "ready"), {
             "requires_strict_bool_true": True,
             "dry_run_default": True,
         }),
        ("compute_census_edit",
         status("skipped_idempotent" if noop else "ready"), {
             "path": CENSUS_PATH,
             "category": category,
             "ceiling_after": ceiling_after,
             "single_line_only": True,
         }),
        ("apply_census_edit",
         status("skipped_idempotent" if noop
                else "preview_only" if dry_run else "ready"), {
             "performed_by": "reviewed_commit_not_this_module",
             "writes_files_in_this_module": False,
         }),
        ("recount_census", status("planned_after_apply"), {
            "command": "python3 -m pytest "
                       "tests/test_registry_measurement.py "
                       "tests/test_ceiling_pin.py "
                       "tests/test_ceiling_pin_execution.py -s",
            "expected_tools_unchanged": expected_tools,
            "ceiling_after": ceiling_after,
        }),
        ("dispatch_fresh_measurement",
         status("planned_after_apply"), {
             "workflow": MEASUREMENT_WORKFLOW,
             "ref": dispatch_ref,
             "exact_head_of_pin_commit": True,
         }),
        ("verify_fresh_measurement",
         status("planned_after_apply"), {
             "requires": ["fresh_artifact_provenance_head_is_pin_head",
                          "measured_at_or_below_pinned_ceiling",
                          "delegated_ceiling_pin_pinned"],
         }),
        ("rollback", status("planned_on_failure_only"), {
            "trigger": "fresh_measurement_disagrees_or_recount_fails",
            "method": "exact_reverse_patch_preview",
            "never_raises_above_prior_ceiling": True,
        }),
    ]
    return tuple(
        {"order": i + 1, "id": step_id, "status": step_status,
         "detail": detail}
        for i, (step_id, step_status, detail) in enumerate(raw))


def build_ceiling_pin_execution_plan(
        artifact_text: str | None,
        *,
        census_source: str | None,
        expected_head: str | None,
        current_head: str | None,
        run: dict[str, Any] | None = None,
        dispatch_ref: str | None = None,
        category: str = DEFAULT_CATEGORY,
        baseline: int | None = None,
        expected_tools: int | None = None,
        current_ceiling: Any = _DERIVE,
        authorized: Any = False,
        dry_run: Any = True) -> CeilingPinExecutionPlan:
    """Deterministic execution plan for pinning the measured residual.

    The pin value is never an input: it is the artifact's measured
    residual for ``category`` (or the already-pinned lower ceiling,
    idempotently). Any input that cannot prove itself — artifact,
    run, heads, census source, authorization — is a named blocker
    and the plan is not executable.
    """
    blockers: list[str] = []

    # Strict bools: truthy forgeries (1, "true", ["yes"]) refuse.
    if type(authorized) is not bool:
        blockers.append("authorization_not_strict_bool")
    if type(dry_run) is not bool:
        blockers.append("dry_run_not_strict_bool")
    if dry_run is False and authorized is not True:
        blockers.append("execution_not_authorized")
    if baseline is None:
        blockers.append("baseline_missing")
    if expected_tools is None:
        blockers.append("expected_tools_missing")
    elif not _is_count(expected_tools) or expected_tools == 0:
        blockers.append("expected_tools_not_a_count")
    if category not in SCHEMA_HANDLER_CATEGORIES:
        blockers.append(f"unknown_category:{category}")
    if not current_head or not _HEX40.match(str(current_head)):
        blockers.append("current_head_not_a_sha")
    elif expected_head and current_head != expected_head:
        # The branch moved after measurement: the artifact no longer
        # describes the tree the pin would land on. Re-measure.
        blockers.append("stale_head_execution_refused")
    if not dispatch_ref or not _REF.match(str(dispatch_ref)) \
            or ".." in str(dispatch_ref) \
            or "//" in str(dispatch_ref) \
            or str(dispatch_ref).endswith(("/", ".lock")):
        blockers.append("dispatch_ref_invalid")
    run = run or {}
    run_id = run.get("id")
    if run and (not _is_count(run_id) or run_id == 0):
        blockers.append("run_id_not_a_positive_int")
    workflow = run.get("workflow") or run.get("name")
    if workflow is not None and "measurement" not in str(workflow):
        blockers.append("run_workflow_mismatch")

    parsed_current, line_number, before_line = _parse_census_ceiling(
        census_source, category, blockers)
    census_known = before_line is not None
    if current_ceiling is not _DERIVE and census_known \
            and current_ceiling != parsed_current:
        blockers.append("census_current_ceiling_mismatch")
    if current_ceiling is not _DERIVE \
            and current_ceiling is not None \
            and not _is_count(current_ceiling):
        blockers.append("current_ceiling_not_a_count")

    # Measured residual first (for the idempotent ceiling_after),
    # then the PR #99 gate over the effective proposed value.
    measured_tools = measured_params = None
    artifact_sha256 = None
    if artifact_text is not None:
        try:
            artifact = parse_measurement_artifact(artifact_text)
            artifact_sha256 = artifact.sha256
            if category in artifact.category_tools:
                measured_tools = artifact.category_tools[category]
                measured_params = artifact.category_params[category]
            for key in ("head_sha", "run_id"):
                if key not in artifact.provenance:
                    blockers.append(
                        f"missing_artifact_provenance:{key}")
        except CeilingPinError:
            pass  # validate_ceiling_pin names the blockers below
    ceiling_after: int | None = None
    if measured_tools is not None and census_known:
        ceiling_after = parsed_current \
            if parsed_current is not None \
            and parsed_current <= measured_tools else measured_tools
    proposed = ceiling_after if ceiling_after is not None \
        else measured_tools
    receipt = validate_ceiling_pin(
        proposed, artifact_text, expected_head=expected_head,
        run=run or None, category=category, baseline=baseline,
        current_ceiling=parsed_current if census_known else None,
        expected_tools=expected_tools
        if _is_count(expected_tools) else None)
    blockers.extend(receipt.blockers)
    if any(b.startswith(_TAMPER_PREFIXES) for b in blockers):
        blockers.append("artifact_tamper_or_forgery_suspected")
    blockers = list(dict.fromkeys(blockers))
    ok = not blockers

    # Exact one-line census edit preview + verified reverse patch.
    after_line = before_line
    patch_preview = rollback_patch_preview = ""
    if census_known and ceiling_after is not None \
            and census_source is not None \
            and line_number is not None and before_line is not None:
        if parsed_current is None \
                or parsed_current > ceiling_after:
            after_line = re.sub(
                r'": (?:None|\d+),', f'": {ceiling_after},',
                before_line, count=1)
        if after_line != before_line:
            lines = census_source.splitlines(keepends=True)
            original_line = lines[line_number - 1]
            ending = "\n" if original_line.endswith("\n") else ""
            lines[line_number - 1] = after_line + ending
            edited = "".join(lines)
            changed = [i for i, (a, b) in enumerate(zip(
                census_source.splitlines(), edited.splitlines()))
                if a != b]
            verify_blockers: list[str] = []
            reparsed, _, _ = _parse_census_ceiling(
                edited, category, verify_blockers)
            if changed != [line_number - 1] \
                    or reparsed != ceiling_after or verify_blockers:
                blockers.append("census_edit_verification_failed")
                ok = False
            else:
                patch_preview = _patch(census_source, edited)
                rollback_patch_preview = _patch(edited, census_source)

    if not ok:
        action = "blocked"
    elif parsed_current is not None \
            and measured_tools is not None \
            and parsed_current <= measured_tools:
        action = "noop_already_pinned"
    else:
        action = "pin_exact_measured_residual"
    executable = ok and authorized is True and dry_run is False
    steps = _steps(
        ok=ok, dry_run=dry_run if type(dry_run) is bool else None,
        action=action, run_id=run_id, dispatch_ref=dispatch_ref,
        category=category, ceiling_after=ceiling_after,
        expected_tools=expected_tools
        if _is_count(expected_tools) else None,
        validation_receipt_sha256=receipt.as_dict()["receipt_sha256"])
    return CeilingPinExecutionPlan(
        ok=ok, executable=executable, action=action,
        blockers=tuple(blockers), category=category,
        measured_tools=measured_tools,
        measured_params=measured_params,
        current_ceiling=parsed_current if census_known else None,
        ceiling_after=ceiling_after, baseline=baseline,
        expected_tools=expected_tools
        if _is_count(expected_tools) else None,
        expected_head=expected_head, current_head=current_head,
        run_id=run_id, dispatch_ref=dispatch_ref,
        authorized=authorized if type(authorized) is bool else None,
        dry_run=dry_run if type(dry_run) is bool else None,
        artifact_sha256=artifact_sha256 or receipt.artifact_sha256,
        census_source_sha256=hashlib.sha256(
            census_source.encode()).hexdigest()
        if isinstance(census_source, str) and census_source else None,
        validation_receipt_sha256=receipt.as_dict()["receipt_sha256"],
        census_path=CENSUS_PATH,
        census_line_number=line_number if census_known else None,
        before_line=before_line, after_line=after_line,
        patch_preview=patch_preview,
        rollback_patch_preview=rollback_patch_preview,
        steps=steps)


def render_plan(plan: CeilingPinExecutionPlan) -> str:
    body = plan.as_dict()
    lines = [
        f"ceiling_pin_execution_ok={str(body['ok']).lower()}",
        f"executable={str(body['executable']).lower()}",
        f"action={body['action']}",
        f"category={body['category']}",
        f"measured_tools={body['measured_tools']}",
        f"measured_params={body['measured_params']}",
        f"current_ceiling={body['current_ceiling']}",
        f"ceiling_after={body['ceiling_after']}",
        f"baseline={body['baseline']}",
        f"expected_head={body['expected_head']}",
        f"current_head={body['current_head']}",
        f"run_id={body['run_id']}",
        f"dispatch_ref={body['dispatch_ref']}",
        f"authorized={body['authorized']}",
        f"dry_run={body['dry_run']}",
        f"artifact_sha256={body['artifact_sha256']}",
        f"census_source_sha256={body['census_source_sha256']}",
        f"validation_receipt_sha256="
        f"{body['validation_receipt_sha256']}",
        f"plan_sha256={body['plan_sha256']}",
    ]
    lines += [f"blocker={b}" for b in body["blockers"]]
    lines += [
        f"step={s['order']}:{s['id']}:{s['status']}"
        for s in body["steps"]]
    if body["before_line"] is not None:
        lines.append(f"before_line={body['before_line']}")
        lines.append(f"after_line={body['after_line']}")
    if body["patch_preview"]:
        lines += ["patch_preview:", body["patch_preview"].rstrip(),
                  "rollback_patch_preview:",
                  body["rollback_patch_preview"].rstrip()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the dry-run execution plan for pinning "
                    "a ceiling at its exact measured residual. "
                    "Never writes; there is no --apply.")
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
    parser.add_argument("--authorized", action="store_true",
                        help="strict authorization to execute the "
                             "plan (still writes nothing here)")
    parser.add_argument("--no-dry-run", action="store_true",
                        help="mark plan executable; requires "
                             "--authorized")
    args = parser.parse_args(argv)
    try:
        with open(args.artifact, encoding="utf-8") as fh:
            text: str | None = fh.read()
    except OSError:
        text = None
    try:
        with open(args.census, encoding="utf-8") as fh:
            census: str | None = fh.read()
    except OSError:
        census = None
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
    print(render_plan(plan))
    return 0 if plan.ok else 2


if __name__ == "__main__":
    sys.exit(main())
