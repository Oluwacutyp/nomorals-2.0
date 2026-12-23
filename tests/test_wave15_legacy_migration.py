"""Wave 15 C: legacy scheduler live-row migration proof.

Proves, on a real canonical store + real legacy tables:

* every live row is accounted for (counts reconcile) — migrated
  losslessly where a canonical twin exists (cron, RRULE, skip_dates
  -> blackout, jitter, quiet-hours shift, nag expansion, overdue
  catch-up, max_runs==1 one-shot, paused-stays-disabled), or
  unmigrated with a taxonomy class + reason and the original row
  preserved untouched + journal snapshot;
* exactly-once: re-run is a no-op, crash-after-create reconciles as
  ``already`` (payload verified, no duplicate, no false conflict),
  name conflicts never overwrite, a held lock moves nothing and a
  stale lock is stolen;
* dry-run writes nothing (no jobs, no marks, no journal tables);
* rollback removes only jobs the run created, restores original
  legacy statuses, refuses owner-diverged jobs unless forced, and
  is itself idempotent;
* recurrence one-parser-truth: the canonical engine's CronSpec IS
  ``scheduler.recurrence.CronSpec`` (identity, not a copy), and
  semantic equivalence (MON == 1, @daily, full-range dom) holds
  without crossing dom/dow OR semantics.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from nomorals.agents import scheduler as agent_mod
from nomorals.scheduler import recurrence
from nomorals.scheduler.migration import (
    deletion_readiness,
    legacy_store_status,
    migrate_legacy_jobs,
    migration_journal,
    rollback_legacy_migration,
)
from nomorals.storage.db import Database

LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    task_id TEXT PRIMARY KEY, task_type TEXT NOT NULL,
    action TEXT NOT NULL, parameters TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    fail_count INTEGER NOT NULL DEFAULT 0,
    claim_token TEXT NOT NULL DEFAULT '', claimed_at REAL,
    last_error TEXT NOT NULL DEFAULT '', paused_at REAL);
CREATE TABLE IF NOT EXISTS cron_jobs (
    task_id TEXT PRIMARY KEY, cron_expr TEXT NOT NULL,
    next_run REAL NOT NULL, last_run REAL,
    run_count INTEGER NOT NULL DEFAULT 0,
    max_runs INTEGER, goal_id TEXT);
CREATE TABLE IF NOT EXISTS reminders (
    task_id TEXT PRIMARY KEY, text TEXT NOT NULL,
    due_at REAL NOT NULL, user_id TEXT NOT NULL,
    snooze_count INTEGER NOT NULL DEFAULT 0, completed_at REAL);
CREATE TABLE IF NOT EXISTS event_hooks (
    task_id TEXT PRIMARY KEY, event_type TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '{}',
    trigger_count INTEGER NOT NULL DEFAULT 0, max_triggers INTEGER);
"""


def _ctx(db):
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw: SimpleNamespace(
            ok=True, value="ok", error=None))
    return SimpleNamespace(db=db, tools=tools,
                           settings=SimpleNamespace(), extras={})


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="w15c-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = Database(os.path.join(self.tmp, "test.db"))
        self.db.migrate()
        for stmt in LEGACY_DDL.split(";"):
            if stmt.strip():
                self.db.execute(stmt)
        self.now = time.time()
        self._seq = 0

    def canon(self):
        return agent_mod.Scheduler(_ctx(self.db))

    def seed(self, task_id, kind, action, *, params=None, meta=None,
             status="pending", cron=None, reminder=None, hook=None,
             raw_params=None, raw_meta=None):
        self._seq += 1
        created = self.now + self._seq  # stable migration order
        self.db.execute(
            "INSERT INTO scheduled_tasks (task_id, task_type, action, "
            "parameters, status, created_at, updated_at, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, kind, action,
             raw_params if raw_params is not None
             else json.dumps(params or {}),
             status, created, created,
             raw_meta if raw_meta is not None
             else json.dumps(meta or {})))
        if cron is not None:
            self.db.execute(
                "INSERT INTO cron_jobs (task_id, cron_expr, next_run, "
                "last_run, run_count, max_runs, goal_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (task_id, cron.get("expr", "0 9 * * *"),
                 cron.get("next_run", self.now + 86400),
                 cron.get("last_run"), cron.get("run_count", 0),
                 cron.get("max_runs"), cron.get("goal_id")))
        if reminder is not None:
            self.db.execute(
                "INSERT INTO reminders (task_id, text, due_at, "
                "user_id, snooze_count) VALUES (?, ?, ?, ?, ?)",
                (task_id, reminder.get("text", "hi"),
                 reminder.get("due_at", self.now + 3600),
                 reminder.get("user_id", "owner"),
                 reminder.get("snooze_count", 0)))
        if hook is not None:
            self.db.execute(
                "INSERT INTO event_hooks (task_id, event_type, "
                "conditions, trigger_count, max_triggers) "
                "VALUES (?, ?, ?, ?, ?)",
                (task_id, hook.get("event_type", "price"),
                 json.dumps(hook.get("conditions", {})),
                 hook.get("trigger_count", 0),
                 hook.get("max_triggers")))

    def legacy_status(self, task_id):
        row = self.db.query_one(
            "SELECT status FROM scheduled_tasks WHERE task_id = ?",
            (task_id,))
        return row["status"] if row else None

    def payload_of(self, name):
        row = self.db.query_one(
            "SELECT payload FROM schedule_jobs WHERE name = ?", (name,))
        self.assertIsNotNone(row, f"no canonical job {name!r}")
        return json.loads(row["payload"] or "{}")


class CensusMigrationTests(_Base):
    def _seed_mix(self):
        n = self.now
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * MON"})
        self.seed("rrule-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "r1"},
                  meta={"recurrence": "rrule", "tz": "UTC"},
                  cron={"expr": "FREQ=MONTHLY;BYDAY=2TU"})
        self.seed("paused-1", "cron", "email_triage.daily",
                  status="paused",
                  meta={"skip_dates": ["2026-12-25"], "jitter_s": 120,
                        "quiet_hours": ["23:00", "07:00"]},
                  cron={"expr": "0 8 * * *", "max_runs": 10,
                        "run_count": 3, "goal_id": "goal-9"})
        self.seed("last-run", "cron", "__trigger_fire__",
                  params={"trigger_id": "last"},
                  cron={"expr": "0 7 * * *", "max_runs": 5,
                        "run_count": 4, "next_run": n + 7200})
        self.seed("overdue-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "od"},
                  meta={"missed_fire_policy": "fire_now"},
                  cron={"expr": "0 6 * * *", "next_run": n - 3600})
        self.seed("draft-1", "one_time", "social.post_draft",
                  params={"draft_id": "d1"},
                  meta={"run_at": n + 3600})
        self.seed("rem-nag", "reminder", "send_reminder",
                  meta={"nag_every_s": 600, "max_nags": 2,
                        "nag_count": 0},
                  reminder={"text": "water plants",
                            "due_at": n + 3600, "user_id": "owner"})
        self.seed("rem-past", "reminder", "send_reminder",
                  reminder={"text": "already due",
                            "due_at": n - 60, "user_id": "owner"})
        # ── unmigratable classes ──
        self.seed("hook-1", "event_hook", "ok",
                  params={"text": "dip"},
                  meta={"cooldown_s": 300},
                  hook={"event_type": "price",
                        "conditions": {"price": {"lt": 100}},
                        "max_triggers": 3})
        self.seed("closure-1", "cron", "social.shorts_publisher",
                  cron={"expr": "*/30 * * * *"})
        self.seed("running-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "run"}, status="running",
                  cron={"expr": "0 9 * * *"})
        self.seed("corrupt-1", "cron", "__trigger_fire__",
                  raw_params="{not json", cron={"expr": "0 9 * * *"})
        self.seed("weird-status", "cron", "__trigger_fire__",
                  params={"trigger_id": "w"}, status="failed",
                  cron={"expr": "0 9 * * *"})
        self.seed("exhausted-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "ex"},
                  cron={"expr": "0 9 * * *", "max_runs": 2,
                        "run_count": 2})
        self.seed("bad-cron", "cron", "__trigger_fire__",
                  params={"trigger_id": "bad"},
                  cron={"expr": "0 0 31 2 *"})
        self.seed("bad-tz", "cron", "__trigger_fire__",
                  params={"trigger_id": "tz"},
                  meta={"tz": "Not/AZone"},
                  cron={"expr": "0 9 * * *"})
        self.seed("stale-rem", "reminder", "send_reminder",
                  reminder={"text": "too late", "due_at": n - 100000,
                            "user_id": "owner"})
        self.seed("skip-once", "one_time", "social.post_draft",
                  params={"draft_id": "skipme"},
                  meta={"run_at": n - 3600,
                        "missed_fire_policy": "skip",
                        "stale_after_s": 86400})
        # ── history: counted, never moved ──
        self.seed("old-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "old"}, status="cancelled",
                  cron={"expr": "0 9 * * *"})
        self.seed("done-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "done"}, status="migrated",
                  cron={"expr": "0 9 * * *"})

    def test_census_reconciles_and_preserves(self):
        self._seed_mix()
        canon = self.canon()
        before = legacy_store_status(self.db)
        self.assertEqual(before["live_rows"], 18)
        self.assertEqual(before["terminal_rows"], 1)
        self.assertEqual(before["migrated_rows"], 1)

        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        counts = result["counts"]
        self.assertTrue(counts["reconciled"], counts)
        self.assertEqual(counts["live"], 18)
        self.assertEqual(counts["migrated"], 8, result["migrated"])
        self.assertEqual(counts["already"], 0)
        self.assertEqual(counts["unmigrated"], 10)
        self.assertEqual(
            result["classes"],
            {"event_hook_no_timed_twin": 1,
             "closure_action_no_tool_twin": 1,
             "in_flight_or_quarantined": 1,
             "corrupt_row": 1, "unknown_status": 1, "exhausted": 1,
             "invalid_schedule": 1, "invalid_timezone": 1,
             "missed_skip": 2})

        jobs = {j["name"]: j for j in canon.list_jobs()}
        # cron + semantic name/spec, exact payload
        self.assertEqual(jobs["trigger:abc"]["spec"], "cron 0 9 * * MON")
        self.assertEqual(self.payload_of("trigger:abc"),
                         {"tool": "__trigger_fire__",
                          "args": {"trigger_id": "abc"}})
        # RRULE migrated as rrule, not as a bogus cron
        self.assertEqual(jobs["trigger:r1"]["kind"], "rrule")
        self.assertIn("FREQ=MONTHLY", jobs["trigger:r1"]["spec"])
        # paused stays disabled; skip_dates -> blackout; caveats named
        self.assertFalse(jobs["paused-1"]["enabled"])
        self.assertEqual(jobs["paused-1"]["blackout_dates"],
                         ["2026-12-25"])
        caveat_text = " ".join(c["note"] for c in result["caveats"])
        for needle in ("max_runs", "goal_id", "quiet-hours",
                       "jitter", "nag", "catch-up", "re-anchors"):
            self.assertIn(needle, caveat_text)
        # max_runs with one remaining -> one-shot, not recurring
        self.assertEqual(jobs["trigger:last"]["kind"], "at")
        # overdue catch-up + nag expansion are real extra jobs
        self.assertIn("trigger:od [overdue-1 catch-up]", jobs)
        self.assertIn("reminder: water plants [rem-nag nag 1]", jobs)
        self.assertIn("reminder: water plants [rem-nag nag 2]", jobs)
        self.assertIn("reminder: already due", jobs)
        self.assertIn("draft post d1", jobs)

        # unmigrated originals untouched; migrated marked; history kept
        for tid in ("hook-1", "closure-1", "corrupt-1", "stale-rem"):
            self.assertEqual(self.legacy_status(tid), "pending", tid)
        self.assertEqual(self.legacy_status("running-1"), "running")
        self.assertEqual(self.legacy_status("trigger:abc"), "migrated")
        self.assertEqual(self.legacy_status("old-1"), "cancelled")
        after = legacy_store_status(self.db)
        self.assertEqual(after["live_rows"], 10)
        self.assertEqual(after["migrated_rows"], 1 + 8)
        self.assertEqual(after["terminal_rows"], 1)

        # journal preserves full originals incl. hook conditions
        journal = {e["task_id"]: e for e in migration_journal(self.db)}
        self.assertEqual(len(journal), 18)
        hook_snap = journal["hook-1"]["snapshot"]
        self.assertEqual(json.loads(hook_snap["hook_conditions"]),
                         {"price": {"lt": 100}})
        self.assertEqual(journal["paused-1"]["snapshot"]["cron_goal_id"],
                         "goal-9")
        self.assertEqual(journal["hook-1"]["class"],
                         "event_hook_no_timed_twin")

        # exactly-once: re-run moves nothing, creates no duplicates
        names_before = sorted(jobs)
        again = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(again["counts"]["migrated"], 0)
        self.assertEqual(again["counts"]["already"], 0)
        self.assertEqual(again["counts"]["unmigrated"], 10)
        self.assertTrue(again["counts"]["reconciled"])
        self.assertEqual(sorted(j["name"] for j in canon.list_jobs()),
                         names_before)

    def test_dry_run_writes_nothing(self):
        self._seed_mix()
        canon = self.canon()
        result = migrate_legacy_jobs(self.db, canon, dry_run=True,
                                     now=time.time())
        self.assertTrue(result["counts"]["reconciled"])
        self.assertEqual(result["counts"]["migrated"], 8)
        self.assertEqual(result["counts"]["unmigrated"], 10)
        self.assertEqual(canon.list_jobs(), [])
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 18)
        for table in ("scheduler_migration_journal",
                      "scheduler_migrations",
                      "scheduler_migration_lock"):
            row = self.db.query_one(
                "SELECT 1 AS ok FROM sqlite_master WHERE type='table' "
                "AND name = ?", (table,))
            self.assertIsNone(row, f"dry-run created {table}")


class ExactlyOnceTests(_Base):
    def test_crash_recovery_already_not_conflict_not_duplicate(self):
        # Canonical job exists (a prior run created it, then died
        # before marking the legacy row); payload is hidden from
        # list_jobs, so this pins DB payload verification.
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * 1"})
        canon = self.canon()
        canon.add("trigger:abc", "cron 0 9 * * MON", "tool",
                  {"tool": "__trigger_fire__",
                   "args": {"trigger_id": "abc"}})
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result["already"]), 1, result)
        self.assertEqual(result["migrated"], [])
        self.assertEqual(result["unmigrated"], [])
        self.assertEqual(len(canon.list_jobs()), 1)
        self.assertEqual(self.legacy_status("trigger:abc"), "migrated")

    def test_name_conflict_never_overwrites(self):
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * *"})
        canon = self.canon()
        canon.add("trigger:abc", "cron 0 12 * * *", "tool",
                  {"tool": "__trigger_fire__",
                   "args": {"trigger_id": "abc"}})
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result["unmigrated"]), 1)
        self.assertEqual(result["unmigrated"][0]["class"],
                         "name_conflict")
        jobs = {j["name"]: j for j in canon.list_jobs()}
        self.assertEqual(jobs["trigger:abc"]["spec"], "cron 0 12 * * *")
        self.assertEqual(self.legacy_status("trigger:abc"), "pending")

    def test_same_text_reminders_stay_distinct(self):
        self.seed("r1", "reminder", "send_reminder",
                  reminder={"text": "call mom",
                            "due_at": self.now + 3600,
                            "user_id": "alice"})
        self.seed("r2", "reminder", "send_reminder",
                  reminder={"text": "call mom",
                            "due_at": self.now + 3600,
                            "user_id": "bob"})
        canon = self.canon()
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result["migrated"]), 2, result)
        names = {j["name"] for j in canon.list_jobs()}
        self.assertEqual(
            names, {"reminder: call mom", "reminder: call mom [r2]"})
        users = {self.payload_of(n).get("legacy_user_id") for n in names}
        self.assertEqual(users, {"alice", "bob"})

    def test_lock_held_moves_nothing_stale_lock_stolen(self):
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * *"})
        canon = self.canon()
        self.db.execute(
            "CREATE TABLE scheduler_migration_lock ("
            "id INTEGER PRIMARY KEY CHECK (id = 1), "
            "run_id TEXT NOT NULL, acquired_at REAL NOT NULL)")
        self.db.execute(
            "INSERT INTO scheduler_migration_lock VALUES (1, 'other', ?)",
            (time.time(),))
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(result["classes"], {"migration_locked": 1})
        self.assertTrue(result["counts"]["reconciled"])
        self.assertEqual(canon.list_jobs(), [])
        self.assertEqual(self.legacy_status("trigger:abc"), "pending")
        # stale lock: stolen, migration proceeds (never blocks forever)
        self.db.execute(
            "UPDATE scheduler_migration_lock SET acquired_at = ?",
            (time.time() - 100000,))
        result2 = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result2["migrated"]), 1, result2)

    def test_paused_without_disable_path_is_unmigrated(self):
        self.seed("paused-1", "cron", "__trigger_fire__",
                  params={"trigger_id": "p"}, status="paused",
                  cron={"expr": "0 9 * * *"})

        class NoDisable:
            def __init__(self):
                self.jobs = {}

            def list_jobs(self):
                return [dict(j) for j in self.jobs.values()]

            def add(self, name, spec, payload_kind, payload, **kw):
                self.jobs[name] = {"id": name, "name": name,
                                   "spec": spec,
                                   "payload_kind": payload_kind,
                                   "payload": dict(payload)}
                return dict(self.jobs[name])

            def remove(self, job_id):
                return self.jobs.pop(job_id, None) is not None

        fake = NoDisable()
        result = migrate_legacy_jobs(self.db, fake, now=time.time())
        self.assertEqual(len(result["unmigrated"]), 1)
        self.assertEqual(result["unmigrated"][0]["class"],
                         "paused_preservation_failed")
        self.assertEqual(fake.jobs, {})  # created job removed again
        self.assertEqual(self.legacy_status("paused-1"), "paused")


class RollbackTests(_Base):
    def test_rollback_restores_and_is_idempotent(self):
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * *"})
        self.seed("rem-1", "reminder", "send_reminder", status="paused",
                  meta={"nag_every_s": 600, "max_nags": 1},
                  reminder={"text": "stretch",
                            "due_at": self.now + 3600,
                            "user_id": "owner"})
        # pre-existing canonical job -> 'already', must survive rollback
        self.seed("trigger:pre", "cron", "__trigger_fire__",
                  params={"trigger_id": "pre"},
                  cron={"expr": "0 10 * * *"})
        canon = self.canon()
        canon.add("trigger:pre", "cron 0 10 * * *", "tool",
                  {"tool": "__trigger_fire__",
                   "args": {"trigger_id": "pre"}})
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result["migrated"]), 2, result)
        self.assertEqual(len(result["already"]), 1)
        names = {j["name"] for j in canon.list_jobs()}
        self.assertIn("reminder: stretch [rem-1 nag 1]", names)

        dry = rollback_legacy_migration(self.db, canon, dry_run=True)
        self.assertEqual(dry["counts"]["rolled_back"], 3)
        self.assertEqual({j["name"] for j in canon.list_jobs()}, names)

        back = rollback_legacy_migration(self.db, canon)
        self.assertTrue(back["counts"]["reconciled"], back)
        self.assertEqual(back["counts"]["rolled_back"], 3)
        self.assertEqual(back["counts"]["refused"], 0)
        remaining = {j["name"] for j in canon.list_jobs()}
        self.assertEqual(remaining, {"trigger:pre"})  # already survives
        self.assertEqual(self.legacy_status("trigger:abc"), "pending")
        self.assertEqual(self.legacy_status("rem-1"), "paused")
        self.assertEqual(self.legacy_status("trigger:pre"), "pending")
        ledger = self.db.query("SELECT task_id FROM scheduler_migrations")
        self.assertEqual(ledger, [])
        # idempotent: second rollback is a no-op
        again = rollback_legacy_migration(self.db, canon)
        self.assertEqual(again["counts"]["entries"], 0)
        # and the rows can migrate again cleanly after rollback
        redo = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(redo["migrated"]), 2, redo)
        self.assertEqual(len(redo["already"]), 1)

    def test_rollback_refuses_diverged_unless_forced(self):
        self.seed("trigger:abc", "cron", "__trigger_fire__",
                  params={"trigger_id": "abc"},
                  cron={"expr": "0 9 * * *"})
        canon = self.canon()
        migrate_legacy_jobs(self.db, canon, now=time.time())
        # owner edits the migrated job's payload in the store
        self.db.execute(
            "UPDATE schedule_jobs SET payload = ? WHERE name = ?",
            (json.dumps({"tool": "__trigger_fire__",
                         "args": {"trigger_id": "edited"}}),
             "trigger:abc"))
        back = rollback_legacy_migration(self.db, canon)
        self.assertEqual(back["counts"]["refused"], 1, back)
        self.assertEqual(self.legacy_status("trigger:abc"), "migrated")
        forced = rollback_legacy_migration(self.db, canon, force=True)
        self.assertEqual(forced["counts"]["rolled_back"], 1)
        self.assertEqual(canon.list_jobs(), [])
        self.assertEqual(self.legacy_status("trigger:abc"), "pending")


class QuietHoursTests(_Base):
    def test_one_shot_quiet_shift_is_exact(self):
        # Tomorrow 23:30 UTC inside 23:00-07:00 -> next 07:00 UTC.
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)
                    ).replace(hour=23, minute=30, second=0,
                              microsecond=0)
        self.seed("once-1", "one_time", "social.post_draft",
                  params={"draft_id": "q"},
                  meta={"run_at": tomorrow.timestamp(), "tz": "UTC",
                        "quiet_hours": ["23:00", "07:00"]})
        canon = self.canon()
        result = migrate_legacy_jobs(self.db, canon, now=time.time())
        self.assertEqual(len(result["migrated"]), 1, result)
        job = canon.list_jobs()[0]
        expected = (tomorrow + timedelta(days=1)).replace(
            hour=7, minute=0).timestamp()
        self.assertAlmostEqual(job["next_run"], expected, delta=2)


class RecurrenceTruthTests(unittest.TestCase):
    def test_one_parser_truth_identity(self):
        # The canonical engine delegates INTO recurrence: same class
        # object, not a reimplementation.
        self.assertIs(agent_mod.CronSpec, recurrence.CronSpec)
        self.assertIs(agent_mod._rec_parse_rrule,
                      recurrence.parse_rrule)
        self.assertIs(agent_mod._rec_next_cron, recurrence.next_cron)
        kind, detail = agent_mod.parse_schedule_spec("cron 0 9 * * MON")
        self.assertEqual(kind, "cron")
        self.assertEqual(recurrence.CronSpec(detail),
                         recurrence.CronSpec("0 9 * * 1"))

    def test_semantic_equivalence(self):
        eq = recurrence.cron_expressions_equivalent
        self.assertTrue(eq("0 9 * * MON", "0 9 * * 1"))
        self.assertTrue(eq("0 9 * JAN *", "0 9 * 1 *"))
        self.assertTrue(eq("@daily", "0 0 * * *"))
        self.assertTrue(eq("*/15 * * * *", "0,15,30,45 * * * *"))
        self.assertTrue(eq("0 9 * * *", "0 9 1-31 * *"))
        self.assertTrue(eq("0 9 L * *", "0 9 L * *"))
        # dom/dow OR semantics: full dom + MON is daily, not Mondays
        self.assertFalse(eq("0 9 1-31 * MON", "0 9 * * MON"))
        self.assertFalse(eq("0 9 * * MON", "0 9 * * TUE"))
        self.assertFalse(eq("garbage", "garbage"))
        self.assertEqual(
            hash(recurrence.CronSpec("0 9 * * MON")),
            hash(recurrence.CronSpec("0 9 * * 1")))
        self.assertTrue(recurrence.rrule_expressions_equivalent(
            "RRULE:BYDAY=MO;FREQ=WEEKLY", "FREQ=WEEKLY;BYDAY=MO"))
        self.assertFalse(recurrence.rrule_expressions_equivalent(
            "FREQ=WEEKLY;COUNT=2", "FREQ=WEEKLY;COUNT=3"))


class DeletionReadinessTests(_Base):
    def test_fail_closed_gates(self):
        verdict = deletion_readiness()
        self.assertFalse(verdict["deletable_now"])
        self.assertGreaterEqual(len(verdict["blockers"]), 3)
        self.seed("hook-1", "event_hook", "ok",
                  hook={"event_type": "price"})
        verdict2 = deletion_readiness(
            self.db, production_imports=0, test_imports=16)
        self.assertFalse(verdict2["deletable_now"])
        self.assertTrue(any("test file" in b
                            for b in verdict2["blockers"]))
        self.assertTrue(any("live legacy" in b
                            for b in verdict2["blockers"]))
        # all gates proven clear -> deletable (empty store here)
        self.db.execute("DELETE FROM scheduled_tasks")
        self.db.execute("DELETE FROM event_hooks")
        verdict3 = deletion_readiness(
            self.db, production_imports=0, test_imports=0)
        self.assertTrue(verdict3["deletable_now"], verdict3)


if __name__ == "__main__":
    unittest.main()
