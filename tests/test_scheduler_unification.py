"""Scheduler unification (games-classes slice 2): one scheduler, one store.

Proves the census fix #1 landing:

* the legacy user scheduler is constructed in NO production path
  (the context-less ``TriggerEngine`` builds an owned canonical
  scheduler); it remains only as migration source + legacy tests;
* schedule triggers wire onto the canonical agent scheduler as
  ``__trigger_fire__`` tool jobs, and the engine never starts or
  stops the shared canonical loop;
* ``__trigger_fire__`` fires a trigger through the live engine;
* legacy store rows migrate onto the canonical engine (or are
  reported with a reason, never silently dropped), idempotently;
* ``backup/coordinator.register_jobs`` lands on the canonical engine;
* ``health()`` is honest about the retired store on every surface
  (chat / CLI / brain tool all read the same dict).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import tempfile
import time
import unittest
import warnings
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents import scheduler as agent_mod
from nomorals.scheduler.facade import SchedulerFacade
from nomorals.scheduler.migration import (
    legacy_store_status,
    migrate_legacy_jobs,
)
from nomorals.storage.db import Database

FUTURE = time.time() + 3600


def _db_payload(db: Database, name: str) -> dict:
    """Raw payload JSON of a canonical job (list_jobs hides it)."""
    import json

    row = db.query_one(
        "SELECT payload FROM schedule_jobs WHERE name = ?", (name,))
    assert row is not None, f"no canonical job named {name!r}"
    return json.loads(row["payload"] or "{}")


def _tmpdir() -> str:
    """Scratch dir for file-backed test DBs.

    ``tempfile`` defaults to ``/tmp``, which is a small tmpfs here and
    is shared with concurrently running suites — a full ``/tmp``
    makes ``Database.migrate()`` fail with "database or disk is
    full". Fall back to a workspace scratch dir when ``/tmp`` is
    nearly full; per-test dirs are still removed in tearDown.
    """
    base = tempfile.gettempdir()
    try:
        free = shutil.disk_usage(base).free
    except OSError:
        free = 0
    if free < 256 * 1024 * 1024:
        alt = os.path.join(os.path.expanduser("~"), "workspace",
                           ".test-scratch")
        os.makedirs(alt, exist_ok=True)
        return alt
    return base


def _ctx(db: Database) -> SimpleNamespace:
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw: SimpleNamespace(
            ok=True, value="ok", error=None))
    return SimpleNamespace(db=db, tools=tools,
                           settings=SimpleNamespace(), extras={})


def _legacy(db: Database):
    """Legacy user scheduler (deprecated — warnings suppressed here)."""
    from nomorals.scheduler.scheduler import Scheduler as LegacyScheduler

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return LegacyScheduler(db)


def _canonical(db: Database) -> agent_mod.Scheduler:
    return agent_mod.Scheduler(_ctx(db))


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="sched-unify-", dir=_tmpdir())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = Database(os.path.join(self.tmp, "test.db"))
        self.db.migrate()


# ── migration ────────────────────────────────────────────────────────────

class MigrationTests(_Base):
    def _seed_legacy(self):
        sched = _legacy(self.db)
        asyncio.run(sched.schedule_cron(
            "trigger:abc", "0 9 * * *", "__trigger_fire__",
            {"trigger_id": "abc"}))
        asyncio.run(sched.schedule_once(
            "post-draft-d1", FUTURE, "social.post_draft",
            {"draft_id": "d1", "platforms": []}))
        asyncio.run(sched.create_reminder(
            "Call mom", FUTURE, "user1"))
        asyncio.run(sched.schedule_cron(
            "weird-1", "0 10 * * *", "some.closure.action", {}))
        asyncio.run(sched.create_event_hook(
            "price", {"price": {"lt": 100}, "sym": "BTC"}, "ok",
            {"text": "dip"}))
        # Terminal history: created then cancelled — never migrated,
        # never resurrected.
        asyncio.run(sched.schedule_cron(
            "old-job", "0 11 * * *", "__trigger_fire__",
            {"trigger_id": "old"}))
        asyncio.run(sched.cancel_cron("old-job"))
        return sched

    def test_migrates_live_rows_reports_the_rest(self) -> None:
        self._seed_legacy()
        canon = _canonical(self.db)
        status_before = legacy_store_status(self.db)
        self.assertEqual(status_before["live_rows"], 5)
        self.assertEqual(status_before["terminal_rows"], 1)

        result = migrate_legacy_jobs(self.db, canon)
        self.assertFalse(result["dry_run"])
        self.assertEqual(len(result["migrated"]), 3)
        migrated_names = {m["canonical_name"] for m in result["migrated"]}
        self.assertEqual(migrated_names,
                         {"trigger:abc", "draft post d1",
                          "reminder: Call mom"})
        self.assertEqual(len(result["unmigrated"]), 2)
        reasons = {u["task_id"]: u["reason"] for u in result["unmigrated"]}
        self.assertIn("weird-1", reasons)  # unknown action: kept, listed
        self.assertTrue(any(u["task_id"] == "weird-1"
                            for u in result["unmigrated"]))

        # Canonical jobs are real and fireable.
        jobs = {j["name"]: j for j in canon.list_jobs()}
        trig = jobs["trigger:abc"]
        self.assertEqual(trig["payload_kind"], "tool")
        self.assertEqual(trig["spec"], "cron 0 9 * * *")
        self.assertEqual(
            _db_payload(self.db, "trigger:abc"),
            {"tool": "__trigger_fire__", "args": {"trigger_id": "abc"}})
        draft = jobs["draft post d1"]
        self.assertEqual(
            _db_payload(self.db, "draft post d1"),
            {"tool": "__draft_post__",
             "args": {"draft_id": "d1", "platforms": []}})
        reminder = jobs["reminder: Call mom"]
        self.assertEqual(reminder["payload_kind"], "message")
        self.assertIn("Call mom", str(_db_payload(self.db, "reminder: Call mom")))

        # Legacy rows are marked migrated; the ledger records them.
        status_after = legacy_store_status(self.db)
        self.assertEqual(status_after["live_rows"], 2)  # the unmigrated
        self.assertEqual(status_after["migrated_rows"], 3)
        self.assertEqual(status_after["terminal_rows"], 1)
        ledger = self.db.query(
            "SELECT task_id FROM scheduler_migrations")
        self.assertEqual(
            {r["task_id"] for r in ledger},
            {m["task_id"] for m in result["migrated"]})

        # Idempotent: a second run moves nothing new.
        again = migrate_legacy_jobs(self.db, canon)
        self.assertEqual(again["migrated"], [])
        self.assertEqual(again["already"], [])
        self.assertEqual(len(again["unmigrated"]), 2)

    def test_dry_run_writes_nothing(self) -> None:
        self._seed_legacy()
        canon = _canonical(self.db)
        result = migrate_legacy_jobs(self.db, canon, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertEqual(len(result["migrated"]), 3)
        self.assertEqual(canon.list_jobs(), [])
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 5)
        self.assertEqual(legacy_store_status(self.db)["migrated_rows"], 0)

    def test_empty_store_is_a_noop(self) -> None:
        canon = _canonical(self.db)
        result = migrate_legacy_jobs(self.db, canon)
        self.assertFalse(result["tables_present"])
        self.assertEqual(result["migrated"], [])
        self.assertEqual(result["unmigrated"], [])

    def test_conflict_never_overwrites_the_live_job(self) -> None:
        self._seed_legacy()
        canon = _canonical(self.db)
        # A live canonical job already owns this name on another cadence.
        canon.add("trigger:abc", "cron 0 12 * * *", "tool",
                  {"tool": "__trigger_fire__",
                   "args": {"trigger_id": "abc"}})
        result = migrate_legacy_jobs(self.db, canon)
        self.assertEqual(
            [m["canonical_name"] for m in result["migrated"]],
            ["draft post d1", "reminder: Call mom"])
        conflicts = [u for u in result["unmigrated"]
                     if u["task_id"] == "trigger:abc"]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("different schedule", conflicts[0]["reason"])
        # The legacy row survives untouched for a human to resolve.
        row = self.db.query_one(
            "SELECT status FROM scheduled_tasks WHERE task_id = ?",
            ("trigger:abc",))
        self.assertEqual(row["status"], "pending")


# ── triggers on the canonical engine ─────────────────────────────────────

class TriggerEngineCanonicalTests(_Base):
    def _engine(self, send=None):
        canon = _canonical(self.db)
        ctx = _ctx(self.db)
        ctx.scheduler_facade = SchedulerFacade(
            agent_scheduler=canon, backend="agent")
        from nomorals.triggers.engine import TriggerEngine

        sent: list = []
        engine = TriggerEngine(
            self.db, ctx,
            send_message=send or (lambda chat, text: sent.append((chat, text))))
        engine._sent = sent  # type: ignore[attr-defined]
        engine._canon = canon  # type: ignore[attr-defined]
        return engine

    def test_schedule_trigger_wires_onto_canonical(self) -> None:
        engine = self._engine()
        trigger = engine.add(
            "morning", "schedule", {"cron": "0 9 * * *"},
            "message", {"chat": "owner", "text": "good morning"})
        self.assertTrue(engine._scheduler_canonical)
        jobs = {j["name"]: j for j in engine._canon.list_jobs()}
        job = jobs.get(f"trigger:{trigger.id}")
        self.assertIsNotNone(job, "no canonical job for the trigger")
        self.assertEqual(job["payload_kind"], "tool")
        payload = _db_payload(self.db, f"trigger:{trigger.id}")
        self.assertEqual(payload["tool"], "__trigger_fire__")
        self.assertEqual(payload["args"], {"trigger_id": trigger.id})
        # No legacy rows for it — one store, not two.
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 0)
        # next_run comes from the shared recurrence engine.
        nxt = engine.next_run(trigger.id)
        self.assertIsInstance(nxt, float)
        self.assertGreater(nxt, time.time())

    def test_engine_start_stop_never_touch_the_shared_loop(self) -> None:
        # start() needs a file-backed DB (threads cannot share :memory:).
        engine = self._engine()
        canon = engine._canon
        canon.start()
        self.addCleanup(canon.stop)
        self.assertTrue(canon.running())
        engine.start()
        self.addCleanup(engine.stop)
        self.assertTrue(canon.running(),
                        "engine.start() must not stop the shared loop")
        engine.stop()
        self.assertTrue(canon.running(),
                        "engine.stop() must not stop the shared loop")
        engine.start()
        self.addCleanup(engine.stop)
        self.assertTrue(canon.running())

    def test_contextless_engine_uses_owned_canonical(self) -> None:
        # No production path constructs the legacy scheduler any
        # more: a context-less engine builds an owned minimal
        # context and wires onto the canonical ONE job store.
        from nomorals.core.policy import CapabilitySet
        from nomorals.triggers.engine import TriggerEngine

        sent: list = []
        engine = TriggerEngine(
            self.db,
            send_message=lambda chat, text: sent.append((chat, text)))
        sch = engine._ensure_scheduler()
        self.assertIsInstance(sch, agent_mod.Scheduler)
        self.assertTrue(engine._scheduler_canonical)
        self.assertTrue(engine._scheduler_owned)
        trigger = engine.add(
            "morning", "schedule", {"cron": "0 9 * * *"},
            "message", {"chat": "owner", "text": "good morning"})
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 0)
        jobs = {j["name"]: j for j in sch.list_jobs()}
        self.assertIn(f"trigger:{trigger.id}", jobs)
        self.assertEqual(engine.next_run(trigger.id) is not None, True)
        engine.start()
        self.addCleanup(engine.stop)
        self.assertTrue(sch.running())
        out = sch.context.tools.call(
            "__trigger_fire__", trigger_id=trigger.id,
            capabilities=CapabilitySet.all())
        self.assertTrue(out.ok, out.error)
        self.assertEqual(sent, [("owner", "good morning")])
        engine.stop()
        self.assertFalse(sch.running())

    def test_trigger_fire_tool_fires_through_the_live_engine(self) -> None:
        # Register ONLY the scheduling module: the full
        # register_builtins() walk (derive_all_needs_brain) takes
        # minutes, and it silently swallows a broken module into
        # _failed_modules — importing + registering the module
        # directly fails loudly instead.
        from nomorals.core.policy import Capability, CapabilitySet
        from nomorals.tools import scheduling as scheduling_tools
        from nomorals.tools.registry import ToolRegistry

        engine = self._engine()
        trigger = engine.add(
            "morning", "schedule", {"cron": "0 9 * * *"},
            "message", {"chat": "owner", "text": "good morning"})
        reg = ToolRegistry()
        reg.context = SimpleNamespace(
            db=self.db, settings=SimpleNamespace(),
            extras={"trigger_engine": engine, "scheduler": engine._canon})
        scheduling_tools.register(reg)
        self.assertIn("__trigger_fire__", reg._tools)
        # The scheduler fires this tool with exactly its declared
        # capability (grant_for_tool) — mirror that here.
        out = reg.call(
            "__trigger_fire__", trigger_id=trigger.id,
            capabilities=CapabilitySet.of(Capability.EXEC_CODE))
        self.assertTrue(out.ok, f"tool failed: {out.error}")
        self.assertEqual(engine._sent, [("owner", "good morning")])
        # And the history records the firing.
        self.assertEqual(engine.store.stats(trigger.id)["fired"], 1)

    def test_saved_search_registers_on_canonical(self) -> None:
        engine = self._engine()
        from nomorals.triggers.saved_search import register_saved_search

        status = register_saved_search(
            engine._ensure_scheduler(), sender_fn=lambda text: None,
            context=_ctx(self.db))
        self.assertNotIn("error", status)
        self.assertTrue(status.get("scheduled"))
        jobs = {j["name"]: j for j in engine._canon.list_jobs()}
        self.assertIn("saved search", jobs)
        self.assertEqual(
            _db_payload(self.db, "saved search"),
            {"tool": "__saved_search_tick__", "args": {}})


# ── backup register_jobs ─────────────────────────────────────────────────

class BackupRegisterJobsTests(unittest.TestCase):
    def test_register_jobs_lands_on_canonical_not_unified(self) -> None:
        from nomorals.backup.coordinator import register_jobs
        from nomorals.backup.jobs import (
            BACKUP_DAILY_JOB,
            BACKUP_DRILL_JOB,
        )

        class FakeScheduler:
            def __init__(self) -> None:
                self.jobs: list = []

            def list_jobs(self):
                return list(self.jobs)

            def add(self, name, spec, payload_kind, payload, **kwargs):
                job = {"id": f"job-{len(self.jobs) + 1}", "name": name,
                       "spec": spec, "payload_kind": payload_kind,
                       "payload": payload, "kwargs": kwargs}
                self.jobs.append(job)
                return job

        class FakeFacade:
            def __init__(self, agent) -> None:
                self.agent_scheduler = agent

        sched = FakeScheduler()
        out = register_jobs(FakeFacade(sched))
        self.assertEqual(len(out), 2)
        self.assertTrue(all(r["installed"] for r in out))
        self.assertEqual(
            {j["name"] for j in sched.jobs},
            {BACKUP_DAILY_JOB, BACKUP_DRILL_JOB})


# ── static guard: zero legacy construction sites ─────────────────────────

class LegacyConstructionGuardTests(unittest.TestCase):
    def test_legacy_scheduler_constructed_nowhere_in_production(self):
        """Production code must not construct the retired engine.

        Zero allowlisted sites: the context-less ``TriggerEngine``
        now builds an owned canonical scheduler.  Tests may still
        construct the legacy engine (they prove the migration);
        any production import is a regression to two engines.
        """
        root = Path(__file__).resolve().parent.parent / "nomorals"
        legacy_import = re.compile(
            r"from\s+(?:\.{1,3}scheduler\.scheduler"
            r"|nomorals\.scheduler\.scheduler)\s+import\b[^\n]*\bScheduler\b")
        package_import = re.compile(
            r"from\s+nomorals\.scheduler\s+import\b[^\n]*\bScheduler\b")
        hits: list[str] = []
        for path in sorted(root.rglob("*.py")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if legacy_import.search(text) or package_import.search(text):
                hits.append(str(path.relative_to(root)))
        self.assertEqual(hits, [])


# ── health honesty + CLI migrate ─────────────────────────────────────────

class HealthLegacyTests(_Base):
    def test_health_reports_legacy_rows_then_clears(self) -> None:
        legacy = _legacy(self.db)
        asyncio.run(legacy.schedule_cron(
            "trigger:abc", "0 9 * * *", "__trigger_fire__",
            {"trigger_id": "abc"}))
        canon = _canonical(self.db)
        health = canon.health()
        self.assertEqual(health["legacy_store"]["live_rows"], 1)
        self.assertTrue(any("nm schedule migrate" in (n or "")
                            for n in health.get("notes") or []))
        migrate_legacy_jobs(self.db, canon)
        health2 = canon.health()
        self.assertEqual(health2["legacy_store"]["live_rows"], 0)
        self.assertFalse(any("nm schedule migrate" in (n or "")
                             for n in health2.get("notes") or []))

    def test_cli_migrate_moves_rows(self) -> None:
        # Deliberately NOT build_context(with_tools=True): that runs
        # register_builtins() and its minutes-long derive_all_needs_brain
        # walk. ``nm schedule migrate`` only needs db + scheduler.
        from nomorals.cmdline.commands.schedule import _cmd_schedule
        from nomorals.cmdline.parser import _parser

        legacy = _legacy(self.db)
        asyncio.run(legacy.schedule_cron(
            "trigger:abc", "0 9 * * *", "__trigger_fire__",
            {"trigger_id": "abc"}))
        ctx = _ctx(self.db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_schedule(
                _parser().parse_args(["schedule", "migrate"]), ctx)
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("migrated: 1", out)
        self.assertIn("trigger:abc", out)
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 0)

    def test_cli_migrate_dry_run_writes_nothing(self) -> None:
        from nomorals.cmdline.commands.schedule import _cmd_schedule
        from nomorals.cmdline.parser import _parser

        legacy = _legacy(self.db)
        asyncio.run(legacy.schedule_cron(
            "trigger:abc", "0 9 * * *", "__trigger_fire__",
            {"trigger_id": "abc"}))
        ctx = _ctx(self.db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_schedule(
                _parser().parse_args(
                    ["schedule", "migrate", "--dry-run"]), ctx)
        self.assertEqual(rc, 0)
        self.assertIn("DRY RUN", buf.getvalue())
        self.assertEqual(legacy_store_status(self.db)["live_rows"], 1)


if __name__ == "__main__":
    unittest.main()
