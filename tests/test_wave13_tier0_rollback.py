"""Wave-13 tier0_rollback: exactly-once, lanes, journal, learning."""

from __future__ import annotations

import threading
import time

import pytest

from nomorals import tier0_rollback as t


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    t.clear_registry()
    yield
    t.clear_registry()


def test_concurrent_rollback_runs_fn_exactly_once():
    calls = []
    t.record_promotion("x", lambda: (time.sleep(0.05), calls.append(1)))
    threads = [threading.Thread(target=lambda: t.rollback("x"))
               for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == [1]
    assert t.promotion_status("x")["status"] == "rolled_back"


def test_concurrent_failure_waiters_share_verdict_not_retry_storm():
    calls = []

    def boom():
        calls.append(1)
        time.sleep(0.03)
        raise RuntimeError("nope")

    t.record_promotion("bad", boom)
    errors, results = [], []

    def call():
        try:
            results.append(t.rollback("bad"))
        except RuntimeError as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=call) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(calls) == 1  # one attempt, shared verdict
    assert len(errors) == 1  # only the executor sees the raise
    assert all(r["status"] == "rollback_failed" for r in results)
    status = t.promotion_status("bad")
    assert status["rollback_attempts"] == 1
    assert "nope" in status["rollback_error"]


def test_failed_rollback_retryable_and_error_cleared_on_success():
    state = {"fail": True}

    def flaky():
        if state["fail"]:
            raise ValueError("first attempt")
        state["fail"] = False

    t.record_promotion("flaky", flaky)
    with pytest.raises(ValueError):
        t.rollback("flaky")
    assert t.promotion_status("flaky")["status"] == "rollback_failed"
    state["fail"] = False
    record = t.rollback("flaky")
    assert record["status"] == "rolled_back"
    assert record["rollback_error"] is None  # no stale error
    assert record["rollback_attempts"] == 2


def test_verify_rollback_false_is_failure_not_success():
    t.record_promotion("v", lambda: None, verify_rollback=lambda: False)
    with pytest.raises(RuntimeError, match="verification failed"):
        t.rollback("v")
    assert t.promotion_status("v")["status"] == "rollback_failed"
    assert t.promotion_status("v")["verified"] is False


def test_metadata_is_deep_copied_both_ways():
    meta = {"a": [1]}
    record = t.record_promotion("m", lambda: None, metadata=meta)
    meta["a"].append(99)
    record["metadata"]["a"].append(100)
    assert t.promotion_status("m")["metadata"] == {"a": [1]}


def test_cascade_and_dependency_wave_order():
    order = []
    t.record_promotion("base", lambda: order.append("base"))
    t.record_promotion("mid", lambda: order.append("mid"),
                       depends_on=["base"])
    t.record_promotion("top", lambda: order.append("top"),
                       depends_on=["mid"])
    t.rollback("base", cascade=True)
    assert order == ["top", "mid", "base"]


def test_rollback_all_parallel_beats_serial_and_isolates_failures():
    for i in range(8):
        t.record_promotion(f"p{i}", lambda: time.sleep(0.08))
    t0 = time.perf_counter()
    serial = t.rollback_all(workers=1)
    serial_s = time.perf_counter() - t0
    assert all(r["status"] == "rolled_back" for r in serial)
    for i in range(8):
        t.record_promotion(f"p{i}", lambda: time.sleep(0.08))

    def boom():
        raise RuntimeError("lane failure")

    t.record_promotion("boom", boom)
    t0 = time.perf_counter()
    parallel = t.rollback_all(workers=0)
    parallel_s = time.perf_counter() - t0
    assert parallel_s < serial_s / 2
    by_name = {r["name"]: r for r in parallel}
    assert by_name["boom"]["status"] == "rollback_failed"
    assert sum(r["status"] == "rolled_back" for r in parallel) == 8
    # Results in record order regardless of completion order.
    assert [r["name"] for r in parallel] == \
        [f"p{i}" for i in range(8)] + ["boom"]


def test_journal_recovery_reports_orphans(tmp_path, monkeypatch):
    journal = tmp_path / "journal.jsonl"
    monkeypatch.setenv("NM_TIER0_JOURNAL_PATH", str(journal))
    t.record_promotion("kept", lambda: None)
    t.record_promotion("gone", lambda: None)
    t.rollback("gone")
    # Simulate process death: registry forgets, journal remembers.
    t._forget("kept")
    t._forget("gone")
    journal.write_text(journal.read_text() + "not json\n")
    recovery = t.recover()
    assert recovery["corrupt_lines"] == 1
    assert [o["name"] for o in recovery["orphans"]] == ["kept"]


def test_rerecord_is_fresh_generation():
    t.record_promotion("g", lambda: None)
    t.rollback("g")
    record = t.record_promotion("g", lambda: None)
    assert record["generation"] == 2
    assert record["status"] == "active"
    assert record["rollback_attempts"] == 0


def test_learning_records_true_labels():
    from nomorals.core import department_learning as dl

    before = dl.department_learning_stats("tier0_rollback")["total"]
    t.record_promotion("learned", lambda: None)
    t.rollback("learned")

    def boom():
        raise RuntimeError("teach me")

    t.record_promotion("learned-bad", boom)
    with pytest.raises(RuntimeError):
        t.rollback("learned-bad")
    with pytest.raises(KeyError):
        t.rollback("learned-missing")
    after = dl.department_learning_stats("tier0_rollback")
    assert after["total"] >= before + 5
    assert after["failures"] >= 1  # errored rollback, true label
    assert t.metrics()["actions"]["rollback"]["failure"] >= 1
    assert t.learning_stats()["shared"]["known"]


def test_qa_and_proof_leave_live_registry_intact():
    t.record_promotion("live", lambda: None)
    assert t.qa_self_check()["ok"]
    proof = t.self_proof()
    assert proof["ok"] and proof["speed"]["speedup"] > 2
    assert proof["recovery_orphans"] == 1
    assert t.promotion_status("live")["status"] == "active"
    assert t.health()["status"] == "ok"
    assert t.main(["health"]) == 0
    assert t.main(["recover"]) == 0


def test_validation_and_unknown():
    with pytest.raises(ValueError):
        t.record_promotion("  ", lambda: None)
    with pytest.raises(TypeError):
        t.record_promotion("x", None)
    with pytest.raises(ValueError):
        t.record_promotion("x", lambda: None, depends_on=["x"])
    with pytest.raises(KeyError):
        t.rollback("missing")
    assert t.resolve_workers(0, items=500) >= 500
    assert t.resolve_workers(3, items=10) == 3
