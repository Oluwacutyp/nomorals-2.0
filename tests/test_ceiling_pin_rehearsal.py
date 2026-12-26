"""Ceiling-pin rehearsal: prove the apply on a copy, never the tree.

Stacked on PR #112's execution plan. These tests prove the rehearsal
re-verifies the plan hash (hand edits refuse), names census/artifact
drift, stale heads, and raise attempts, applies the plan's own patch
to a temp copy and re-parses it at exactly the measured residual,
recounts every other pin unchanged, simulates the fresh measurement,
and rolls the copy back byte-identically — while the real census
file stays byte-identical and no ``--apply`` exists.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_execution import (
    build_ceiling_pin_execution_plan,
)
from nomorals.tools.ceiling_pin_rehearsal import (
    main,
    rehearse_ceiling_pin_apply,
    render_receipt,
)
from tests.registry_census import (
    SCHEMA_DELEGATED_BASELINE_TOOLS,
    SCHEMA_HANDLER_CEILING,
    TOOL_CENSUS,
)
from tests.test_ceiling_pin_execution import HEAD, OTHER_HEAD, REF, RUN_ID
from tests.test_ceiling_pin_execution import _artifact, _census, _run


def _census_full(current="None"):
    return _census(current) + f"\nTOOL_CENSUS = {TOOL_CENSUS}\n"


def _plan(text=None, census=None, **kwargs):
    kwargs.setdefault("census_source",
                      _census_full() if census is None else census)
    kwargs.setdefault("expected_head", HEAD)
    kwargs.setdefault("current_head", HEAD)
    kwargs.setdefault("run", _run())
    kwargs.setdefault("dispatch_ref", REF)
    kwargs.setdefault("baseline", SCHEMA_DELEGATED_BASELINE_TOOLS)
    kwargs.setdefault("expected_tools", TOOL_CENSUS)
    return build_ceiling_pin_execution_plan(
        _artifact() if text is None else text, **kwargs)


def _rehearse(plan=None, census=None, text=None, **kwargs):
    kwargs.setdefault("current_head", HEAD)
    return rehearse_ceiling_pin_apply(
        _plan() if plan is None else plan,
        census_source=_census_full() if census is None else census,
        artifact_text=_artifact() if text is None else text, **kwargs)


def _rehash(body):
    body = {k: v for k, v in body.items() if k != "plan_sha256"}
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    body["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


class CeilingPinRehearsalTests(unittest.TestCase):
    def test_rehearsal_pins_exact_residual_on_temp_copy(self):
        receipt = _rehearse()
        self.assertTrue(receipt.ok, receipt.blockers)
        self.assertEqual(receipt.action,
                         "pin_exact_measured_residual")
        self.assertIsNone(receipt.current_ceiling)
        self.assertEqual(receipt.rehearsed_ceiling, 4)
        self.assertEqual(receipt.measured_tools, 4)
        self.assertTrue(receipt.temp_copy_used)
        self.assertFalse(receipt.real_census_written)
        self.assertIn("ceiling_pin_rehearsal_ok=true",
                      render_receipt(receipt))
        self.assertIn("real_census_written=false",
                      render_receipt(receipt))

    def test_rollback_restores_byte_identical_original(self):
        census = _census_full()
        receipt = _rehearse(census=census)
        self.assertTrue(receipt.ok, receipt.blockers)
        self.assertTrue(receipt.rollback_byte_identical)
        self.assertEqual(receipt.rollback_census_sha256,
                         hashlib.sha256(census.encode()).hexdigest())
        self.assertEqual(receipt.census_source_sha256,
                         receipt.rollback_census_sha256)
        self.assertNotEqual(receipt.rehearsed_census_sha256,
                            receipt.census_source_sha256)

    def test_recount_only_rehearsed_category_moves(self):
        receipt = _rehearse()
        recount = receipt.recount
        self.assertEqual(recount["changed_categories"],
                         ["undeclared_delegated"])
        self.assertTrue(recount["only_rehearsed_category_changed"])
        self.assertTrue(recount["other_pins_unchanged"])
        self.assertEqual(recount["pinned_after"],
                         recount["pinned_before"] + 1)
        self.assertEqual(recount["unpinned_after"], [])
        self.assertEqual(recount["tool_census_before"], TOOL_CENSUS)
        self.assertEqual(recount["tool_census_after"], TOOL_CENSUS)

    def test_fresh_measurement_simulation_expectations(self):
        receipt = _rehearse()
        fresh = receipt.fresh_measurement
        self.assertEqual(fresh["workflow"], "measurement.yml")
        self.assertEqual(fresh["ref"], REF)
        self.assertEqual(fresh["expected_tools"], TOOL_CENSUS)
        self.assertEqual(fresh["expected_category_tools"], 4)
        self.assertEqual(fresh["expected_ceiling"], 4)
        self.assertEqual(fresh["verify_status"], "pass_expected")
        self.assertIn("delegated_ceiling_pin=pinned",
                      fresh["expected_artifact_lines"])
        self.assertFalse(fresh["fresh_artifact_checked"])

    def test_steps_are_the_rehearsal_chain_in_order(self):
        receipt = _rehearse()
        self.assertEqual(
            [s["id"] for s in receipt.steps],
            ["verify_plan_hash", "verify_no_drift",
             "apply_patch_to_temp_copy", "reparse_rehearsed_census",
             "recount_pins", "simulate_fresh_measurement",
             "rollback_temp_copy"])
        self.assertTrue(all(s["status"] == "passed"
                            for s in receipt.steps))

    def test_hand_edited_plan_refused_by_hash(self):
        body = _plan().as_dict()
        body["ceiling_after"] = 16  # raise attempt, un-rehashed
        receipt = _rehearse(plan=body)
        self.assertFalse(receipt.ok)
        self.assertIn("plan_hash_mismatch", receipt.blockers)
        self.assertIn("pin_above_measured_residual",
                      receipt.blockers)

    def test_rehashed_raise_attempts_still_refused(self):
        # Even a forger who recomputes plan_sha256 cannot raise:
        # residual, baseline, and current-ceiling checks re-derive.
        body = _plan(census=_census_full("16")).as_dict()
        body["ceiling_after"] = 20
        receipt = _rehearse(plan=_rehash(body),
                            census=_census_full("16"))
        self.assertIn("pin_above_measured_residual",
                      receipt.blockers)
        self.assertIn("pin_above_baseline", receipt.blockers)
        self.assertIn("ceiling_raise_refused", receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_census_and_artifact_drift_named(self):
        receipt = _rehearse(census=_census_full().replace(
            '"unknown": 9', '"unknown": 8'))
        self.assertIn("census_drift_since_plan", receipt.blockers)
        receipt = _rehearse(text=_artifact(delegated_params=10))
        self.assertIn("artifact_drift_since_plan", receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_tampered_artifact_and_missing_inputs_named(self):
        tampered = _artifact().replace(
            "'undeclared_delegated': 4",
            "'undeclared_delegated': 1", 1)
        receipt = _rehearse(text=tampered)
        self.assertIn("artifact_drift_since_plan", receipt.blockers)
        self.assertIn("artifact_tamper_or_forgery_suspected",
                      receipt.blockers)
        receipt = rehearse_ceiling_pin_apply(
            None, census_source=None, artifact_text=None)
        self.assertIn("plan_missing", receipt.blockers)
        self.assertIn("missing_artifact", receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_stale_head_refused(self):
        receipt = _rehearse(current_head=OTHER_HEAD)
        self.assertIn("stale_head_rehearsal_refused",
                      receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_blocked_plan_cannot_be_rehearsed(self):
        plan = _plan(text=_artifact(provenance=False))
        self.assertFalse(plan.ok)
        receipt = _rehearse(plan=plan,
                            text=_artifact(provenance=False))
        self.assertIn("plan_not_ok", receipt.blockers)
        self.assertIn("plan_blockers_present", receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_patch_context_mismatch_named(self):
        body = _plan().as_dict()
        body["patch_preview"] = body["patch_preview"].replace(
            '"unknown": 9', '"unknown": 7')
        receipt = _rehearse(plan=_rehash(body))
        self.assertTrue(any(
            b in receipt.blockers for b in (
                "apply_patch_context_mismatch",
                "patch_preview_mismatch")), receipt.blockers)
        self.assertFalse(receipt.ok)

    def test_idempotent_noop_rehearsal(self):
        for current in ("4", "3"):
            census = _census_full(current)
            receipt = _rehearse(plan=_plan(census=census),
                                census=census)
            self.assertTrue(receipt.ok, (current, receipt.blockers))
            self.assertEqual(receipt.action, "noop_already_pinned")
            self.assertEqual(receipt.rehearsed_ceiling, int(current))
            self.assertTrue(receipt.rollback_byte_identical)
            self.assertEqual(receipt.recount["changed_categories"],
                             [])
        # Pinned below today's residual: fresh verify honestly
        # requires the residual to shrink to the ceiling first.
        census = _census_full("3")
        receipt = _rehearse(plan=_plan(census=census), census=census)
        self.assertEqual(
            receipt.fresh_measurement["verify_status"],
            "residual_must_shrink_to_ceiling_before_verify")

    def test_shrink_from_higher_ceiling_rehearses(self):
        census = _census_full("16")
        receipt = _rehearse(plan=_plan(census=census), census=census)
        self.assertTrue(receipt.ok, receipt.blockers)
        self.assertEqual(receipt.current_ceiling, 16)
        self.assertEqual(receipt.rehearsed_ceiling, 4)
        self.assertTrue(receipt.rollback_byte_identical)

    def test_fresh_artifact_checked_against_expectations(self):
        fresh = _artifact(provenance_head=OTHER_HEAD,
                          provenance_run=RUN_ID + 1)
        receipt = _rehearse(fresh_artifact_text=fresh,
                            fresh_head=OTHER_HEAD)
        self.assertTrue(receipt.ok, receipt.blockers)
        self.assertTrue(
            receipt.fresh_measurement["fresh_artifact_checked"])
        self.assertEqual(
            receipt.fresh_measurement["fresh_measured_tools"], 4)
        # A fresh residual above the rehearsed ceiling disagrees.
        receipt = _rehearse(
            fresh_artifact_text=_artifact(
                delegated_tools=9, delegated_params=18,
                provenance_head=OTHER_HEAD,
                provenance_run=RUN_ID + 1),
            fresh_head=OTHER_HEAD)
        self.assertIn("fresh_measurement_disagrees_with_pin",
                      receipt.blockers)
        receipt = _rehearse(fresh_artifact_text=fresh,
                            fresh_head=HEAD)
        self.assertIn("fresh_artifact_provenance_mismatch",
                      receipt.blockers)

    def test_receipt_hash_binds_plan_census_artifact_outcome(self):
        base = _rehearse().as_dict()
        self.assertEqual(base["receipt_sha256"],
                         _rehearse().as_dict()["receipt_sha256"])
        self.assertEqual(len(base["receipt_sha256"]), 64)
        census = _census_full("16")
        changed = _rehearse(plan=_plan(census=census),
                            census=census).as_dict()
        self.assertNotEqual(base["receipt_sha256"],
                            changed["receipt_sha256"])
        self.assertNotEqual(base["plan_sha256"],
                            changed["plan_sha256"])
        blocked = _rehearse(current_head=OTHER_HEAD).as_dict()
        self.assertNotEqual(base["receipt_sha256"],
                            blocked["receipt_sha256"])

    def test_real_census_ceiling_still_none_or_below_baseline(self):
        ceiling = SCHEMA_HANDLER_CEILING["undeclared_delegated"]
        self.assertTrue(
            ceiling is None
            or 0 <= ceiling <= SCHEMA_DELEGATED_BASELINE_TOOLS)

    def test_cli_exit_codes_plan_json_and_no_real_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            artifact = os.path.join(tmp, "registry-measurement.txt")
            census = os.path.join(tmp, "registry_census.py")
            plan_json = os.path.join(tmp, "plan.json")
            with open(artifact, "w", encoding="utf-8") as fh:
                fh.write(_artifact())
            with open(census, "w", encoding="utf-8") as fh:
                fh.write(_census_full())
            with open(plan_json, "w", encoding="utf-8") as fh:
                json.dump(_plan().as_dict(), fh)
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
            self.assertIn("ceiling_pin_rehearsal_ok=true",
                          out.getvalue())
            self.assertIn("rollback_byte_identical=true",
                          out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    main(argv + ["--plan-json", plan_json,
                                 "--json"]), 0)
            self.assertTrue(json.loads(out.getvalue())["ok"])
            # Rehearsal never writes the census it read.
            with open(census, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), _census_full())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(
                    argv[:3] + ["--expected-head", HEAD,
                                "--current-head", OTHER_HEAD]
                    + argv[7:]), 2)
            self.assertIn("blocker=stale_head_rehearsal_refused",
                          out.getvalue())
            # There is deliberately no --apply to the real tree.
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    main(argv + ["--apply"])
            self.assertEqual(ctx.exception.code, 2)
            with open(census, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), _census_full())


if __name__ == "__main__":
    unittest.main()
