"""Wave-5 organs_bus corporation: parallel lanes, ordering,
backpressure, dead-letter/replay, recovery, learning, proof."""

import threading
import time

import pytest

from nomorals.organs_bus import (
    SPECIALISTS,
    BusFull,
    LaneFull,
    PersistedBus,
    TopicLaneExecutor,
    health,
    learning_stats,
    metrics,
    qa_self_check,
    record_outcome,
    register_learning_hooks,
    resolve_workers,
    self_proof,
)
from nomorals.organs_bus import department


@pytest.fixture()
def bus(tmp_path):
    instance = PersistedBus(tmp_path / "bus.jsonl", max_attempts=2,
                            retry_backoff_s=0.001)
    yield instance
    instance.close()


def test_specialists_and_health(bus):
    assert len(SPECIALISTS) >= 5
    report = health(bus)
    assert report["department"] == "organs_bus"
    assert report["bus"]["pending"] == 0
    assert report["pipeline"][-1]["department"] == "qa"


def test_publish_many_sequences_and_batch_drain(bus):
    stored = bus.publish_many(
        [{"kind": "k", "dst": "a", "payload": {"n": n}}
         for n in range(5)])
    assert [e["_topic_seq"] for e in stored] == [1, 2, 3, 4, 5]
    assert [e["_seq"] for e in stored] == sorted(
        e["_seq"] for e in stored)
    drained = bus.drain("a", limit=10)
    assert [e["payload"]["n"] for e in drained] == list(range(5))
    assert bus.drain("a") == []


def test_parallel_dispatch_per_topic_ordering_no_hol(bus):
    topics, per_topic = 6, 8
    bus.publish_many(
        [{"kind": "k", "dst": f"t{t}", "payload": {"n": n}}
         for t in range(topics) for n in range(per_topic)])
    bus.publish(kind="slow", dst="slow", payload={"n": 0})
    handled = {}
    lock = threading.Lock()
    slow_started = threading.Event()
    release = threading.Event()

    def handler(event):
        if event["dst"] == "slow":
            slow_started.set()
            release.wait(timeout=10)
        with lock:
            handled.setdefault(event["dst"], []).append(
                event["payload"]["n"])

    box = {}
    thread = threading.Thread(
        target=lambda: box.update(
            result=bus.dispatch(handler, workers=topics + 1,
                                limit=100)),
        daemon=True)
    thread.start()
    assert slow_started.wait(timeout=10)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with lock:
            done = sum(len(v) for k, v in handled.items()
                       if k != "slow")
        if done >= topics * per_topic:
            break
        time.sleep(0.005)
    assert done >= topics * per_topic, "head-of-line blocking"
    release.set()
    thread.join(timeout=10)
    assert box["result"]["delivered"] == topics * per_topic + 1
    for t in range(topics):
        assert handled[f"t{t}"] == list(range(per_topic))
    assert bus.pending_count() == 0


def test_dispatch_poison_dead_letters_without_blocking_others(bus):
    bus.publish_many(
        [{"kind": "k", "dst": "good", "payload": {"n": n}}
         for n in range(3)]
        + [{"kind": "k", "dst": "bad", "payload": {"n": 9}}])

    def handler(event):
        if event["dst"] == "bad":
            raise ValueError("poison")

    result = bus.dispatch(handler, workers=4)
    assert result["delivered"] == 3
    assert result["dead_lettered"] == 1
    review = bus.dead_letter_review()
    assert "poison" in review[0]["reason"]
    # replay recovery: fix the cause, re-drive
    assert bus.replay_dead_letters()["replayed"] == 1
    recovered = []
    result = bus.dispatch(
        lambda e: recovered.append(e["payload"]["n"]), workers=2)
    assert result["delivered"] == 1 and recovered == [9]
    assert bus.dead_letter_review() == []


def test_dispatch_unrouted_stays_pending(bus):
    bus.publish(kind="k", dst="nobody", payload={})
    result = bus.dispatch(workers=2)
    assert result["unrouted"] == 1
    assert bus.pending_count("nobody") == 1
    seen = []
    bus.subscribe("nobody", lambda e: seen.append(e["dst"]))
    assert bus.dispatch(workers=2)["delivered"] == 1
    assert seen == ["nobody"]


def test_backpressure_bounded_owner_unlimited(tmp_path):
    bounded = PersistedBus(tmp_path / "b.jsonl", max_pending=2)
    bounded.publish(dst="a")
    bounded.publish(dst="a")
    with pytest.raises(BusFull):
        bounded.publish(dst="a")
    bounded.publish(dst="owner", owner=True)  # owner bypasses
    bounded.close()
    unlimited = PersistedBus(tmp_path / "u.jsonl", max_pending=0)
    unlimited.publish_many([{"dst": "a"} for _ in range(50)])
    assert unlimited.pending_count() == 50
    unlimited.close()
    assert resolve_workers(0, items=500) >= 500


def test_lane_owner_reserve_and_backpressure():
    with TopicLaneExecutor(workers=1, owner_reserve=1,
                           max_pending=2) as lanes:
        gate = threading.Event()
        lanes.submit("bg", gate.wait, 5)
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        owner = lanes.submit("owner", lambda: "ok", owner=True)
        assert owner.result(timeout=5) == "ok"
        lanes.submit("a", lambda: None)
        lanes.submit("b", lambda: None)
        with pytest.raises(LaneFull):
            lanes.submit("c", lambda: None)
        gate.set()
    assert lanes.stats()["metrics"]["rejected_backpressure"] == 1


def test_lane_aging_prevents_starvation():
    order = []
    with TopicLaneExecutor(workers=1, owner_reserve=0,
                           aging_interval_s=0.01,
                           aging_boost=10.0) as lanes:
        gate = threading.Event()
        lanes.submit("blocker", gate.wait, 5)
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        lanes.submit("low", lambda: order.append("low"), priority=0)
        time.sleep(0.05)  # low ages past a fresh high-priority job
        lanes.submit("high", lambda: order.append("high"), priority=5)
        gate.set()
    assert order == ["low", "high"]


def test_compact_and_reopen_recovery(bus, tmp_path):
    bus.publish_many([{"dst": "a", "payload": {"n": n}}
                      for n in range(4)])
    bus.drain("a", limit=3)
    result = bus.compact()
    assert result["removed"] == 3 and result["kept"] == 1
    bus.close()
    reopened = PersistedBus(tmp_path / "bus.jsonl")
    pending = reopened.drain("a")
    assert [e["payload"]["n"] for e in pending] == [3]
    # sequence continues, never reused after compaction
    assert reopened.publish(dst="a")["_seq"] > 4
    reopened.close()


def test_corrupt_state_quarantine_redelivers(bus):
    bus.publish(dst="a", payload={"n": 1})
    assert len(bus.drain("a")) == 1
    bus.state_path.write_text("{corrupt", encoding="utf-8")
    assert bus.pending_count("a") == 1  # redelivery, never loss
    assert (str(bus.state_path) + ".corrupt")
    import pathlib
    assert pathlib.Path(str(bus.state_path) + ".corrupt").exists()
    assert bus.stats()["counters"]["state_recoveries"] >= 1


def test_learning_success_and_failure_true_labels(bus):
    captured = []
    prior = dict(department._learning_hooks)
    register_learning_hooks(
        record=lambda dept, action, success, **kw: captured.append(
            (dept, action, success, kw.get("status")))
        or {"recorded": True})
    try:
        bus.publish(dst="a")
        bus.dispatch(lambda e: None, workers=1)
        bus.publish(dst="bad")
        bus.dispatch(
            lambda e: (_ for _ in ()).throw(ValueError("x")),
            dst="bad", workers=1)
        record_outcome("organs_bus", "probe", False,
                       detail="denied", status="denied")
    finally:
        department._learning_hooks.update(prior)
    assert ("organs_bus", "publish", True, None) in captured
    assert any(c[1] == "dispatch" and c[2] for c in captured)
    assert any(c[1] == "dispatch" and not c[2]
               and c[3] == "errored" for c in captured)
    assert ("organs_bus", "probe", False, "denied") in captured
    assert metrics()["calls"] >= 1
    assert "local" in learning_stats()


def test_organs_bridge_health_and_dispatch(tmp_path, monkeypatch):
    from nomorals import organs

    class FakeDB:
        path = str(tmp_path / "nomorals.db")

        def execute(self, *a, **k):
            raise AssertionError("persisted mode must not use sqlite")

        def query(self, *a, **k):
            return []

        def query_one(self, *a, **k):
            return None

    monkeypatch.setenv("NM_ORGAN_BUS_MODE", "persisted")
    monkeypatch.setenv("NM_ORGAN_BUS_PATH",
                       str(tmp_path / "events.jsonl"))
    organs._BUS_CACHE.clear()
    try:
        organs.emit(FakeDB(), "research", "wisdom", "finding",
                    {"n": 1})
        seen = []
        result = organs.dispatch(
            FakeDB(), lambda e: seen.append(e["payload"]["n"]),
            "wisdom")
        assert result["delivered"] == 1 and seen == [1]
        report = organs.organ_bus_health(FakeDB())
        assert report["mode"] == "persisted"
        assert report["learning_wired"] is True
    finally:
        organs._BUS_CACHE.clear()


def test_qa_and_standalone_proof():
    qa = qa_self_check()
    assert qa["ok"], qa
    proof = self_proof(topics=6, per_topic=6, handler_sleep_s=0.01)
    assert proof["ok"]
    assert proof["per_topic_ordering"] is True
    assert proof["head_of_line_blocking"] is False
    assert proof["speed"]["speedup"] > 1
    assert proof["learning_successes"] >= 1
    assert proof["learning_failures"] >= 1
