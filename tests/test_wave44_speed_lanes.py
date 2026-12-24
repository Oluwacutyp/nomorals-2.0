"""Wave 44 speed lanes: no queue ever serialises the system.

Stephanie: speed without Telegram Serverless; profile-aware runtime
— capability identical on every profile, only sizing adapts.

Root causes pinned here (measured on base 1df486ef, 4,000 trivial
jobs queued behind saturated workers):

* PriorityLaneExecutor rescanned its whole pending list (with a
  Future.cancelled() lock per element) on every pick/submit:
  submit 545ms, drain 27.5s on 2 workers.  Indexed candidate
  heaps: submit ~104ms, drain ~198ms.
* VirtualCPUFarm sorted/scanned all pending on every worker wake
  and notify_all-herded every elastic worker per enqueue, plus an
  O(pending) runnable rescan per submit: direct submit 4.1s.
  Candidate heads + split owner condition + O(1) counters.
* Cancelled farm jobs were skipped by pick but never removed:
  pending leak, bound pollution, shutdown worker-exit block.
* Idle-gate denial parked a worker even with real work waiting.
* Group dedupe eviction was list pop(0) under the global lock and
  dedupe check/record were separate critical sections (concurrent
  redelivery could run twice); stats() held the lock through
  department stats; mailbox owner-command scan was O(mailbox)/turn.
* Command classification stat()ed runtime.py on every submit.
* Scheduler loop slept a full tick after each tick (period drift).

Timing bounds are deliberately generous (shared CI CPU); they pin
the asymptotic shape, not a benchmark record.  No real traffic.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from nomorals.agents.partner.command_lanes import (
    BRAIN,
    DETERMINISTIC,
    CommandLaneDispatcher,
    classify_command_lane,
    command_lane_sizing,
)
from nomorals.agents.partner.group_runtime import GroupTurnRuntime
from nomorals.core.lanes import (
    BACKGROUND,
    IDLE,
    INTERACTIVE,
    STANDARD,
    PriorityLaneExecutor,
    VirtualCPUFarm,
)
from nomorals.core.profile import EnvironmentProfile, detect_live_signals
from nomorals.core.runtune import CAPABILITY_INVARIANTS, build_tune


def _msg(platform, gid, n):
    chat_id = f"{gid}@g.us" if platform == "whatsapp" else f"-{gid}"
    chat = SimpleNamespace(platform=platform, chat_id=chat_id,
                           kind="group", thread_id="",
                           key=f"{platform}:{chat_id}")
    return SimpleNamespace(chat=chat, sender_id="u1",
                           message_id=f"{gid}-{n}", text=f"turn {n}",
                           meta={})


# ── lane executor: backlog is not quadratic ────────────────────────

def test_lane_backlog_submit_and_drain_not_quadratic():
    release = threading.Event()
    ex = PriorityLaneExecutor(workers=2, interactive_reserve=0,
                              farm=False, department="w44-backlog",
                              work_kind="io")
    try:
        for _ in range(2):
            ex.submit(lambda: release.wait(10), priority=BACKGROUND)
        time.sleep(0.1)
        start = time.monotonic()
        futs = [ex.submit(lambda i=i: i, priority=BACKGROUND)
                for i in range(3000)]
        submit_s = time.monotonic() - start
        assert submit_s < 1.5, submit_s
        assert ex.stats()["pending"] == 3000
        release.set()
        start = time.monotonic()
        assert [f.result(timeout=20) for f in futs] == list(range(3000))
        drain_s = time.monotonic() - start
        # Old shape: ~15s+ at this depth (O(n^2) pick scans).
        assert drain_s < 4.0, drain_s
    finally:
        release.set()
        ex.shutdown()


def test_lane_key_fifo_owner_reserve_and_cross_key_parallel():
    release = threading.Event()
    ex = PriorityLaneExecutor(workers=4, interactive_reserve=1,
                              farm=False, department="w44-keys",
                              work_kind="io")
    try:
        # Saturate every non-reserve worker with background work.
        for _ in range(6):
            ex.submit(lambda: release.wait(10), priority=BACKGROUND)
        time.sleep(0.1)
        start = time.monotonic()
        owner = ex.submit(lambda: "owner", priority=INTERACTIVE,
                          key="chat-owner")
        assert owner.result(timeout=5) == "owner"
        assert time.monotonic() - start < 1.0  # reserve, not queue
        release.set()
        order = []
        lock = threading.Lock()

        def turn(i):
            with lock:
                order.append(i)
            return i

        futs = [ex.submit(turn, i, priority=STANDARD, key="chat-a")
                for i in range(50)]
        other = [ex.submit(turn, 1000 + i, priority=STANDARD,
                           key=f"chat-{i}") for i in range(20)]
        assert [f.result(timeout=10) for f in futs] == list(range(50))
        [f.result(timeout=10) for f in other]
        same_key = [i for i in order if i < 1000]
        assert same_key == list(range(50))  # FIFO inside the key
    finally:
        release.set()
        ex.shutdown()


def test_lane_cancelled_queued_job_unblocks_key():
    release = threading.Event()
    ex = PriorityLaneExecutor(workers=1, interactive_reserve=0,
                              farm=False, department="w44-cancel",
                              work_kind="io")
    try:
        first = ex.submit(lambda: release.wait(10), key="k")
        doomed = ex.submit(lambda: "never", key="k")
        third = ex.submit(lambda: "third", key="k")
        time.sleep(0.1)
        assert doomed.cancel()
        release.set()
        assert first.result(timeout=5)
        assert third.result(timeout=5) == "third"
        assert ex.stats()["pending"] == 0
    finally:
        release.set()
        ex.shutdown()


# ── farm: candidates, owner condition, cancellation, idle gate ────

def test_farm_batch_submit_not_quadratic_and_owner_jumps():
    release = threading.Event()
    farm = VirtualCPUFarm(physical_threads=2, elastic=True,
                          max_physical_threads=16)
    try:
        for _ in range(2):
            farm.submit(lambda: release.wait(10), vcore="w44",
                        priority=BACKGROUND, max_pending=0)
        time.sleep(0.1)
        start = time.monotonic()
        futs = [farm.submit(lambda i=i: i, vcore="w44",
                            priority=BACKGROUND, max_pending=0)
                for i in range(2000)]
        submit_s = time.monotonic() - start
        # Old shape: ~2s at this depth (herd + runnable rescan).
        assert submit_s < 2.5, submit_s
        owner_start = time.monotonic()
        owner = farm.submit_owner(lambda: "owner-now")
        assert owner.result(timeout=5) == "owner-now"
        assert time.monotonic() - owner_start < 1.0
        release.set()
        assert [f.result(timeout=20) for f in futs] == list(range(2000))
    finally:
        release.set()
        farm.shutdown()


def test_farm_cancelled_pending_removed_and_shutdown_prompt():
    release = threading.Event()
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        farm.submit(lambda: release.wait(10), vcore="w44c",
                    priority=STANDARD, max_pending=0)
        time.sleep(0.1)
        doomed = [farm.submit(lambda: "never", vcore="w44c",
                              priority=STANDARD, max_pending=0)
                  for _ in range(5)]
        for fut in doomed:
            assert fut.cancel()
        deadline = time.monotonic() + 2
        while farm.pending_count() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert farm.pending_count() == 0  # no cancelled leak
        release.set()
        start = time.monotonic()
        farm.shutdown()
        assert time.monotonic() - start < 3.0
    finally:
        release.set()
        farm.shutdown()


def test_farm_aging_background_not_starved_by_standard_stream():
    release = threading.Event()
    farm = VirtualCPUFarm(physical_threads=1, aging_s=0.005)
    try:
        farm.submit(lambda: release.wait(10), vcore="w44a",
                    priority=STANDARD, max_pending=0)
        time.sleep(0.05)
        done = []
        lock = threading.Lock()

        def mark(name):
            with lock:
                done.append(name)
            return name

        bg = farm.submit(lambda: mark("background"), vcore="w44a",
                         priority=BACKGROUND, max_pending=0)
        time.sleep(0.15)  # background ages into the standard band
        std = [farm.submit(lambda i=i: mark(f"std-{i}"), vcore="w44a",
                           priority=STANDARD, max_pending=0)
               for i in range(10)]
        release.set()
        assert bg.result(timeout=10) == "background"
        [f.result(timeout=10) for f in std]
        # Aged background runs early, never behind the whole stream.
        assert done.index("background") < len(done) - 1, done
    finally:
        release.set()
        farm.shutdown()


def test_farm_idle_gate_denial_falls_back_to_real_work():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        release = threading.Event()
        farm.submit(lambda: release.wait(10), vcore="w44i",
                    priority=STANDARD, max_pending=0)
        time.sleep(0.05)

        def idle_work():
            yield
            return "idle-done"

        farm.submit_idle(idle_work, category="indexing")
        real = farm.submit(lambda: "real", vcore="w44i",
                           priority=BACKGROUND, max_pending=0)
        # Force the headroom gate closed: pick must still serve
        # real work instead of parking the only worker.
        farm._idle_gate_locked = lambda job, now: False
        release.set()
        assert real.result(timeout=5) == "real"
    finally:
        release.set()
        farm.shutdown(wait=False)


def test_farm_many_groups_keyed_parallel_no_starvation():
    farm = VirtualCPUFarm(physical_threads=4, elastic=True,
                          max_physical_threads=32)
    try:
        start = time.monotonic()
        futs = []
        for gid in range(40):  # TG + WA shaped keys, 5 turns each
            platform = "telegram" if gid % 2 == 0 else "whatsapp"
            for n in range(5):
                futs.append(farm.submit(
                    lambda gid=gid, n=n: (time.sleep(0.01), (gid, n))[1],
                    group=f"{platform}:{gid}",
                    key=f"{platform}:{gid}", max_pending=0))
        results = [f.result(timeout=20) for f in futs]
        elapsed = time.monotonic() - start
        assert len(results) == 200
        # Serial would be 2s of sleeps alone; parallel groups beat it.
        assert elapsed < 1.8, elapsed
    finally:
        farm.shutdown()


# ── group runtime: dedupe race, parallel groups, owner command ────

def test_group_concurrent_redelivery_runs_handler_once():
    runtime = GroupTurnRuntime(workers=8)
    try:
        calls = []
        lock = threading.Lock()

        def handler(message):
            with lock:
                calls.append(message.message_id)
            time.sleep(0.02)
            return "done"

        msg = _msg("telegram-bot", 7, 1)
        futs = []
        threads = [threading.Thread(
            target=lambda: futs.append(runtime.submit(msg, handler)))
            for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert [f.result(timeout=10) for f in futs] == ["done"] * 16
        assert calls == ["7-1"]  # exactly once, however raced
    finally:
        runtime.shutdown()


def test_group_many_groups_parallel_and_stats_fast():
    runtime = GroupTurnRuntime(workers=16)
    try:
        def handler(message):
            time.sleep(0.03)
            return message.text

        start = time.monotonic()
        futs = [runtime.submit(_msg(p, gid, n), handler)
                for gid in range(1, 21)
                for p in ("telegram-bot", "whatsapp")
                for n in range(3)]
        stats = runtime.stats()  # must not stall submits
        assert stats["stats"]["submitted"] == len(futs)
        [f.result(timeout=15) for f in futs]
        elapsed = time.monotonic() - start
        # 40 groups x 3 serial turns x 30ms = 3.6s if serialised.
        assert elapsed < 2.5, elapsed
    finally:
        runtime.shutdown()


# ── command lanes + profile invariants ─────────────────────────────

_CANONICAL = {  # kind -> (cpu, ram_mb, (min, target, max) vcpus)
    "embedded": (1, 1024, (1, 1, 2)),
    "termux": (4, 4096, (1, 2, 3)),
    "mobile": (4, 4096, (1, 2, 3)),
    "vps": (4, 8192, (2, 4, 8)),
    "pc": (8, 16384, (2, 4, 8)),
    "workstation": (16, 65536, (4, 8, 16)),
}


def _tune(kind, *, pressure=False):
    cpu, mem, (lo, mid, hi) = _CANONICAL[kind]
    prof = EnvironmentProfile(kind=kind, min_vcpus=lo,
                              target_vcpus=mid, max_vcpus=hi,
                              cpu=cpu, memory_mb=mem,
                              detail=f"canonical {kind}")
    live = detect_live_signals(
        prof, cpu=cpu, load=40.0 if pressure else 0.1,
        ram_total_mb=mem,
        ram_available_mb=64 if pressure else mem // 2,
        battery_percent=5.0 if pressure else None,
        charging=False if pressure else None,
        thermal_c=95.0 if pressure else None, gpu=False)
    return build_tune(None, profile=prof, live=live, environ={})


def test_profile_capability_same_sizing_only_adapts():
    kinds = ["embedded", "termux", "vps", "pc", "workstation"]
    tunes = {k: _tune(k) for k in kinds}
    # Capability: identical everywhere, pressure included.
    for kind in kinds:
        assert tunes[kind].capability_dict() == CAPABILITY_INVARIANTS
        assert _tune(kind, pressure=True).capability_dict() == \
            CAPABILITY_INVARIANTS
    # Sizing: widths adapt (monotonic), floors never give.
    sizings = {k: command_lane_sizing(tunes[k], env={}) for k in kinds}
    fast = [sizings[k].fast_workers for k in kinds]
    brain = [sizings[k].brain_workers for k in kinds]
    assert fast == sorted(fast) and brain == sorted(brain)
    assert fast[-1] > fast[0]  # big hardware really scales up
    for kind in kinds:
        assert sizings[kind].fast_reserve >= 1, kind
        assert sizings[kind].brain_reserve >= 1, kind
        assert sizings[kind].aging_s > 0, kind


def test_command_dispatcher_same_surface_smallest_profile():
    """Embedded sizing runs the full command surface; owner and
    deterministic commands still jump a saturated brain lane."""
    sizing = command_lane_sizing(_tune("embedded"), env={})
    release = threading.Event()
    with CommandLaneDispatcher(sizing) as dispatcher:
        for i in range(sizing.brain_workers * 3):
            dispatcher.submit(lambda: release.wait(10), lane=BRAIN,
                              chat_key=f"brain-{i}")
        time.sleep(0.1)
        start = time.monotonic()
        assert dispatcher.run(lambda: "det", timeout=5,
                              lane=DETERMINISTIC,
                              chat_key="det") == "det"
        assert dispatcher.run(lambda: "own", timeout=5, lane=BRAIN,
                              owner=True, chat_key="own") == "own"
        assert time.monotonic() - start < 1.5
        release.set()


def test_classify_command_lane_hot_path_cached():
    assert classify_command_lane("status") == DETERMINISTIC
    start = time.monotonic()
    for _ in range(2000):
        assert classify_command_lane("status") == DETERMINISTIC
    # No stat()/lock per command on the hot path.
    assert time.monotonic() - start < 0.5


def test_farm_capability_manifest_profile_invariant():
    manifests = {}
    for threads in (1, 8):
        with VirtualCPUFarm(physical_threads=threads) as farm:
            manifests[threads] = {
                k: v for k, v in farm.capability_manifest().items()
                if k != "physical_threads"}
    assert manifests[1] == manifests[8]


# ── scheduler fixed period ─────────────────────────────────────────

def test_scheduler_loop_period_does_not_drift_by_tick_duration():
    from nomorals.agents.scheduler import Scheduler

    sched = Scheduler.__new__(Scheduler)
    sched._stop = threading.Event()
    sched._generation = 0
    sched.tick_seconds = 0.2
    ticks = []

    def fake_tick():
        ticks.append(time.monotonic())
        time.sleep(0.15)  # tick work takes most of the period
        return []

    sched.tick = fake_tick
    thread = threading.Thread(target=sched._loop, daemon=True)
    start = time.monotonic()
    thread.start()
    time.sleep(0.72)
    sched._stop.set()
    thread.join(timeout=2)
    elapsed = time.monotonic() - start
    # Fixed period: ticks at ~0, .2, .4, .6 (>=4 starts in .72s
    # window incl. the one in flight).  Old drift shape (sleep a
    # full period after each tick): period .35s, only 3 starts.
    assert len(ticks) >= 4, (len(ticks), elapsed)
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    assert all(gap < 0.3 for gap in gaps), gaps
