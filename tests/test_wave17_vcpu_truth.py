"""Wave 17 F: actual host vCPU truth.

Stephanie's correction: software vcores/lanes are concurrency and
fairness, not compute.  Lane-busy % (thread occupancy incl. IO
waits — the synthetic wave-15/16 "99.3%") must never be presented
as host vCPU utilization.  These tests pin the three separate
numbers (lane_busy_fraction / host_cpu_utilization measured from
/proc/stat deltas / process_cpu_cores), work classification and
routing by physics (io->lanes, cpu->process pool, blocking_native
->sacrificial process), real capacity detection (affinity/cgroup),
owner reserve, and idle admission only into measured headroom.
"""
from __future__ import annotations

import os
import time

import pytest

from nomorals.core.lanes import (
    HostCpuSampler,
    PriorityLaneExecutor,
    VirtualCPUFarm,
    classify_work,
    cpu_pool_workers_for,
    host_cpu_capacity,
    idle_headroom,
    normalize_work_kind,
    owner_reserve_cpus,
    parse_proc_stat,
    route_for_work,
    run_blocking_native,
    run_cpu_bound,
)


def _burn(n=400_000):
    total = 0
    for i in range(n):
        total += i * i
    return total


def _sleep_s(seconds=5.0):
    time.sleep(seconds)
    return "slept"


# -- classification ---------------------------------------------------

def test_classify_explicit_heuristic_unknown():
    assert classify_work(pow, explicit="cpu")["routes"] is True
    assert classify_work(pow, explicit="blocking-native")["kind"] == \
        "blocking_native"
    assert classify_work(pow, explicit="io")["kind"] == "io"
    # Heuristics label + recommend, never silently reroute.
    def fetch_http_thing():
        return 1
    guessed = classify_work(fetch_http_thing)
    assert guessed["kind"] == "io" and guessed["routes"] is False
    assert guessed["source"] == "heuristic"

    def hash_payload():
        return 1
    assert classify_work(hash_payload)["kind"] == "cpu"

    def mt5_terminal_call():
        return 1
    assert classify_work(mt5_terminal_call)["kind"] == \
        "blocking_native"
    # Honest unknown.
    unknown = classify_work(pow)
    assert unknown["kind"] == "unknown"
    assert unknown["confidence"] == 0.0
    # Callable-declared kind routes.
    def declared():
        return 1
    declared.__nm_work_kind__ = "cpu"
    assert classify_work(declared)["routes"] is True
    with pytest.raises(ValueError):
        normalize_work_kind("quantum")
    assert "process" in route_for_work("cpu")
    assert "sacrificial" in route_for_work("blocking_native")


# -- real capacity ------------------------------------------------------

def test_host_capacity_provenance_and_reserve():
    cap = host_cpu_capacity()
    assert cap["effective_cpus"] >= 1
    assert cap["provenance"], "every input carries its source"
    assert cap["binding_constraint"]
    if hasattr(os, "sched_getaffinity"):
        assert cap["affinity_cpus"] == len(os.sched_getaffinity(0))
        assert cap["effective_cpus"] <= cap["affinity_cpus"]
    assert owner_reserve_cpus(1) == 0.25
    assert owner_reserve_cpus(4) == 1.0
    assert owner_reserve_cpus(64) == 1.0
    assert cpu_pool_workers_for(1) == 1
    assert cpu_pool_workers_for(4) == 3  # 4 - 1 owner reserve
    assert cpu_pool_workers_for(2) == 1  # 2 - 0.5 reserve, floor


def test_cgroup_quota_parsing(tmp_path):
    # cgroup v2 quota: 1.5 CPUs.
    (tmp_path / "cpu.max").write_text("150000 100000\n")
    cap = host_cpu_capacity(cgroup_root=str(tmp_path))
    assert cap["cgroup_quota_cpus"] == 1.5
    assert cap["effective_cpus"] <= 1.5
    assert any("cpu.max" in p for p in cap["provenance"])
    # cgroup v2 unlimited.
    (tmp_path / "cpu.max").write_text("max 100000\n")
    cap = host_cpu_capacity(cgroup_root=str(tmp_path))
    assert cap["cgroup_quota_cpus"] is None
    # cgroup v1 quota + cpuset.
    v1 = tmp_path / "v1"
    (v1 / "cpu").mkdir(parents=True)
    (v1 / "cpuset").mkdir()
    (v1 / "cpu" / "cpu.cfs_quota_us").write_text("200000")
    (v1 / "cpu" / "cpu.cfs_period_us").write_text("100000")
    (v1 / "cpuset" / "cpuset.cpus").write_text("0-1")
    cap = host_cpu_capacity(cgroup_root=str(v1))
    assert cap["cgroup_quota_cpus"] == 2.0
    assert cap["cpuset_cpus"] == 2
    assert cap["effective_cpus"] <= 2.0


# -- measured host CPU ----------------------------------------------------

def test_proc_stat_delta_math_and_honest_none():
    parsed = parse_proc_stat(
        "cpu  100 0 100 700 50 0 0 50 0 0\n"
        "cpu0 50 0 50 350 25 0 0 25 0 0\n"
        "cpu1 50 0 50 350 25 0 0 25 0 0\n")
    assert parsed["aggregate"][3] == 700
    assert set(parsed["per_cpu"]) == {"cpu0", "cpu1"}

    sampler = HostCpuSampler(min_window_s=0.0)
    base = {"at": 100.0, "aggregate": [100, 0, 100, 700, 50, 0, 0, 50],
            "per_cpu": {"cpu0": [50, 0, 50, 350, 25, 0, 0, 25]},
            "loadavg": [1.0, 1.0, 1.0],
            "cpu_pressure_some_avg10": 0.0,
            "process_cpu_s": 10.0, "children_cpu_s": 0.0}
    now = {"at": 101.0,
           "aggregate": [200, 0, 200, 1200, 100, 0, 0, 100],
           "per_cpu": {"cpu0": [100, 0, 100, 600, 50, 0, 0, 50]},
           "loadavg": [2.0, 1.0, 1.0],
           "cpu_pressure_some_avg10": 3.0,
           "process_cpu_s": 11.5, "children_cpu_s": 0.5}
    delta = sampler.delta(base, now)
    # total delta 800, idle 500, iowait 50 -> busy 250/800.
    assert delta["host_cpu_utilization"] == pytest.approx(250 / 800)
    assert delta["host_steal_fraction"] == pytest.approx(50 / 800)
    assert delta["host_iowait_fraction"] == pytest.approx(50 / 800)
    assert delta["process_cpu_cores"] == pytest.approx(1.5)
    assert delta["children_cpu_cores"] == pytest.approx(0.5)
    # No baseline / too-short window: None with reason, never 0%.
    assert sampler.delta(None, now)["host_cpu_utilization"] is None
    strict = HostCpuSampler(min_window_s=10.0)
    short = strict.delta(base, now)
    assert short["host_cpu_utilization"] is None
    assert "noise" in short["reason"]


def test_lane_busy_is_not_host_cpu():
    """The core correction: IO sleep occupies lanes ~100% while the
    process burns ~0 cores.  Both numbers reported, labelled."""
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        futs = [farm.submit(time.sleep, 0.3) for _ in range(2)]
        [f.result(timeout=5) for f in futs]
        util = farm.utilization()
        assert util["lane_busy_pct"] > 80
        assert util["lane_busy_is_synthetic"] is True
        assert "NOT host CPU" in util["lane_busy_meaning"]
        assert util["process_cpu_cores"] is not None
        assert util["process_cpu_cores"] < 0.2
        # Host number is measured or honestly None — never lane copy.
        assert util["host_cpu_utilization"] is None or \
            0.0 <= util["host_cpu_utilization"] <= 1.0
        assert util["host_cpu_utilization_pct"] != util["lane_busy_pct"] \
            or util["host_cpu_utilization"] is None
        # Deprecated aliases labelled.
        assert util["busy_pct"] == util["lane_busy_pct"]
        assert "deprecated" in util["deprecated_aliases"]["busy_pct"]
        assert "synthetic" in util["status_text"]
        assert "host CPU" in util["status_text"]
        # Observed physics: sleep is io-like (thread CPU << wall).
        observed = util["observed_work"]["io"]
        assert observed["observed_physics"] == "io-like"
        assert observed["observed_cpu_ratio"] < 0.2
    finally:
        farm.shutdown()


# -- routing by physics ---------------------------------------------------

def test_cpu_work_routes_to_process_pool():
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        assert farm.submit(pow, 2, 10,
                           work_kind="cpu").result(timeout=30) == 1024
        util = farm.utilization()
        assert util["route_counts"].get("process-pool", 0) >= 1
        assert util["work_kind_counts"].get("cpu", 0) >= 1
        # Unpicklable explicit cpu: local, labelled, still correct.
        assert farm.submit(lambda: 7,
                           work_kind="cpu").result(timeout=5) == 7
        assert farm.utilization()["route_counts"].get(
            "local-unpicklable", 0) >= 1
        # Keyed cpu work keeps per-key FIFO on lanes.
        assert farm.submit(pow, 3, 3, work_kind="cpu",
                           key="k1").result(timeout=5) == 27
        assert farm.utilization()["route_counts"].get(
            "local-key-ordered", 0) >= 1
    finally:
        farm.shutdown()
    future, route = run_cpu_bound(pow, (2, 8))
    assert route == "process-pool" and future.result(timeout=30) == 256


def test_blocking_native_sacrificial_timeout():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        # Wedged native call: killed at timeout, lane never wedges.
        fut = farm.submit(_sleep_s, 30.0, work_kind="blocking_native",
                          timeout_s=0.3)
        with pytest.raises(TimeoutError):
            fut.result(timeout=10)
        assert farm.utilization()["route_counts"].get(
            "sacrificial-process", 0) >= 1
        # Owner lane still instant afterwards.
        t0 = time.monotonic()
        assert farm.submit_owner(lambda: "owner").result(
            timeout=2) == "owner"
        assert time.monotonic() - t0 < 1.0
        # Fast blocking-native completes normally.
        assert farm.submit(_sleep_s, 0.01,
                           work_kind="blocking_native",
                           timeout_s=5).result(timeout=10) == "slept"
    finally:
        farm.shutdown()
    # Unpicklable blocking work refused, not run on a lane thread.
    future, route = run_blocking_native(lambda: 1, timeout_s=1)
    assert route == "refused-unpicklable"
    with pytest.raises(TypeError):
        future.result(timeout=5)


def test_adapters_route_cpu_and_label_kinds():
    pool = PriorityLaneExecutor(workers=2, department="w17truth",
                                farm=False)
    try:
        assert pool.submit(pow, 2, 9,
                           work_kind="cpu").result(timeout=30) == 512
        stats = pool.stats()
        assert stats["route_counts"].get("process-pool", 0) >= 1
        assert stats["work_kind_counts"].get("cpu", 0) >= 1
    finally:
        pool.shutdown()

    from nomorals.core.farm_executor import FarmThreadPoolExecutor
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        with FarmThreadPoolExecutor(
                max_workers=2, thread_name_prefix="nm-w17truth",
                farm=farm, work_kind="cpu") as tpool:
            assert tpool.submit(pow, 2, 7).result(timeout=30) == 128
            assert tpool.stats()["route_counts"].get(
                "process-pool", 0) >= 1
    finally:
        farm.shutdown()


def test_borrow_farm_cpu_and_blocking_routes():
    from nomorals.workspace.remote_vcpu import BorrowFarm
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        borrow = BorrowFarm(farm)  # no peers: local process pool
        out = borrow.submit_routed(pow, 2, 11,
                                   work_kind="cpu").result(timeout=30)
        assert out.result == 2048 and out.route == "process-pool"
        out = borrow.submit_routed(_sleep_s, 30.0,
                                   work_kind="blocking_native",
                                   timeout_s=0.3).result(timeout=10)
        assert out.route == "sacrificial-process" and out.error
        out = borrow.submit_routed(lambda: "io-ish",
                                   work_kind="io").result(timeout=5)
        assert out.result == "io-ish" and out.route == "local"
        status = borrow.status()
        assert status["host_capacity"]["effective_cpus"] >= 1
    finally:
        farm.shutdown()


def test_owner_latency_under_routed_cpu_saturation():
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        futs = [farm.submit(_burn, 3_000_000, work_kind="cpu")
                for _ in range(4)]
        time.sleep(0.05)
        t0 = time.monotonic()
        assert farm.submit_owner(lambda: "owner").result(
            timeout=5) == "owner"
        # Routed CPU burn lives in other processes: owner lane is
        # not GIL-starved.  Generous bound for loaded CI hosts;
        # measured 0.2-4.8ms in the wave-17 benchmark.
        assert time.monotonic() - t0 < 1.0
        assert all(f.result(timeout=30) > 0 for f in futs)
    finally:
        farm.shutdown()


# -- idle headroom ---------------------------------------------------------

def test_idle_headroom_policy():
    cap = {"effective_cpus": 4.0, "owner_reserve_cpus": 1.0}
    calm = {"host_cpu_utilization": 0.30,
            "host_steal_fraction": 0.0, "loadavg": [1.0, 1.0, 1.0],
            "cpu_pressure_some_avg10": 0.0}
    head = idle_headroom(cap, calm, ceiling=0.70)
    assert head["admitted"] is True
    assert head["idle_budget_cores"] == pytest.approx(0.7 * 4 - 1.0)
    assert head["max_idle_concurrency"] >= 1
    # Never target 100%: hot host stops idle.
    hot = dict(calm, host_cpu_utilization=0.85)
    assert idle_headroom(cap, hot, ceiling=0.70)["admitted"] is False
    # Steal pressure stops idle.
    stolen = dict(calm, host_steal_fraction=0.20)
    assert idle_headroom(cap, stolen)["admitted"] is False
    # Load queueing stops idle.
    loaded = dict(calm, loadavg=[8.0, 8.0, 8.0])
    assert idle_headroom(cap, loaded)["admitted"] is False
    # Unmeasured: admit width 1 only, labelled.
    unmeasured = idle_headroom(
        cap, {"host_cpu_utilization": None, "reason": "no /proc"})
    assert unmeasured["admitted"] is True
    assert unmeasured["max_idle_concurrency"] == 1
    assert "unmeasured" in unmeasured["reason"]


class _PressureSampler(HostCpuSampler):
    """Injected sampler reporting a saturated host."""

    def __init__(self):
        super().__init__(min_window_s=0.0)
        self._n = 0

    def sample(self):
        self._n += 1
        # Busy jiffies advance fast, idle barely: ~95% host util.
        return {"at": time.monotonic(),
                "aggregate": [self._n * 950, 0, 0, self._n * 50,
                              0, 0, 0, 0],
                "per_cpu": {}, "loadavg": [16.0, 16.0, 16.0],
                "cpu_pressure_some_avg10": 50.0,
                "process_cpu_s": time.process_time(),
                "children_cpu_s": 0.0}


def test_idle_deferred_under_pressure_then_trickles():
    from nomorals.agents.runtime_vcpu import batch_idle
    farm = VirtualCPUFarm(physical_threads=1,
                          host_sampler=_PressureSampler(),
                          idle_max_defer_s=0.6)
    try:
        time.sleep(0.3)  # let gate metrics establish pressure
        head = farm.idle_headroom_now()
        assert head["admitted"] is False
        fut = farm.submit_idle(
            batch_idle(list(range(10)), lambda i: i * 2),
            category="evals")
        # Deferred under pressure (not started instantly)...
        time.sleep(0.25)
        assert not fut.done()
        # ...but never starved: deferral expires, job completes.
        assert fut.result(timeout=10) == [i * 2 for i in range(10)]
        util = farm.utilization()
        assert util["idle_deferred_jobs"] >= 1
        assert util["idle_defer_expired"] >= 1
        # Real work never waits behind the gate.
        assert farm.submit(lambda: "real").result(timeout=5) == "real"
    finally:
        farm.shutdown()


def test_capability_manifest_truth():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        manifest = farm.capability_manifest()
        assert set(manifest["work_kinds"]) == {
            "io", "cpu", "blocking_native", "unknown"}
        assert "synthetic" in manifest["host_cpu_truth"]
        assert manifest["idle_ceiling"] <= 0.95
        assert isinstance(manifest["subinterpreter_available"], bool)
    finally:
        farm.shutdown()
