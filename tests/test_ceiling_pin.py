"""Ceiling-pin gate: no pin without its exact-head artifact.

PR #87 leaves the undeclared_delegated ceiling at None pending the
exact-head measurement artifact. These tests prove the gate that
pin must pass refuses every shortcut — above the measured residual,
above the baseline, wrong/stale head, queued or red run, tampered
or malformed artifact — by named blocker, and only passes a pin at
or below a residual measured by a successful run on the expected
head.
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin import (
    CeilingPinError,
    exact_pin_candidate,
    main,
    parse_measurement_artifact,
    render_receipt,
    validate_ceiling_pin,
)
from tests.registry_census import (
    SCHEMA_DELEGATED_BASELINE_PARAMS,
    SCHEMA_DELEGATED_BASELINE_TOOLS,
    SCHEMA_HANDLER_CEILING,
    TOOL_CENSUS,
)

HEAD = "7fc0e62d38d1a594d118759373768cf11e8402f6"
OTHER_HEAD = "0" * 40


def _artifact(delegated_tools=4, delegated_params=9, *,
              tools=TOOL_CENSUS, provenance_head=None,
              provenance_run=None, findings=None):
    categories = {
        "rejected": 0, "variadic_schema": 0,
        "undeclared_accepted": 0, "undeclared_consumed": 0,
        "undeclared_delegated": delegated_tools,
        "swallowed_unconsumed": 0, "required_mismatch": 0,
        "unreachable_required": 0,
    }
    params = dict(categories)
    params["undeclared_delegated"] = delegated_params
    if findings is None:
        findings = []
        for i in range(delegated_params):
            tool = f"tool_{i % delegated_tools}" if delegated_tools \
                else "tool_0"
            findings.append(
                f"{tool}:undeclared_delegated:param_{i}")
    lines = [
        "REGISTRY MEASUREMENT KNOWNS",
        f"tools={tools} expected={tools}",
    ]
    if provenance_head:
        lines.append(f"measurement_head_sha={provenance_head}")
    if provenance_run:
        lines.append(f"measurement_run_id={provenance_run}")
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


def _run(**overrides):
    run = {"id": 51903068762, "head_sha": HEAD,
           "status": "completed", "conclusion": "success"}
    run.update(overrides)
    return run


def _validate(proposed, text=None, **kwargs):
    kwargs.setdefault("expected_head", HEAD)
    kwargs.setdefault("run", _run())
    kwargs.setdefault("baseline", SCHEMA_DELEGATED_BASELINE_TOOLS)
    kwargs.setdefault("expected_tools", TOOL_CENSUS)
    return validate_ceiling_pin(
        proposed, _artifact() if text is None else text, **kwargs)


class CeilingPinTests(unittest.TestCase):
    def test_exact_and_below_measured_pin_pass_with_receipt(self):
        for proposed in (4, 3, 0):
            receipt = _validate(proposed)
            self.assertTrue(receipt.ok, receipt.blockers)
            self.assertEqual(receipt.measured_tools, 4)
            self.assertEqual(receipt.measured_params, 9)
            body = receipt.as_dict()
            self.assertEqual(len(body["receipt_sha256"]), 64)
            self.assertEqual(len(body["artifact_sha256"]), 64)
            self.assertIn("ceiling_pin_ok=true",
                          render_receipt(receipt))
        # Receipt digest is deterministic for identical inputs.
        self.assertEqual(_validate(4).as_dict()["receipt_sha256"],
                         _validate(4).as_dict()["receipt_sha256"])

    def test_pin_above_measured_refused(self):
        receipt = _validate(5)
        self.assertFalse(receipt.ok)
        self.assertIn("pin_above_measured", receipt.blockers)

    def test_pin_and_measured_above_baseline_refused(self):
        # A residual above the 16-tool baseline is a regression,
        # not a pin candidate, even pinning below it.
        text = _artifact(delegated_tools=20, delegated_params=40)
        receipt = _validate(16, text)
        self.assertIn("measured_above_baseline", receipt.blockers)
        receipt = _validate(17, text)
        self.assertIn("pin_above_baseline", receipt.blockers)

    def test_wrong_head_and_missing_run_binding_refused(self):
        receipt = _validate(4, run=_run(head_sha=OTHER_HEAD))
        self.assertIn("wrong_head_artifact", receipt.blockers)
        receipt = _validate(4, run=None)
        self.assertIn("missing_run_binding", receipt.blockers)

    def test_queued_and_red_runs_refused(self):
        receipt = _validate(
            4, run=_run(status="queued", conclusion=None))
        self.assertIn("run_not_completed:queued", receipt.blockers)
        receipt = _validate(4, run=_run(conclusion="failure"))
        self.assertIn("run_not_successful:failure", receipt.blockers)

    def test_stale_provenance_refused(self):
        text = _artifact(provenance_head=OTHER_HEAD,
                         provenance_run=51903068762)
        receipt = _validate(4, text)
        self.assertIn("stale_artifact_provenance_head",
                      receipt.blockers)
        self.assertIn("artifact_run_head_mismatch", receipt.blockers)
        text = _artifact(provenance_head=HEAD, provenance_run=123)
        receipt = _validate(4, text)
        self.assertIn("artifact_run_id_mismatch", receipt.blockers)
        text = _artifact(provenance_head=HEAD,
                         provenance_run=51903068762)
        self.assertTrue(_validate(4, text).ok)

    def test_malformed_and_tampered_artifacts_refused(self):
        with self.assertRaises(CeilingPinError) as ctx:
            parse_measurement_artifact("")
        self.assertIn("empty_artifact", ctx.exception.blockers)
        receipt = _validate(4, "tools=1 expected=1\n")
        self.assertTrue(any(b.startswith("missing_artifact_key:")
                            for b in receipt.blockers))
        # Count line edited down, findings still tell the truth.
        tampered = _artifact().replace(
            "'undeclared_delegated': 4", "'undeclared_delegated': 1", 1)
        receipt = _validate(1, tampered)
        self.assertTrue(any(
            b.startswith("artifact_findings_mismatch:")
            for b in receipt.blockers), receipt.blockers)
        # A second appended measurement block is ambiguous.
        receipt = _validate(4, _artifact() + _artifact())
        self.assertTrue(any(b.startswith("duplicate_artifact_key:")
                            for b in receipt.blockers))
        receipt = _validate(
            4, _artifact().replace("schema_handler_status=",
                                   "schema_handler_status=not-a-dict #"))
        self.assertTrue(any(
            b.startswith("malformed_artifact_value:")
            for b in receipt.blockers))

    def test_census_mismatch_and_bad_pins_refused(self):
        receipt = _validate(4, _artifact(tools=TOOL_CENSUS - 1))
        self.assertIn("census_mismatch", receipt.blockers)
        for proposed, blocker in ((None, "pin_missing"),
                                  (True, "pin_not_a_count"),
                                  (-1, "pin_not_a_count"),
                                  ("4", "pin_not_a_count")):
            self.assertIn(blocker, _validate(proposed).blockers)
        receipt = _validate(4, None, )
        self.assertTrue(receipt.ok)  # default artifact supplied
        receipt = validate_ceiling_pin(
            4, None, expected_head=HEAD, run=_run())
        self.assertIn("missing_artifact", receipt.blockers)

    def test_pin_never_raises_current_ceiling(self):
        receipt = _validate(4, current_ceiling=3)
        self.assertIn("pin_raises_current_ceiling", receipt.blockers)
        self.assertTrue(_validate(3, current_ceiling=3).ok)
        self.assertTrue(_validate(2, current_ceiling=3).ok)

    def test_exact_candidate_reads_measured_residual(self):
        receipt = exact_pin_candidate(
            _artifact(), expected_head=HEAD, run=_run(),
            baseline=SCHEMA_DELEGATED_BASELINE_TOOLS,
            expected_tools=TOOL_CENSUS)
        self.assertTrue(receipt.ok, receipt.blockers)
        self.assertEqual(receipt.proposed, 4)
        # No artifact, no candidate: the pin stays owed, by name.
        receipt = exact_pin_candidate(
            None, expected_head=HEAD, run=_run(status="queued",
                                               conclusion=None))
        self.assertFalse(receipt.ok)
        self.assertIn("missing_artifact", receipt.blockers)
        self.assertIn("pin_missing", receipt.blockers)

    def test_ceiling_stays_none_or_below_baseline(self):
        # The census itself: unpinned (None) until the artifact
        # lands, and any future pin at/below the baseline.
        ceiling = SCHEMA_HANDLER_CEILING["undeclared_delegated"]
        self.assertTrue(
            ceiling is None
            or 0 <= ceiling <= SCHEMA_DELEGATED_BASELINE_TOOLS)
        self.assertEqual(SCHEMA_DELEGATED_BASELINE_TOOLS, 16)
        self.assertEqual(SCHEMA_DELEGATED_BASELINE_PARAMS, 171)

    def test_cli_ok_and_refusal_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "registry-measurement.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_artifact())
            argv = [path, "--expected-head", HEAD,
                    "--run-id", "51903068762", "--run-head", HEAD,
                    "--run-status", "completed",
                    "--run-conclusion", "success",
                    "--baseline", "16",
                    "--expected-tools", str(TOOL_CENSUS)]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(argv), 0)
            self.assertIn("proposed=4", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    main(argv + ["--proposed", "9"]), 2)
            self.assertIn("blocker=pin_above_measured",
                          out.getvalue())


if __name__ == "__main__":
    unittest.main()
