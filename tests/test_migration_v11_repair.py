"""Migration v11 repair (CR-12 follow-up).

The CR-12 fix rewrote migration v11 in place — old v11 was SQL
``DROP TABLE achievements; CREATE TABLE ...`` (same for ``game_stats``),
new v11 is the copy-across Python fn. Any database that already applied
the old v11 stores its legacy 16-char source hash
(``5e780202d4110b9e``, the SHA-256 prefix of the old v11 SQL at base
``e6a9545``), so ``validate()`` refuses to migrate at all and Devon
cannot boot. The runner now blesses exactly that one known edit
automatically (verified stored hash, repaired fn, tables already in the
new schema) via the audited ``repair()`` path; every other mismatch
still refuses.

The old v11 already dropped the ``achievements`` / ``game_stats`` rows
when it first ran, so this repair un-bricks boot — it does not recover
the dropped rows.
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from nomorals.core.errors import MigrationError
from nomorals.storage.db import Database
from nomorals.storage.migrations import MIGRATIONS, latest_version
from nomorals.storage.schema import MigrationRunner

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None

#: Legacy 16-char prefix of the SHA-256 of the pre-CR-12 v11 SQL
#: (``_V11_FIX_ACHIEVEMENTS`` at base ``e6a9545``). Verified by hashing
#: that revision's SQL text, not guessed.
OLD_V11_HASH = "5e780202d4110b9e"

_NEW_V11 = next(m for m in MIGRATIONS if m.version == 11)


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

    def _legacy_v11_db(self) -> Database:
        """A database shaped like one that applied the OLD v11.

        Fresh-migrated (so the tables are in the new schema, exactly as
        old v11 left them — it created new-schema tables after dropping
        the rows), then the v11 bookkeeping row is rewritten to the
        legacy 16-char hash an old build stored.
        """
        db = self.make_db()
        db.migrate()
        db.execute(
            "UPDATE schema_migrations SET checksum = ?, source_checksum = ? "
            "WHERE version = 11",
            (OLD_V11_HASH, OLD_V11_HASH),
        )
        return db

    def _tamper(self, db: Database, version: int, value: str = "deadbeefdeadbeef") -> None:
        db.execute(
            "UPDATE schema_migrations SET checksum = ?, source_checksum = ? "
            "WHERE version = ?",
            (value, value, version),
        )


class TestV11LegacyRepair(_FileDbTest):
    def test_legacy_v11_row_migrates_and_records_repair_audit(self) -> None:
        db = self._legacy_v11_db()
        runner = MigrationRunner(db)
        self.assertEqual(
            runner.validate(MIGRATIONS),
            [
                "migration 0011_fix_achievements was modified after being applied "
                f"(stored source {OLD_V11_HASH}, now {_NEW_V11.source_checksum})"
            ],
        )
        summary = db.migrate()
        self.assertEqual(summary.applied, [])
        self.assertEqual(summary.version, latest_version())
        # The stored checksum was updated to the repaired definition.
        row = db.query_one(
            "SELECT checksum, source_checksum FROM schema_migrations WHERE version = 11"
        )
        assert row is not None
        self.assertEqual(row["source_checksum"], _NEW_V11.source_checksum)
        self.assertEqual(row["checksum"], _NEW_V11.checksum)
        # The blessing is audited, with the operator and reason recorded.
        events = [
            e for e in runner.audit_history()
            if e.get("action") == "repair" and e.get("version") == 11
        ]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["operator"], "auto-v11-repair")
        self.assertIn("CR-12", events[0]["reason"])
        # Second migrate is a clean no-op — the repair is not re-applied.
        self.assertEqual(db.migrate().applied, [])
        self.assertEqual(
            [e for e in runner.audit_history() if e.get("action") == "repair"],
            events,
        )

    def test_fresh_db_still_gets_copy_across_v11(self) -> None:
        db = self.make_db()
        summary = db.migrate()
        self.assertEqual(summary.version, latest_version())
        self.assertIn("player_key", _columns(db, "achievements"))
        self.assertNotIn("user_id", _columns(db, "achievements"))
        self.assertIn("player_key", _columns(db, "game_stats"))
        self.assertIn("created_at", _columns(db, "game_stats"))


class TestV11RepairRefuses(_FileDbTest):
    def test_unknown_v11_hash_still_refuses(self) -> None:
        db = self._legacy_v11_db()
        self._tamper(db, 11, "1234567890abcdef")
        with self.assertRaises(MigrationError) as ctx:
            db.migrate()
        self.assertIn("0011_fix_achievements", str(ctx.exception))
        # Nothing was blessed: the stored hash is untouched.
        row = db.query_one(
            "SELECT source_checksum FROM schema_migrations WHERE version = 11"
        )
        assert row is not None
        self.assertEqual(row["source_checksum"], "1234567890abcdef")

    def test_tampered_non_v11_migration_still_refuses(self) -> None:
        db = self._legacy_v11_db()
        self._tamper(db, 12)
        with self.assertRaises(MigrationError) as ctx:
            db.migrate()
        self.assertIn("0012_goals_project_id", str(ctx.exception))
        # The known v11 edit was NOT blessed as a side effect of the
        # other problem: its stored hash is still the legacy one.
        row = db.query_one(
            "SELECT source_checksum FROM schema_migrations WHERE version = 11"
        )
        assert row is not None
        self.assertEqual(row["source_checksum"], OLD_V11_HASH)
        self.assertEqual(
            [e for e in MigrationRunner(db).audit_history()
             if e.get("action") == "repair"],
            [],
        )

    def test_legacy_v11_row_but_tables_missing_still_refuses(self) -> None:
        db = self._legacy_v11_db()
        db.execute("DROP TABLE achievements")
        with self.assertRaises(MigrationError) as ctx:
            db.migrate()
        self.assertIn("0011_fix_achievements", str(ctx.exception))


class TestMigrateRepairScript(_FileDbTest):
    @staticmethod
    def _load_script():
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location(
            "migrate_repair", root / "scripts" / "migrate_repair.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_script_repairs_any_edited_migration_explicitly(self) -> None:
        # The operator escape hatch: a tampered non-v11 migration, which
        # the automatic path refuses, is blessable explicitly with a reason.
        db = self._legacy_v11_db()
        self._tamper(db, 12)
        db.close()
        script = self._load_script()
        rc = script.main([
            "--db", str(self.path),
            "--reason", "test: blessing a tampered v12 explicitly",
            "--operator", "test-operator",
        ])
        self.assertEqual(rc, 0)
        db2 = self.make_db()
        self.assertEqual(db2.migrate().applied, [])
        events = MigrationRunner(db2).audit_history()
        self.assertTrue(
            any(
                e.get("action") == "repair"
                and e.get("operator") == "test-operator"
                and "tampered v12" in e.get("reason", "")
                for e in events
            ),
            f"expected explicit repair audit event, got: {events}",
        )

    def test_script_requires_a_reason(self) -> None:
        script = self._load_script()
        with self.assertRaises(SystemExit):
            script.main(["--db", str(self.path)])


if __name__ == "__main__":
    unittest.main()
