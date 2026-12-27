"""OCR/capability slice5: CI gate over committed capability baseline.

Probe sites produce the current verdict map by solving, evidence is
re-checked against the tree, and the committed baseline ratchets
tighten-only: regression, tamper, missing and corrupt all refuse by
name, never empty-clean.  Propose writes nothing.
"""
import copy
import json
import pathlib
import tempfile
import unittest

from nomorals.agents.capability_gate import (
    PROBE_SITES, check_gate, current_verdict_map, main,
    propose_gate_update)
from nomorals.agents.capability_ledger import (
    load_baseline, make_baseline, save_baseline)

REPO = pathlib.Path(__file__).resolve().parent.parent
BASELINE = REPO / "docs" / "capability-ledger-baseline.json"
EXPECTED = {
    "ocr-review-plan": "compose_from_existing",
    "ocr-repo-changeset": "compose_from_existing",
    "capability-solve": "compose_from_existing",
    "capability-ledger-baseline": "compose_from_existing",
    "review-live-github-fetch": "compose_from_existing",
    "review-keyless-public-fetch": "compose_from_existing",
    "credentialed-external-review": "honest_blocker",
}


class CurrentMapTests(unittest.TestCase):
    def test_probe_sites_produce_expected_map(self):
        out = current_verdict_map(root=REPO)
        self.assertEqual(out["verdict"], "current_map")
        self.assertEqual(out["entries"], EXPECTED)
        self.assertEqual(out["sites"], len(PROBE_SITES))

    def test_vanished_evidence_demotes_to_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = current_verdict_map(root=tmp)
        self.assertEqual(
            out["entries"]["ocr-review-plan"], "build_new_organ")
        self.assertEqual(
            out["entries"]["capability-solve"], "build_new_organ")

    def test_empty_sites_never_clean(self):
        out = current_verdict_map(sites=[], root=REPO)
        self.assertEqual(out["verdict"], "no_sites")

    def test_duplicate_site_id_refused(self):
        sites = [dict(PROBE_SITES[0]), dict(PROBE_SITES[0])]
        out = current_verdict_map(sites=sites, root=REPO)
        self.assertEqual(out["verdict"], "bad_input")
        self.assertEqual(out["field"], "sites")

    def test_garbage_site_named_no_echo(self):
        site = copy.deepcopy(PROBE_SITES[0])
        site["needs"] = ["review.plan", "review.plan"]
        out = current_verdict_map(sites=[site], root=REPO)
        self.assertEqual(out["verdict"], "bad_input")
        self.assertIn("ocr-review-plan", out["field"])


class GateTests(unittest.TestCase):
    def test_committed_baseline_loads_and_gate_ok(self):
        loaded = load_baseline(BASELINE)
        self.assertEqual(loaded["verdict"], "baseline_loaded")
        self.assertEqual(loaded["baseline"]["entries"], EXPECTED)
        out = check_gate(root=REPO)
        self.assertEqual(out["verdict"], "ledger_ok")
        self.assertEqual(out["current"], EXPECTED)

    def test_regression_against_baseline_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = check_gate(baseline_path=BASELINE, root=tmp)
        self.assertEqual(out["verdict"], "ledger_regression")
        regressed = {r["identity"] for r in out["regressions"]}
        self.assertIn("ocr-review-plan", regressed)

    def test_missing_baseline_never_clean(self):
        out = check_gate(
            baseline_path="docs/no-such-baseline.json", root=REPO)
        self.assertEqual(out["verdict"], "baseline_missing")

    def test_tampered_baseline_digest_refused(self):
        doc = json.loads(BASELINE.read_text(encoding="utf-8"))
        doc["entries"]["review-live-github-fetch"] = (
            "build_new_organ")
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            path.write_text(json.dumps(doc), encoding="utf-8")
            out = check_gate(baseline_path=path, root=REPO)
        self.assertEqual(out["verdict"],
                         "baseline_digest_mismatch")

    def test_corrupt_baseline_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            path.write_text("{not json", encoding="utf-8")
            out = check_gate(baseline_path=path, root=REPO)
        self.assertEqual(out["verdict"], "baseline_corrupt")


class ProposeTests(unittest.TestCase):
    def test_propose_unchanged_writes_nothing(self):
        before = BASELINE.read_bytes()
        out = propose_gate_update(root=REPO)
        self.assertEqual(out["verdict"], "baseline_unchanged")
        self.assertIsNone(out["written"])
        self.assertEqual(BASELINE.read_bytes(), before)

    def test_propose_regression_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = propose_gate_update(
                baseline_path=BASELINE, root=tmp)
        self.assertEqual(out["verdict"], "ledger_regression")
        self.assertIsNone(out["proposed"])
        self.assertIsNone(out["written"])

    def test_propose_improvement_tightens(self):
        entries = dict(EXPECTED)
        entries["ocr-review-plan"] = "build_new_organ"
        doc = make_baseline(entries, head_sha="a" * 40,
                            source="slice5-test")
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            self.assertEqual(save_baseline(path, doc)["verdict"],
                             "baseline_saved")
            out = propose_gate_update(
                baseline_path=path, root=REPO, head_sha="b" * 40)
            self.assertEqual(
                load_baseline(path)["baseline"]["entries"],
                entries)
        self.assertEqual(out["verdict"], "baseline_update_ready")
        self.assertEqual(out["improvements"], ["ocr-review-plan"])
        self.assertIsNone(out["written"])


class CliTests(unittest.TestCase):
    def test_cli_check_ok_and_garbage_refused(self):
        self.assertEqual(main(["check"]), 0)
        self.assertEqual(main(["current"]), 0)
        self.assertEqual(main(["propose"]), 0)
        self.assertEqual(main([]), 2)
        self.assertEqual(main(["check", "extra"]), 2)
        self.assertEqual(main(["bogus"]), 2)


if __name__ == "__main__":
    unittest.main()
