"""Wave 10A: sync / backup / system_profile complete corporations.

Real gaps fixed + proven: sync per-key merge atomicity, monotonic
cursors, parallel peer lanes with owner reserve, history retention;
backup outbox lock/dedupe, snapshot label traversal, parallel
protect/drain, cancelled-sealed queue recovery, disk-full reporting,
S3-when-queued; system_profile durable state, jitter-vs-change,
single-flight first snapshot, watcher generation, cache-invalidation
resurrection. Learning true labels + stats/targets consumption for
all three; standalone proofs run offline in isolated homes.
"""

from __future__ import annotations

import importlib
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

# Import every module of the three departments (QA mapping + the
# surfaces must all at least load standalone).
for _mod in (
    "nomorals.sync", "nomorals.sync.__main__", "nomorals.sync.cli",
    "nomorals.sync.config", "nomorals.sync.department",
    "nomorals.sync.engine", "nomorals.sync.errors",
    "nomorals.sync.http_peer", "nomorals.sync.jobs",
    "nomorals.sync.namespaces", "nomorals.sync.ns_store",
    "nomorals.sync.producers", "nomorals.sync.store",
    "nomorals.sync.surface",
    "nomorals.backup", "nomorals.backup.__main__",
    "nomorals.backup.coordinator", "nomorals.backup.department",
    "nomorals.backup.errors", "nomorals.backup.jobs",
    "nomorals.backup.manifest", "nomorals.backup.plan",
    "nomorals.backup.policy", "nomorals.backup.protect",
    "nomorals.backup.report", "nomorals.backup.ship",
    "nomorals.backup.snapshot", "nomorals.backup.verify",
    "nomorals.system_profile", "nomorals.system_profile.__main__",
    "nomorals.system_profile.apps",
    "nomorals.system_profile.department",
    "nomorals.system_profile.detect",
    "nomorals.system_profile.live",
    "nomorals.system_profile.profile",
    "nomorals.system_profile.state",
    "nomorals.tools.sync_department",
    "nomorals.tools.backup_department",
    "nomorals.tools.system_profile_department",
):
    importlib.import_module(_mod)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for var in ("NM_SYNC_DEPT_STATE", "NM_BACKUP_DEPT_STATE",
                "NM_SYSPROFILE_DEPT_STATE"):
        monkeypatch.delenv(var, raising=False)
    yield


# ---------------------------------------------------------------------------
# sync
# ---------------------------------------------------------------------------

def _sync_engine(tmp_path, name="local"):
    from nomorals.storage.db import Database
    from nomorals.sync.engine import SyncEngine
    from nomorals.sync.store import SyncStore

    db = Database(str(tmp_path / f"{name}.db"))
    store = SyncStore(db, device_id=name)
    return SyncEngine(db, store, retry_attempts=0,
                      retry_base_s=0.0), store


def test_sync_department_corporation_surface():
    from nomorals.sync import department as dept

    assert len(dept.PIPELINE) == 10
    assert dept.qa_self_check()["ok"]
    health = dept.health()
    assert health["status"] == "ok"
    assert health["specialists"] and health["pipeline"]
    stats = dept.learning_stats()
    assert "shared" in stats and "evolution_targets" in stats
    assert dept.run_sync_department("specialists")["ok"]
    assert dept.run_sync_department("bogus")["ok"] is False
    assert dept.resolve_workers(0, items=500) >= 500


def test_sync_learning_true_labels():
    from nomorals.sync import department as dept

    ok = dept.record_outcome("sync", "wave10_probe", True,
                             detail="completed")
    denied = dept.record_outcome("sync", "wave10_probe", False,
                                 detail="auth refused",
                                 status="denied")
    failed = dept.record_outcome("sync", "wave10_probe", False,
                                 detail="errored: boom")
    assert ok.get("label") == "success"
    assert denied.get("label") == "denied"
    assert failed.get("label") in ("failure", "errored")
    shared = dept.learning_stats()["shared"]
    assert shared.get("successes", 0) >= 1
    assert shared.get("failures", 0) >= 1


def test_sync_parallel_peers_owner_reserve_and_isolation(tmp_path):
    from nomorals.storage.db import Database
    from nomorals.sync.engine import LocalPeer, SyncPeer
    from nomorals.sync.store import SyncStore

    engine, local = _sync_engine(tmp_path)
    local.put("theme", {"mode": "dark"})

    class SlowPeer(SyncPeer):
        def __init__(self, store, delay):
            self._peer = LocalPeer(store)
            self._delay = delay

        def push_records(self, records):
            time.sleep(self._delay)
            return self._peer.push_records(records)

        def fetch_since(self, since):
            time.sleep(self._delay)
            return self._peer.fetch_since(since)

        def fetch_since_seq(self, seq):
            time.sleep(self._delay)
            return self._peer.fetch_since_seq(seq)

        def ping(self):
            return True

    class DeadPeer(SyncPeer):
        def push_records(self, records):
            raise RuntimeError("hub dead")

        def fetch_since(self, since):
            raise RuntimeError("hub dead")

        def fetch_since_seq(self, seq):
            raise RuntimeError("hub dead")

        def ping(self):
            return False

    peers = {}
    for i in range(5):
        store = SyncStore(Database(str(tmp_path / f"p{i}.db")),
                          device_id=f"p{i}")
        store.put(f"k{i}", {"v": i})
        peers[f"p{i}"] = SlowPeer(store, 0.15)
    peers["dead"] = DeadPeer()
    started = time.perf_counter()
    results = engine.sync_all(peers, owner_peer="p0", workers=8)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.9  # serial would exceed 1.5s of peer latency
    assert all(results[f"p{i}"].ok for i in range(5))
    assert results["dead"].ok is False  # isolated, never aborting rest
    assert local.get("k3").value["v"] == 3


def test_sync_concurrent_field_merges_all_survive(tmp_path):
    from nomorals.storage.db import Database
    from nomorals.sync.store import SyncStore

    base = SyncStore(Database(str(tmp_path / "base.db")),
                     device_id="base")
    base.put("doc", {"a": 1})
    records = []
    for i in range(8):
        other = SyncStore(Database(str(tmp_path / f"w{i}.db")),
                          device_id=f"w{i}")
        other.apply(base.get_record("doc"))
        other.put("doc", {"a": 1, f"field{i}": i})
        records.append(other.get_record("doc"))
    threads = [threading.Thread(target=base.apply, args=(r,))
               for r in records]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    merged = base.get("doc").value
    assert all(merged.get(f"field{i}") == i for i in range(8))


def test_sync_cursor_monotonic_and_history_retention(tmp_path):
    from nomorals.sync.engine import LocalPeer

    engine, local = _sync_engine(tmp_path)
    peer_engine, peer = _sync_engine(tmp_path, "peer")
    local.put("k", {"v": 1})
    engine.sync(LocalPeer(peer), peer_id="hub")
    engine._save_progress("hub", 999, 999, 10.0, 10.0)
    engine._save_progress("hub", 1, 1, 1.0, 1.0)  # stale save
    push_seq, pull_seq, _, _ = engine._progress("hub")
    assert (push_seq, pull_seq) == (999, 999)
    for _ in range(5):
        engine._record_run("hub", "both", time.time(), 0.01, 0, 0, 0,
                           ok=True)
    dry = engine.prune_history(keep_per_peer=2)
    assert dry["eligible"] >= 4 and dry["deleted"] == 0
    applied = engine.prune_history(keep_per_peer=2, apply=True)
    assert applied["deleted"] == dry["eligible"]
    assert len(engine.history("hub", limit=0)) == 2
    assert engine.prune_history(keep_per_peer=0)["eligible"] == 0


def test_sync_standalone_proof():
    from nomorals.sync.department import self_proof

    proof = self_proof()
    assert proof["ok"]
    assert proof["speed"]["speedup"] > 1.5


# ---------------------------------------------------------------------------
# backup
# ---------------------------------------------------------------------------

def test_backup_department_corporation_surface():
    from nomorals.backup import department as dept

    assert len(dept.PIPELINE) == 11
    assert dept.qa_self_check()["ok"]
    health = dept.health()
    assert health["status"] == "ok"
    stats = dept.learning_stats()
    assert "shared" in stats and "evolution_targets" in stats
    assert dept.run_backup_department("pipeline")["ok"]
    assert dept.resolve_workers(0, items=500) >= 500


def test_backup_learning_true_labels():
    from nomorals.backup import department as dept

    shipped = dept.record_outcome("backup", "wave10_probe", True,
                                  detail="shipped")
    queued = dept.record_outcome("backup", "wave10_probe", False,
                                 detail="queued", status="pending")
    denied = dept.record_outcome("backup", "wave10_probe", False,
                                 detail="token scope", status="denied")
    assert shipped.get("label") == "success"
    assert queued.get("label") == "pending"  # never success
    assert denied.get("label") == "denied"


def test_backup_outbox_dedupe_and_concurrent_enqueue(tmp_path):
    from nomorals.backup.ship import Outbox

    outbox = Outbox(tmp_path / "outbox")
    outbox.enqueue({"backup_id": "backup-a", "manifest": {},
                    "blob_files": []})
    outbox.enqueue({"backup_id": "backup-a", "manifest": {},
                    "blob_files": [], "error": "again"})
    assert outbox.depth() == 1
    threads = [threading.Thread(
        target=outbox.enqueue,
        args=({"backup_id": f"backup-t{i}", "manifest": {},
               "blob_files": []},)) for i in range(10)]
    marks = [threading.Thread(target=outbox.mark_failed,
                              args=("backup-a",)) for _ in range(3)]
    for t in threads + marks:
        t.start()
    for t in threads + marks:
        t.join(timeout=10)
    assert outbox.depth() == 11
    assert outbox.queued_ids() >= {"backup-a", "backup-t9"}


def _backup_home(tmp_path):
    root = tmp_path / "home"
    (root / "data").mkdir(parents=True)
    (root / "memory").mkdir()
    db = sqlite3.connect(root / "data" / "nomorals.db")
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    db.execute("INSERT INTO t (v) VALUES ('x')")
    db.commit()
    db.close()
    (root / "memory" / "note.md").write_text("note\n")
    return root


def test_backup_snapshot_label_traversal_and_unique_ids(tmp_path):
    from nomorals.backup.snapshot import take_snapshot

    root = _backup_home(tmp_path)
    work = tmp_path / "backups"
    first = take_snapshot(root, work, label="../../escape")
    assert Path(first.staging_dir).parent == work
    assert ".." not in first.backup_id
    ids = {first.backup_id}
    for _ in range(3):  # same second, same process: never collide
        snap = take_snapshot(root, work, label="manual")
        assert snap.backup_id not in ids
        ids.add(snap.backup_id)


def _coordinator(tmp_path, **kwargs):
    from nomorals.backup.coordinator import BackupCoordinator
    from nomorals.backup.protect import generate_backup_key

    root = _backup_home(tmp_path)
    key = generate_backup_key()

    class Vault:
        pass

    coord = BackupCoordinator(
        root=root, work_dir=tmp_path / "backups", vault=Vault(),
        connector=None, notifier=None, **kwargs)
    coord._key = lambda: key  # noqa: SLF001 - test seam
    return coord, key


def test_backup_cancelled_sealed_generation_queues_for_recovery(
        tmp_path):
    from nomorals.backup.ship import Outbox

    coord, _key = _coordinator(tmp_path)
    calls = {"n": 0}

    def cancel_after_manifest():
        calls["n"] += 1
        return calls["n"] >= 2  # snapshot ok, stop after manifest

    result = coord.run_backup(label="manual",
                              cancel=cancel_after_manifest)
    assert result["cancelled"] and result["queued"]
    assert result["backup_id"] in Outbox(
        tmp_path / "backups" / "outbox").queued_ids()


def test_backup_queued_run_and_s3_copy_still_attempted(tmp_path):
    coord, _key = _coordinator(tmp_path)
    shipped = {}

    class FakeS3:
        pass

    coord.s3_store = FakeS3()
    import nomorals.backup.coordinator as coord_mod

    original = coord_mod.ship_to_blob_store
    coord_mod.ship_to_blob_store = (
        lambda store, files: shipped.update(files=len(files))
        or {"ok": True})
    try:
        result = coord.run_backup(label="manual")
    finally:
        coord_mod.ship_to_blob_store = original
    assert result["queued"] is True  # no connector: queued, not shipped
    assert shipped.get("files", 0) >= 1  # 4th copy still attempted
    assert result.get("s3") == {"ok": True}


def test_backup_disk_full_is_reported_and_learned(tmp_path, monkeypatch):
    import nomorals.backup.coordinator as coord_mod
    from nomorals.backup.errors import DiskFullError

    coord, _key = _coordinator(tmp_path)
    reported = {}
    monkeypatch.setattr(
        coord_mod, "report_backup_failure",
        lambda target, bid, exc, state_dir=None:
            reported.update(bid=bid, exc=type(exc).__name__))
    monkeypatch.setattr(
        coord_mod, "protect_snapshot",
        lambda *a, **k: (_ for _ in ()).throw(
            DiskFullError("no space")))
    with pytest.raises(DiskFullError):
        coord.run_backup(label="manual")
    assert reported["exc"] == "DiskFullError"


def test_backup_missing_work_dir_is_honest(tmp_path):
    from nomorals.backup.coordinator import BackupCoordinator
    from nomorals.backup.errors import BackupError

    coord = BackupCoordinator(root=tmp_path,
                              work_dir=tmp_path / "nope")
    assert coord._prune_local()["pruned"] == []
    with pytest.raises(BackupError, match="no local generations"):
        coord.run_drill()


def test_backup_parallel_drain_isolation(tmp_path):
    from nomorals.backup.department import drain_outbox_parallel
    from nomorals.backup.ship import Outbox

    outbox = Outbox(tmp_path / "outbox")
    for i in range(5):
        outbox.enqueue({"backup_id": f"backup-d{i}", "manifest": {},
                        "blob_files": []})
    items = outbox._load()
    for item in items:
        item["next_retry_at"] = 0
    outbox._save(items)

    def ship_one(queued):
        time.sleep(0.1)
        if queued["backup_id"] == "backup-d2":
            raise RuntimeError("upload died")

    started = time.perf_counter()
    drained = drain_outbox_parallel(None, outbox, workers=6,
                                    ship_one=ship_one)
    assert time.perf_counter() - started < 0.45
    assert drained["shipped"] == 4 and drained["failed"] == 1
    assert drained["results"]["backup-d2"]["ok"] is False


def test_backup_standalone_proof():
    from nomorals.backup.department import self_proof

    proof = self_proof()
    assert proof["ok"]
    assert proof["speed"]["speedup"] > 1.5


# ---------------------------------------------------------------------------
# system_profile
# ---------------------------------------------------------------------------

def _profile(kind="pc"):
    from nomorals.system_profile.profile import SystemProfile

    return SystemProfile(detected_kind=kind, tuning_kind=kind,
                         configured_kind=None, detail="test",
                         cloud="", line=f"{kind} test")


def test_sysprofile_department_corporation_surface():
    from nomorals.system_profile import department as dept

    assert len(dept.PIPELINE) == 6
    assert "state" in dept.SPECIALISTS
    assert dept.qa_self_check()["ok"]
    stats = dept.learning_stats()
    assert "shared" in stats and "evolution_targets" in stats
    assert dept.run_system_profile_department("pipeline")["ok"]
    health = dept.system_profile_health()
    assert health["pipeline"] and "snapshot_history" in health


def test_sysprofile_durable_state_survives_and_strips_identity(
        tmp_path, monkeypatch):
    from nomorals.system_profile import state

    ledger = tmp_path / "ledger.json"
    monkeypatch.setenv("NM_SYSPROFILE_DEPT_STATE", str(ledger))
    with state._lock:
        state._cache.update(path=None, state=None)
    state.record_action("detect", True, detail="ok", latency_ms=5)
    state.record_action("detect", False, detail="errored: x")
    state.record_snapshot({"detected_kind": "pc",
                           "public_ip": "203.0.113.9",
                           "hostname": "secret-host",
                           "gaps": 1})
    # Simulate restart: drop the cache, reload from disk.
    with state._lock:
        state._cache.update(path=None, state=None)
    metrics = state.ledger_metrics()
    assert metrics["calls"] == 2 and metrics["failures"] == 1
    history = state.snapshot_history()
    assert history and "public_ip" not in history[-1]
    assert "hostname" not in history[-1]
    assert state.audit_trail()
    assert state.state_info()["snapshots"] == 1


def test_sysprofile_jitter_is_not_change_but_real_move_is():
    from nomorals.system_profile.live import _diff

    old = {"detected_kind": "pc", "battery_pct": 80.0,
           "disk_free": {"/": 10 * 1024**3}}
    jitter = {"detected_kind": "pc", "battery_pct": 79.0,
              "disk_free": {"/": 10 * 1024**3 - 10 * 1024**2}}
    assert _diff(old, jitter) == {}
    moved = {"detected_kind": "vps", "battery_pct": 50.0,
             "disk_free": {"/": 5 * 1024**3}}
    changed = _diff(old, moved)
    assert set(changed) == {"detected_kind", "battery_pct",
                            "disk_free"}


def test_sysprofile_env_typo_does_not_kill_watcher(monkeypatch):
    from nomorals.system_profile.live import LiveSystemProfile

    monkeypatch.setenv("NM_SYSPROFILE_REFRESH_S", "banana")
    monkeypatch.setenv("NM_SYSPROFILE_HISTORY_MAX", "banana")
    live = LiveSystemProfile(detect_fn=lambda: _profile())
    assert live.refresh_interval_s == 60.0
    assert live.history_max == 0


def test_sysprofile_first_snapshot_single_flight():
    from nomorals.system_profile.live import LiveSystemProfile

    calls = {"n": 0}
    lock = threading.Lock()

    def detect():
        with lock:
            calls["n"] += 1
        time.sleep(0.2)
        return _profile()

    live = LiveSystemProfile(refresh_interval_s=0, detect_fn=detect)
    threads = [threading.Thread(target=live.snapshot)
               for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert calls["n"] == 1


def test_sysprofile_cache_invalidate_not_resurrected(monkeypatch):
    import nomorals.system_profile.profile as profile_mod

    profile_mod.invalidate_cached_profile()
    started = threading.Event()
    release = threading.Event()
    calls = {"n": 0}

    def fake_detect(**kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            started.set()
            release.wait(timeout=5)
        return _profile(f"kind{calls['n']}")

    monkeypatch.setattr(profile_mod, "detect_system_profile",
                        fake_detect)
    first = profile_mod.cached_system_profile()
    assert first.detected_kind == "kind1"
    # Stale read triggers background revalidation that blocks.
    stale = profile_mod.cached_system_profile(max_age_s=0)
    assert stale is first
    assert started.wait(timeout=5)
    profile_mod.invalidate_cached_profile()
    release.set()
    time.sleep(0.2)  # let the revalidation land
    assert not profile_mod.cached_profile_info()["cached"]


def test_sysprofile_tool_actions_and_standalone_proof():
    from nomorals.system_profile.department import self_proof
    from nomorals.tools.system_profile import system_profile_sync

    assert system_profile_sync("pipeline")["ok"]
    assert system_profile_sync("targets")["ok"]
    assert system_profile_sync("history")["ok"]
    proof = self_proof()
    assert proof["ok"]
    assert proof["speed"]["speedup"] > 2


def test_department_tools_register():
    import nomorals.tools.backup_department as backup_tool
    import nomorals.tools.sync_department as sync_tool
    import nomorals.tools.system_profile_department as sp_tool

    registered = {}

    class Registry:
        context = None

        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    sync_tool.register(Registry())
    backup_tool.register(Registry())
    sp_tool.register(Registry())
    assert set(registered) == {"sync_department",
                               "backup_department",
                               "system_profile_department"}
    assert registered["sync_department"]("specialists")["ok"]
    assert registered["backup_department"]("specialists")["ok"]
    assert registered["system_profile_department"]("pipeline")["ok"]
