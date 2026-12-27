"""OCR/capability slice4: capability-ledger baseline persistence.

A persisted baseline document with provenance + digest, a
tighten-only update that cannot launder a regression, and an
atomic library file door; merge_gate check/propose stay read-only.
"""
import json
import pathlib
import tempfile
import unittest

from nomorals.agents.capability_ledger import (
    check_baseline, load_baseline, make_baseline,
    propose_baseline_update, save_baseline, update_baseline_file,
    validate_baseline)
from nomorals.tools.merge_gate import MERGE_GATE_ACTIONS, merge_gate

HEAD = "a" * 40
NEXT = "b" * 40
ENTRIES = {"voice_room": "compose_from_existing",
           "mixer": "build_new_organ"}


def baseline(**over):
    doc = make_baseline(dict(ENTRIES), head_sha=HEAD,
                        source="slice4-test")
    doc.update(over)
    return doc


class BaselineDocumentTests(unittest.TestCase):
    def test_make_validate_roundtrip_digest_stable(self):
        doc = baseline()
        self.assertEqual(doc["schema"], "capability-ledger/1")
        self.assertEqual(validate_baseline(doc), doc)
        again = make_baseline(
            dict(reversed(list(ENTRIES.items()))), head_sha=HEAD,
            source="slice4-test")
        self.assertEqual(again["digest"], doc["digest"])

    def test_tampered_entries_fail_digest_by_name(self):
        doc = baseline()
        doc["entries"] = {"voice_room": "honest_blocker",
                          "mixer": "build_new_organ"}
        out = validate_baseline(doc)
        self.assertEqual(out["verdict"],
                         "baseline_digest_mismatch")
        self.assertEqual(
            check_baseline(doc, dict(ENTRIES))["verdict"],
            "baseline_digest_mismatch")

    def test_garbage_refused_by_field_never_echoed(self):
        secret = "sk-live-1234567890"
        for doc, field in (
                (baseline(schema="nope"), "schema"),
                (baseline(extra=1), "baseline"),
                (make_baseline({"x": secret}), "entries.x"),
                (make_baseline({"bad identity!": "build_new_organ"}),
                 "entries"),
                (make_baseline(dict(ENTRIES), head_sha="ZZZ"),
                 "head_sha")):
            out = doc if doc.get("verdict") == "bad_input" \
                else validate_baseline(doc)
            self.assertEqual(out["verdict"], "bad_input")
            self.assertEqual(out["field"], field)
            self.assertNotIn(secret, json.dumps(out))

    def test_empty_baseline_never_clean(self):
        self.assertEqual(make_baseline({})["verdict"], "no_sites")
        self.assertEqual(
            validate_baseline(baseline(entries={}))["verdict"],
            "no_sites")

    def test_check_ratchet_regression_and_ok(self):
        ok = check_baseline(baseline(), dict(ENTRIES))
        self.assertEqual(ok["verdict"], "ledger_ok")
        self.assertEqual(ok["baseline_head_sha"], HEAD)
        bad = check_baseline(
            baseline(), {"voice_room": "honest_blocker",
                         "mixer": "build_new_organ"})
        self.assertEqual(bad["verdict"], "ledger_regression")
        self.assertEqual(bad["regressions"][0]["identity"],
                         "voice_room")


class ProposeUpdateTests(unittest.TestCase):
    def test_improvement_new_and_missing_retained(self):
        out = propose_baseline_update(
            baseline(),
            {"mixer": "compose_from_existing",
             "presence": "build_new_organ"},
            head_sha=NEXT)
        self.assertEqual(out["verdict"], "baseline_update_ready")
        self.assertEqual(out["improvements"], ["mixer"])
        self.assertEqual(out["added"], ["presence"])
        self.assertEqual(out["retained_missing"], ["voice_room"])
        proposed = out["proposed"]
        self.assertEqual(proposed["head_sha"], NEXT)
        self.assertEqual(
            proposed["entries"]["voice_room"],
            "compose_from_existing")
        self.assertEqual(validate_baseline(proposed), proposed)

    def test_regression_update_refused_no_proposal(self):
        out = propose_baseline_update(
            baseline(), {"voice_room": "honest_blocker",
                         "mixer": "compose_from_existing"})
        self.assertEqual(out["verdict"], "ledger_regression")
        self.assertIsNone(out["proposed"])
        self.assertEqual(out["regressions"][0]["from"],
                         "compose_from_existing")

    def test_unchanged_named(self):
        out = propose_baseline_update(baseline(), dict(ENTRIES))
        self.assertEqual(out["verdict"], "baseline_unchanged")
        self.assertEqual(out["proposed"]["digest"],
                         baseline()["digest"])


class BaselineFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "ledger.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_roundtrip_no_tmp_left(self):
        saved = save_baseline(self.path, baseline())
        self.assertEqual(saved["verdict"], "baseline_saved")
        self.assertEqual(
            [p.name for p in self.path.parent.iterdir()],
            ["ledger.json"])
        loaded = load_baseline(self.path)
        self.assertEqual(loaded["verdict"], "baseline_loaded")
        self.assertEqual(loaded["baseline"], baseline())

    def test_missing_corrupt_tampered_named_never_clean(self):
        self.assertEqual(load_baseline(self.path)["verdict"],
                         "baseline_missing")
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_baseline(self.path)["verdict"],
                         "baseline_corrupt")
        doc = baseline()
        doc["entries"]["mixer"] = "honest_blocker"
        self.path.write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(load_baseline(self.path)["verdict"],
                         "baseline_digest_mismatch")

    def test_update_file_tightens_and_persists(self):
        save_baseline(self.path, baseline())
        out = update_baseline_file(
            self.path,
            {"voice_room": "compose_from_existing",
             "mixer": "compose_from_existing"},
            head_sha=NEXT)
        self.assertEqual(out["verdict"], "baseline_updated")
        loaded = load_baseline(self.path)["baseline"]
        self.assertEqual(loaded["entries"]["mixer"],
                         "compose_from_existing")
        self.assertEqual(loaded["head_sha"], NEXT)

    def test_update_file_regression_leaves_bytes_untouched(self):
        save_baseline(self.path, baseline())
        before = self.path.read_bytes()
        out = update_baseline_file(
            self.path, {"voice_room": "honest_blocker",
                        "mixer": "build_new_organ"})
        self.assertEqual(out["verdict"], "ledger_regression")
        self.assertEqual(self.path.read_bytes(), before)

    def test_update_missing_refuses_and_creates_nothing(self):
        out = update_baseline_file(self.path, dict(ENTRIES))
        self.assertEqual(out["verdict"], "baseline_missing")
        self.assertFalse(self.path.exists())


class MergeGateBaselineTests(unittest.TestCase):
    def test_actions_and_status(self):
        for action in ("capability_baseline_check",
                       "capability_baseline_propose"):
            self.assertIn(action, MERGE_GATE_ACTIONS)
        status = merge_gate(action="status")
        self.assertIn("capability_ledger", status["organs"])
        self.assertFalse(status["writes"])

    def test_check_and_propose_read_only(self):
        doc = json.dumps(baseline())
        ok = merge_gate(action="capability_baseline_check",
                        baseline=doc,
                        current=json.dumps(ENTRIES))
        self.assertTrue(ok["ok"])
        self.assertIsNone(ok["written"])
        regressed = merge_gate(
            action="capability_baseline_propose", baseline=doc,
            current=json.dumps({"voice_room": "honest_blocker",
                                "mixer": "build_new_organ"}))
        self.assertFalse(regressed["ok"])
        self.assertIsNone(regressed["result"]["proposed"])
        self.assertIsNone(regressed["written"])

    def test_garbage_baseline_field_named_not_echoed(self):
        secret = "sk-live-1234567890"
        out = merge_gate(action="capability_baseline_check",
                         baseline="{bad json " + secret,
                         current=json.dumps(ENTRIES))
        self.assertFalse(out["ok"])
        self.assertEqual(out["field"], "baseline")
        self.assertNotIn(secret, json.dumps(out))


if __name__ == "__main__":
    unittest.main()
