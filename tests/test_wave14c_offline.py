"""Wave 14C offline: queue durability/dedupe, sync lanes/conflicts, matrix, tools.

Imports every offline module by dotted path (QA mapping) and
exercises the real behaviour hermetically (tmp roots only).
"""

from __future__ import annotations

import json
import threading
import time

import pytest

import nomorals.offline
import nomorals.offline.department
import nomorals.offline.matrix
import nomorals.offline.queue
import nomorals.offline.sync
import nomorals.offline.tools
from nomorals.offline import OfflineQueue, SyncEngine
from nomorals.offline.matrix import (
    explain,
    features_at,
    matrix_summary,
    matrix_table,
    offline_level,
    register_feature,
    validate_matrix,
)
from nomorals.offline.queue import OfflineQueueError
from nomorals.offline.tools import run_offline_tool


def test_matrix_explain_register_validate():
    assert offline_level("payments") == "unavailable"
    assert explain("payments")["allowed"] is False
    assert explain("email_send")["allowed"] is True
    assert explain("nope_feature")["known"] is False
    assert validate_matrix()["ok"]
    assert matrix_summary()["features"] == len(matrix_table())
    assert "chat_reply" in features_at("full")
    register_feature("wave14c_feature", "degraded", "queued")
    try:
        assert offline_level("wave14c_feature") == "degraded"
        with pytest.raises(ValueError):
            register_feature("wave14c_feature", "full")
        register_feature("wave14c_feature", "full", replace=True)
        assert offline_level("wave14c_feature") == "full"
    finally:
        nomorals.offline.matrix.OFFLINE_MATRIX.pop("wave14c_feature", None)


def test_queue_idempotency_batch_and_validation(tmp_path):
    queue = OfflineQueue(tmp_path / "q")
    first = queue.enqueue("email_send", {"to": "a"}, idempotency_key="k1")
    again = queue.enqueue("email_send", {"to": "a"}, idempotency_key="k1")
    assert again.id == first.id and queue.count_pending() == 1
    batch = queue.enqueue_many([
        {"kind": "note", "entity": "e1", "base_version": 0},
        {"kind": "note", "idempotency_key": "k1"},
        {"kind": ""},
        {"kind": "note", "payload": {"bad": object()}},
    ])
    assert len(batch["added"]) == 1
    assert batch["deduped"] == [first.id]
    assert len(batch["errors"]) == 2
    with pytest.raises(OfflineQueueError):
        queue.enqueue("  ")
    stats = queue.stats()
    assert stats["pending"] == 2 and stats["by_kind"]["note"] == 1
    assert queue.doctor()["ok"] and queue.doctor()["backup_exists"]


def test_queue_corrupt_recovers_from_backup(tmp_path):
    root = tmp_path / "q"
    queue = OfflineQueue(root)
    queue.enqueue("note", {"i": 1})
    (root / "queue.json").write_text("{corrupt", encoding="utf-8")
    recovered = OfflineQueue(root)
    assert recovered.count_pending() == 1
    assert recovered.recovered_from_backup
    # Both copies corrupt: quarantine + save refusal, never silent loss.
    (root / "queue.json").write_text("{corrupt", encoding="utf-8")
    (root / "queue.json.bak").write_text("{corrupt", encoding="utf-8")
    broken = OfflineQueue(root)
    assert broken.all() == []
    assert (root / "queue.json.corrupt").exists()
    with pytest.raises(OfflineQueueError):
        broken.enqueue("note", {})


def test_queue_concurrent_enqueue_lossless(tmp_path):
    queue = OfflineQueue(tmp_path / "q")
    threads = [threading.Thread(
        target=lambda i=i: queue.enqueue("note", {"i": i}))
        for i in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert queue.count_pending() == 24
    assert len({a.id for a in queue.all()}) == 24


def test_sync_parallel_per_entity_fifo_and_preview(tmp_path):
    queue = OfflineQueue(tmp_path / "q")
    queue.enqueue_many([
        {"kind": "note", "entity": f"e{i % 4}", "base_version": i // 4,
         "payload": {"i": i}} for i in range(16)])
    seen: list[tuple[str, int]] = []
    lock = threading.Lock()
    concurrent = {"now": 0, "max": 0}

    def apply(action):
        with lock:
            concurrent["now"] += 1
            concurrent["max"] = max(concurrent["max"], concurrent["now"])
        time.sleep(0.02)
        with lock:
            concurrent["now"] -= 1
            seen.append((action.entity, action.payload["i"]))

    engine = SyncEngine(queue, apply, {f"e{i}": 0 for i in range(4)})
    assert engine.preview()["would_apply"] == 16
    result = engine.sync(workers=4)
    assert result.ok and len(result.applied) == 16
    # Independent entities really ran in parallel lanes (observed
    # concurrency, not a wall-clock race against a loaded machine).
    assert concurrent["max"] >= 2
    for entity in {f"e{i}" for i in range(4)}:
        order = [i for ent, i in seen if ent == entity]
        assert order == sorted(order)
    assert engine.stats()["applied_total"] == 16


def test_sync_conflict_resolve_and_retry(tmp_path):
    queue = OfflineQueue(tmp_path / "q")
    stale = queue.enqueue("note", {}, entity="doc", base_version=0)
    engine = SyncEngine(queue, lambda a: None, {"doc": 3})
    result = engine.sync()
    assert len(result.conflicts) == 1 and not result.ok
    assert queue.get(stale.id).status == "conflict"
    assert engine.conflicts(open_only=True)
    engine.resolve_conflict(stale.id, "retry")
    assert queue.get(stale.id).base_version == 3
    assert engine.sync().ok
    assert not engine.conflicts(open_only=True)

    queue.enqueue("note", {}, entity="doc", base_version=0)
    engine2 = SyncEngine(queue, lambda a: None, {"doc": 9})
    engine2.sync()
    target = queue.by_status("conflict")[0]
    engine2.resolve_conflict(target.id, "drop")
    assert queue.get(target.id).error == "dropped by owner resolution"

    attempts = {"n": 0}

    def flaky(action):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transport down")

    queue2 = OfflineQueue(tmp_path / "q2")
    queue2.enqueue("email_send", {})
    engine3 = SyncEngine(queue2, flaky)
    assert engine3.sync(retries=2, backoff_s=0).ok
    assert attempts["n"] == 3


def test_requeue_failed_and_prune(tmp_path):
    queue = OfflineQueue(tmp_path / "q")
    queue.enqueue("note", {})
    engine = SyncEngine(
        queue, lambda a: (_ for _ in ()).throw(RuntimeError("down")))
    assert not engine.sync().ok
    assert queue.by_status("failed")
    assert queue.requeue_failed() == 1
    assert queue.count_pending() == 1
    assert SyncEngine(queue, lambda a: None).sync().ok
    assert queue.clear_synced() == 1
    queue.enqueue("note", {})
    pruned = queue.prune(keep_statuses=("pending",))
    assert pruned["kept"] == 1


def test_tools_surface_and_department(tmp_path):
    root = str(tmp_path / "q")
    added = run_offline_tool("enqueue", root=root, kind="note",
                             payload={"x": 1}, idempotency_key="t1")
    assert added["ok"] and added["action_row"]["kind"] == "note"
    assert run_offline_tool("pending", root=root)["count"] == 1
    assert run_offline_tool("explain", feature="maps")["level"] == "degraded"
    assert run_offline_tool("bogus", root=root)["ok"] is False
    dept = nomorals.offline.department
    assert dept.tool_spec()["name"] == "offline_department"
    assert dept.qa_self_check()["ok"]
    proof = dept.self_proof()
    assert proof["ok"] and proof["demo"]["per_entity_fifo"]
    assert json.dumps(dept.health(), default=str)
