"""Wave 17 builder B: FarmThreadPoolExecutor on-ramp + idle ticker.

Proof obligations: max_workers cap (incl. serial + 0/None stdlib
semantics), nested submit without deadlock, owner latency under
saturation, tiny-host (1 physical thread) operation, honest
private fallback / env opt-out, labelled idle work filling idle
slices with owner preemption, production idle wiring in the
partner runtime, and the mechanical migration audit (migrated vs
remaining raw ThreadPoolExecutor sites with reasons).
"""
from __future__ import annotations

import ast
import concurrent.futures as cf
import os
import pathlib
import threading
import time

import pytest

from nomorals.core.farm_executor import (
    FarmThreadPoolExecutor, farm_thread_pool_stats,
    thread_pool_farm_mode)
from nomorals.core.lanes import VirtualCPUFarm


@pytest.fixture()
def farm():
    f = VirtualCPUFarm(physical_threads=2, elastic=True,
                       max_physical_threads=8)
    yield f
    f.shutdown(wait=False)


def _pool(farm, **kw):
    kw.setdefault("thread_name_prefix", "nm-w17test-batch")
    return FarmThreadPoolExecutor(farm=farm, **kw)


# -- stdlib semantics ------------------------------------------------------

def test_max_workers_semantics(farm):
    with pytest.raises(ValueError):
        FarmThreadPoolExecutor(max_workers=0, farm=farm)
    with pytest.raises(ValueError):
        FarmThreadPoolExecutor(max_workers=-3, farm=farm)
    with _pool(farm, max_workers=None) as pool:
        assert pool.max_workers == min(32, (os.cpu_count() or 1) + 4)
        assert pool.submit(lambda: 7).result(timeout=5) == 7


def test_cap_enforced_and_serial(farm):
    lock = threading.Lock()
    live = {"now": 0, "peak": 0}

    def work(n):
        with lock:
            live["now"] += 1
            live["peak"] = max(live["peak"], live["now"])
        time.sleep(0.05)
        with lock:
            live["now"] -= 1
        return n

    with _pool(farm, max_workers=2) as pool:
        assert list(pool.map(work, range(8))) == list(range(8))
    assert live["peak"] == 2

    order = []
    with _pool(farm, max_workers=1) as pool:
        futs = [pool.submit(order.append, i) for i in range(10)]
        [f.result(timeout=5) for f in futs]
    assert order == list(range(10))


def test_submit_map_exceptions_as_completed(farm):
    with _pool(farm, max_workers=3) as pool:
        assert list(pool.map(lambda a, b: a + b, [1, 2], [10, 20])) == [11, 22]
        futs = [pool.submit(lambda n=n: n * n) for n in range(5)]
        assert sorted(f.result() for f in cf.as_completed(futs)) == [0, 1, 4, 9, 16]
        done, pending = cf.wait(futs, timeout=5)
        assert len(done) == 5 and not pending

        def boom():
            raise KeyError("nope")

        with pytest.raises(KeyError):
            pool.submit(boom).result(timeout=5)
        with pytest.raises(cf.TimeoutError):
            list(pool.map(lambda _: time.sleep(0.5), [1], timeout=0.05))
        st = pool.stats()
        assert st["backend"] == "farm" and st["failed"] >= 1
        assert st["private_threads"] == 0


def test_shutdown_cancel_futures_and_after_shutdown(farm):
    pool = _pool(farm, max_workers=1)
    gate = threading.Event()
    running = pool.submit(gate.wait, 5)
    queued = pool.submit(lambda: "never")
    time.sleep(0.05)
    pool.shutdown(wait=False, cancel_futures=True)
    assert queued.cancelled()
    with pytest.raises(RuntimeError):
        pool.submit(lambda: 1)
    gate.set()
    assert running.result(timeout=5)
    pool.shutdown(wait=True)


def test_initializer_initargs_and_thread_name(farm):
    seen = []
    lock = threading.Lock()

    def init(tag):
        with lock:
            seen.append((tag, threading.current_thread().name))

    def probe():
        return threading.current_thread().name

    with FarmThreadPoolExecutor(
            max_workers=2, thread_name_prefix="nm-probe-batch",
            initializer=init, initargs=("boot",), farm=farm) as pool:
        names = list(pool.map(lambda _: probe(), range(4)))
    assert all(n.startswith("nm-probe-batch_") for n in names)
    assert seen and all(tag == "boot" for tag, _ in seen)
    # initializer ran at most once per physical thread for this pool
    assert len({name for _, name in seen}) == len(seen)


def test_initializer_failure_breaks_pool(farm):
    def bad_init():
        raise RuntimeError("init boom")

    pool = FarmThreadPoolExecutor(
        max_workers=1, thread_name_prefix="nm-badinit-batch",
        initializer=bad_init, farm=farm)
    with pytest.raises(cf.BrokenExecutor):
        pool.submit(lambda: 1).result(timeout=5)
    with pytest.raises(cf.BrokenExecutor):
        pool.submit(lambda: 2)
    assert pool.stats()["broken"]
    pool.shutdown(wait=True)


# -- nested submit: no deadlock ---------------------------------------------

def test_nested_submit_serial_pool_no_deadlock(farm):
    with _pool(farm, max_workers=1) as pool:
        def nested(n):
            if n == 0:
                return 0
            return pool.submit(nested, n - 1).result(timeout=10) + 1

        assert pool.submit(nested, 5).result(timeout=10) == 5
        assert pool.stats()["nested_overflow"] >= 1


def test_nested_as_completed_and_cross_pool(farm):
    with _pool(farm, max_workers=2) as pool, \
            _pool(farm, max_workers=1,
                  thread_name_prefix="nm-w17other-batch") as other:
        def fanout():
            futs = [pool.submit(lambda n=n: n + 1) for n in range(4)]
            return sorted(f.result(timeout=10)
                          for f in cf.as_completed(futs))

        assert pool.submit(fanout).result(timeout=10) == [1, 2, 3, 4]

        def cross():
            return other.submit(lambda: "cross").result(timeout=10)

        assert pool.submit(cross).result(timeout=10) == "cross"


# -- owner lane + tiny host ---------------------------------------------------

def test_owner_latency_under_saturation():
    farm = VirtualCPUFarm(physical_threads=2)  # fixed tiny host
    try:
        with FarmThreadPoolExecutor(
                max_workers=4, thread_name_prefix="nm-sat-background",
                farm=farm) as bg, FarmThreadPoolExecutor(
                max_workers=2, thread_name_prefix="partner-owner",
                farm=farm) as owner:
            blockers = [bg.submit(time.sleep, 0.6) for _ in range(4)]
            time.sleep(0.05)  # farm workers saturated
            t0 = time.monotonic()
            assert owner.submit(lambda: "owner").result(timeout=5) == "owner"
            owner_latency = time.monotonic() - t0
            assert owner_latency < 0.25, owner_latency
            assert owner.priority == 0  # INTERACTIVE from prefix
            [f.result(timeout=5) for f in blockers]
    finally:
        farm.shutdown(wait=False)


def test_tiny_host_many_pools_one_thread():
    farm = VirtualCPUFarm(physical_threads=1)  # fixed, no elastic
    try:
        pools = [FarmThreadPoolExecutor(
            max_workers=2, thread_name_prefix=f"nm-tiny{i}-batch",
            farm=farm) for i in range(20)]
        try:
            futs = [p.submit(lambda n=n: n * 2, i)
                    for i, p in enumerate(pools) for n in (i,)]
            assert [f.result(timeout=10) for f in futs] == \
                [i * 2 for i in range(20)]
            assert all(p.stats()["private_threads"] == 0 for p in pools)
        finally:
            for p in pools:
                p.shutdown(wait=True)
    finally:
        farm.shutdown(wait=False)


# -- opt-out / honest fallback ------------------------------------------------

def test_env_opt_out_and_exclude(monkeypatch):
    monkeypatch.setenv("NM_THREADPOOL_FARM", "off")
    use, reason = thread_pool_farm_mode("anything")
    assert not use and "NM_THREADPOOL_FARM" in reason
    with FarmThreadPoolExecutor(
            max_workers=2, thread_name_prefix="nm-optout-batch") as pool:
        assert pool.stats()["backend"] == "private"
        assert pool.submit(lambda: 3).result(timeout=5) == 3
        assert pool.stats()["private_threads"] >= 1

    monkeypatch.delenv("NM_THREADPOOL_FARM")
    monkeypatch.setenv("NM_THREADPOOL_FARM_EXCLUDE", "optout")
    with FarmThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nm-optout-batch") as pool:
        assert pool.stats()["backend"] == "private"


def test_farm_false_and_factory_fallback_honest():
    with FarmThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nm-priv-batch",
            farm=False) as pool:
        assert pool.stats()["backend"] == "private"
        assert "opt-out" in pool.stats()["backend_reason"]

    def bad_factory():
        raise RuntimeError("no farm today")

    with FarmThreadPoolExecutor(
            max_workers=2, thread_name_prefix="nm-fallback-batch",
            farm_factory=bad_factory) as pool:
        st = pool.stats()
        assert st["backend"] == "private-fallback"
        assert "no farm today" in st["fallback_reason"]
        assert pool.submit(lambda: 9).result(timeout=5) == 9


def test_farm_dies_midlife_converts_private():
    farm = VirtualCPUFarm(physical_threads=1)
    pool = FarmThreadPoolExecutor(
        max_workers=2, thread_name_prefix="nm-dying-batch", farm=farm)
    assert pool.submit(lambda: 1).result(timeout=5) == 1
    farm.shutdown(wait=True)
    # Next dispatch discovers the dead farm and converts honestly;
    # accepted work still runs, on private threads now.
    assert pool.submit(lambda: 2).result(timeout=5) == 2
    st = pool.stats()
    assert st["backend"] == "private-fallback"
    assert st["fallback_reason"]
    pool.shutdown(wait=True)


def test_department_and_priority_derivation(farm):
    with FarmThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nm-accounts-batch",
            farm=farm) as pool:
        assert pool.department == "accounts"
        assert pool.farm_vcore == "dept:accounts"
    with FarmThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nm-x-background",
            farm=farm) as pool:
        assert pool.priority == 20
    stats = farm_thread_pool_stats()
    assert stats["cumulative"]["pools_created_farm"] >= 1


# -- idle work -----------------------------------------------------------------

def test_idle_ticker_fills_and_owner_preempts(tmp_path):
    from nomorals.agents.runtime_vcpu import (
        IdleWorkRegistry, file_index_idle, module_warm_idle)

    for i in range(60):
        (tmp_path / f"f{i}.txt").write_text("x" * 200)
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        farm.mark_utilization_window()
        time.sleep(0.2)
        before = farm.utilization()
        registry = IdleWorkRegistry(farm)
        registry.register(
            "file-index", category="indexing",
            factory=lambda: file_index_idle(str(tmp_path)),
            interval_s=60.0, label=f"index:{tmp_path}")
        registry.register(
            "module-warm", category="cache_warming",
            factory=lambda: module_warm_idle(["json", "hashlib"]),
            interval_s=60.0, label="warm:test")
        assert registry.start(tick_s=0.05)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            jobs = {j["name"]: j for j in registry.status()["jobs"]}
            if all(j["completed"] >= 1 for j in jobs.values()):
                break
            time.sleep(0.05)
        jobs = {j["name"]: j for j in registry.status()["jobs"]}
        assert jobs["file-index"]["completed"] >= 1, jobs
        assert jobs["file-index"]["last_result"]["indexed"] == 60
        assert jobs["module-warm"]["completed"] >= 1, jobs
        after = farm.utilization()
        assert after["idle_work_busy_s"] > before["idle_work_busy_s"]
        assert after["busy_by_kind_s"].get("idle:indexing", 0) > 0

        # Owner preempts idle slices instantly.
        def long_idle():
            for i in range(100000):
                time.sleep(0.001)
                yield i

        idle_fut = farm.submit_idle(long_idle, category="indexing",
                                    label="index:long")
        time.sleep(0.05)
        t0 = time.monotonic()
        assert farm.submit_owner(lambda: "owner").result(timeout=5) == "owner"
        assert time.monotonic() - t0 < 0.25
        idle_fut.cancel()
        registry.stop()
        assert not registry.ticker_alive
    finally:
        farm.shutdown(wait=False)


def test_partner_runtime_idle_wiring(tmp_path, monkeypatch):
    from nomorals.agents.partner.runtime import PartnerRuntime

    for i in range(20):
        (tmp_path / f"f{i}.txt").write_text("y" * 100)
    monkeypatch.setenv("NM_IDLE_ROOT", str(tmp_path))
    monkeypatch.setenv("NM_IDLE_WARM_MODULES", "json")
    monkeypatch.setenv("NM_IDLE_INTERVAL_S", "60")
    monkeypatch.setenv("NM_IDLE_TICK_S", "0.05")
    monkeypatch.delenv("NM_IDLE_WORK", raising=False)

    runtime = object.__new__(PartnerRuntime)
    runtime.dry_run = False
    runtime.settings = type("S", (), {"home_path": str(tmp_path)})()
    runtime.context = type("C", (), {"extras": {}})()
    names = runtime._start_idle_ticker()
    # Wave 19 labelled idle work rides the same ticker: anticipation
    # + tech-radar schedules register alongside index/warm. Exact
    # list — a silently dropped (or unlabelled added) job fails.
    assert names == [
        "file-index", "module-warm",
        "anticipation_simulate", "anticipation_foresight_eval",
        "anticipation_curriculum_refresh",
        "anticipation_premortem_cache",
        "anticipation_drill_guards",
        "tech_radar_producers", "tech_radar_assumption_audit",
        "evolution_loop_cycle"]
    assert runtime.context.extras["idle_registry"] is runtime._idle_registry
    deadline = time.monotonic() + 10
    jobs = {}
    while time.monotonic() < deadline:
        jobs = {j["name"]: j
                for j in runtime._idle_registry.status()["jobs"]}
        # The two local jobs complete promptly; the wave-19 jobs
        # are long-interval (900s+) and only registration is pinned
        # here — waiting on them would pin wall-clock, not wiring.
        if all(jobs[n]["completed"] >= 1
               for n in ("file-index", "module-warm")):
            break
        time.sleep(0.05)
    assert jobs["file-index"]["completed"] >= 1, jobs
    assert jobs["module-warm"]["completed"] >= 1, jobs
    assert set(jobs) == set(names), jobs
    runtime._stop_idle_ticker()
    assert runtime._idle_registry is None

    monkeypatch.setenv("NM_IDLE_WORK", "off")
    assert runtime._start_idle_ticker() == []


def test_runtime_vcpu_thread_pool_onramp(monkeypatch):
    from nomorals.agents.runtime_vcpu import RuntimeVCPUAdapter

    def bad_factory(**kw):
        raise RuntimeError("workspace unavailable in test")

    adapter = RuntimeVCPUAdapter(farm_factory=bad_factory,
                                 shared_farm=False, physical_threads=2)
    try:
        assert not adapter.using_farm  # honest fallback, never faked
        with adapter.thread_pool(
                max_workers=2,
                thread_name_prefix="nm-adapter-batch") as pool:
            assert pool.stats()["backend"] == "farm"
            assert pool.submit(lambda: 5).result(timeout=5) == 5
        monkeypatch.setenv("NM_IDLE_WORK", "off")
        assert adapter.register_default_idle_jobs(
            root="/tmp", modules=["json"]) == []
        assert "thread_pools" in adapter.status()
    finally:
        adapter.shutdown()


# -- migration audit -------------------------------------------------------------

# Remaining raw sites, each with its reason (wave 17 audit):
# owned by other builders (planner/mission/agency/planning/pulse/
# social-chat + partner runtime idle-only + scheduler convergence),
# thread-affinity correctness, capacity-layer/fallback honesty.
EXPECTED_RAW = {
    "nomorals/agency/sourcehealth.py": 1,        # agency: other builder
    "nomorals/planning/congestion.py": 1,        # planning: other builder
    "nomorals/pulses/department.py": 1,          # pulse: other builder
    "nomorals/security/social_enum.py": 1,       # social: other builder
    "nomorals/agents/partner/runtime.py": 2,     # idle wiring only owned
    "nomorals/agents/partner/runtime_meta.py": 2,  # partner: not owned
    "nomorals/scheduler/scheduler.py": 1,        # scheduler convergence
    "nomorals/browser/provision.py": 2,          # thread-local initializer
    "nomorals/storage/db.py": 1,                 # sqlite thread-local
    "nomorals/workspace/remote_vcpu.py": 2,      # capacity layer below farm
    "nomorals/agents/runtime_vcpu.py": 1,        # honest private fallback
    "nomorals/core/farm_executor.py": 1,         # private fallback itself
    "nomorals/tier0_rollback/lanes.py": 1,       # L0: cannot import L1 core
}


def test_migration_audit():
    root = pathlib.Path(__file__).resolve().parent.parent
    raw: dict[str, int] = {}
    migrated_files = 0
    migrated_constructs = 0
    for path in sorted((root / "nomorals").rglob("*.py")):
        src = path.read_text(errors="ignore")
        if "ThreadPoolExecutor" not in src:
            continue
        rel = str(path.relative_to(root))
        tree = ast.parse(src)
        raw_alias = set()
        farm_alias = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if node.module == "concurrent.futures" \
                            and a.name == "ThreadPoolExecutor":
                        raw_alias.add(a.asname or a.name)
                    if (node.module or "").endswith("core.farm_executor") \
                            and a.name == "FarmThreadPoolExecutor":
                        farm_alias.add(a.asname or a.name)
        if farm_alias:
            migrated_files += 1
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if isinstance(f, ast.Name) and f.id in raw_alias:
                raw[rel] = raw.get(rel, 0) + 1
            elif isinstance(f, ast.Name) and f.id in farm_alias:
                migrated_constructs += 1
            elif isinstance(f, ast.Attribute) \
                    and f.attr == "ThreadPoolExecutor":
                raw[rel] = raw.get(rel, 0) + 1
    # Subset, not exact: other wave-17 builders own several of
    # these files and may migrate/remove their sites in flight.
    # What must never happen is a raw site outside the audited set.
    assert set(raw) <= set(EXPECTED_RAW), raw
    assert all(raw[k] <= EXPECTED_RAW[k] for k in raw), raw
    assert migrated_files >= 140, migrated_files
    assert migrated_constructs >= 170, migrated_constructs
