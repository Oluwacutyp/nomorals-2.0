"""Storage round B — surfaces + housekeeping.

Health core (read-only, both backup systems labelled), retention
housekeeping legs, brain-tool registration + call, ``/storage`` chat
handler, ``nm storage`` CLI dispatch, doctor read-only default,
coordinator cadence/retention config.
"""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from nomorals.core.config import Settings
from nomorals.storage.db import Database
from nomorals.storage.health import (
    ensure_housekeeping_job,
    run_housekeeping,
    storage_health,
)


def _settings(tmp: Path) -> Settings:
    settings = Settings(home=str(tmp))
    settings.ensure_dirs()
    return settings


class HealthCoreTests(unittest.TestCase):
    def test_health_on_unmigrated_db_does_not_mutate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "fresh.db")
            before = db.tables()
            data = storage_health(db, _settings(Path(tmp)))
            self.assertEqual(db.tables(), before)  # no migrate on read
            self.assertEqual(data["migrations"]["current_version"], 0)
            self.assertGreater(data["migrations"]["pending_count"], 0)
            self.assertIn("local", data["backups"])
            self.assertIn("coordinator", data["backups"])
            db.close()

    def test_health_migrated_full_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            db = Database(settings.db_path)
            db.migrate()
            data = storage_health(db, settings, full=True)
            self.assertEqual(data["database"]["integrity"], "ok")
            self.assertEqual(data["database"]["foreign_key_violations"], [])
            self.assertEqual(data["migrations"]["pending_count"], 0)
            self.assertEqual(
                data["migrations"]["current_version"],
                data["migrations"]["latest_version"])
            self.assertGreater(data["database"]["table_count"], 10)
            self.assertTrue(data["database"]["largest_tables"])
            db.close()


class HousekeepingTests(unittest.TestCase):
    def test_purges_expired_kv_and_old_finished_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            # No local backup leg noise in this test.
            settings.backup.interval_seconds = 0
            db = Database(settings.db_path)
            db.migrate()
            now = time.time()
            db.execute(
                "INSERT INTO kv_store (key, value, kind, updated_at, "
                "expires_at) VALUES ('dead', '1', 'json', ?, ?)",
                (now - 100, now - 10))
            db.execute(
                "INSERT INTO kv_store (key, value, kind, updated_at, "
                "expires_at) VALUES ('live', '1', 'json', ?, NULL)",
                (now,))
            for job_id, status, updated in (
                    ("old-done", "done", now - 30 * 86400),
                    ("new-done", "done", now),
                    ("ready", "ready", now - 30 * 86400)):
                db.execute(
                    "INSERT INTO work_queue (id, topic, status, "
                    "created_at, updated_at) VALUES (?, 't', ?, ?, ?)",
                    (job_id, status, updated, updated))
            dry = run_housekeeping(db, settings, dry_run=True)
            self.assertEqual(dry["legs"]["queue_finished"]["would_purge"], 1)
            self.assertIsNotNone(db.query_one(
                "SELECT key FROM kv_store WHERE key='dead'"))
            report = run_housekeeping(db, settings)
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["legs"]["kv_expired"]["purged"], 1)
            self.assertEqual(report["legs"]["queue_finished"]["purged"], 1)
            self.assertIsNone(db.query_one(
                "SELECT key FROM kv_store WHERE key='dead'"))
            self.assertIsNotNone(db.query_one(
                "SELECT key FROM kv_store WHERE key='live'"))
            remaining = {r["id"] for r in db.query(
                "SELECT id FROM work_queue")}
            self.assertEqual(remaining, {"new-done", "ready"})
            db.close()

    def test_ensure_housekeeping_job_idempotent_and_off(self) -> None:
        class FakeScheduler:
            def __init__(self) -> None:
                self.jobs: list[dict] = []

            def list_jobs(self):
                return list(self.jobs)

            def add(self, name, spec, kind, payload, **kwargs):
                job = {"id": str(len(self.jobs) + 1), "name": name,
                       "spec": spec, "payload": payload, "kwargs": kwargs}
                self.jobs.append(job)
                return job

            def remove(self, ref):
                self.jobs = [j for j in self.jobs if j["id"] != ref]
                return True

        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            context = SimpleNamespace(settings=settings)
            sched = FakeScheduler()
            out = ensure_housekeeping_job(context, scheduler=sched)
            self.assertTrue(out["scheduled"])
            self.assertTrue(sched.jobs[0]["kwargs"]["routine"])
            out = ensure_housekeeping_job(context, scheduler=sched)
            self.assertTrue(out["already_scheduled"])
            settings.storage.housekeeping_interval_seconds = 0
            out = ensure_housekeeping_job(context, scheduler=sched)
            self.assertFalse(out["scheduled"])
            self.assertEqual(sched.jobs, [])


class BrainToolTests(unittest.TestCase):
    def test_storage_and_backup_tools_register_and_call(self) -> None:
        from nomorals.tools import backup as backup_tools

        class FakeRegistry:
            def __init__(self, context) -> None:
                self.context = context
                self.tools: dict = {}
                self.caps: dict = {}

            def register(self, name, **kwargs):
                def deco(fn):
                    self.tools[name] = fn
                    self.caps[name] = kwargs.get("capability")
                    return fn
                return deco

        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            db = Database(settings.db_path)
            db.migrate()
            context = SimpleNamespace(settings=settings, db=db)
            registry = FakeRegistry(context)
            backup_tools.register(registry)
            for name in ("storage_status", "storage_check",
                         "storage_vacuum", "storage_prune",
                         "backup_now", "backup_list", "backup_verify",
                         "__storage_housekeeping_tick__",
                         "__backup_tick__", "__backup_drill__"):
                self.assertIn(name, registry.tools)
            self.assertEqual(registry.caps["storage_status"], "db.read")
            self.assertEqual(registry.caps["storage_vacuum"], "db.admin")
            self.assertEqual(registry.caps["backup_now"], "sys.backup")
            status = registry.tools["storage_status"]()
            self.assertIn("backups", status)
            made = registry.tools["backup_now"](system="local")
            self.assertTrue(made["ok"], made)
            listed = registry.tools["backup_list"]()
            self.assertEqual(listed["backups"]["local"]["count"], 1)
            verified = registry.tools["backup_verify"](system="local")
            self.assertTrue(verified["ok"], verified)
            self.assertEqual(verified["system"], "local")
            bad = registry.tools["backup_verify"](system="nope")
            self.assertFalse(bad["ok"])
            db.close()


class ChatAndCliTests(unittest.TestCase):
    def test_storage_chat_handler_and_confirm_gates(self) -> None:
        from nomorals.agents.partner.runtime_storage import (
            RuntimeStorageMixin)

        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            db = Database(settings.db_path)
            db.migrate()
            mixin = object.__new__(RuntimeStorageMixin)
            mixin.context = SimpleNamespace(settings=settings, db=db)
            reply = mixin._control_storage("")
            text = getattr(reply, "text", reply)
            datas = {data for row in (getattr(reply, "buttons", None)
                                      or []) for _label, data in row}
            self.assertIn("storage", text)
            # Next actions ride as tappable buttons (wave 64).
            self.assertIn("storage check full", datas)
            self.assertIn("backup[local]", text)
            self.assertIn("backup[coordinator]", text)
            confirm = mixin._control_storage("vacuum")
            self.assertIn("confirm", getattr(confirm, "text", confirm))
            cdatas = {data for row in (getattr(confirm, "buttons", None)
                                       or []) for _label, data in row}
            self.assertIn("storage vacuum yes", cdatas)
            prune = mixin._control_storage("prune")
            self.assertIn("dry-run", getattr(prune, "text", prune))
            db.close()

    def test_nm_storage_status_via_dispatch(self) -> None:
        from nomorals.cmdline.commands.storage import _cmd_storage

        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            db = Database(settings.db_path)
            db.migrate()
            context = SimpleNamespace(settings=settings, db=db)
            args = argparse.Namespace(task=["status"], json=True,
                                      dry_run=False)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = _cmd_storage(args, context)
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertIn("migrations", payload)
            self.assertIn("coordinator", payload["backups"])
            db.close()

    def test_doctor_does_not_migrate_by_default(self) -> None:
        from nomorals.cmdline.commands.doctor import _cmd_doctor

        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp))
            args = argparse.Namespace(json=True, build_native=False,
                                      live=False, migrate=False)
            out = io.StringIO()
            with redirect_stdout(out):
                _cmd_doctor(args, settings)
            raw = out.getvalue()
            payload = json.loads(raw[raw.index("{"):])
            self.assertEqual(payload["database"]["schema_version"], 0)
            self.assertGreater(
                payload["database"]["pending_migrations"], 0)
            self.assertEqual(payload["database"]["migrated_by_doctor"], [])


class CoordinatorConfigTests(unittest.TestCase):
    def test_cadence_and_retention_from_settings(self) -> None:
        from nomorals.backup.coordinator import (
            BackupCoordinator, schedule_specs)
        from nomorals.backup.policy import select_keepers

        settings = Settings(home="/tmp")
        settings.backup.coordinator_cron = "30 4 * * *"
        specs = schedule_specs(settings)
        self.assertEqual(specs[0]["recurrence"]["spec"], "30 4 * * *")
        settings.backup.coordinator_keep_last = 3
        retention = BackupCoordinator.retention_from_settings(settings)
        self.assertEqual(retention["keep_last"], 3)
        entries = [{"backup_id": f"backup-{i}", "created_at": float(i)}
                   for i in range(5)]
        keepers = select_keepers(entries, keep_last=-1, keep_daily=0,
                                 keep_monthly=0, now=10.0)
        self.assertEqual(len(keepers), 5)  # negative = unlimited


if __name__ == "__main__":
    unittest.main()
