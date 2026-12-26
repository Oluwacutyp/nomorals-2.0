"""Ceiling-pin execution prep: the plan that pins, or refuses.

Stacked on PR #99's pin gate. These tests prove the execution plan
pins exactly the measured residual as a one-line census edit with
a reverse rollback patch, is dry-run by default, demands strict-bool
authorization to be executable, refuses missing/tampered/forged
artifacts and stale heads by name, is idempotent once pinned at or
below the residual, and binds every input into its plan hash. The
module never writes: the CLI test proves the census file is
byte-identical after an authorized non-dry-run plan.
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_execution import (
    build_ceiling_pin_execution_plan,
    main,
    render_plan,
)
from tests.registry_census import (
    SCHEMA_DELEGATED_BASELINE_TOOLS,
    SCHEMA_HANDLER_CEILING,
    TOOL_CENSUS,
)

HEAD = "584f844472c581bb8ccb0644ff851e501611d226"
OTHER_HEAD = "0" * 40
RUN_ID = 51903876798
REF = "anu/schema-ceiling-pin-execution"


def _artifact(delegated_tools=4, delegated_params=9, *,
              tools=TOOL_CENSUS, provenance=True,
              provenance_head=HEAD, provenance_run=RUN_ID):
    categories = {
        "rejected": 0, "variadic_schema": 0,
        "undeclared_accepted": 0, "undeclared_consumed": 0,
        "undeclared_delegated": delegated_tools,
        "swallowed_unconsumed": 0, "required_mismatch": 0,
        "unreachable_required": 0,
    }
    params = dict(categories)
    params["undeclared_delegated"] = delegated_params
    findings = [
        f"tool_{i % delegated_tools if delegated_tools else 0}"
        f":undeclared_delegated:param_{i}"
        for i in range(delegated_params)]
    lines = ["REGISTRY MEASUREMENT KNOWNS",
             f"tools={tools} expected={tools}"]
    if provenance:
        lines += [f"measurement_head_sha={provenance_head}",
                  f"measurement_run_id={provenance_run}",
                  f"measurement_ref=refs/heads/{REF}"]
    lines += [
        "schema_handler_status="
        f"{{'clean': {tools - delegated_tools}, "
        f"'flagged': {delegated_tools}, 'unknown': 0}}",
        f"schema_handler_category_tools={categories}",
        f"schema_handler_category_params={params}",
        "schema_handler_exempted_tools=0",
        "schema_handler_findings:",
        *findings,
        "schema_handler_unknown_tools:",
        "graph_declared_orphan_inputs=[]",
    ]
    return "\n".join(lines) + "\n"


def _census(current="None"):
    return (
        '"""Census fixture."""\n\n'
        "SCHEMA_HANDLER_CEILING = {\n"
        '    "rejected": 3,\n'
        f'    "undeclared_delegated": {current},\n'
        '    "unknown": 9,\n'
        "}\n")


def _run(**overrides):
    run = {"id": RUN_ID, "head_sha": HEAD, "status": "completed",
           "conclusion": "success"}
    run.update(overrides)
    return run


def _plan(text=None, **kwargs):
    kwargs.setdefault("census_source", _census())
    kwargs.setdefault("expected_head", HEAD)
    kwargs.setdefault("current_head", HEAD)
    kwargs.setdefault("run", _run())
    kwargs.setdefault("dispatch_ref", REF)
    kwargs.setdefault("baseline", SCHEMA_DELEGATED_BASELINE_TOOLS)
    kwargs.setdefault("expected_tools", TOOL_CENSUS)
    return build_ceiling_pin_execution_plan(
        _artifact() if text is None else text, **kwargs)


class CeilingPinExecutionTests(unittest.TestCase):
    def test_dry_run_plan_pins_exact_residual_one_line(self):
        plan = _plan()
        self.assertTrue(plan.ok, plan.blockers)
        self.assertFalse(plan.executable)  # dry-run default
        self.assertTrue(plan.dry_run)
        self.assertEqual(plan.action, "pin_exact_measured_residual")
        self.assertEqual(plan.measured_tools, 4)
        self.assertEqual(plan.ceiling_after, 4)
        self.assertEqual(plan.before_line,
                         '    "undeclared_delegated": None,')
        self.assertEqual(plan.after_line,
                         '    "undeclared_delegated": 4,')
        self.assertIn('-    "undeclared_delegated": None,',
                      plan.patch_preview)
        self.assertIn('+    "undeclared_delegated": 4,',
                      plan.patch_preview)
        # Rollback is the exact reverse edit.
        self.assertIn('-    "undeclared_delegated": 4,',
                      plan.rollback_patch_preview)
        self.assertIn('+    "undeclared_delegated": None,',
                      plan.rollback_patch_preview)
        self.assertIn("ceiling_pin_execution_ok=true",
                      render_plan(plan))

    def test_steps_are_the_full_execution_chain_in_order(self):
        plan = _plan()
        self.assertEqual(
            [s["id"] for s in plan.steps],
            ["fetch_artifact", "verify_run_provenance",
             "validate_pin", "authorize_execution",
             "compute_census_edit", "apply_census_edit",
             "recount_census", "dispatch_fresh_measurement",
             "verify_fresh_measurement", "rollback"])
        by_id = {s["id"]: s for s in plan.steps}
        self.assertEqual(by_id["apply_census_edit"]["status"],
                         "preview_only")
        self.assertFalse(
            by_id["apply_census_edit"]["detail"]
            ["writes_files_in_this_module"])
        self.assertEqual(
            by_id["dispatch_fresh_measurement"]["detail"]["ref"], REF)
        self.assertEqual(
            by_id["recount_census"]["detail"]
            ["expected_tools_unchanged"], TOOL_CENSUS)

    def test_authorized_non_dry_run_is_executable(self):
        plan = _plan(authorized=True, dry_run=False)
        self.assertTrue(plan.ok, plan.blockers)
        self.assertTrue(plan.executable)

    def test_non_dry_run_without_authorization_refused(self):
        plan = _plan(dry_run=False)
        self.assertFalse(plan.ok)
        self.assertIn("execution_not_authorized", plan.blockers)
        self.assertFalse(plan.executable)
        self.assertEqual(plan.action, "blocked")
        self.assertTrue(all(s["status"] == "blocked"
                            for s in plan.steps))

    def test_authorization_must_be_strict_bool(self):
        for forged in (1, "true", ["yes"]):
            plan = _plan(authorized=forged, dry_run=False)
            self.assertIn("authorization_not_strict_bool",
                          plan.blockers, forged)
            self.assertFalse(plan.executable)
        plan = _plan(dry_run="false")
        self.assertIn("dry_run_not_strict_bool", plan.blockers)

    def test_missing_artifact_never_pins(self):
        plan = build_ceiling_pin_execution_plan(
            None, census_source=_census(), expected_head=HEAD,
            current_head=HEAD, run=_run(), dispatch_ref=REF,
            baseline=SCHEMA_DELEGATED_BASELINE_TOOLS,
            expected_tools=TOOL_CENSUS,
            authorized=True, dry_run=False)
        self.assertFalse(plan.ok)
        self.assertIn("missing_artifact", plan.blockers)
        self.assertIsNone(plan.ceiling_after)
        self.assertEqual(plan.patch_preview, "")
        self.assertFalse(plan.executable)

    def test_tampered_and_forged_artifacts_named(self):
        tampered = _artifact().replace(
            "'undeclared_delegated': 4",
            "'undeclared_delegated': 1", 1)
        plan = _plan(tampered)
        self.assertTrue(any(
            b.startswith("artifact_findings_mismatch:")
            for b in plan.blockers), plan.blockers)
        self.assertIn("artifact_tamper_or_forgery_suspected",
                      plan.blockers)
        # No in-artifact provenance: caller metadata alone cannot
        # vouch for a forged artifact at execution time.
        plan = _plan(_artifact(provenance=False))
        self.assertIn("missing_artifact_provenance:head_sha",
                      plan.blockers)
        self.assertIn("missing_artifact_provenance:run_id",
                      plan.blockers)
        plan = _plan(_artifact(provenance_head=OTHER_HEAD))
        self.assertIn("stale_artifact_provenance_head",
                      plan.blockers)
        self.assertIn("artifact_tamper_or_forgery_suspected",
                      plan.blockers)

    def test_stale_current_head_and_wrong_run_head_block(self):
        plan = _plan(current_head=OTHER_HEAD)
        self.assertIn("stale_head_execution_refused", plan.blockers)
        self.assertFalse(plan.executable)
        plan = _plan(run=_run(head_sha=OTHER_HEAD))
        self.assertIn("wrong_head_artifact", plan.blockers)

    def test_queued_red_and_wrong_workflow_runs_block(self):
        plan = _plan(run=_run(status="queued", conclusion=None))
        self.assertIn("run_not_completed:queued", plan.blockers)
        plan = _plan(run=_run(conclusion="failure"))
        self.assertIn("run_not_successful:failure", plan.blockers)
        plan = _plan(run=_run(workflow="lint.yml"))
        self.assertIn("run_workflow_mismatch", plan.blockers)
        plan = _plan(run=_run(id="51903876798"))
        self.assertIn("run_id_not_a_positive_int", plan.blockers)

    def test_idempotent_when_pinned_at_or_below_residual(self):
        for current in ("4", "3", "0"):
            plan = _plan(census_source=_census(current),
                         authorized=True, dry_run=False)
            self.assertTrue(plan.ok, (current, plan.blockers))
            self.assertEqual(plan.action, "noop_already_pinned")
            self.assertEqual(plan.ceiling_after, int(current))
            self.assertEqual(plan.patch_preview, "")
            self.assertEqual(plan.before_line, plan.after_line)
            by_id = {s["id"]: s for s in plan.steps}
            self.assertEqual(by_id["apply_census_edit"]["status"],
                             "skipped_idempotent")

    def test_pin_only_shrinks_a_higher_current_ceiling(self):
        plan = _plan(census_source=_census("16"))
        self.assertTrue(plan.ok, plan.blockers)
        self.assertEqual(plan.ceiling_after, 4)
        self.assertIn('-    "undeclared_delegated": 16,',
                      plan.patch_preview)
        # A residual above baseline is a regression, not a pin.
        plan = _plan(_artifact(delegated_tools=20,
                               delegated_params=40))
        self.assertIn("measured_above_baseline", plan.blockers)

    def test_census_source_is_the_truth_or_refused(self):
        plan = _plan(current_ceiling=7)
        self.assertIn("census_current_ceiling_mismatch",
                      plan.blockers)
        plan = _plan(census_source=None)
        self.assertIn("census_source_missing", plan.blockers)
        plan = _plan(census_source="SCHEMA_HANDLER_CEILING = {}\n")
        self.assertTrue(any(
            b.startswith("census_ceiling_category_missing:")
            for b in plan.blockers), plan.blockers)
        plan = _plan(census_source=_census() + _census())
        self.assertIn("census_ceiling_duplicate_assignment",
                      plan.blockers)
        plan = _plan(census_source=_census("compute()"))
        self.assertTrue(any(
            b.startswith("census_ceiling_malformed:")
            for b in plan.blockers), plan.blockers)
        plan = _plan(dispatch_ref="../escape")
        self.assertIn("dispatch_ref_invalid", plan.blockers)
        plan = _plan(baseline=None)
        self.assertIn("baseline_missing", plan.blockers)

    def test_plan_hash_binds_every_input(self):
        base = _plan().as_dict()["plan_sha256"]
        self.assertEqual(base, _plan().as_dict()["plan_sha256"])
        self.assertEqual(len(base), 64)
        for kwargs in ({"dispatch_ref": "anu/other-pin"},
                       {"authorized": True},
                       {"census_source": _census("16")},
                       {"run": _run(id=RUN_ID + 1)}):
            text = _artifact(
                provenance_run=kwargs["run"]["id"]) \
                if "run" in kwargs else None
            changed = _plan(text, **kwargs).as_dict()["plan_sha256"]
            self.assertNotEqual(base, changed, kwargs)

    def test_real_census_ceiling_still_none_or_below_baseline(self):
        ceiling = SCHEMA_HANDLER_CEILING["undeclared_delegated"]
        self.assertTrue(
            ceiling is None
            or 0 <= ceiling <= SCHEMA_DELEGATED_BASELINE_TOOLS)

    def test_cli_dry_run_default_exit_codes_and_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            artifact = os.path.join(tmp, "registry-measurement.txt")
            census = os.path.join(tmp, "registry_census.py")
            with open(artifact, "w", encoding="utf-8") as fh:
                fh.write(_artifact())
            with open(census, "w", encoding="utf-8") as fh:
                fh.write(_census())
            argv = [artifact, "--census", census,
                    "--expected-head", HEAD, "--current-head", HEAD,
                    "--run-id", str(RUN_ID), "--run-head", HEAD,
                    "--run-status", "completed",
                    "--run-conclusion", "success",
                    "--baseline", "16",
                    "--expected-tools", str(TOOL_CENSUS),
                    "--dispatch-ref", REF]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(argv), 0)
            self.assertIn("dry_run=True", out.getvalue())
            self.assertIn("executable=false", out.getvalue())
            self.assertIn('+    "undeclared_delegated": 4,',
                          out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(
                    argv + ["--authorized", "--no-dry-run"]), 0)
            self.assertIn("executable=true", out.getvalue())
            # Even authorized + non-dry-run writes nothing.
            with open(census, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), _census())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(argv + ["--no-dry-run"]), 2)
            self.assertIn("blocker=execution_not_authorized",
                          out.getvalue())


if __name__ == "__main__":
    unittest.main()
