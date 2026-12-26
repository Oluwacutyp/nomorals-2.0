"""CI workflow config contract.

Tier: unit. CI is a THIN CALLER (census §3B.4): ``ci.yml`` holds
no job bodies and calls ``shared-ci.yml``, which owns the four
required stages (repo linter, layering contract, error scan,
offline unit suite) and the secret-scan gate; the composite
``ci-setup`` action owns TMPDIR and the pinned ruff install.
These pins follow that delegation and assert every gate where it
actually lives — plus that the caller stayed thin, so a gate
cannot silently move back into an unchecked caller body.
Lint runs under the Wave-8 ruff ratchet with a pinned ruff, the
secret scan is a real gate (Wave 8 — advisory-only before), and
no Termux/aarch64 job is faked.
"""

from __future__ import annotations

import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a CI/dev dependency
    yaml = None

_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"
SHARED = _ROOT / ".github" / "workflows" / "shared-ci.yml"
SETUP_ACTION = _ROOT / ".github" / "actions" / "ci-setup" / "action.yml"


@unittest.skipIf(yaml is None, "PyYAML not installed")
class CiConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        for path in (WORKFLOW, SHARED, SETUP_ACTION):
            self.assertTrue(path.is_file(), f"missing {path}")
        self.doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        self.shared = yaml.safe_load(SHARED.read_text(encoding="utf-8"))
        self.setup = yaml.safe_load(
            SETUP_ACTION.read_text(encoding="utf-8"))
        # The executable jobs live in the shared workflow; the
        # caller only delegates.
        self.jobs = self.shared.get("jobs", {})
        self.caller_jobs = self.doc.get("jobs", {})

    def _job_text(self, job: dict) -> str:
        return "\n".join(
            str(step.get("name", "")) + "\n" + str(step.get("run", ""))
            for step in job.get("steps", [])
        )

    def test_workflow_parses_with_required_top_level_keys(self) -> None:
        self.assertIn("name", self.doc)
        # YAML 1.1 parsers read the bare key `on:` as boolean True.
        triggers = self.doc.get("on", self.doc.get(True))
        self.assertTrue(triggers, "workflow must declare triggers")
        self.assertIn("jobs", self.doc)

    def test_python_matrix_matches_requires_python(self) -> None:
        import json

        # pyproject.toml sets requires-python >= 3.11, so the matrix must not
        # include 3.10 (pip refuses to install the package there).
        # The caller passes the versions; the shared workflow's
        # matrix consumes them via fromJSON and its input default
        # must agree, so neither side can drift alone.
        caller = self.caller_jobs.get("ci", {})
        passed = json.loads(
            caller.get("with", {}).get("python-versions", "[]"))
        self.assertEqual(sorted(passed), ["3.11", "3.12"])
        triggers = self.shared.get("on", self.shared.get(True, {}))
        default = (triggers.get("workflow_call", {})
                   .get("inputs", {}).get("python-versions", {})
                   .get("default", "[]"))
        self.assertEqual(sorted(json.loads(default)), ["3.11", "3.12"])
        ci = self.jobs.get("ci", {})
        matrix = (ci.get("strategy", {}).get("matrix", {})
                  .get("python-version", ""))
        self.assertIn("fromJSON(inputs.python-versions)", str(matrix))

    def test_required_stages_present(self) -> None:
        text = self._job_text(self.jobs.get("ci", {}))
        # (a) the repo's linter: ruff, per [tool.ruff] in pyproject.toml
        self.assertIn("ruff", text, "lint stage must use the repo's ruff config")
        # (b) the layering contract
        self.assertIn("test_layering", text)
        # (c) the error scanner over the package
        self.assertIn("error_scan", text)
        # (d) the offline unit suite, NM_RUN_INTEGRATION unset.
        # Batch A (F04): ONE canonical runner — pytest collects AND
        # executes, so plain test functions run alongside unittest
        # classes. The old pin demanded the literal "unittest
        # discover" stage, which is precisely the split-runner
        # defect F04 removed (~15k collected functions never ran).
        self.assertIn("pytest", text)
        self.assertIn("EXECUTED_VS_COLLECTED", text)
        self.assertNotIn("unittest discover", text)
        self.assertIn("NM_RUN_INTEGRATION", text)

    def test_collection_gate_pipefail_before_tee(self) -> None:
        # The collection gate records the file list via
        # `pytest --collect-only | tee`. Without pipefail the
        # pipeline exit code is tee's, so a broken test import
        # would pass the gate green with a partial file list and
        # the suite would silently run a subset. Pin the explicit
        # `set -o pipefail` ahead of the tee pipeline.
        ci = self.jobs.get("ci", {})
        gate_steps = [
            step for step in ci.get("steps", [])
            if "collection gate" in str(step.get("name", "")).lower()
        ]
        self.assertEqual(len(gate_steps), 1)
        run = str(gate_steps[0].get("run", ""))
        self.assertIn("| tee /tmp/collect_all.txt", run)
        self.assertIn("set -o pipefail", run)
        self.assertLess(
            run.index("set -o pipefail"),
            run.index("| tee /tmp/collect_all.txt"),
            "pipefail must be set before the collect | tee pipeline",
        )

    def test_secret_scan_is_a_real_gate(self) -> None:
        # Wave 8 reversed the pre-Wave-8 contract: the scan was advisory
        # by design (continue-on-error + explicit exit 0) and could never
        # block a push. It is a gate now: no continue-on-error anywhere
        # on the job, no advisory exit 0, and it runs the repo's one
        # gate module over the shared pattern battery.
        scan = self.jobs.get("secret-scan", {})
        self.assertTrue(scan, "expected a secret-scan job")
        self.assertNotEqual(
            scan.get("continue-on-error"), True,
            "secret-scan is a gate (Wave 8): continue-on-error would "
            "make it advisory again",
        )
        self.assertIn("gate", scan.get("name", "").lower())
        text = self._job_text(scan)
        self.assertIn("nomorals.tools.secret_scan", text)
        self.assertNotIn("exit 0", text)

    def test_lint_runs_under_the_ratchet_with_a_pinned_ruff(self) -> None:
        # Wave 8: the raw advisory `ruff check` step is replaced by the
        # ratchet gate, and the install step pins the ruff version the
        # ratchet was measured with (counts are not comparable across
        # ruff releases).
        ci = self.jobs.get("ci", {})
        text = self._job_text(ci)
        self.assertIn("nomorals.tools.ruff_ratchet", text)
        # The pinned install lives in the ci-setup composite
        # action; the ci job must actually invoke it with
        # dev-deps on, or the pin is decoration.
        setup_text = self._job_text(
            {"steps": self.setup.get("runs", {}).get("steps", [])})
        self.assertIn("ruff==", setup_text.replace('"', ""))
        setup_steps = [step for step in ci.get("steps", [])
                       if "ci-setup" in str(step.get("uses", ""))]
        self.assertTrue(setup_steps, "ci job must use ci-setup")
        self.assertEqual(
            str(setup_steps[0].get("with", {}).get("dev-deps")),
            "true")
        for step in ci.get("steps", []):
            self.assertNotEqual(
                step.get("continue-on-error"), True,
                f"step {step.get('name')!r} must not be advisory: the "
                "Wave-8 gates block",
            )

    def test_no_faked_termux_or_aarch64_job(self) -> None:
        for name in list(self.jobs) + list(self.caller_jobs):
            lowered = name.lower()
            self.assertNotIn("termux", lowered)
            self.assertNotIn("aarch64", lowered)
            self.assertNotIn("arm64", lowered)

    def test_tmpdir_set_for_offline_suite(self) -> None:
        # TMPDIR is exported by the ci-setup action via
        # $GITHUB_ENV (the runner context is unavailable in
        # job-level env), and the ci job must run that action
        # before the suite.
        setup_text = self._job_text(
            {"steps": self.setup.get("runs", {}).get("steps", [])})
        self.assertIn("TMPDIR", setup_text)
        self.assertIn("runner.temp", setup_text)
        ci = self.jobs.get("ci", {})
        uses = [str(step.get("uses", ""))
                for step in ci.get("steps", [])]
        self.assertTrue(
            any("ci-setup" in u for u in uses),
            "ci job must run ci-setup so TMPDIR is set")

    def test_caller_is_thin_and_delegates_to_shared(self) -> None:
        # The thin-caller contract: ci.yml's ci job is a uses:
        # delegation with no runs-on/steps of its own, so the
        # gates asserted above are the ones that actually run.
        caller = self.caller_jobs.get("ci", {})
        self.assertEqual(
            caller.get("uses"), "./.github/workflows/shared-ci.yml")
        self.assertNotIn("steps", caller)
        self.assertNotIn("runs-on", caller)


if __name__ == "__main__":
    unittest.main()
