"""Wave 41 arena: world snapshot persistence — first write is
history, drift/tamper/corruption named, commands record what they
render, unbound arena says so."""
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from nomorals.arena.commands import dispatch
from nomorals.arena.snapshots import (
    SnapshotCorrupt,
    SnapshotStore,
    regenerate_packet,
    snapshot_world,
)

DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()


def test_snapshot_world_record_replay_audit_restart(tmp_path):
    path = tmp_path / "world_snapshots.json"
    store = SnapshotStore(path)
    first = snapshot_world(store, "t1", day=DAY)
    assert {first[k]["status"] for k in
            ("festival", "chronicle", "living_day", "poster")} == {"recorded"}
    again = snapshot_world(store, "t1", day=DAY)
    assert {again[k]["status"] for k in
            ("festival", "chronicle", "living_day", "poster")} == {"replayed"}
    audit = store.audit(regenerate_packet)
    assert audit["ok"] and len(audit["verified"]) == 4
    assert len(store.history("t1")) == 4
    assert store.history("other") == []
    # restart: history survives, replay still replay
    store2 = SnapshotStore(path)
    assert snapshot_world(store2, "t1", day=DAY)["chronicle"]["status"] == "replayed"


def test_drift_keeps_original_and_tamper_named(tmp_path):
    path = tmp_path / "snap.json"
    store = SnapshotStore(path)
    assert store.record("chronicle", "t1", "2026-12-24", {"v": 1})["status"] == "recorded"
    drift = store.record("chronicle", "t1", "2026-12-24", {"v": 2})
    assert drift["status"] == "drift"
    assert store.get("chronicle", "t1", "2026-12-24")["packet"] == {"v": 1}
    assert store.history("t1")[0]["drift_count"] == 1
    # tamper with stored body: audit names it before regeneration
    raw = json.loads(path.read_text())
    key = next(iter(raw["records"]))
    raw["records"][key]["packet"] = {"v": 999}
    path.write_text(json.dumps(raw))
    audit = SnapshotStore(path).audit(lambda *a: {"v": 1})
    assert not audit["ok"] and audit["tampered"] == [key]


def test_corrupt_store_refuses_never_resets(tmp_path):
    path = tmp_path / "snap.json"
    path.write_text("{not json")
    with pytest.raises(SnapshotCorrupt):
        SnapshotStore(path)
    path.write_text(json.dumps({"schema": "other/v9", "records": {}}))
    with pytest.raises(SnapshotCorrupt):
        SnapshotStore(path)


def test_commands_record_snapshots_and_unbound_says_so(tmp_path):
    arena = SimpleNamespace(data_dir=tmp_path)
    for command in ("arena_festival", "arena_chronicle",
                    "arena_today", "arena_poster"):
        out = dispatch(arena, "t1", "m1", command, [], now=NOW)
        assert out["ok"], (command, out)
        assert out["result"]["snapshot"]["status"] in (
            "recorded", "replayed"), command
    assert (tmp_path / "world_snapshots.json").exists()
    unbound = dispatch(SimpleNamespace(), "t1", "m1",
                       "arena_chronicle", [], now=NOW)
    assert unbound["result"]["snapshot"]["status"] == "unbound"
