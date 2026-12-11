"""Storage round C: core-correctness fixes.

Carry rowid<=0, hashchain unknown-table + INSERT OR IGNORE no-advance,
baseline repeatables, share concurrent budget, sidecar
absent-then-present import, FTS rebuild crash-safety — plus the
smaller guards each fix landed with.
"""
from __future__ import annotations

import json
import math
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.storage.atomic_write import (
    VersionConflict,
    atomic_write_json,
    file_version,
)
from nomorals.storage.blob import BlobStore
from nomorals.storage.carry import RowDocumentView, carry, run_parity_gate
from nomorals.storage.db import Database
from nomorals.storage.docstore import SQLiteDocumentStore
from nomorals.storage.fts import FTSIndex
from nomorals.storage.hashchain import (
    GENESIS,
    append_chained,
    link_arranged,
    note_write_outcome,
    verify_table,
)
from nomorals.storage.migrations import MIGRATIONS
from nomorals.storage.parity import check_document_parity
from nomorals.storage.schema import Migration, MigrationRunner
from nomorals.storage.share import ShareStore, mint_share, serve_share
from nomorals.storage.sidecars import SidecarPort


def _migrated() -> Database:
    db = Database(":memory:")
    MigrationRunner(db).apply_all(MIGRATIONS)
    return db


def _tool_fields(n: int) -> dict:
    return {"id": f"call-{n}", "actor": "test", "tool": "echo",
            "capability": "", "decision": "allow", "args_digest": "aa",
            "status": "ok", "duration_ms": 1.0, "error": "",
            "created_at": 1700000000.0 + n}


# ── carry ──────────────────────────────────────────────────────────────────

def test_carry_includes_rowid_zero_and_negative(tmp_path):
    db = Database(tmp_path / "src.db")
    db.execute("CREATE TABLE no_pk (x TEXT)")
    db.execute("INSERT INTO no_pk (rowid, x) VALUES (-5, 'neg')")
    db.execute("INSERT INTO no_pk (rowid, x) VALUES (0, 'zero')")
    db.execute("INSERT INTO no_pk (rowid, x) VALUES (3, 'pos')")
    view = RowDocumentView(db)
    docs = view.find("no_pk", include_expired=True)
    assert {d["x"] for d in docs} == {"neg", "zero", "pos"}
    assert view.count("no_pk", include_expired=True) == 3
    assert view.get("no_pk", "rowid:-5", include_expired=True)["x"] == "neg"

    target = SQLiteDocumentStore(Database(tmp_path / "dst.db"))
    report = carry(db, target)
    assert report.ok, report.to_dict()
    carried = target.find("no_pk", include_expired=True)
    assert {d["x"] for d in carried} == {"neg", "zero", "pos"}
    gate = run_parity_gate(db, target)
    assert gate["passed"], gate
    db.close()


def test_carry_unknown_collection_is_not_ok(tmp_path):
    db = Database(tmp_path / "src.db")
    db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
    target = SQLiteDocumentStore(Database(tmp_path / "dst.db"))
    report = carry(db, target, collections=["t", "nope_missing"])
    assert not report.ok
    assert report.unknown == ["nope_missing"]
    statuses = {c.collection: c.status for c in report.collections}
    assert statuses["nope_missing"] == "unknown"
    db.close()


def test_carry_verified_skip_reverifies_target(tmp_path):
    db = Database(tmp_path / "src.db")
    db.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v TEXT)")
    db.insert("t", {"id": "a", "v": "1"})
    target = SQLiteDocumentStore(Database(tmp_path / "dst.db"))
    assert carry(db, target).ok
    again = carry(db, target)
    assert again.collections[0].status == "verified_skip"
    # Wipe the target data (state record remains): skip must not stand.
    target.delete("t", "a")
    third = carry(db, target)
    assert third.collections[0].status == "carried"
    assert target.count("t", include_expired=True) == 1
    db.close()


# ── hashchain ──────────────────────────────────────────────────────────────

def test_hashchain_unknown_table_tool_result():
    from nomorals.tools.registry import ToolRegistry
    from nomorals.tools.security import register as register_security

    db = _migrated()
    reg = ToolRegistry(SimpleNamespace(db=db), enforce=False)
    register_security(reg)
    out = reg.call("audit_verify", table="kv_store")
    assert out.ok  # domain result, not a tool failure
    assert out.value["ok"] is False
    assert "unknown chained table" in out.value["error"]
    db.close()


def test_hashchain_insert_or_ignore_does_not_advance_head():
    db = _migrated()
    first = append_chained(db, "tool_calls", _tool_fields(0))
    # Duplicate PK via INSERT OR IGNORE: inserts nothing, head must
    # stay at `first` so the next real row chains onto a real row.
    arranged = {
        "table": "tool_calls",
        "sql": 'INSERT OR IGNORE INTO "tool_calls" ("id", "actor", "tool", '
               '"capability", "decision", "args_digest", "status", '
               '"duration_ms", "error", "created_at") '
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        "params": tuple(_tool_fields(0).values()),
    }
    from nomorals.storage.hashchain import chain_lock
    with chain_lock():
        linked = link_arranged(db, arranged)
        assert linked is not None
        effective, _prev = linked
        cursor = db.execute(effective["sql"], effective["params"])
        note_write_outcome(db, "tool_calls", effective["params"][-1],
                           rowcount=cursor.rowcount)
    assert cursor.rowcount == 0
    second = append_chained(db, "tool_calls", _tool_fields(1))
    assert second["prev"] == first["hash"]
    out = verify_table(db, "tool_calls")
    assert out["state"] == "intact" and out["chained"] == 2
    db.close()


def test_hashchain_dropped_submit_rolls_back_head():
    db = _migrated()
    first = append_chained(db, "audit_log", {
        "id": "a0", "ts": 1.0, "actor": "t", "action": "x",
        "capability": "", "decision": "allow", "detail": "{}"})
    # Fire-and-forget duplicate (plain INSERT -> apply fails).
    from nomorals.agents.db_agent import DbAgent, stop_db_agent
    agent = DbAgent(database=db, profile="termux")
    try:
        agent.drop("vault", {"table": "audit_log", "fields": {
            "id": "a0", "ts": 2.0, "actor": "t", "action": "x",
            "capability": "", "decision": "allow", "detail": "{}"}},
            db=db)
        assert agent.drain(timeout=5.0)
        nxt = append_chained(db, "audit_log", {
            "id": "a1", "ts": 3.0, "actor": "t", "action": "x",
            "capability": "", "decision": "allow", "detail": "{}"})
        assert nxt["prev"] == first["hash"]
        out = verify_table(db, "audit_log")
        assert out["state"] == "intact", out
    finally:
        agent.close()
        stop_db_agent()


def test_hashchain_unchained_nonprefix_reported():
    db = _migrated()
    append_chained(db, "tool_calls", _tool_fields(0))
    db.insert("tool_calls", _tool_fields(1))  # unlinked, mid-chain
    out = verify_table(db, "tool_calls")
    assert out["unchained"] == 1
    assert out["unchained_nonprefix"] == 1
    assert out["warning"]
    db.close()


# ── schema ─────────────────────────────────────────────────────────────────

def test_baseline_repeatable_not_stamped_as_v0():
    db = Database(":memory:")
    runner = MigrationRunner(db)
    migrations = [
        Migration(1, "one", sql="CREATE TABLE one (id INTEGER)"),
        Migration(0, "view_a", sql="CREATE VIEW view_a AS SELECT 1 AS x",
                  repeatable=True),
        Migration(0, "view_b", sql="CREATE VIEW view_b AS SELECT 2 AS x",
                  repeatable=True),
    ]
    stamped = runner.baseline(migrations, 1)
    assert stamped == ["0001_one", "R__view_a", "R__view_b"] or \
        set(stamped) == {"0001_one", "R__view_a", "R__view_b"}
    assert 0 not in runner.applied()
    assert set(runner.applied_repeatable()) == {"view_a", "view_b"}
    assert runner.pending_repeatable(migrations) == []
    db.close()


def test_validate_name_mismatch_and_duplicate_repeatable():
    db = Database(":memory:")
    runner = MigrationRunner(db)
    runner.apply_all([Migration(1, "one", sql="CREATE TABLE one (id INTEGER)")])
    problems = runner.validate([
        Migration(1, "renamed", sql="CREATE TABLE one (id INTEGER)"),
        Migration(0, "r", sql="SELECT 1", repeatable=True),
        Migration(0, "r", sql="SELECT 2", repeatable=True),
    ])
    assert any("recorded name mismatch" in p for p in problems), problems
    assert any("duplicate repeatable" in p for p in problems), problems
    db.close()


# ── share ──────────────────────────────────────────────────────────────────

def _share_store(tmp_path, name="home"):
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    db = Database(":memory:")
    db.migrate()
    blobs = BlobStore(db, home / "blobs")
    return ShareStore(str(home), blob_store=blobs), blobs, db


def test_share_concurrent_budget_spent_once(tmp_path):
    store, blobs, db = _share_store(tmp_path)
    src = tmp_path / "f.txt"
    src.write_bytes(b"hello share")
    out = mint_share(store, str(src), downloads=1)
    assert out["ok"]
    token = out["link"].rsplit("/", 1)[-1]
    # Two store instances over the same home (two processes' shape).
    other = ShareStore(store.home, blob_store=blobs)
    results: list[str] = []
    barrier = threading.Barrier(8)

    def worker(s):
        barrier.wait()
        results.append(serve_share(s, token)[0])

    threads = [threading.Thread(target=worker,
                                 args=(store if i % 2 else other,))
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1, results
    assert results.count("gone") == 7
    db.close()


def test_share_mint_validation_bool_and_nonfinite(tmp_path):
    store, _blobs, db = _share_store(tmp_path)
    src = tmp_path / "f.txt"
    src.write_bytes(b"x")
    assert not mint_share(store, str(src), downloads=True)["ok"]
    assert not mint_share(store, str(src), expires_in_s=math.inf)["ok"]
    assert not mint_share(store, str(src), expires_in_s=math.nan)["ok"]
    db.close()


def test_share_corrupt_non_dict_quarantined(tmp_path):
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "data" / "shares.json").write_text(json.dumps(["not", "a", "dict"]))
    store = ShareStore(str(home))
    assert store.shares == {}
    quarantined = list((home / "data").glob("shares.json.corrupt-*"))
    assert quarantined, "non-dict store must be quarantined, not dropped"


# ── sidecars ───────────────────────────────────────────────────────────────

def _sidecar_port(tmp_path, sqlite_path):
    store = SQLiteDocumentStore(Database(tmp_path / "doc.db"))
    ddl = "CREATE TABLE items (id TEXT PRIMARY KEY, v TEXT)"
    port = SidecarPort("teststore", store, ddl, ("items",), sqlite_path)
    return port, store


def test_sidecar_absent_then_present_imports(tmp_path):
    src_path = tmp_path / "side.db"
    port, store = _sidecar_port(tmp_path, src_path)

    def writer(rows):
        for row in rows:
            port.put_raw("items", row["id"], {"v": row["v"]})
        return len(rows)

    # Absent source: not done forever.
    assert port.ensure_imported({"items": writer}) == {}
    assert store.get(port.meta_collection, "import") in (None, {}) or \
        not store.get(port.meta_collection, "import").get("done")
    # Source appears later: next construction imports it.
    src = Database(src_path)
    src.execute("CREATE TABLE items (id TEXT PRIMARY KEY, v TEXT)")
    src.insert("items", {"id": "a", "v": "1"})
    src.insert("items", {"id": "b", "v": "2"})
    src.close()
    port2 = SidecarPort("teststore", store,
                        "CREATE TABLE items (id TEXT PRIMARY KEY, v TEXT)",
                        ("items",), src_path)
    counts = port2.ensure_imported({"items": writer})
    assert counts == {"items": 2}
    assert store.count("teststore__items") == 2
    # Marker now done: idempotent.
    assert port2.ensure_imported({"items": writer}) == {}


def test_sidecar_partial_import_resumes(tmp_path):
    src_path = tmp_path / "side.db"
    src = Database(src_path)
    src.execute("CREATE TABLE items (id TEXT PRIMARY KEY, v TEXT)")
    for i in range(3):
        src.insert("items", {"id": str(i), "v": str(i)})
    src.close()
    port, store = _sidecar_port(tmp_path, src_path)
    # Simulate a partial import: one doc present, no marker.
    port.put_raw("items", "0", {"v": "0"})

    def writer(rows):
        for row in rows:
            port.put_raw("items", row["id"], {"v": row["v"]})
        return len(rows)

    counts = port.ensure_imported({"items": writer})
    assert counts == {"items": 3}
    assert store.count("teststore__items") == 3


# ── fts ────────────────────────────────────────────────────────────────────

def test_fts_rebuild_failure_keeps_old_index(tmp_path):
    db = Database(tmp_path / "fts.db")
    idx = FTSIndex(db, "docs_fts", columns=["body"], auto_create=True)
    idx.put(1, ["the cat sat"])
    idx.put(2, ["a dog barked"])

    def bad_source():
        yield (3, ["brand new zebra"])
        raise RuntimeError("source died mid-rebuild")

    with pytest.raises(RuntimeError):
        idx.rebuild(bad_source)
    assert idx.count() == 2
    assert [h.rowid for h in idx.search("cat")] == [1]
    assert idx.search("zebra") == []
    # Successful rebuild replaces.
    assert idx.rebuild([(9, ["zebra stripes"])]) == 1
    assert [h.rowid for h in idx.search("zebra")] == [9]
    drift = idx.check_drift(source_rowids=[9, 10])
    assert drift["missing"] == [10] and not drift["healthy"]
    db.close()


# ── parity / atomic_write / models ─────────────────────────────────────────

def test_parity_type_collisions_and_unlimited_limit(tmp_path):
    a = SQLiteDocumentStore(Database(tmp_path / "a.db"))
    b = SQLiteDocumentStore(Database(tmp_path / "b.db"))
    a.put("c", "1", {"v": 1})
    b.put("c", "1", {"v": True})
    report = check_document_parity(a, b, "c", limit=0)
    assert not report.ok and report.differing == ["1"]
    b.put("c", "1", {"v": 1})
    assert check_document_parity(a, b, "c", limit=0).ok


def test_atomic_write_any_payload_and_version_check(tmp_path):
    path = tmp_path / "x.json"
    version = atomic_write_json(path, [1, "two", {"three": 3}], lock=True)
    assert version == file_version(path)
    assert json.loads(path.read_text()) == [1, "two", {"three": 3}]
    with pytest.raises(VersionConflict):
        atomic_write_json(path, {}, expected_version="0" * 64)


def test_repository_typed_get(tmp_path):
    from nomorals.storage.models import MissionRecord
    from nomorals.storage.repository import Repository

    db = _migrated()
    cols = [r["name"] for r in db.query("PRAGMA table_info(missions)")]
    assert "id" in cols
    repo = Repository(db, "missions")
    row = {c: None for c in cols}
    row["id"] = "m1"
    if "goal" in row:
        row["goal"] = "test goal"
    if "status" in row:
        row["status"] = "pending"
    # Fill NOT NULL columns generically.
    for r in db.query("PRAGMA table_info(missions)"):
        if r["notnull"] and row[r["name"]] is None and r["dflt_value"] is None:
            row[r["name"]] = "" if "TEXT" in (r["type"] or "") else 0
    db.insert("missions", {k: v for k, v in row.items() if v is not None})
    rec = repo.get_typed("m1")
    assert isinstance(rec, MissionRecord)
    assert rec.id == "m1"
    db.close()


def test_db_caps_configurable_defaults_unchanged():
    db = Database(":memory:", write_lock_timeout_s=7.0,
                  stmt_interrupt_s=0, lock_retry_attempts=0)
    assert db.write_lock_timeout_s == 7.0
    assert db.stmt_interrupt_s == 0
    assert db.lock_retry_attempts == 0
    db.close()
    db2 = Database(":memory:")
    assert db2.write_lock_timeout_s == 30.0
    assert db2.idle_txn_reap_s == 10.0
    db2.close()
