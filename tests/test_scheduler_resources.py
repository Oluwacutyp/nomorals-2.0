"""Canonical scheduler resource-aware execution: heavy jobs defer.

Wave 16: rewritten from the legacy user scheduler onto the canonical
agent scheduler (same doctrine): the resource advisor is injected via
the ``resources`` constructor kwarg and only needs the ``consult()``
protocol.  Deterministic stub advisor — pressure is scripted.
"""

import time
import unittest
from types import SimpleNamespace

from nomorals.agents.scheduler import HEAVY_WEIGHT_THRESHOLD, Scheduler
from nomorals.storage.db import Database


class StubAdvisor:
    def __init__(self, *, ok=True, throttled=False, reasons=None):
        self.ok = ok
        self.throttled = throttled
        self.reasons = list(reasons or [])
        self.calls = 0

    def consult(self, mission=None):
        self.calls += 1
        return {"ok": self.ok, "throttled": self.throttled,
                "reasons": list(self.reasons),
                "pressure": {"overall": 0.9 if self.throttled else 0.1},
                "sample": {}}


class ExplodingAdvisor:
    def consult(self, mission=None):
        raise RuntimeError("boom")


def _make_scheduler(advisor=None):
    db = Database(":memory:")
    db.migrate()
    calls = []

    class _Tools:
        def call(self, tool, capabilities=None, **args):
            calls.append(tool)
            return SimpleNamespace(ok=True, value={"ok": True},
                                   error=None)

    ctx = SimpleNamespace(db=db, tools=_Tools(),
                          settings=SimpleNamespace(), extras={})
    sched = Scheduler(ctx, resources=advisor)
    sched.notifier = SimpleNamespace(
        publish=lambda *a, **k: {"delivered": True})
    return sched, db, calls


def _due_job(sched, db, name, **kw):
    job = sched.add(name, "every 1h", "tool", {"tool": "echo"}, **kw)
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                   (time.time() - 1, job["id"]))
    return job


class TestResourceGating(unittest.TestCase):
    def test_light_job_runs_under_pressure(self):
        sched, db, calls = _make_scheduler(
            StubAdvisor(throttled=True, reasons=["thermal state warm"]))
        _due_job(sched, db, "light")
        sched.tick()
        self.assertEqual(len(calls), 1)

    def test_heavy_job_deferred_under_throttle(self):
        advisor = StubAdvisor(throttled=True,
                              reasons=["thermal state warm"])
        sched, db, calls = _make_scheduler(advisor)
        job = _due_job(sched, db, "heavy", heavy=True)
        sched.tick()
        self.assertEqual(calls, [])
        row = db.query(
            "SELECT enabled, next_run FROM schedule_jobs WHERE id = ?",
            (job["id"],))[0]
        self.assertTrue(row["enabled"])  # not dropped
        self.assertLess(row["next_run"], time.time())  # still due
        self.assertEqual(sched._deferrals.get(job["id"]), 1)
        self.assertEqual(advisor.calls, 1)  # one consult per tick

    def test_heavy_job_picked_up_when_pressure_eases(self):
        advisor = StubAdvisor(throttled=True, reasons=["cpu pressure"])
        sched, db, calls = _make_scheduler(advisor)
        job = _due_job(sched, db, "heavy", heavy=True)
        sched.tick()
        self.assertEqual(calls, [])
        advisor.throttled = False
        advisor.reasons = []
        sched.tick()
        self.assertEqual(len(calls), 1)
        # Deferral cleared on fire.
        self.assertNotIn(job["id"], sched._deferrals)

    def test_critical_ok_false_defers_heavy_light_still_runs(self):
        advisor = StubAdvisor(ok=False,
                              reasons=["battery 10% <= minimum 15%"])
        sched, db, calls = _make_scheduler(advisor)
        light = _due_job(sched, db, "light")
        heavy = _due_job(sched, db, "heavy", heavy=True)
        sched.tick()
        self.assertEqual(len(calls), 1)
        self.assertEqual(sched._deferrals.get(heavy["id"]), 1)
        self.assertIsNone(sched._deferrals.get(light["id"]))

    def test_weight_threshold_marks_heavy(self):
        advisor = StubAdvisor(throttled=True, reasons=["cpu pressure"])
        sched, db, calls = _make_scheduler(advisor)
        heavy = _due_job(sched, db, "heavy",
                         weight=HEAVY_WEIGHT_THRESHOLD + 1.0)
        feather = _due_job(sched, db, "feather", weight=0.5)
        sched.tick()
        self.assertEqual(len(calls), 1)
        self.assertEqual(sched._deferrals.get(heavy["id"]), 1)
        self.assertIsNone(sched._deferrals.get(feather["id"]))

    def test_message_job_default_light_runs_under_pressure(self):
        # The reminder equivalent: a message job is light by default.
        sched, db, calls = _make_scheduler(
            StubAdvisor(throttled=True, reasons=["memory pressure"]))
        job = sched.add("reminder: drink water", "every 1h", "message",
                        {"text": "drink water"})
        with db.transaction():
            db.execute(
                "UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                (time.time() - 1, job["id"]))
        row = db.query("SELECT heavy FROM schedule_jobs WHERE id = ?",
                       (job["id"],))[0]
        self.assertFalse(row["heavy"])
        sched.tick()
        self.assertNotIn(job["id"], sched._deferrals)

    def test_heavy_cron_deferred_without_advancing(self):
        advisor = StubAdvisor(throttled=True, reasons=["metered network"])
        sched, db, calls = _make_scheduler(advisor)
        job = sched.add("heavy cron", "cron 0 9 * * *", "tool",
                        {"tool": "echo"}, heavy=True)
        due = time.time() - 1
        with db.transaction():
            db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                       (due, job["id"]))
        sched.tick()
        self.assertEqual(calls, [])
        after = db.query(
            "SELECT next_run FROM schedule_jobs WHERE id = ?",
            (job["id"],))[0]
        self.assertEqual(after["next_run"], due)  # untouched
        advisor.throttled = False
        advisor.reasons = []
        sched.tick()
        self.assertEqual(len(calls), 1)
        fired = db.query(
            "SELECT next_run FROM schedule_jobs WHERE id = ?",
            (job["id"],))[0]
        self.assertGreater(fired["next_run"], due)  # advanced

    def test_no_advisor_runs_everything_ungated(self):
        sched, db, calls = _make_scheduler(None)
        _due_job(sched, db, "heavy", heavy=True)
        sched.tick()
        self.assertEqual(len(calls), 1)
        self.assertEqual(sched._deferrals, {})

    def test_consult_failure_defers_heavy_but_tick_survives(self):
        sched, db, calls = _make_scheduler(ExplodingAdvisor())
        _due_job(sched, db, "heavy", heavy=True)
        _due_job(sched, db, "light")
        sched.tick()  # must not raise
        self.assertEqual(len(calls), 1)

    def test_deferral_is_logged(self):
        advisor = StubAdvisor(throttled=True,
                              reasons=["thermal state warm"])
        sched, db, _calls = _make_scheduler(advisor)
        job = _due_job(sched, db, "heavy", heavy=True)
        with self.assertLogs("nomorals.agents.scheduler",
                             level="WARNING") as logs:
            sched.tick()
        output = "\n".join(logs.output)
        self.assertIn(job["id"], output)
        self.assertIn("deferring heavy", output)
        self.assertIn("thermal state warm", output)

    def test_heavy_weight_persist(self):
        sched, db, _calls = _make_scheduler()
        job = sched.add("heavy", "every 1h", "tool", {"tool": "echo"},
                        heavy=True, weight=2.5)
        row = db.query(
            "SELECT heavy, weight FROM schedule_jobs WHERE id = ?",
            (job["id"],))[0]
        self.assertTrue(row["heavy"])
        self.assertEqual(row["weight"], 2.5)

    def test_is_heavy_classification(self):
        self.assertTrue(Scheduler._is_heavy({"heavy": 1}))
        self.assertTrue(Scheduler._is_heavy(
            {"weight": HEAVY_WEIGHT_THRESHOLD}))
        self.assertFalse(Scheduler._is_heavy({"weight": 0.5}))
        self.assertFalse(Scheduler._is_heavy({}))
        self.assertFalse(Scheduler._is_heavy(
            {"heavy": 0, "weight": 0.0}))
        self.assertFalse(Scheduler._is_heavy(
            {"weight": "not-a-number"}))


if __name__ == "__main__":
    unittest.main()
