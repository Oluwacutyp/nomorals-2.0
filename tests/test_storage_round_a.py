"""Storage round A: hardened connects, manifest durability, blob
atomicity/repair, replication restore safety, push honesty.

Tier: unit (offline, tmp dirs, real SQLite files).
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from nomorals.core.errors import StorageError
from nomorals.storage.backup import BackupManager
from nomorals.storage.blob import BlobStore
from nomorals.storage.db import Database, connect_hardened
from nomorals.storage.replication import SqliteReplicator


class _Fixture:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "live.db")
        self.db.migrate()
        self.db.insert(
            "conversations",
            {"id": "c1", "title": "t", "created_at": 1.0, "updated_at": 1.0},
        )

    def cleanup(self) -> None:
        self.db.close()
        self.tmp.cleanup()


class HardenedConnectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = _Fixture()

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_busy_timeout_and_foreign_keys_pragmas(self) -> None:
        conn = connect_hardened(
            self.fx.root / "probe.db", busy_timeout_ms=1234,
            isolation_level=None)
        try:
            self.assertEqual(
                conn.execute("PRAGMA busy_timeout").fetchone()[0], 1234)
            self.assertEqual(
                conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            conn.close()

    def test_readonly_never_creates_missing_file(self) -> None:
        missing = self.fx.root / "does-not-exist.db"
        with self.assertRaises(sqlite3.Error):
            connect_hardened(missing, readonly=True, isolation_level=None)
        self.assertFalse(missing.exists())

    def test_readonly_quotes_special_path_characters(self) -> None:
        weird = self.fx.root / "a b?c#d.db"
        conn = connect_hardened(weird, isolation_level=None)
        conn.execute("CREATE TABLE t (x)")
        conn.execute("INSERT INTO t VALUES (42)")
        conn.close()
        probe = connect_hardened(weird, readonly=True, isolation_level=None)
        try:
            self.assertEqual(
                probe.execute("SELECT x FROM t").fetchone()[0], 42)
            self.assertEqual(
                probe.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
        finally:
            probe.close()

    def test_readonly_probe_leaves_no_wal_sidecars(self) -> None:
        path = self.fx.root / "wal.db"
        conn = connect_hardened(path, wal=True, isolation_level=None)
        conn.execute("CREATE TABLE t (x)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.close()
        self.assertFalse(Path(f"{path}-wal").exists())
        probe = connect_hardened(path, readonly=True, isolation_level=None)
        try:
            self.assertEqual(
                probe.execute("SELECT x FROM t").fetchone()[0], 1)
        finally:
            probe.close()
        self.assertFalse(Path(f"{path}-wal").exists())
        self.assertFalse(Path(f"{path}-shm").exists())

    def test_readonly_rejects_writes(self) -> None:
        probe = connect_hardened(
            self.fx.root / "live.db", readonly=True, isolation_level=None)
        try:
            with self.assertRaises(sqlite3.Error):
                probe.execute("CREATE TABLE nope (x)")
        finally:
            probe.close()


class ManifestDurabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = _Fixture()
        self.manager = BackupManager(
            self.fx.db, self.fx.root / "backups", keep=14)

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_corrupt_manifest_quarantined_and_history_rebuilt(self) -> None:
        first = self.manager.create(label="one")
        second = self.manager.create(label="two")
        manifest = self.manager.manifest_path
        manifest.write_text("{ this is not json", encoding="utf-8")

        listed = self.manager.list()
        self.assertEqual(
            {b.name for b in listed}, {first.name, second.name})
        quarantined = list(
            self.manager.directory.glob("manifest.json.corrupt-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertIn("not json", quarantined[0].read_text(encoding="utf-8"))
        # Rebuilt manifest is valid JSON carrying both snapshots...
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(
            {e["name"] for e in entries}, {first.name, second.name})
        # ...and the next append extends history instead of replacing it.
        third = self.manager.create(label="three")
        self.assertEqual(
            {b.name for b in self.manager.list()},
            {first.name, second.name, third.name})
        self.assertEqual(self.manager.verify(), [])

    def test_list_tolerates_malformed_entries(self) -> None:
        good = self.manager.create(label="good")
        entries = json.loads(
            self.manager.manifest_path.read_text(encoding="utf-8"))
        entries += [
            "junk",
            {"name": "missing-path"},
            {"name": "bad-numbers", "path": str(Path(good.path)),
             "size": "NaN-ish", "created_at": "yesterday"},
            {"name": "gone", "path": str(self.fx.root / "gone.db")},
        ]
        self.manager.manifest_path.write_text(
            json.dumps(entries), encoding="utf-8")
        listed = self.manager.list()
        self.assertEqual([b.name for b in listed], [good.name])

    def test_stale_manifest_lock_is_broken(self) -> None:
        self.manager.create(label="before")
        lock = self.manager.directory / ".manifest.lock"
        lock.write_text("999999999\n0\n", encoding="utf-8")  # dead pid
        old = time.time() - 3600
        os.utime(lock, (old, old))
        info = self.manager.create(label="after")
        self.assertIn(info.name, {b.name for b in self.manager.list()})
        self.assertFalse(lock.exists())

    def test_keep_zero_keeps_everything(self) -> None:
        manager = BackupManager(self.fx.db, self.fx.root / "keep0", keep=0)
        for label in ("a", "b", "c"):
            manager.create(label=label)
        self.assertEqual(manager.rotate(), [])
        self.assertEqual(len(manager.list()), 3)


class BlobAtomicityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = _Fixture()
        self.store = BlobStore(self.fx.db, self.fx.root / "blobs")

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_truncated_blob_file_repaired_on_dedup_hit(self) -> None:
        data = b"repair-me" * 500
        info = self.store.put_bytes(data)
        path = self.store.path_for(info.sha256, info.compressed)
        path.write_bytes(data[:10])  # truncate behind the index's back
        again = self.store.put_bytes(data)
        self.assertEqual(again.sha256, info.sha256)
        self.assertEqual(self.store.get_bytes(info.sha256), data)
        self.assertEqual(self.store.verify(), [])
        self.assertGreaterEqual(self.store.stats["repairs"], 1)

    def test_missing_blob_file_repaired_on_dedup_hit(self) -> None:
        data = b"gone-then-back" * 100
        info = self.store.put_bytes(data)
        self.store.path_for(info.sha256, info.compressed).unlink()
        self.store.put_bytes(data)
        self.assertEqual(self.store.get_bytes(info.sha256), data)

    def test_put_leaves_no_tmp_debris(self) -> None:
        self.store.put_bytes(b"clean" * 100)
        leftovers = list((self.fx.root / "blobs").rglob("*.tmp-*"))
        self.assertEqual(leftovers, [])

    def test_concurrent_same_content_puts(self) -> None:
        data = b"same-content" * 1000
        errors: list[BaseException] = []

        def put() -> None:
            try:
                self.store.put_bytes(data)
            except BaseException as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=put) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        info = self.store.info(
            __import__("hashlib").sha256(data).hexdigest())
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.refcount, 8)
        self.assertEqual(self.store.get_bytes(info.sha256), data)


class ReplicationRestoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = _Fixture()
        self.replicator = SqliteReplicator(
            self.fx.db, self.fx.root / "replicas", name="test", keep=3)

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_restore_rejects_corrupt_snapshot_and_keeps_target(self) -> None:
        info = self.replicator.snapshot()
        target = self.fx.root / "restored.db"
        target.write_bytes(b"previous-generation")
        # Corrupt the snapshot bytes behind its sidecar's back.
        Path(info.path).write_bytes(b"not a database at all" * 64)
        with self.assertRaises(StorageError):
            self.replicator.restore(info, target=target)
        self.assertEqual(target.read_bytes(), b"previous-generation")

    def test_restore_removes_stale_wal_sidecars(self) -> None:
        info = self.replicator.snapshot()
        target = self.fx.root / "live-target.db"
        conn = connect_hardened(target, wal=True, isolation_level=None)
        conn.execute("CREATE TABLE old (x)")
        conn.execute("INSERT INTO old VALUES (1)")
        conn.close()
        Path(f"{target}-wal").write_bytes(b"stale-wal")
        Path(f"{target}-shm").write_bytes(b"stale-shm")
        restored = self.replicator.restore(info, target=target)
        self.assertFalse(Path(f"{target}-wal").exists())
        self.assertFalse(Path(f"{target}-shm").exists())
        probe = connect_hardened(
            restored, readonly=True, isolation_level=None)
        try:
            self.assertEqual(
                probe.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            row = probe.execute(
                "SELECT title FROM conversations WHERE id = 'c1'").fetchone()
            self.assertEqual(row[0], "t")
        finally:
            probe.close()
        # Safety copy of the previous target exists.
        spares = list(self.fx.root.glob("live-target.db.pre-restore-*"))
        self.assertEqual(len(spares), 1)

    def test_orphan_snapshot_and_sidecar_are_visible(self) -> None:
        info = self.replicator.snapshot()
        Path(info.path + ".replica.json").unlink()
        self.assertEqual(self.replicator.list_snapshots(), [])
        with_orphans = self.replicator.list_snapshots(include_orphans=True)
        self.assertEqual([s.name for s in with_orphans], [info.name])
        self.assertTrue(with_orphans[0].orphan)
        orphans = self.replicator.list_orphans()
        self.assertEqual(
            [(o["kind"], o["name"]) for o in orphans],
            [("snapshot", info.name)])
        # An orphaned sidecar (snapshot deleted) is visible too.
        Path(info.path).unlink()
        Path(info.path + ".replica.json").write_text(
            json.dumps(info.to_dict()), encoding="utf-8")
        orphans = self.replicator.list_orphans()
        self.assertEqual([o["kind"] for o in orphans], ["sidecar"])

    def test_name_is_sanitized(self) -> None:
        replicator = SqliteReplicator(
            self.fx.db, self.fx.root / "replicas2", name="../../evil name")
        self.assertNotIn("/", replicator.name)
        self.assertNotIn("..", replicator.name)
        info = replicator.snapshot()
        self.assertEqual(Path(info.path).parent, self.fx.root / "replicas2")


class PushHonestyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = _Fixture()
        self.blobs = self.fx.root / "blobdir"
        self.blobs.mkdir()
        (self.blobs / "a.bin").write_bytes(b"blob-a" * 100)
        self.manager = BackupManager(
            self.fx.db, self.fx.root / "backups",
            include_blobs=True, blob_dir=self.blobs)
        self.store = BlobStore(self.fx.db, self.fx.root / "offsite")

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_push_to_s3_missing_sidecar_is_partial_not_success(self) -> None:
        info = self.manager.create(label="ship")
        self.assertTrue(info.blob_name)
        (self.manager.directory / info.blob_name).unlink()
        result = self.manager.push_to_s3(self.store, backup=info)
        self.assertFalse(result["pushed"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["partial"])
        self.assertIn(info.blob_name, result["reason"])
        # The database object did ship; that is what "partial" means.
        self.assertEqual(len(result["objects"]), 1)

    def test_push_to_s3_complete_is_success(self) -> None:
        info = self.manager.create(label="ship")
        result = self.manager.push_to_s3(self.store, backup=info)
        self.assertTrue(result["pushed"])
        self.assertTrue(result["ok"])
        self.assertFalse(result["partial"])
        self.assertEqual(len(result["objects"]), 2)


if __name__ == "__main__":
    unittest.main()
