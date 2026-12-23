"""Section B (scheduler) verification: the new capabilities.

Covers what Section B added on top of the earlier upgrade suites:
- recurrence engine (extended cron, tz-aware next_run, RRULE)
- agents scheduler: real concurrent dispatch, rrule kind, blackout
  dates, start jitter, run-history retention
- canonical scheduler (wave 16: was the user-facing scheduler):
  reschedule/snooze, failed-cron backoff, missed-fire/staleness, tz,
  rrule, condition operators, overlap, timeout, bus events,
  pause/resume/reschedule, catch-up, health, history.  Event hooks
  end-to-end live in the triggers engine; legacy hooks are a named
  migration-unmigrated class.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from nomorals.agents.scheduler import Scheduler as AgentScheduler
from nomorals.agents.scheduler import parse_schedule_spec
from nomorals.scheduler.recurrence import (
    CronSpec,
    RRule,
    cron_matches,
    next_cron,
)
from nomorals.scheduler.conditions import evaluate_conditions
from nomorals.scheduler.recurrence import CronParser
from nomorals.storage.db import Database


def _agent_ctx(db):
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw: SimpleNamespace(
            ok=True, value="ok", error=None))
    return SimpleNamespace(db=db, tools=tools,
                           settings=SimpleNamespace(profile="workstation"),
                           extras={})


def _file_db():
    tmp = tempfile.mkdtemp()
    db = Database(os.path.join(tmp, "sched.db"))
    db.migrate()
    return db


# ── recurrence engine ────────────────────────────────────────────────────

class RecurrenceCronTests(unittest.TestCase):
    def test_last_day_of_month(self):
        self.assertTrue(cron_matches("0 9 L * *", datetime(2026, 2, 28, 9, 0)))
        self.assertFalse(cron_matches("0 9 L * *", datetime(2026, 2, 27, 9, 0)))
        # leap year
        self.assertTrue(cron_matches("0 9 L * *", datetime(2024, 2, 29, 9, 0)))

    def test_last_weekday(self):
        # Oct 2026: 31st is Saturday → last weekday = Fri 30th
        self.assertTrue(cron_matches("0 9 LW * *", datetime(2026, 10, 30, 9, 0)))
        self.assertFalse(cron_matches("0 9 LW * *", datetime(2026, 10, 31, 9, 0)))

    def test_nearest_weekday(self):
        # Aug 15 2026 is Saturday → Friday 14th
        self.assertTrue(cron_matches("0 9 15W * *", datetime(2026, 8, 14, 9, 0)))
        self.assertFalse(cron_matches("0 9 15W * *", datetime(2026, 8, 15, 9, 0)))

    def test_nth_and_last_dow(self):
        self.assertTrue(cron_matches("0 9 * * 5#3", datetime(2026, 10, 16, 9, 0)))
        self.assertFalse(cron_matches("0 9 * * 5#3", datetime(2026, 10, 9, 9, 0)))
        self.assertTrue(cron_matches("0 9 * * 5L", datetime(2026, 10, 30, 9, 0)))

    def test_question_mark_and_names(self):
        self.assertTrue(cron_matches("0 9 ? * MON-FRI", datetime(2026, 10, 9, 9, 0)))
        self.assertFalse(cron_matches("0 9 ? * MON-FRI", datetime(2026, 10, 10, 9, 0)))

    def test_classic_still_works(self):
        self.assertTrue(cron_matches("*/15 * * * *", datetime(2026, 1, 1, 0, 30)))
        self.assertTrue(cron_matches("0 0 29 2 *", datetime(2024, 2, 29, 0, 0)))

    def test_next_cron_extended(self):
        nxt = next_cron("0 9 L * *", datetime(2026, 10, 9, 12, 0))
        self.assertEqual(datetime.fromtimestamp(nxt).strftime("%Y-%m-%d %H:%M"),
                         "2026-10-31 09:00")

    def test_next_cron_tz_aware(self):
        nxt = next_cron("0 9 * * *", datetime(2026, 10, 9, 12, 0),
                        "America/New_York")
        self.assertEqual(
            datetime.fromtimestamp(nxt, ZoneInfo("America/New_York"))
            .strftime("%H:%M"), "09:00")

    def test_parse_validates(self):
        with self.assertRaises(ValueError):
            CronSpec("0 9 * * 8")  # bad weekday
        with self.assertRaises(ValueError):
            CronSpec("not a cron")


class RRuleTests(unittest.TestCase):
    def test_second_tuesday(self):
        r = RRule.parse("FREQ=MONTHLY;BYDAY=2TU", datetime(2026, 1, 1, 9, 0))
        self.assertEqual(r.after(datetime(2026, 10, 9)),
                         datetime(2026, 10, 13, 9, 0))

    def test_last_friday_bysetpos(self):
        r = RRule.parse("FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1",
                        datetime(2026, 1, 1, 9, 0))
        self.assertEqual(r.after(datetime(2026, 10, 9)),
                         datetime(2026, 10, 30, 9, 0))

    def test_count_exhausts(self):
        r = RRule.parse("FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=3",
                        datetime(2026, 10, 5, 9, 0))
        self.assertEqual(r.after(datetime(2026, 10, 6)),
                         datetime(2026, 10, 7, 9, 0))
        self.assertIsNone(r.after(datetime(2026, 10, 12)))

    def test_until(self):
        r = RRule.parse("FREQ=DAILY;UNTIL=20261010T000000Z",
                        datetime(2026, 10, 1, 9, 0))
        self.assertIsNone(r.after(datetime(2026, 10, 9, 10, 0)))

    def test_negative_monthday(self):
        r = RRule.parse("FREQ=MONTHLY;BYMONTHDAY=-1",
                        datetime(2026, 1, 31, 9, 0))
        self.assertEqual(r.after(datetime(2026, 10, 9)),
                         datetime(2026, 10, 31, 9, 0))

    def test_interval(self):
        r = RRule.parse("FREQ=DAILY;INTERVAL=2", datetime(2026, 10, 1, 8, 30))
        self.assertEqual(r.after(datetime(2026, 10, 2)),
                         datetime(2026, 10, 3, 8, 30))

    def test_parse_rejects_garbage(self):
        with self.assertRaises(ValueError):
            RRule.parse("FREQ=NEVER", datetime(2026, 1, 1))
        with self.assertRaises(ValueError):
            RRule.parse("INTERVAL=2", datetime(2026, 1, 1))
        with self.assertRaises(ValueError):
            RRule.parse("FREQ=WEEKLY;BYDAY=2TU", datetime(2026, 1, 1))


# ── agents scheduler: new capabilities ───────────────────────────────────

class AgentConcurrencyTests(unittest.TestCase):
    def test_tick_dispatches_concurrently(self):
        db = _file_db()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               max_concurrent=4, missed_grace_s=30)
        events = []
        orig = AgentScheduler._execute

        def slow(self, row, **kw):
            events.append(("start", row["name"], threading.current_thread().name,
                           time.time()))
            time.sleep(1.2)
            return {"id": row["id"], "name": row["name"], "ok": True,
                    "result": "ok", "seconds": 1.2,
                    "next_run": time.time() + 3600, "will_retry": False,
                    "retry_count": 0, "timed_out": False,
                    "trigger_source": "tick"}
        AgentScheduler._execute = slow
        try:
            for name in ("jobA", "jobB"):
                sched.add(name, "every 3600s", "message", {"text": "hi"})
            db.execute("UPDATE schedule_jobs SET next_run = ?",
                       (time.time() - 1,))
            t0 = time.monotonic()
            outcomes = sched.tick()
            total = time.monotonic() - t0
        finally:
            AgentScheduler._execute = orig
        threads = {e[2] for e in events if e[0] == "start"}
        self.assertEqual(len(outcomes), 2)
        self.assertLess(total, 2.0, "jobs did not overlap — still serial")
        self.assertEqual(len(threads), 2)

    def test_max_concurrent_bounds(self):
        db = _file_db()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               max_concurrent=1, missed_grace_s=30)
        orig = AgentScheduler._execute
        AgentScheduler._execute = lambda self, row, **kw: (
            time.sleep(0.6), {"id": row["id"], "name": row["name"],
                              "ok": True, "result": "ok", "seconds": 0.6,
                              "next_run": time.time() + 3600,
                              "will_retry": False, "retry_count": 0,
                              "timed_out": False,
                              "trigger_source": "tick"})[1]
        try:
            for name in ("jobA", "jobB"):
                sched.add(name, "every 3600s", "message", {"text": "hi"})
            db.execute("UPDATE schedule_jobs SET next_run = ?",
                       (time.time() - 1,))
            t0 = time.monotonic()
            sched.tick()
            total = time.monotonic() - t0
        finally:
            AgentScheduler._execute = orig
        self.assertGreaterEqual(total, 1.1, "max_concurrent=1 not enforced")


class AgentRruleTests(unittest.TestCase):
    def test_rrule_kind_parses(self):
        kind, detail = parse_schedule_spec("rrule FREQ=WEEKLY;BYDAY=MO")
        self.assertEqual(kind, "rrule")
        kind, detail = parse_schedule_spec("FREQ=DAILY;INTERVAL=2")
        self.assertEqual(kind, "rrule")
        with self.assertRaises(ValueError):
            parse_schedule_spec("rrule FREQ=NEVER")

    def test_rrule_job_fires_and_advances(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               missed_grace_s=3600)
        job = sched.add("rrule-job", "rrule FREQ=MINUTELY",
                        "message", {"text": "rrule hi"})
        self.assertEqual(job["kind"], "rrule")
        first = job["next_run"]
        db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                   (time.time() - 1, job["id"]))
        outcomes = sched.tick()
        self.assertEqual(len(outcomes), 1)
        self.assertTrue(outcomes[0]["ok"])
        row = sched._find(job["id"])
        # next firing is a real future occurrence of the series
        self.assertGreater(row["next_run"], time.time() - 1)

    def test_exhausted_rrule_retires(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               missed_grace_s=3600)
        job = sched.add("one-rrule", "rrule FREQ=MINUTELY;COUNT=2",
                        "message", {"text": "once"})
        # age the series anchor so its single occurrence already passed
        db.execute("UPDATE schedule_jobs SET created_at = ?, next_run = ? "
                   "WHERE id = ?",
                   (time.time() - 180, time.time() - 1, job["id"]))
        sched.tick()
        row = sched._find(job["id"])
        self.assertFalse(row["enabled"])


class AgentBlackoutTests(unittest.TestCase):
    def test_blackout_day_skips_without_running(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               missed_grace_s=3600)
        today = datetime.now().strftime("%Y-%m-%d")
        job = sched.add("blackout-job", "every 3600s",
                        "message", {"text": "should not fire"},
                        blackout_dates=[today])
        db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                   (time.time() - 1, job["id"]))
        outcomes = sched.tick()
        self.assertEqual(outcomes, [])
        runs = sched.recent_runs(job["id"])
        self.assertTrue(any("blackout" in r["result"] for r in runs))
        row = sched._find(job["id"])
        self.assertGreater(row["next_run"], time.time())

    def test_set_blackout_dates(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db))
        job = sched.add("j", "every 3600s", "message", {"text": "x"})
        fmt = sched.set_blackout_dates(job["id"], ["2026-12-25"])
        self.assertEqual(fmt["blackout_dates"], ["2026-12-25"])
        with self.assertRaises(ValueError):
            sched.set_blackout_dates(job["id"], ["not-a-date"])

    def test_start_jitter_spreads_first_firing(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db))
        sched._rng = __import__("random").Random(7)
        before = time.time()
        job = sched.add("jitter-job", "every 3600s", "message",
                        {"text": "x"}, start_jitter_s=100)
        gap = job["next_run"] - before - 3600
        self.assertGreaterEqual(gap, 0.0)
        self.assertLessEqual(gap, 100.0)


class AgentRetentionTests(unittest.TestCase):
    def test_run_history_pruned(self):
        db = Database(":memory:")
        db.migrate()
        sched = AgentScheduler(_agent_ctx(db), tick_seconds=60,
                               missed_grace_s=3600, run_history_limit=3)
        job = sched.add("j", "every 3600s", "message", {"text": "x"})
        for _ in range(5):
            db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                       (time.time() - 1, job["id"]))
            sched.tick()
        rows = db.query("SELECT COUNT(*) AS n FROM schedule_runs WHERE job_id = ?",
                        (job["id"],))
        self.assertEqual(rows[0]["n"], 3)
        self.assertEqual(sched.prune_run_history(job["id"]), 0)


# ── canonical scheduler (wave 16: was user-facing) ─────────────────────

def _canon_sched(tool_fn=None):
    db = _file_db()
    calls = []

    def call(tool, capabilities=None, **args):
        calls.append((tool, args))
        if tool_fn is not None:
            return tool_fn(tool, args)
        return SimpleNamespace(ok=True, value="ok", error=None)

    ctx = SimpleNamespace(db=db, tools=SimpleNamespace(call=call),
                          settings=SimpleNamespace(), extras={})
    sched = AgentScheduler(ctx, retry_delay_floor_s=0)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    return sched, db, calls


def _due(db, job, when=None):
    db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
               (when if when is not None else time.time() - 1,
                job["id"]))


class SnoozeTests(unittest.TestCase):
    def test_rescheduled_reminder_fires(self):
        # Snooze = reschedule the one-shot (update_job spec); the
        # named snooze verb was legacy-only.
        sched, db, calls = _canon_sched()
        when = time.strftime("%Y-%m-%d %H:%M:%S",
                             time.localtime(time.time() + 3600))
        job = sched.add("reminder: take meds", f"at {when}", "message",
                        {"text": "take meds"})
        later = time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(time.time() + 7200))
        sched.update_job(job["id"], spec=f"at {later}")
        self.assertGreater(sched._find(job["id"])["next_run"],
                           time.time() + 3600)
        _due(db, job)
        sched.tick()
        self.assertEqual(
            sched.recent_runs(job["id"])[0]["status"], "ran")


class FailureTests(unittest.TestCase):
    def test_failed_cron_backs_off_then_exhausts(self):
        def boom(tool, args):
            raise RuntimeError("kaboom")

        sched, db, _calls = _canon_sched(boom)
        job = sched.add("c1", "cron * * * * *", "tool", {"tool": "boom"},
                        max_retries=1, retry_delay=5, backoff_jitter=0)
        _due(db, job, time.time() - 5)
        sched.tick()  # attempt 1: retry scheduled, job stays enabled
        row = sched._find(job["id"])
        self.assertGreater(row["next_run"], time.time())
        self.assertTrue(row["enabled"])
        _due(db, job)
        sched.tick()  # attempt 2: retries exhausted, journaled failed
        runs = sched.recent_runs(job["id"])
        self.assertEqual(len(runs), 2)
        self.assertFalse(any(r["ok"] for r in runs))

    def test_stale_job_skip_policy_journaled_not_fired(self):
        sched, db, calls = _canon_sched()
        job = sched.add("old", "every 1h", "tool", {"tool": "t"},
                        missed_fire_policy="skip")
        _due(db, job, time.time() - 7200)
        sched.tick()
        self.assertEqual(calls, [])
        self.assertEqual(
            sched.recent_runs(job["id"])[0]["status"], "skipped")

    def test_missing_tool_fails_loudly_and_revives(self):
        def missing(tool, args):
            raise RuntimeError("unknown tool 'ghost'")

        sched, db, _calls = _canon_sched(missing)
        job = sched.add("ghost", "every 1h", "tool", {"tool": "ghost"},
                        max_retries=0)
        _due(db, job)
        sched.tick()
        self.assertEqual(
            sched.recent_runs(job["id"])[0]["status"], "failed")
        self.assertTrue(sched.revive(job["id"], when="now")["enabled"])


class OverlapTests(unittest.TestCase):
    def test_overlap_skip(self):
        sched, db, calls = _canon_sched()
        job = sched.add("c1", "cron * * * * *", "tool", {"tool": "t"},
                        overlap_policy="skip")
        _due(db, job)
        sched._active_inc(job["id"])  # simulate a run in flight
        try:
            sched.tick()
        finally:
            sched._active_dec(job["id"])
        self.assertEqual(calls, [])
        runs = sched.recent_runs(job["id"])
        self.assertTrue(any("overlap" in r["result"] for r in runs))


class TimeoutTests(unittest.TestCase):
    def test_slow_action_times_out_abandoned(self):
        def slow(tool, args):
            time.sleep(5)
            return SimpleNamespace(ok=True, value="late", error=None)

        sched, db, _calls = _canon_sched(slow)
        job = sched.add("t1", "every 1h", "tool", {"tool": "slow"},
                        run_timeout_s=0.1, max_retries=0)
        _due(db, job)
        t0 = time.monotonic()
        sched.tick()
        self.assertLess(time.monotonic() - t0, 4.0)
        runs = sched.recent_runs(job["id"])
        self.assertTrue(any(r["status"] == "abandoned"
                            and "abandoned" in r["result"] for r in runs))


class BusEventTests(unittest.TestCase):
    def test_job_finished_emitted_on_bus(self):
        # Listener callbacks were legacy-only; canonical emits
        # scheduler.job.finished on the event bus.
        from nomorals.core.events import global_bus

        seen = []
        token = global_bus.subscribe(
            "scheduler.job.finished",
            lambda event: seen.append(event.data))
        try:
            sched, db, _calls = _canon_sched()
            job = sched.add("t1", "every 1h", "tool", {"tool": "t"})
            _due(db, job)
            sched.tick()
        finally:
            global_bus.unsubscribe(token)
        self.assertTrue(any(d.get("job_id") == job["id"] and d.get("ok")
                            for d in seen))


class HookOperatorTests(unittest.TestCase):
    def test_operators(self):
        self.assertTrue(evaluate_conditions(
            {"price": {"lt": 100}}, {"price": 50}))
        self.assertFalse(evaluate_conditions(
            {"price": {"lt": 100}}, {"price": 150}))
        self.assertTrue(evaluate_conditions(
            {"tags": {"contains": "x"}}, {"tags": ["a", "x"]}))
        self.assertTrue(evaluate_conditions(
            {"msg": {"icontains": "HELLO"}}, {"msg": "well hello there"}))
        self.assertTrue(evaluate_conditions(
            {"user.tier": "pro"}, {"user": {"tier": "pro"}}))
        self.assertTrue(evaluate_conditions(
            {"n": {"regex": "^a+$"}}, {"n": "aaa"}))
        self.assertFalse(evaluate_conditions(
            {"missing": {"gt": 1}}, {}))
        self.assertTrue(evaluate_conditions({"k": "v"}, {"k": "v"}))
        self.assertTrue(evaluate_conditions(
            {"$or": [{"a": 1}, {"b": 2}]}, {"b": 2}))
        self.assertFalse(evaluate_conditions(
            {"$not": {"a": 1}}, {"a": 1}))


class RruleTests2(unittest.TestCase):
    def test_schedule_rrule_and_fire(self):
        sched, db, calls = _canon_sched()
        job = sched.add("r1", "rrule FREQ=DAILY;COUNT=2", "tool",
                        {"tool": "t", "args": {"text": "rrule-fire"}})
        self.assertGreater(sched._find(job["id"])["next_run"],
                           time.time())
        _due(db, job)
        sched.tick()
        self.assertEqual(calls[0][1].get("text"), "rrule-fire")
        with self.assertRaises(ValueError):
            sched.add("r2", "rrule FREQ=NEVER", "tool", {"tool": "t"})


class TzTests(unittest.TestCase):
    def test_tz_cron_next_run_in_zone(self):
        sched, db, _calls = _canon_sched()
        job = sched.add("c9", "cron 0 9 * * *", "tool", {"tool": "t"},
                        timezone="Africa/Lagos")
        lagos = ZoneInfo("Africa/Lagos")
        nxt = sched._find(job["id"])["next_run"]
        self.assertEqual(
            datetime.fromtimestamp(nxt, lagos).strftime("%H:%M"),
            "09:00")
        with self.assertRaises(ValueError):
            sched.add("cb", "cron 0 9 * * *", "tool", {"tool": "t"},
                      timezone="Not/AZone")


class LifecycleTests(unittest.TestCase):
    def test_pause_resume_reschedule(self):
        sched, db, _calls = _canon_sched()
        job = sched.add("c1", "cron 0 9 * * *", "tool", {"tool": "t"})
        sched.pause(job["id"])
        self.assertFalse(sched._find(job["id"])["enabled"])
        sched.resume(job["id"])
        self.assertTrue(sched._find(job["id"])["enabled"])
        sched.update_job(job["id"], spec="cron 0 10 * * *")
        self.assertIn("0 10 * * *", sched._find(job["id"])["spec"])
        with self.assertRaises(LookupError):
            sched.update_job("nope", spec="cron 0 1 * * *")

    def test_catch_up_fires_missed_one_time(self):
        sched, db, calls = _canon_sched()
        job = sched.add("t1", "every 1h", "tool",
                        {"tool": "t", "args": {"text": "caught"}})
        _due(db, job, time.time() - 30)
        got = sched.catch_up_on_startup()
        self.assertEqual(len(got), 1)
        self.assertEqual(calls[0][1].get("text"), "caught")

    def test_health(self):
        sched, db, _calls = _canon_sched()
        job = sched.add("t1", "every 1h", "tool", {"tool": "t"})
        _due(db, job)
        sched.tick()
        h = sched.health()
        self.assertIn("ok", h)
        self.assertIn("tick_job", h)
        self.assertTrue(h["recent_runs"])

    def test_cron_parser_backwards_compat(self):
        parsed = CronParser.parse("0 9 * * MON-FRI")
        self.assertEqual(parsed["minute"], {0})
        self.assertEqual(parsed["hour"], {9})
        self.assertIn(1, parsed["day_of_week"])
        self.assertEqual(CronParser.DAY_NAMES["MON"], 1)
        nxt = CronParser.next_run("0 9 * * *")
        self.assertGreater(nxt, time.time())
        CronParser.parse("0 9 L * *")
        CronParser.parse("0 9 * * 5#3")


if __name__ == "__main__":
    unittest.main()
