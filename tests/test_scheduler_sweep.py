"""Scheduler sweep tests: mined-then-built upgrades.

Covers the recurrence upgrades (human descriptions, exdate/rdate,
between/next_n, natural-language parsing) and the canonical
scheduler upgrades (start jitter, blackout dates, quiet-hours math,
condition combinators, job management, preview/explain, run_now,
health).  Wave 16: legacy-only semantics (nag, quiet-hours
suppression, hook cooldown, pause-on-failure) are pinned at the
migration boundary in tests/test_wave16_legacy_retirement.py.
"""

from __future__ import annotations

import time
import unittest
from datetime import datetime, timedelta

from nomorals.scheduler.conditions import evaluate_conditions
from nomorals.scheduler.quiet import fmt_next, parse_quiet_hours, quiet_shift
from nomorals.scheduler.recurrence import (
    describe_cron,
    describe_rrule,
    parse_natural_datetime,
    parse_natural_schedule,
    parse_rrule_set,
    prev_cron,
)
from nomorals.storage.db import Database


def _make_scheduler():
    from types import SimpleNamespace

    from nomorals.agents.scheduler import Scheduler

    db = Database(":memory:")
    db.migrate()
    calls: list = []

    def call(tool, capabilities=None, **args):
        calls.append((tool, args))
        if tool == "boom":
            raise RuntimeError("boom")
        return SimpleNamespace(ok=True, value="ok", error=None)

    ctx = SimpleNamespace(db=db, tools=SimpleNamespace(call=call),
                          settings=SimpleNamespace(), extras={})
    sched = Scheduler(ctx, retry_delay_floor_s=0)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    return sched, db, calls


class TestDescribeCron(unittest.TestCase):
    def test_common_shapes(self):
        self.assertEqual(describe_cron("* * * * *"), "Every minute")
        self.assertEqual(describe_cron("*/5 * * * *"), "Every 5 minutes")
        self.assertEqual(describe_cron("0 * * * *"), "Every hour")
        self.assertEqual(describe_cron("0 */2 * * *"), "Every 2 hours")
        self.assertEqual(describe_cron("30 11 * * *"), "At 11:30 AM")

    def test_weekday_range(self):
        self.assertEqual(
            describe_cron("30 11 * * 1-5"),
            "At 11:30 AM, on Monday through Friday")

    def test_extended_fields(self):
        self.assertEqual(
            describe_cron("0 9 L * *"),
            "At 9:00 AM, on the last day of the month")
        self.assertEqual(
            describe_cron("0 9 LW * *"),
            "At 9:00 AM, on the last weekday of the month")
        self.assertEqual(
            describe_cron("0 9 15W * *"),
            "At 9:00 AM, on the weekday nearest day 15")
        self.assertEqual(
            describe_cron("0 9 * * 5#3"),
            "At 9:00 AM, on the 3rd Friday of the month")
        self.assertEqual(
            describe_cron("0 9 * * 5L"),
            "At 9:00 AM, on the last Friday of the month")

    def test_month_restriction(self):
        self.assertEqual(
            describe_cron("23 12 15 3 *"),
            "At 12:23 PM, on day 15th of the month, only in March")

    def test_garbage_raises(self):
        with self.assertRaises(ValueError):
            describe_cron("not a cron")


class TestDescribeRrule(unittest.TestCase):
    def test_shapes(self):
        self.assertTrue(
            describe_rrule("FREQ=DAILY").startswith("Every day at "))
        self.assertTrue(
            describe_rrule("FREQ=DAILY;INTERVAL=3").startswith("Every 3 days"))
        self.assertIn("Monday", describe_rrule("FREQ=WEEKLY;BYDAY=MO"))
        self.assertTrue(
            describe_rrule("FREQ=MONTHLY;BYDAY=2TU").startswith(
                "Every month on the 2nd Tuesday"))
        self.assertIn("last Friday",
                      describe_rrule("FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1"))
        self.assertIn("5 times", describe_rrule("FREQ=DAILY;COUNT=5"))
        self.assertIn("until", describe_rrule("FREQ=DAILY;UNTIL=20270101"))

    def test_garbage_raises(self):
        with self.assertRaises(ValueError):
            describe_rrule("FREQ=NEVER")


class TestPrevCron(unittest.TestCase):
    def test_prev(self):
        before = datetime(2026, 10, 10, 12, 30)
        prev = datetime.fromtimestamp(prev_cron("0 9 * * *", before))
        self.assertEqual((prev.hour, prev.minute), (9, 0))
        self.assertEqual(prev.date(), before.date())

    def test_prev_strict(self):
        # exactly on a firing minute → the one before it
        before = datetime(2026, 10, 10, 9, 0)
        prev = datetime.fromtimestamp(prev_cron("0 9 * * *", before))
        self.assertEqual(prev.date(), datetime(2026, 10, 9).date())


# ── recurrence: exdate/rdate, between, next_n ───────────────────────────────

class TestRruleSet(unittest.TestCase):
    def test_exdate_skips(self):
        rule = parse_rrule_set(
            "DTSTART:20260105T090000\n"
            "RRULE:FREQ=WEEKLY;BYDAY=MO\n"
            "EXDATE:20260112T090000")
        days = [d.strftime("%m-%d")
                for d in rule.next_n(3, datetime(2026, 1, 5))]
        self.assertEqual(days, ["01-05", "01-19", "01-26"])

    def test_rdate_merges(self):
        rule = parse_rrule_set(
            "DTSTART:20260105T090000\n"
            "RRULE:FREQ=WEEKLY;BYDAY=MO\n"
            "RDATE:20260114T090000")
        days = [d.strftime("%m-%d")
                for d in rule.next_n(3, datetime(2026, 1, 5))]
        self.assertEqual(days, ["01-05", "01-12", "01-14"])

    def test_between(self):
        rule = parse_rrule_set(
            "DTSTART:20260105T090000\nRRULE:FREQ=WEEKLY;BYDAY=MO")
        days = [d.strftime("%m-%d")
                for d in rule.between(datetime(2026, 1, 6),
                                      datetime(2026, 2, 1))]
        self.assertEqual(days, ["01-12", "01-19", "01-26"])

    def test_next_n(self):
        rule = parse_rrule_set(
            "DTSTART:20260105T090000\nRRULE:FREQ=DAILY;COUNT=3")
        occ = rule.next_n(10, datetime(2026, 1, 1))
        self.assertEqual(len(occ), 3)

    def test_needs_rrule(self):
        with self.assertRaises(ValueError):
            parse_rrule_set("EXDATE:20260112T090000")


# ── recurrence: natural language ────────────────────────────────────────────

class TestParseNaturalSchedule(unittest.TestCase):
    def test_patterns(self):
        cases = {
            "every minute": ("cron", "* * * * *"),
            "every 15 minutes": ("cron", "*/15 * * * *"),
            "hourly": ("cron", "0 * * * *"),
            "every 2 hours": ("cron", "0 */2 * * *"),
            "daily at 9am": ("cron", "0 9 * * *"),
            "every day at 18:30": ("cron", "30 18 * * *"),
            "every weekday at 9am": ("cron", "0 9 * * MON-FRI"),
            "weekends at 10am": ("cron", "0 10 * * SAT,SUN"),
            "weekly on monday at 8am": ("cron", "0 8 * * 1"),
            "every friday at 5pm": ("cron", "0 17 * * 5"),
            "monthly on the 15th": ("cron", "0 9 15 * *"),
            "every 3 days": ("rrule", "FREQ=DAILY;INTERVAL=3"),
            "every 2nd tuesday": ("rrule", "FREQ=MONTHLY;BYDAY=2TU"),
            "last friday of the month": (
                "rrule", "FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1"),
            "yearly on jan 1": ("cron", "0 9 1 1 *"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_natural_schedule(text), expected)

    def test_garbage_raises_helpfully(self):
        with self.assertRaises(ValueError) as ctx:
            parse_natural_schedule("flurb the wizzle")
        self.assertIn("every weekday at 9am", str(ctx.exception))


class TestParseNaturalDatetime(unittest.TestCase):
    BASE = datetime(2026, 10, 10, 8, 0)  # a Saturday

    def p(self, text, **kw):
        return parse_natural_datetime(text, now=self.BASE, **kw)

    def test_relative(self):
        self.assertEqual(self.p("in 20 minutes"),
                         self.BASE + timedelta(minutes=20))
        self.assertEqual(self.p("in an hour"),
                         self.BASE + timedelta(hours=1))
        self.assertEqual(self.p("in 2 weeks"),
                         self.BASE + timedelta(weeks=2))

    def test_day_words(self):
        self.assertEqual(self.p("tomorrow at 8am"),
                         datetime(2026, 10, 11, 8, 0))
        self.assertEqual(self.p("tonight"), datetime(2026, 10, 10, 20, 0))
        self.assertEqual(self.p("noon"), datetime(2026, 10, 10, 12, 0))
        self.assertEqual(self.p("midnight"), datetime(2026, 10, 11, 0, 0))

    def test_weekdays(self):
        # Saturday base: "wednesday" → Oct 14, "next monday" → Oct 19
        self.assertEqual(self.p("wednesday"), datetime(2026, 10, 14, 9, 0))
        self.assertEqual(self.p("next monday at 9"),
                         datetime(2026, 10, 19, 9, 0))
        self.assertEqual(self.p("this fri at 5pm"),
                         datetime(2026, 10, 16, 17, 0))

    def test_month_day(self):
        self.assertEqual(self.p("oct 15"), datetime(2026, 10, 15, 9, 0))
        self.assertEqual(self.p("15 october"), datetime(2026, 10, 15, 9, 0))
        # past date without year rolls to next year
        self.assertEqual(self.p("jan 5").year, 2027)

    def test_bare_time(self):
        self.assertEqual(self.p("9:30pm"), datetime(2026, 10, 10, 21, 30))
        # 7am already passed at 08:00 → tomorrow
        self.assertEqual(self.p("at 7"), datetime(2026, 10, 11, 7, 0))

    def test_iso(self):
        self.assertEqual(self.p("2026-12-25 14:00"),
                         datetime(2026, 12, 25, 14, 0))

    def test_tz_aware(self):
        dt = self.p("in 20 minutes", tz="Africa/Lagos")
        self.assertIsNotNone(dt.tzinfo)

    def test_garbage_raises_helpfully(self):
        with self.assertRaises(ValueError) as ctx:
            self.p("flurb the wizzle")
        self.assertIn("in 20 minutes", str(ctx.exception))


# ── scheduler: jitter / pause-on-failure / skip dates / idempotency ─────────

class TestScheduleCronUpgrades(unittest.TestCase):
    def test_duplicate_name_dedupes_or_updates(self):
        # Canonical doctrine: same name+spec+payload dedupes (no
        # duplicate firing); on_reregister="error" refuses by name.
        sched, _db, _calls = _make_scheduler()
        j1 = sched.add("dup1", "cron * * * * *", "tool", {"tool": "ok"})
        j2 = sched.add("dup1", "cron * * * * *", "tool", {"tool": "ok"})
        self.assertEqual(j1["id"], j2["id"])
        with self.assertRaises(ValueError):
            sched.add("dup1", "cron * * * * *", "tool", {"tool": "ok"},
                      on_reregister="error")

    def test_natural_language_cron(self):
        self.assertEqual(parse_natural_schedule("every weekday at 9am"),
                         ("cron", "0 9 * * MON-FRI"))
        sched, _db, _calls = _make_scheduler()
        job = sched.add("nl", "cron 0 9 * * MON-FRI", "tool",
                        {"tool": "ok"})
        self.assertIn("MON-FRI", sched._find(job["id"])["spec"])

    def test_natural_language_rrule(self):
        kind, expr = parse_natural_schedule("every 2nd tuesday")
        self.assertEqual((kind, expr),
                         ("rrule", "FREQ=MONTHLY;BYDAY=2TU"))
        sched, _db, _calls = _make_scheduler()
        job = sched.add("nlr", f"rrule {expr}", "tool", {"tool": "ok"})
        self.assertGreater(sched._find(job["id"])["next_run"],
                           time.time())

    def test_start_jitter_bounded(self):
        from nomorals.scheduler.recurrence import CronParser

        sched, _db, _calls = _make_scheduler()
        nominal = CronParser.next_run("* * * * *")
        job = sched.add("jit", "cron * * * * *", "tool", {"tool": "ok"},
                        start_jitter_s=3600)
        nxt = sched._find(job["id"])["next_run"]
        self.assertGreaterEqual(nxt, nominal - 2)
        self.assertLessEqual(nxt, nominal + 3600)

    def test_no_jitter_by_default(self):
        from nomorals.scheduler.recurrence import CronParser

        sched, _db, _calls = _make_scheduler()
        nominal = CronParser.next_run("* * * * *")
        job = sched.add("nojit", "cron * * * * *", "tool",
                        {"tool": "ok"})
        self.assertAlmostEqual(sched._find(job["id"])["next_run"],
                               nominal, delta=2)

    def test_blackout_dates_skip(self):
        sched, _db, _calls = _make_scheduler()
        tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        job = sched.add("blk", "cron 0 9 * * *", "tool", {"tool": "ok"},
                        blackout_dates=[tomorrow])
        nxt_date = datetime.fromtimestamp(
            sched._find(job["id"])["next_run"]).strftime("%Y-%m-%d")
        self.assertNotEqual(nxt_date, tomorrow)

    def test_update_blackout_dates(self):
        sched, _db, _calls = _make_scheduler()
        job = sched.add("blk2", "cron 0 9 * * *", "tool", {"tool": "ok"})
        day_after = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
        sched.update_job(job["id"], blackout_dates=[day_after])
        self.assertIn(day_after,
                      sched._find(job["id"])["blackout_dates"])
        sched.update_job(job["id"], blackout_dates=[])
        self.assertNotIn(day_after,
                         sched._find(job["id"])["blackout_dates"])

    def test_bad_blackout_date_raises(self):
        sched, _db, _calls = _make_scheduler()
        with self.assertRaises(ValueError):
            sched.add("bad", "cron 0 9 * * *", "tool", {"tool": "ok"},
                      blackout_dates=["yesterday-ish"])


class TestReminderUpgrades(unittest.TestCase):
    def test_natural_language_due_at(self):
        from nomorals.scheduler.recurrence import parse_natural_datetime

        before = time.time()
        due = parse_natural_datetime("in 20 minutes").timestamp()
        self.assertGreaterEqual(due, before + 19 * 60)
        self.assertLessEqual(due, before + 21 * 60)
        sched, _db, _calls = _make_scheduler()
        when = datetime.fromtimestamp(due).strftime("%Y-%m-%d %H:%M:%S")
        job = sched.add("reminder: ping", f"at {when}", "message",
                        {"text": "ping"})
        self.assertGreater(sched._find(job["id"])["next_run"],
                           time.time())

    def test_quiet_shift_math(self):
        base = datetime(2026, 10, 10, 2, 0)
        shifted = quiet_shift(base.timestamp(), ("23:00", "07:00"), None)
        self.assertIsNotNone(shifted)
        self.assertEqual(
            datetime.fromtimestamp(shifted).strftime("%H:%M"), "07:00")
        noon = datetime(2026, 10, 10, 12, 0).timestamp()
        self.assertIsNone(quiet_shift(noon, ("23:00", "07:00"), None))
        early = datetime(2026, 10, 10, 13, 30).timestamp()
        shifted2 = quiet_shift(early, ("13:00", "14:00"), None)
        self.assertEqual(
            datetime.fromtimestamp(shifted2).strftime("%H:%M"), "14:00")

    def test_bad_quiet_hours_raises(self):
        with self.assertRaises(ValueError):
            parse_quiet_hours("whenever")
        self.assertEqual(parse_quiet_hours("00:00-23:59"),
                         ("00:00", "23:59"))


class TestHookUpgrades(unittest.TestCase):
    def test_condition_combinators(self):
        data = {"kind": "email", "spam": False, "price": 50}
        self.assertTrue(evaluate_conditions(
            {"$or": [{"kind": "sms"}, {"price": {"lt": 100}}]}, data))
        self.assertFalse(evaluate_conditions(
            {"$or": [{"kind": "sms"}, {"price": {"gt": 100}}]}, data))
        self.assertTrue(evaluate_conditions(
            {"$and": [{"kind": "email"}, {"$not": {"spam": True}}]}, data))
        self.assertFalse(evaluate_conditions(
            {"$and": [{"kind": "email"}, {"spam": True}]}, data))
        self.assertTrue(evaluate_conditions({"$not": {"spam": True}}, data))
        self.assertFalse(evaluate_conditions({"$not": {"kind": "email"}},
                                             data))
        self.assertFalse(evaluate_conditions({"$or": "nope"}, data))


class TestTaskManagement(unittest.TestCase):
    def _seed(self, sched):
        cron = sched.add("cron job", "cron * * * * *", "tool",
                         {"tool": "ok"})
        when = datetime.fromtimestamp(
            time.time() + 600).strftime("%Y-%m-%d %H:%M:%S")
        rem = sched.add("reminder: r", f"at {when}", "message",
                        {"text": "r"})
        once = sched.add("once job", "every 1h", "tool", {"tool": "ok"})
        return cron, rem, once

    def test_get_and_list_jobs(self):
        sched, _db, _calls = _make_scheduler()
        cron, rem, once = self._seed(sched)
        self.assertIn("* * * * *", sched._find(cron["id"])["spec"])
        self.assertEqual(len(sched.list_jobs()), 3)
        names = {j["name"] for j in sched.list_jobs()}
        self.assertEqual(names, {"cron job", "reminder: r", "once job"})

    def test_update_job(self):
        sched, _db, _calls = _make_scheduler()
        cron, _rem, _once = self._seed(sched)
        sched.update_job(cron["id"], max_retries=3)
        self.assertEqual(sched._find(cron["id"])["max_retries"], 3)
        with self.assertRaises(LookupError):
            sched.update_job("nope", max_retries=1)

    def test_delete_job(self):
        sched, _db, _calls = _make_scheduler()
        cron, _rem, _once = self._seed(sched)
        self.assertTrue(sched.remove(cron["id"]))
        self.assertIsNone(sched._find(cron["id"]))
        self.assertFalse(sched.remove(cron["id"]))


class TestPreviewDescribeRunNow(unittest.TestCase):
    def test_preview_cron(self):
        sched, _db, _calls = _make_scheduler()
        job = sched.add("prev", "cron * * * * *", "tool", {"tool": "ok"})
        nxt = sched.preview(job["id"], 3)["next"]
        self.assertEqual(len(nxt), 3)
        self.assertLess(nxt[0], nxt[1])
        self.assertLess(nxt[1], nxt[2])
        self.assertAlmostEqual(nxt[1] - nxt[0], 60, delta=2)

    def test_preview_oneshot_and_missing(self):
        sched, _db, _calls = _make_scheduler()
        when = datetime.fromtimestamp(
            time.time() + 600).strftime("%Y-%m-%d %H:%M:%S")
        rem = sched.add("reminder: r", f"at {when}", "message",
                        {"text": "r"})
        self.assertEqual(len(sched.preview(rem["id"])["next"]), 1)
        with self.assertRaises(LookupError):
            sched.preview("nope")

    def test_explain(self):
        sched, _db, _calls = _make_scheduler()
        job = sched.add("exp", "cron 30 11 * * 1-5", "tool",
                        {"tool": "ok"}, timezone="Africa/Lagos")
        out = sched.explain(job["id"])
        self.assertEqual(out["job"]["name"], "exp")
        sched.pause(job["id"])
        out2 = sched.explain(job["id"])
        self.assertTrue(any(r["code"] == "disabled"
                            for r in out2["reasons"]))
        with self.assertRaises(LookupError):
            sched.explain("nope")

    def test_run_now(self):
        sched, _db, calls = _make_scheduler()
        job = sched.add("rn", "cron * * * * *", "tool", {"tool": "ok"})
        before = sched._find(job["id"])["next_run"]
        out = sched.run_now(job["id"])
        self.assertTrue(out["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(sched._find(job["id"])["next_run"], before)
        runs = sched.recent_runs(job["id"])
        self.assertEqual(runs[0]["trigger_source"], "manual")
        with self.assertRaises(LookupError):
            sched.run_now("nope")

    def test_run_now_failure(self):
        sched, _db, _calls = _make_scheduler()
        job = sched.add("rnf", "cron * * * * *", "tool",
                        {"tool": "boom"})
        out = sched.run_now(job["id"])
        self.assertFalse(out["ok"])
        self.assertFalse(sched.recent_runs(job["id"])[0]["ok"])


class TestHealthUpgrades(unittest.TestCase):
    def test_health_shape_and_next_job(self):
        sched, _db, _calls = _make_scheduler()
        sched.add("h1", "cron * * * * *", "tool", {"tool": "ok"})
        when = datetime.fromtimestamp(
            time.time() + 600).strftime("%Y-%m-%d %H:%M:%S")
        sched.add("reminder: r", f"at {when}", "message", {"text": "r"})
        h = sched.health()
        self.assertIn("ok", h)
        self.assertEqual(h["jobs"]["total"], 2)
        self.assertIsNotNone(h["next_job"])
        self.assertIn("legacy_store", h)

    def test_fmt_next(self):
        now = time.time()
        self.assertTrue(fmt_next(now).startswith("today"))
        self.assertTrue(fmt_next(now + 86400).startswith("tomorrow"))


if __name__ == "__main__":
    unittest.main()
