"""Priority lanes: parallel departments, per-key order, owner first."""
import threading
import time

import pytest

from nomorals.core.lanes import (
    BACKGROUND,
    INTERACTIVE,
    LaneFull,
    PriorityLaneExecutor,
)


def test_independent_tasks_run_concurrently():
    with PriorityLaneExecutor(workers=4) as ex:
        start = time.monotonic()
        futs = [ex.submit(time.sleep, 0.3, priority=BACKGROUND)
                for _ in range(4)]
        # reserve=2 caps background at 2 running; still 2x serial.
        [f.result(timeout=5) for f in futs]
        assert time.monotonic() - start < 0.85  # serial would be 1.2s
    with PriorityLaneExecutor(workers=4, interactive_reserve=0) as ex:
        start = time.monotonic()
        futs = [ex.submit(time.sleep, 0.3) for _ in range(4)]
        [f.result(timeout=5) for f in futs]
        assert time.monotonic() - start < 0.55


def test_same_key_ordering_preserved_other_keys_parallel():
    with PriorityLaneExecutor(workers=4) as ex:
        order, lock = [], threading.Lock()
        active = {"chat-1": 0, "peak": 0}

        def rec(n):
            with lock:
                active["chat-1"] += 1
                active["peak"] = max(active["peak"], active["chat-1"])
            time.sleep(0.01)
            with lock:
                order.append(n)
                active["chat-1"] -= 1

        futs = [ex.submit(rec, i, key="chat-1") for i in range(15)]
        other = ex.submit(lambda: "other", key="chat-2")
        assert other.result(timeout=5) == "other"
        [f.result(timeout=5) for f in futs]
        assert order == list(range(15))
        assert active["peak"] == 1  # same conversation never overlaps


def test_interactive_jumps_background_backlog():
    with PriorityLaneExecutor(workers=2, interactive_reserve=1) as ex:
        gate = threading.Event()
        started = []
        # Saturate background allowance (workers-reserve = 1 running).
        first = ex.submit(lambda: gate.wait(5), priority=BACKGROUND)
        queued = [ex.submit(lambda: started.append("bg"),
                            priority=BACKGROUND) for _ in range(5)]
        owner = ex.submit(lambda: "owner", priority=INTERACTIVE)
        # Owner runs on the reserved worker despite the backlog and
        # the still-blocked background job.
        assert owner.result(timeout=2) == "owner"
        assert started == []
        gate.set()
        first.result(timeout=5)
        [f.result(timeout=5) for f in queued]


def test_failure_in_one_lane_does_not_stall_others():
    with PriorityLaneExecutor(workers=3) as ex:
        def boom():
            raise ValueError("lane failure")
        bad = ex.submit(boom, key="chat-1")
        good = ex.submit(lambda: 42, key="chat-2", priority=INTERACTIVE)
        after = ex.submit(lambda: "after", key="chat-1")
        assert good.result(timeout=5) == 42
        with pytest.raises(ValueError):
            bad.result(timeout=5)
        assert after.result(timeout=5) == "after"  # same key unblocked
        stats = ex.stats()
        assert stats["lanes"]["standard"]["failed"] == 1


def test_backpressure_bounded_lane_interactive_unbounded():
    with PriorityLaneExecutor(
            workers=1, interactive_reserve=0,
            max_pending={BACKGROUND: 2}) as ex:
        gate = threading.Event()
        running = ex.submit(lambda: gate.wait(5), priority=BACKGROUND)
        time.sleep(0.05)
        ex.submit(lambda: None, priority=BACKGROUND)
        ex.submit(lambda: None, priority=BACKGROUND)
        with pytest.raises(LaneFull):
            ex.submit(lambda: None, priority=BACKGROUND)
        # Owner lane never rejected by a background bound.
        owner = ex.submit(lambda: "owner", priority=INTERACTIVE)
        gate.set()
        running.result(timeout=5)
        assert owner.result(timeout=5) == "owner"
