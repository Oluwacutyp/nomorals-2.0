import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "team_system_gate",
    pathlib.Path(__file__).resolve().parents[1] / "tools" / "team_system_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


class Classify(unittest.TestCase):
    def test_treadmill_chains(self):
        for s in ["Redaction residuals 111: eightyseven-word pre-frame",
                  "Witness163: chain segment domain receipt",
                  "P0 greeting81: unoctogesimal towns",
                  "Promptz188: breaker fresh families incorporated (motion-v189)",
                  "jackmudr98 avatar guards v96: breaker98 fresh cont/tail",
                  "avery youtube pilot v86: breaker incorporation",
                  "halfxai81 glassfx-v82 breaker guards",
                  "jianghu living world v82: breaker v81 incorporation"]:
            self.assertEqual(gate.classify(s), "treadmill", s)

    def test_real_progress(self):
        self.assertEqual(gate.classify(
            "fix79: wire house registry into public chat menu"), "ux")
        self.assertEqual(gate.classify(
            "Maglev downloader arsenal skill: verified Kaos599/Maglev"),
            "capability")
        self.assertEqual(gate.classify(
            "House PNG v2: galaxy-art Devon banner/menu"), "ux")
        self.assertEqual(gate.classify(
            "redeploy current main, live walk greeting"), "live")


class AuditWindow(unittest.TestCase):
    def test_treadmill_dominated_window_fails(self):
        subjects = [f"Witness{150+i}: chain" for i in range(14)] + \
                   ["House PNG v2: banner/menu"]
        r = gate.audit_window(subjects, window=15)
        self.assertFalse(r["ok"])
        self.assertGreater(r["treadmill_ratio"], 0.6)

    def test_balanced_window_passes(self):
        subjects = ["Witness163: chain", "wire registry into menu",
                    "browser connector organ", "live walk after redeploy",
                    "frontier research: agent evals"]
        r = gate.audit_window(subjects, window=5)
        self.assertTrue(r["ok"], r)

    def test_zero_real_progress_fails(self):
        r = gate.audit_window(["fix84: rig regression", "fix85: cap stacks"],
                              window=2)
        self.assertFalse(r["ok"])


class AuditLanes(unittest.TestCase):
    def test_problems(self):
        lanes = [
            {"name": "greeting82", "owner": "anu", "age_days": 0},
            {"name": "Greeting82", "owner": "merlin", "age_days": 0},
            {"name": "doors81", "owner": "anu", "blocker": "approval",
             "age_days": 5},
            {"name": "orphan", "age_days": 0},
        ]
        problems = gate.audit_lanes(lanes)
        self.assertTrue(any("duplicate" in p for p in problems))
        self.assertTrue(any("blocked" in p for p in problems))
        self.assertTrue(any("stale" in p for p in problems))
        self.assertTrue(any("without owner" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
