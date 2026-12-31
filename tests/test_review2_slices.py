import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = load("team_system_gate", "tools/team_system_gate.py")


class Freeze(unittest.TestCase):
    def test_frozen_active_without_gap_fails(self):
        lanes = [{"name": "witness164+", "owner": "anu-muse",
                  "kind": "treadmill", "frozen": True, "status": "active"}]
        self.assertTrue(any("frozen" in p for p in gate.audit_lanes(lanes)))

    def test_frozen_with_closes_gap_ok(self):
        lanes = [{"name": "witness164+", "owner": "anu-muse",
                  "kind": "treadmill", "frozen": True, "status": "active",
                  "closes_gap": "MT5 bundle intake proof"}]
        self.assertEqual(gate.audit_lanes(lanes), [])

    def test_registry_passes(self):
        lanes = json.loads((ROOT / "team_lanes.json").read_text())["lanes"]
        self.assertEqual(gate.audit_lanes(lanes), [])


try:
    walk_mod = load("devon_live_walk", "scripts/devon_live_walk.py")
except FileNotFoundError:
    walk_mod = None


@unittest.skipIf(walk_mod is None, "live walk not in this repo")
class LiveWalk(unittest.TestCase):
    def test_unconfigured_blocked(self):
        r = walk_mod.walk("")
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertFalse(r["live"])

    def test_billing_blocked_not_live(self):
        def fetch(url):
            return {"url": url, "status": 402, "seconds": 0.1,
                    "body": "billing_blocked"}
        r = walk_mod.walk("https://example.invalid", fetcher=fetch)
        self.assertFalse(r["live"])
        self.assertIn("not_billing_blocked", r["missing"])

    def test_healthy_live(self):
        def fetch(url):
            body = "ok" if url.endswith("/health") else "chat composer"
            return {"url": url, "status": 200, "seconds": 0.5, "body": body}
        r = walk_mod.walk("https://example.invalid", fetcher=fetch)
        self.assertTrue(r["live"], r)


try:
    ready_mod = load("forecast_readiness", "scripts/forecast_readiness.py")
except FileNotFoundError:
    ready_mod = None


@unittest.skipIf(ready_mod is None, "readiness not in this repo")
class Readiness(unittest.TestCase):
    def test_nothing_blocked(self):
        r = ready_mod.readiness()
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertFalse(r["live_allowed"])
        self.assertEqual(len(r["missing"]), 3)

    def test_all_present_ready(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d)
            (p / "bundle").mkdir()
            (p / "bundle" / "model.bin").write_bytes(b"x")
            (p / "blocks.json").write_text("{}")
            (p / "causal.txt").write_text("causal PASS")
            r = ready_mod.readiness(str(p / "bundle"), str(p / "blocks.json"),
                                    str(p / "causal.txt"))
            self.assertTrue(r["live_allowed"], r)


if __name__ == "__main__":
    unittest.main()
