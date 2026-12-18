"""Migration 95 collision: scheduler branch vs main.

Both branches claimed version 95 — ``scheduler_engine_root`` on
feat/scheduler, ``media_queue_chat_id`` on main.  At the merge the
scheduler migration was renumbered to 96 (fn unchanged).  A database
that booted the scheduler branch records version 95 as
``scheduler_engine_root`` with that fn's checksums; the runner must
renumber that known row 95 -> 96 (audited) and then apply main's
v95, instead of refusing to migrate and bricking boot.  A v95 row
with any other name/hash still refuses.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from nomorals.core.errors import MigrationError
from nomorals.storage.db import Database
from nomorals.storage.migrations import (
    LATEST_MIGRATION_VERSION,
    MIGRATIONS,
    latest_version,
)
from nomorals.storage.schema import MigrationRunner

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None

_V95 = next(m for m in MIGRATIONS if m.version == 95)
_V96 = next(m for m in MIGRATIONS if m.version == 96)


def _columns(db: Database, table: str) -> set[str]:
    return {str(row["name"]) for row in db.query(f"PRAGMA table_info({table})")}


class _FileDbTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(dir=_TEST_TMPDIR)
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "test.db"

    def make_db(self) -> Database:
        db = Database(self.path)
        self.addCleanup(db.close)
        return db

    def _scheduler_v95_db(self) -> Database:
        """Fresh-migrated, then rewound to the scheduler-branch shape:
        v95 recorded as scheduler_engine_root (v96's checksums), no
        v96 row, and media_queue without chat_id (main's v95 never
        ran there)."""
        db = self.make_db()
        db.migrate()
        # Inside a transaction so the DDL routes to the write agents
        # (bare ALTER/DROP would run on the caller's read connection
        # and the migrator would not see it).
        with db.transaction():
            db.execute("DELETE FROM schema_migrations WHERE version = 96")
            db.execute(
                "UPDATE schema_migrations SET name = ?, checksum = ?, "
                "source_checksum = ? WHERE version = 95",
                (_V96.name, _V96.checksum, _V96.source_checksum),
            )
            db.execute("DROP INDEX IF EXISTS idx_media_queue_chat")
            db.execute("ALTER TABLE media_queue DROP COLUMN chat_id")
        return db


class TestV95Renumber(_FileDbTest):
    def test_versions_are_unique_and_ordered(self) -> None:
        versions = [m.version for m in MIGRATIONS if not m.repeatable]
        self.assertEqual(versions, sorted(set(versions)))
        self.assertEqual(_V95.name, "media_queue_chat_id")
        self.assertEqual(_V96.name, "scheduler_engine_root")
        # Slice 54: the 96 literal becomes the shared constant
        # (LATEST_MIGRATION_VERSION, derived from the migration list
        # itself) so the next migration cannot stale this file.
        self.assertEqual(latest_version(), LATEST_MIGRATION_VERSION)

    def test_scheduler_v95_row_renumbers_and_media_v95_applies(self) -> None:
        db = self._scheduler_v95_db()
        self.assertNotIn("chat_id", _columns(db, "media_queue"))
        summary = db.migrate()
        self.assertEqual(summary.version, latest_version())
        self.assertIn(_V95.label, summary.applied)
        self.assertNotIn(_V96.label, summary.applied)
        # Both migrations now recorded under their merged numbers.
        rows = {int(r["version"]): r for r in db.query(
            "SELECT * FROM schema_migrations WHERE version IN (95, 96)")}
        self.assertEqual(rows[95]["name"], "media_queue_chat_id")
        self.assertEqual(rows[95]["source_checksum"], _V95.source_checksum)
        self.assertEqual(rows[96]["name"], "scheduler_engine_root")
        self.assertEqual(rows[96]["source_checksum"], _V96.source_checksum)
        # Main's v95 actually ran; scheduler columns survived.
        self.assertIn("chat_id", _columns(db, "media_queue"))
        self.assertIn("firing_claim", _columns(db, "schedule_jobs"))
        # The renumber is audited, once; a second migrate is a no-op.
        runner = MigrationRunner(db)
        events = [e for e in runner.audit_history()
                  if e.get("action") == "renumber"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["operator"], "auto-v95-renumber")
        self.assertEqual(db.migrate().applied, [])
        self.assertEqual(
            [e for e in runner.audit_history()
             if e.get("action") == "renumber"], events)

    def test_main_v95_db_applies_v96_normally(self) -> None:
        db = self.make_db()
        db.migrate()
        db.execute("DELETE FROM schema_migrations WHERE version = 96")
        summary = db.migrate()
        self.assertEqual(summary.applied, [_V96.label])
        self.assertEqual(summary.version, latest_version())

    def test_unknown_v95_hash_still_refuses(self) -> None:
        db = self._scheduler_v95_db()
        db.execute(
            "UPDATE schema_migrations SET checksum = ?, "
            "source_checksum = ? WHERE version = 95",
            ("deadbeefdeadbeef", "deadbeefdeadbeef"),
        )
        with self.assertRaises(MigrationError):
            db.migrate()
        row = db.query_one(
            "SELECT name FROM schema_migrations WHERE version = 95")
        assert row is not None
        self.assertEqual(row["name"], "scheduler_engine_root")
