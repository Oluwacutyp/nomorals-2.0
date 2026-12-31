import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "team_system_gate",
    pathlib.Path(__file__).resolve().parents[1] / "tools" / "team_system_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def real(subject, path="app.py"):
    return {"subject": subject, "evidence": "proof: tests pass, walk ok",
            "files": [{"path": path, "additions": 40, "deletions": 5},
                      {"path": "tests/test_x.py", "additions": 20,
                       "deletions": 0}]}


class Classify(unittest.TestCase):
    def test_treadmill_chains(self):
        for s in ["Redaction residuals 111: eightyseven-word pre-frame",
                  "Witness163: chain segment domain receipt",
                  "P0 greeting81: unoctogesimal towns",
                  "Promptz188: breaker fresh families incorporated (motion-v189)",
                  "jackmudr98 avatar guards v96: breaker98 fresh cont/tail",
                  "halfxai81 glassfx-v82 breaker guards"]:
            self.assertEqual(gate.classify(s), "treadmill", s)


class AuditWindowV3(unittest.TestCase):
    def test_old_06_window_now_fails(self):
        # 5/10 treadmill passed v2 (<=0.6); v3 threshold is 0.34.
        subjects = [f"Witness{150+i}: chain" for i in range(5)] + \
                   ["wire registry into menu", "browser connector organ",
                    "live walk after redeploy", "composer ux fix",
                    "settings account system"]
        r = gate.audit_window(subjects, window=10)
        self.assertFalse(r["ok"], r)
        self.assertTrue(any("0.34" in f for f in r["failures"]), r)

    def test_balanced_window_passes(self):
        subjects = ["Witness163: chain", "wire registry into menu",
                    "browser connector organ", "live walk after redeploy",
                    "composer ux redesign", "settings account system"]
        r = gate.audit_window(subjects, window=6)
        self.assertTrue(r["ok"], r)

    def test_single_real_bucket_fails_big_window(self):
        subjects = ["browser connector organ"] * 6 + \
                   ["fix84: rig regression"] * 6
        r = gate.audit_window(subjects, window=12)
        self.assertFalse(r["ok"], r)
        self.assertTrue(any("distinct" in f for f in r["failures"]), r)

    def test_research_is_not_real_progress(self):
        r = gate.audit_window(["frontier research: patterns"] * 4, window=4)
        self.assertFalse(r["ok"], r)
        self.assertEqual(r["real_progress"], 0)


class EvidenceAudit(unittest.TestCase):
    def test_renamed_lexicon_slice_caught_by_diff(self):
        commits = [real("capability: wire browser connector organ"),
                   real("ux: composer menu redesign"),
                   {"subject": "capability: universal guard organ",
                    "evidence": "proof claimed",
                    "files": [{"path": "motion.py", "additions": 900,
                               "deletions": 10},
                              {"path": "tests/test_motion.py",
                               "additions": 5, "deletions": 0}]}]
        r = gate.audit_commits(commits)
        self.assertFalse(r["ok"], r)
        self.assertEqual(r["verdicts"][2]["kind"], "treadmill")
        self.assertTrue(any("renamed treadmill" in f
                            for f in r["failures"]), r)

    def test_capability_without_evidence_downgraded(self):
        commits = [{"subject": "capability: browser connector organ",
                    "files": [{"path": "app.py", "additions": 10,
                               "deletions": 0}]}]
        r = gate.audit_commits(commits)
        self.assertEqual(r["verdicts"][0]["kind"], "other")
        self.assertFalse(r["ok"], r)

    def test_shape_shrink_counts_capability(self):
        commits = [real("ux: composer menu redesign"),
                   real("live walk after redeploy"),
                   {"subject": "promptz189 shape engine",
                    "evidence": "proof: lists shrunk, rerun 0 fails",
                    "files": [{"path": "motion.py", "additions": 30,
                               "deletions": 4000},
                              {"path": "tests/test_motion.py",
                               "additions": 20, "deletions": 0}]}]
        r = gate.audit_commits(commits)
        self.assertEqual(r["verdicts"][2]["kind"], "capability", r)
        self.assertTrue(r["ok"], r)

    def test_list_shrink_must_be_negative(self):
        self.assertTrue(gate.audit_list_shrink(3110377, 2700000)["ok"])
        self.assertFalse(gate.audit_list_shrink(100, 100)["ok"])
        self.assertFalse(gate.audit_list_shrink(100, 101)["ok"])


class RegistryOwners(unittest.TestCase):
    def registry(self):
        return {"lanes": [{"name": "promptz190+", "owner": "anu-muse",
                           "kind": "treadmill", "frozen": True,
                           "status": "frozen", "next": "convert slot"}],
                "plan": [{"id": i, "owner": o, "next": "do it",
                          "status": "active"} for i, o in enumerate(
                    ["anu-muse", "merlin", "striker", "striker",
                     "anu-muse", "merlin", "vrede"], start=1)]}

    def test_named_owners_verified(self):
        r = gate.audit_registry(self.registry())
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["plan_owners"],
                         ["anu-muse", "merlin", "striker", "vrede"])

    def test_unknown_or_missing_owner_fails(self):
        reg = self.registry()
        reg["plan"][3]["owner"] = "somebody"
        del reg["plan"][6]
        r = gate.audit_registry(reg)
        self.assertFalse(r["ok"], r)
        self.assertTrue(any("known named owner" in p
                            for p in r["problems"]), r)
        self.assertTrue(any("plan item 7 missing" in p
                            for p in r["problems"]), r)

    def test_frozen_active_without_closes_gap_fails(self):
        reg = self.registry()
        reg["lanes"][0]["status"] = "active"
        r = gate.audit_registry(reg)
        self.assertFalse(r["ok"], r)


if __name__ == "__main__":
    unittest.main()
