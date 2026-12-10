"""Audit fixes — storage: CR-12 (v11 copy-across), H-12 (rollback modes),
H-13 (full SHA-256 + audited repair/apply), H-34/M-8 (FTS rebuild),
H-35 (incremental vector load)."""

from __future__ import annotations

import math
import unittest
from pathlib import Path
from unittest import mock

from nomorals.core.errors import MigrationError, StorageError
from nomorals.core.ids import new_id
from nomorals.storage.db import Database
from nomorals.storage.fts import FTSIndex
from nomorals.storage.migrations import MIGRATIONS
from nomorals.storage.schema import (
    Migration,
    MigrationRunner,
    generate_down,
)
from nomorals.storage.vectors import VectorStore, _pack

REPO = Path(__file__).resolve().parent.parent


def _v11_old_rows(db: Database) -> None:
    """Old-schema rows as they existed before v11 (pre-rebuild shape)."""
    db.execute(
        "INSERT INTO achievements (id, achievement_id, name, description, "
        "unlocked_at, user_id) VALUES "
        "('a1', 'first-win', 'First Win', 'desc', 123.0, 'player-1'),"
        "('a2', 'first-win', 'First Win', 'desc', 456.0, 'player-1'),"
        "('a3', 'explorer', 'Explorer', 'desc', 789.0, 'player-2')"
    )
    db.execute(
        "INSERT INTO game_stats (player_key, game_name, games_played, "
        "games_won, total_score, best_score, total_time, updated_at) "
        "VALUES ('player-1', 'arena', 5, 3, 100, 40, 12.5, 999.0)"
    )


class CR12Tests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.runner = MigrationRunner(self.db)

    def tearDown(self):
        self.db.close()

    def test_v11_preserves_rows_on_old_schema(self):
        self.runner.apply_all(MIGRATIONS, target=10)
        _v11_old_rows(self.db)
        self.runner.apply_all(MIGRATIONS)
        cols = {r["name"] for r in self.db.query("PRAGMA table_info(achievements)")}
        self.assertEqual(cols, {"player_key", "achievement_id", "unlocked_at"})
        rows = self.db.query(
            "SELECT player_key, achievement_id, unlocked_at FROM achievements "
            "ORDER BY player_key, achievement_id")
        # Duplicate (player, achievement) pairs merge; latest unlock wins.
        self.assertEqual(
            [(r["player_key"], r["achievement_id"], r["unlocked_at"]) for r in rows],
            [("player-1", "first-win", 456.0), ("player-2", "explorer", 789.0)])
        gs = self.db.query("SELECT * FROM game_stats")
        self.assertEqual(len(gs), 1)
        self.assertEqual(gs[0]["games_played"], 5)
        self.assertEqual(gs[0]["created_at"], 0)  # backfilled; old table had none
        self.assertTrue(self.db.table_exists("leaderboards"))

    def test_v11_unknown_shape_refuses_instead_of_destroying(self):
        self.runner.apply_all(MIGRATIONS, target=10)
        self.db.execute("DROP TABLE achievements")
        self.db.execute("CREATE TABLE achievements (id TEXT PRIMARY KEY)")
        # The runner wraps the fn's refusal in MigrationError.
        with self.assertRaises(MigrationError) as ctx:
            self.runner.apply_all(MIGRATIONS)
        self.assertIn("unknown schema", str(ctx.exception))

    def test_no_unguarded_drop_table_on_user_data(self):
        import inspect
        import re

        from nomorals.storage.migrations import _apply_v11_fix_achievements

        src = (REPO / "nomorals" / "storage" / "migrations.py").read_text()
        # No raw-SQL migration string drops a user-data table.
        for block in re.findall(r"_V\d+ = \"\"\"(.*?)\"\"\"", src, re.S):
            self.assertNotIn("DROP TABLE achievements", block)
            self.assertNotIn("DROP TABLE game_stats", block)
        # The v11 rebuild drops the old table only AFTER copying its
        # rows into a staging table (copy-across, not destroy-and-pray).
        fn_src = inspect.getsource(_apply_v11_fix_achievements)
        self.assertIn("achievements_new", fn_src)
        self.assertIn("game_stats_new", fn_src)
        self.assertLess(
            fn_src.index("INSERT INTO achievements_new"),
            fn_src.index('ex("DROP TABLE achievements")'))
        self.assertLess(
            fn_src.index("INSERT INTO game_stats_new"),
            fn_src.index('ex("DROP TABLE game_stats")'))
        # v11 is a function migration (inspect-then-rebuild), not raw SQL.
        self.assertIn('Migration(11, "fix_achievements", fn=', src)


class H12Tests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.runner = MigrationRunner(self.db)

    def tearDown(self):
        self.db.close()

    def test_rollback_unsupported_by_default(self):
        self.runner.apply_all(
            [Migration(1, "a", sql="CREATE TABLE t(x)")])
        with self.assertRaises(MigrationError) as ctx:
            self.runner.rollback(
                [Migration(1, "a", sql="CREATE TABLE t(x)")], to_version=0)
        self.assertIn("unsupported", str(ctx.exception))
        self.assertTrue(self.db.table_exists("t"))

    def test_rollback_explicit_down_additive(self):
        runner = MigrationRunner(self.db, rollback_mode="explicit-down")
        ms = [Migration(1, "a", sql="CREATE TABLE t(x)"),
              Migration(2, "b", sql="CREATE INDEX idx_t_x ON t(x)")]
        runner.apply_all(ms)
        rolled = runner.rollback(ms, to_version=1)
        self.assertEqual(rolled, ["0002"])
        self.assertEqual(runner.current_version(), 1)
        self.assertTrue(self.db.table_exists("t"))

    def test_rollback_explicit_down_without_down_refuses(self):
        runner = MigrationRunner(self.db, rollback_mode="explicit-down")
        ms = [Migration(1, "a", sql="CREATE TABLE t(x)"),
              Migration(2, "b", sql="ALTER TABLE t ADD COLUMN y TEXT")]
        runner.apply_all(ms)
        with self.assertRaises(MigrationError) as ctx:
            runner.rollback(ms, to_version=1)
        self.assertIn("no down-migration", str(ctx.exception))
        self.assertEqual(runner.current_version(), 2)

    def test_generate_down_additive_vs_alter(self):
        self.assertIn(
            'DROP TABLE IF EXISTS "t";',
            generate_down(Migration(1, "a", sql="CREATE TABLE t(x)")))
        self.assertEqual(
            generate_down(Migration(2, "b",
                                    sql="ALTER TABLE t ADD COLUMN y TEXT")),
            "")


class H13Tests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.runner = MigrationRunner(self.db)

    def tearDown(self):
        self.db.close()

    def test_full_sha256_stored_and_legacy_16char_validates(self):
        self.runner.apply_all([Migration(1, "a", sql="CREATE TABLE t(x)")])
        row = self.db.query_one(
            "SELECT checksum, source_checksum FROM schema_migrations")
        self.assertEqual(len(row["checksum"]), 64)
        self.assertEqual(len(row["source_checksum"]), 64)
        # A database whose rows were written by the old [:16] truncation
        # still validates — legacy prefix match, not a false mismatch.
        self.db.execute(
            "UPDATE schema_migrations SET checksum = substr(checksum, 1, 16), "
            "source_checksum = substr(source_checksum, 1, 16)")
        self.assertEqual(
            self.runner.validate([Migration(1, "a", sql="CREATE TABLE t(x)")]),
            [])

    def test_repair_requires_reason_and_writes_audit_row(self):
        self.runner.apply_all([Migration(1, "a", sql="CREATE TABLE t(x)")])
        edited = Migration(1, "a", sql="CREATE TABLE t(x, y)")
        with self.assertRaises(MigrationError):
            self.runner.repair([edited])
        with self.assertRaises(MigrationError):
            self.runner.repair([edited], reason="   ")
        self.runner.repair([edited], reason="bless edited def", operator="tester")
        audit = self.runner.audit_history()
        self.assertTrue(any(
            a.get("action") == "repair" and a.get("reason") == "bless edited def"
            and a.get("operator") == "tester" for a in audit))
        self.assertEqual(self.runner.validate([edited]), [])

    def test_apply_all_strict_false_requires_flag_and_audits(self):
        self.runner.apply_all([Migration(1, "a", sql="CREATE TABLE t(x)")])
        edited = Migration(1, "a", sql="CREATE TABLE t(x, y)")
        with self.assertRaises(MigrationError):
            self.runner.apply_all([edited], strict=False)
        self.runner.apply_all([edited], strict=False,
                              allow_unchecked=True, operator="tester")
        audit = self.runner.audit_history()
        self.assertTrue(any(
            a.get("action") == "unchecked_apply" for a in audit))


class H34FTSTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.fts = FTSIndex(self.db, "docs_fts", columns=["content"],
                            auto_create=True)

    def tearDown(self):
        self.db.close()

    def test_rebuild_repopulates_from_source(self):
        self.fts.put_many([(1, ["alpha bravo"]), (2, ["charlie delta"])])
        self.assertEqual(self.fts.count(), 2)
        # Delete-only (no source) leaves the index empty — the old bug.
        self.assertEqual(self.fts.rebuild(), 0)
        self.assertEqual(self.fts.count(), 0)
        # With a source the rebuild repopulates.
        n = self.fts.rebuild([(1, ["alpha bravo"]), (2, ["charlie delta"])])
        self.assertEqual(n, 2)
        self.assertEqual(self.fts.count(), 2)
        hits = self.fts.search("bravo")
        self.assertEqual([h.rowid for h in hits], [1])
        # A callable source works too (e.g. a query over the source table).
        self.assertEqual(
            self.fts.rebuild(lambda: [(3, ["echo foxtrot"])]), 1)
        self.assertEqual([h.rowid for h in self.fts.search("foxtrot")], [3])


def _pack4(values):
    return _pack([float(v) for v in values])


class H35VectorTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.store = VectorStore(self.db)

    def tearDown(self):
        self.db.close()

    def _put(self, vector, owner_id):
        return self.store.put(vector, owner_type="memory", owner_id=owner_id)

    def _external_insert(self, vector, owner_id):
        values = [float(v) for v in vector]
        self.db.insert("embeddings", {
            "id": new_id(), "owner_type": "memory", "owner_id": owner_id,
            "model": "default", "dim": len(values),
            "norm": math.sqrt(sum(v * v for v in values)),
            "vector": _pack(values), "created_at": 0.0,
        })

    def test_put_after_load_searches_without_full_reload(self):
        self._put([1.0, 0.0, 0.0, 0.0], "a")
        self._put([0.0, 1.0, 0.0, 0.0], "b")
        self.assertTrue(self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory"))
        with mock.patch.object(
                self.store, "_load_full",
                wraps=self.store._load_full) as spy:
            self._put([0.0, 0.0, 1.0, 0.0], "c")
            hits = self.store.search([0.0, 0.0, 1.0, 0.0], owner_type="memory")
            self.assertEqual(hits[0].owner_id, "c")
            self.assertIn("c", [h.owner_id for h in hits])
            self.assertEqual(spy.call_count, 0)
        self.assertEqual(len(self.store._meta), 3)

    def test_external_append_picked_up_via_tail(self):
        self._put([1.0, 0.0, 0.0, 0.0], "a")
        self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory")
        self._external_insert([0.0, 0.0, 0.0, 1.0], "ext")
        with mock.patch.object(
                self.store, "_load_full",
                wraps=self.store._load_full) as spy:
            hits = self.store.search([0.0, 0.0, 0.0, 1.0], owner_type="memory")
            self.assertEqual(hits[0].owner_id, "ext")
            self.assertEqual(spy.call_count, 0)

    def test_external_delete_triggers_full_reload(self):
        ida = self._put([1.0, 0.0, 0.0, 0.0], "a")
        self._put([0.0, 1.0, 0.0, 0.0], "b")
        self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory")
        self.db.execute('DELETE FROM "embeddings" WHERE id = ?', (ida,))
        with mock.patch.object(
                self.store, "_load_full",
                wraps=self.store._load_full) as spy:
            hits = self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory")
            self.assertEqual([h.owner_id for h in hits], ["b"])
            self.assertGreaterEqual(spy.call_count, 1)

    def test_mixed_dimensions_still_raise(self):
        self._put([1.0, 0.0, 0.0, 0.0], "a")
        self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory")
        self._external_insert([1.0, 0.0, 0.0], "bad-dim")
        with self.assertRaises(StorageError):
            self.store.search([1.0, 0.0, 0.0, 0.0], owner_type="memory")


if __name__ == "__main__":
    unittest.main()
