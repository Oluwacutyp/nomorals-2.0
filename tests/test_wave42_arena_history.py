"""Wave 42 arena/design: world-history page, drift report, portable
snapshot bundle (export/import first-write-wins, tamper refused)."""
import copy
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from nomorals.arena.commands import dispatch
from nomorals.arena.snapshots import (
    SnapshotCorrupt, SnapshotStore, snapshot_world)

DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()


def test_bundle_roundtrip_replay_and_tenant_seal(tmp_path):
    store = SnapshotStore(tmp_path / "a.json")
    snapshot_world(store, "t1", day=DAY)
    snapshot_world(store, "t2", day=DAY)
    bundle = store.export_bundle("t1")
    assert len(bundle["records"]) == 4
    assert all(r["tenant"] == "t1" for r in bundle["records"])
    other = SnapshotStore(tmp_path / "b.json")
    out = other.import_bundle(bundle)
    assert out == {"imported": 4, "replayed": 0, "drifted": 0,
                   "total": 4}
    again = other.import_bundle(bundle)
    assert again["replayed"] == 4 and again["imported"] == 0
    assert other.history("t2") == []  # seal preserved


def test_bundle_tamper_refused_by_name(tmp_path):
    store = SnapshotStore(tmp_path / "a.json")
    snapshot_world(store, "t1", day=DAY)
    bundle = store.export_bundle("t1")
    bad = copy.deepcopy(bundle)
    bad["records"][0]["packet"] = {"v": 999}
    with pytest.raises(SnapshotCorrupt):
        SnapshotStore(tmp_path / "b.json").import_bundle(bad)
    bad2 = copy.deepcopy(bundle)
    bad2["bundle_hash"] = "0" * 64
    with pytest.raises(SnapshotCorrupt):
        SnapshotStore(tmp_path / "c.json").import_bundle(bad2)
    with pytest.raises(SnapshotCorrupt):
        store.import_bundle({"schema": "nope", "records": []})


def test_import_conflict_drifts_original_kept(tmp_path):
    a = SnapshotStore(tmp_path / "a.json")
    a.record("chronicle", "t1", "2026-12-24", {"v": 1})
    b = SnapshotStore(tmp_path / "b.json")
    b.record("chronicle", "t1", "2026-12-24", {"v": 2})
    out = a.import_bundle(b.export_bundle("t1"))
    assert out["drifted"] == 1
    assert a.get("chronicle", "t1", "2026-12-24")["packet"] == \
        {"v": 1}


def test_drift_report_and_render_history(tmp_path):
    store = SnapshotStore(tmp_path / "a.json")
    snapshot_world(store, "t1", day=DAY)
    store.record("chronicle", "t1", DAY.isoformat(), {"v": "x"})
    report = store.drift_report("t1")
    assert report["drift_count"] == 1 and not report["clean"]
    row = report["drift"][0]
    assert row["original_hash"] != row["seen_hash"]
    page = store.render_history("t1", limit=2)
    assert page["total"] == 4 and len(page["shown"]) == 2
    assert "World history" in page["plain"]
    assert "earlier" in page["plain"]
    empty = SnapshotStore(tmp_path / "e.json").render_history("t9")
    assert empty["total"] == 0 and "No snapshots yet" in \
        empty["plain"]


def test_chronicle_command_carries_history(tmp_path):
    arena = SimpleNamespace(data_dir=tmp_path)
    out = dispatch(arena, "t1", "m1", "arena_chronicle", [],
                   now=NOW)
    assert out["ok"]
    assert out["result"]["history"]["total"] >= 1
    assert out["result"]["drift"]["drift_count"] == 0
    assert "World history" in out["reply"]
    unbound = dispatch(SimpleNamespace(), "t1", "m1",
                       "arena_chronicle", [], now=NOW)
    assert unbound["ok"] and unbound["result"]["history"] is None
