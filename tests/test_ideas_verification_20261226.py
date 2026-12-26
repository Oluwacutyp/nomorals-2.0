"""Four-Ideas verification slices (2026-12-26): dated platform
deadlines in tech radar + plain-words legacy-scheduler verdict.
WA NativeFlow and composition verdicts are covered by existing
suites (test_wave68/76, mesh) — verified, not duplicated here."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nomorals.scheduler.migration import legacy_machine_verdict
from nomorals.tech_radar.deadlines import platform_deadlines
from nomorals.tech_radar.query import tech_radar_query

DEC26 = datetime(2026, 12, 26, tzinfo=timezone.utc).timestamp()


class DeadlineTests(unittest.TestCase):
    def test_wa_and_graph_deadlines_due_soon(self):
        rows = platform_deadlines(now=DEC26)
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(
            by_id["wa-field-switch-2026-12-31"]["state"],
            "due_soon")
        self.assertEqual(
            by_id["graph-v21-shutdown-2027-01-21"]["state"],
            "due_soon")
        self.assertEqual(rows[0]["date"], "2026-12-31")

    def test_handled_remembered_not_nagged(self):
        rows = platform_deadlines(
            now=DEC26, handled=["wa-field-switch-2026-12-31"])
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(
            by_id["wa-field-switch-2026-12-31"]["state"],
            "handled")

    def test_absent_route_never_handled(self):
        rows = platform_deadlines(now=DEC26, routes_present=[])
        self.assertTrue(all(r["state"] == "route_absent"
                            for r in rows))

    def test_overdue_and_garbage(self):
        rows = platform_deadlines(now=DEC26 + 90 * 86400)
        self.assertTrue(all(r["state"] == "overdue" for r in rows))
        with self.assertRaises(TypeError):
            platform_deadlines(now=DEC26, handled="wa-x")
        with self.assertRaises(TypeError):
            platform_deadlines(now="soon")

    def test_query_action_scoped(self):
        with tempfile.TemporaryDirectory() as td:
            denied = tech_radar_query("deadlines", root=td)
            self.assertFalse(denied["ok"])
            ok = tech_radar_query(
                "deadlines", root=td, tenant_id="t1",
                owner_id="o1")
            self.assertTrue(ok["ok"], ok)
            self.assertEqual(ok["total"], 3)
            self.assertIn("2026-12-31", ok["reply"])


class LegacyVerdictTests(unittest.TestCase):
    def test_missing_home_unknown_never_empty(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "nope"
            verdict = legacy_machine_verdict(home)
            self.assertFalse(verdict["empty"])
            self.assertIn(verdict["state"],
                          ("unknown", "live_rows"))
            self.assertTrue(verdict["deletes_nothing"])
            self.assertFalse(home.exists())

    def test_empty_home_ready_only_when_proven(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / "data").mkdir()
            verdict = legacy_machine_verdict(home)
            # No databases at all: either proven empty or unknown,
            # never a fabricated live_rows claim.
            self.assertIn(verdict["state"], ("empty", "unknown"))
            self.assertEqual(verdict["empty"],
                             verdict["state"] == "empty")

    def test_garbage_label_refused(self):
        with self.assertRaises(TypeError):
            legacy_machine_verdict(machine_label=5)


if __name__ == "__main__":
    unittest.main()
