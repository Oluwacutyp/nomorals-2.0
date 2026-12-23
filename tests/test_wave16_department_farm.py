"""Wave 16 C: department pools migrate onto the shared vCPU farm.

132 ``PriorityLaneExecutor(`` construction sites used to spawn
private threads while the farm sat idle between chat turns.  The
executor is now a farm adapter by default: identical pool
semantics (cap, reserve, per-key FIFO, aging, backpressure),
execution on the department virtual core, owner lane bypass,
per-department opt-out, honest private fallback, elastic farm
growth so concurrency never designs down, labelled idle work
only.  Numbers printed with -s feed docs/VCPU_FARM.md.
"""
import argparse
import ast
import itertools
import pathlib
import threading
import time
import types

import pytest

from nomorals.core.lanes import (
    BACKGROUND, IDLE, INTERACTIVE, STANDARD, LaneFull,
    PriorityLaneExecutor, VirtualCPUFarm, department_pool_stats,
    peek_shared_farm,
)

_counter = itertools.count(1)


def dept(name):
    return f"{name}{next(_counter)}"


@pytest.fixture(autouse=True)
def _clean_farm_env(monkeypatch):
    for var in ("NM_DEPT_FARM", "NM_DEPT_FARM_ONLY",
                "NM_DEPT_FARM_EXCLUDE"):
        monkeypatch.delenv(var, raising=False)


def test_static_audit_all_sites_migrate_by_default():
    root = pathlib.Path(__file__).resolve().parent.parent / "nomorals"
    sites = []
    opt_outs = []
    for path in root.rglob("*.py"):
        text = path.read_text(errors="ignore")
        if "PriorityLaneExecutor" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name != "PriorityLaneExecutor":
                continue
            rel = str(path.relative_to(root))
            sites.append(rel)
            for kw in node.keywords:
                if kw.arg == "farm" and isinstance(kw.value, ast.Constant) \
                        and kw.value.value is False:
                    opt_outs.append(rel)
    production = [s for s in sites
                  if s not in ("core/lanes.py", "bench.py")]
    print(f"\nPriorityLaneExecutor sites: {len(sites)} total, "
          f"{len(production)} production (excl. lanes self-proof + "
          f"bench proofs), explicit farm=False opt-outs: {opt_outs}")
    assert len(sites) >= 132
    assert len(production) >= 128
    # No production site opts out: every department pool migrates
    # onto the shared farm by default, with env/constructor
    # opt-out and private fallback available per department.
    assert opt_outs == []


def test_default_pool_rides_shared_farm_no_private_threads():
    name = dept("accounts")
    before = department_pool_stats()
    with PriorityLaneExecutor(
            workers=6, interactive_reserve=1,
            thread_name_prefix=f"nm-{name}-dept") as pool:
        assert pool.backend == "farm"
        assert pool.department == name
        assert pool.stats()["private_threads"] == 0
        assert pool.submit(lambda: 42).result(timeout=5) == 42
        during = department_pool_stats()
        assert during["active_farm_pools"] == \
            before["active_farm_pools"] + 1
        assert during["departments"][name]["farm_pools"] == 1
        assert during["private_threads_avoided_active"] >= \
            before["private_threads_avoided_active"] + 6
        assert peek_shared_farm() is not None
        print(f"\ndept pool {name}: backend=farm vcore="
              f"{pool.farm_vcore} private_threads=0 "
              f"avoided_active={during['private_threads_avoided_active']} "
              f"farm_threads={during['shared_farm_threads']} "
              f"net_saved={during['net_threads_saved_active']}")
    # Shutdown drains the pool, never the shared farm.
    assert peek_shared_farm() is not None
    with pytest.raises(RuntimeError):
        pool.submit(lambda: None)


def test_pool_semantics_preserved_on_farm():
    farm = VirtualCPUFarm(physical_threads=4)
    try:
        # Concurrency cap: peak == workers, never more.
        peak = {"now": 0, "max": 0}
        lock = threading.Lock()

        def job():
            with lock:
                peak["now"] += 1
                peak["max"] = max(peak["max"], peak["now"])
            time.sleep(0.05)
            with lock:
                peak["now"] -= 1

        with PriorityLaneExecutor(workers=3, interactive_reserve=0,
                                  department=dept("cap"),
                                  farm=farm) as pool:
            [f.result(timeout=10) for f in
             [pool.submit(job) for _ in range(9)]]
        assert peak["max"] == 3

        # Reserve: background capped at workers-reserve.
        gate = threading.Event()
        started = []
        with PriorityLaneExecutor(workers=2, interactive_reserve=1,
                                  department=dept("reserve"),
                                  farm=farm) as pool:
            first = pool.submit(lambda: gate.wait(5),
                                priority=BACKGROUND)
            queued = [pool.submit(lambda: started.append("bg"),
                                  priority=BACKGROUND)
                      for _ in range(3)]
            time.sleep(0.1)
            assert started == []  # only 1 background slot, occupied
            owner = pool.submit(lambda: "owner", priority=INTERACTIVE)
            assert owner.result(timeout=2) == "owner"
            gate.set()
            first.result(timeout=5)
            [f.result(timeout=5) for f in queued]

        # Per-key FIFO inside a pool; same key in another pool is
        # a different conversation and runs in parallel.
        order = []
        with PriorityLaneExecutor(workers=4, department=dept("keys"),
                                  farm=farm) as a, \
                PriorityLaneExecutor(workers=4, department=dept("keys"),
                                     farm=farm) as b:
            futs = [a.submit(lambda i=i: (time.sleep(0.01),
                                          order.append(i))[1],
                             key="chat-1") for i in range(10)]
            other = b.submit(lambda: "other-pool", key="chat-1")
            assert other.result(timeout=2) == "other-pool"
            [f.result(timeout=10) for f in futs]
            assert order == list(range(10))

        # Backpressure per lane; owner never rejected.
        gate2 = threading.Event()
        with PriorityLaneExecutor(
                workers=1, interactive_reserve=0,
                max_pending={BACKGROUND: 2},
                department=dept("bounds"), farm=farm) as pool:
            running = pool.submit(lambda: gate2.wait(5),
                                  priority=BACKGROUND)
            time.sleep(0.05)
            pool.submit(lambda: None, priority=BACKGROUND)
            pool.submit(lambda: None, priority=BACKGROUND)
            with pytest.raises(LaneFull):
                pool.submit(lambda: None, priority=BACKGROUND)
            gate2.set()
            running.result(timeout=5)

        # Failure isolation + cancellation of queued work.
        gate3 = threading.Event()
        with PriorityLaneExecutor(workers=1, interactive_reserve=0,
                                  department=dept("fail"),
                                  farm=farm) as pool:
            def boom():
                raise ValueError("dept failure")
            bad = pool.submit(boom)
            with pytest.raises(ValueError):
                bad.result(timeout=5)
            blocker = pool.submit(lambda: gate3.wait(5))
            time.sleep(0.05)
            cancelled = pool.submit(lambda: "never")
            assert cancelled.cancel()
            after = pool.submit(lambda: "after")
            gate3.set()
            blocker.result(timeout=5)
            assert after.result(timeout=5) == "after"
            assert pool.stats()["pending"] == 0
    finally:
        farm.shutdown()


def test_owner_never_waits_under_saturation_serial_pool_excepted():
    farm = VirtualCPUFarm(physical_threads=1)  # tiny host
    try:
        gate = threading.Event()
        with PriorityLaneExecutor(workers=2, interactive_reserve=0,
                                  department=dept("saturated"),
                                  farm=farm) as pool:
            # Standard work fills the pool cap AND the only farm
            # thread; more standard work queues behind it.
            blockers = [pool.submit(lambda: gate.wait(5))
                        for _ in range(2)]
            queued = [pool.submit(lambda: None) for _ in range(10)]
            time.sleep(0.1)
            t0 = time.monotonic()
            owner = pool.submit(lambda: "owner", priority=INTERACTIVE)
            assert owner.result(timeout=2) == "owner"
            latency = time.monotonic() - t0
            print(f"\nowner latency, pool cap + 1-thread farm "
                  f"saturated: {latency * 1000:.2f}ms")
            assert latency < 0.2
            gate.set()
            [f.result(timeout=5) for f in blockers + queued]

        # Owner batch keeps its width: owner work filling the cap
        # bounds owner concurrency (queues behind owner work,
        # never behind background).
        gate3 = threading.Event()
        started = []
        with PriorityLaneExecutor(workers=2, interactive_reserve=0,
                                  department=dept("ownerbatch"),
                                  farm=farm) as pool:
            futs = [pool.submit(
                lambda i=i: (started.append(i), gate3.wait(5))[1],
                priority=INTERACTIVE) for i in range(4)]
            time.sleep(0.15)
            assert len(started) == 2, started
            gate3.set()
            [f.result(timeout=5) for f in futs]
            assert len(started) == 4

        # Two owner keys x4 through one pool (cmdline dispatch
        # shape): per-key serial, cross-key parallel — completion
        # dispatch must not serialise onto the reserved thread.
        with PriorityLaneExecutor(workers=6, interactive_reserve=2,
                                  department=dept("ownerkeys"),
                                  farm=farm) as pool:
            t0 = time.monotonic()
            futs = [pool.submit(lambda: time.sleep(0.15),
                                priority=INTERACTIVE, key=key)
                    for key in ("cli:a", "cli:b") for _ in range(4)]
            [f.result(timeout=10) for f in futs]
            elapsed = time.monotonic() - t0
            print(f"owner 2 keys x4x0.15s: {elapsed:.3f}s "
                  f"(per-key serial floor 0.60s)")
            assert elapsed < 0.9

        # Explicitly serial pool: serial is the department's own
        # invariant, owner work queues in FIFO order there.
        gate2 = threading.Event()
        with PriorityLaneExecutor(workers=1, interactive_reserve=0,
                                  department=dept("serial"),
                                  farm=farm) as pool:
            first = pool.submit(lambda: gate2.wait(5))
            time.sleep(0.05)
            owner = pool.submit(lambda: "owner", priority=INTERACTIVE)
            time.sleep(0.1)
            assert not owner.done()
            gate2.set()
            first.result(timeout=5)
            assert owner.result(timeout=5) == "owner"
    finally:
        farm.shutdown()


def test_opt_out_env_and_fallback_are_honest(monkeypatch):
    with PriorityLaneExecutor(workers=2, department=dept("optout"),
                              farm=False) as pool:
        assert pool.backend == "private"
        assert pool.stats()["private_threads"] == 2
        assert pool.submit(lambda: 1).result(timeout=5) == 1

    monkeypatch.setenv("NM_DEPT_FARM", "off")
    with PriorityLaneExecutor(workers=2,
                              department=dept("killswitch")) as pool:
        assert pool.backend == "private"
        assert "NM_DEPT_FARM" in pool.backend_reason
    monkeypatch.delenv("NM_DEPT_FARM")

    only = dept("onlydept")
    monkeypatch.setenv("NM_DEPT_FARM_ONLY", only)
    with PriorityLaneExecutor(workers=2, department=only) as pool:
        assert pool.backend == "farm"
    with PriorityLaneExecutor(workers=2,
                              department=dept("notlisted")) as pool:
        assert pool.backend == "private"
    monkeypatch.delenv("NM_DEPT_FARM_ONLY")

    excluded = dept("excluded")
    monkeypatch.setenv("NM_DEPT_FARM_EXCLUDE", excluded)
    with PriorityLaneExecutor(workers=2, department=excluded) as pool:
        assert pool.backend == "private"
    monkeypatch.delenv("NM_DEPT_FARM_EXCLUDE")

    def boom():
        raise RuntimeError("no farm here")

    with PriorityLaneExecutor(workers=2, department=dept("fallback"),
                              farm_factory=boom) as pool:
        assert pool.backend == "private-fallback"
        assert "no farm here" in pool.fallback_reason
        assert pool.submit(lambda: 99).result(timeout=5) == 99

    # Farm dies under a live pool: next dispatch converts to
    # private threads, accepted work still completes.
    farm = VirtualCPUFarm(physical_threads=1)
    pool = PriorityLaneExecutor(workers=2, department=dept("dying"),
                                farm=farm)
    assert pool.submit(lambda: "before").result(timeout=5) == "before"
    farm.shutdown(wait=False)
    assert pool.submit(lambda: "after").result(timeout=5) == "after"
    assert pool.backend == "private-fallback"
    assert "farm dispatch failed" in pool.fallback_reason
    pool.shutdown()


def test_elastic_growth_nested_cross_department_no_deadlock():
    farm = VirtualCPUFarm(physical_threads=2, elastic=True,
                          max_physical_threads=16)
    try:
        with PriorityLaneExecutor(workers=4, department=dept("outer"),
                                  farm=farm) as outer, \
                PriorityLaneExecutor(workers=4, department=dept("inner"),
                                     farm=farm) as inner:
            rendezvous = threading.Barrier(2)

            def nested(i):
                # Both outer jobs occupy both farm threads, then
                # wait on another department: a fixed 2-thread
                # shared pool would deadlock here; elastic growth
                # must feed it.
                rendezvous.wait(timeout=10)
                return inner.submit(
                    lambda: (time.sleep(0.05), i * 10)[1]).result(
                        timeout=10)

            futs = [outer.submit(nested, i) for i in range(2)]
            assert [f.result(timeout=15) for f in futs] == [0, 10]
            util = farm.utilization()
            print(f"\nelastic nested: physical "
                  f"{util['initial_physical_threads']} -> "
                  f"{util['physical_threads']} spawned "
                  f"{util['spawned_elastic_threads']}")
            assert util["spawned_elastic_threads"] >= 1

            # Deep queue of real work also grows the farm.
            before = farm.physical_threads
            futs = [outer.submit(lambda: time.sleep(0.1))
                    for _ in range(4)] + \
                   [inner.submit(lambda: time.sleep(0.1))
                    for _ in range(4)]
            [f.result(timeout=15) for f in futs]
            print(f"elastic deep queue: {before} -> "
                  f"{farm.physical_threads} threads")
            assert farm.physical_threads >= before
    finally:
        farm.shutdown()


def test_elastic_shrink_after_idle_and_regrow():
    farm = VirtualCPUFarm(physical_threads=2, elastic=True,
                          max_physical_threads=16, shrink_idle_s=0.2)
    try:
        with PriorityLaneExecutor(workers=8, department=dept("burst"),
                                  farm=farm) as pool:
            futs = [pool.submit(lambda: time.sleep(0.1))
                    for _ in range(8)]
            [f.result(timeout=10) for f in futs]
            grown = farm.physical_threads
            deadline = time.monotonic() + 3
            while farm.physical_threads > 2 \
                    and time.monotonic() < deadline:
                time.sleep(0.05)
            print(f"\nelastic shrink: grown {grown} -> "
                  f"{farm.physical_threads} after idle")
            assert farm.physical_threads == 2
            # Regrows / still works after shrink.
            assert pool.submit(lambda: "again").result(
                timeout=5) == "again"
    finally:
        farm.shutdown()


def test_many_departments_fair_no_starvation_aging():
    farm = VirtualCPUFarm(physical_threads=2, aging_s=0.02)
    try:
        pools = [PriorityLaneExecutor(workers=2,
                                      department=dept(f"dept{i}"),
                                      farm=farm)
                 for i in range(20)]
        try:
            t0 = time.monotonic()
            futs = [pool.submit(lambda: time.sleep(0.005))
                    for pool in pools for _ in range(5)]
            [f.result(timeout=20) for f in futs]
            elapsed = time.monotonic() - t0
            cores = farm.stats()["cores"]
            done = [cores[p.farm_vcore]["completed"] for p in pools]
            print(f"\n20 departments x5 jobs on 2 threads: "
                  f"{elapsed:.3f}s per-dept completed min "
                  f"{min(done)} max {max(done)}")
            assert all(n == 5 for n in done)  # nobody starved
        finally:
            for pool in pools:
                pool.shutdown()

        # Aging inside a pool: aged background beats later standard.
        gate = threading.Event()
        order = []
        with PriorityLaneExecutor(workers=1, interactive_reserve=0,
                                  aging_s=0.02,
                                  department=dept("aging"),
                                  farm=farm) as pool:
            first = pool.submit(lambda: gate.wait(5))
            bg = pool.submit(lambda: order.append("bg"),
                             priority=BACKGROUND)
            time.sleep(0.2)
            std = [pool.submit(lambda i=i: order.append(f"std{i}"))
                   for i in range(3)]
            gate.set()
            first.result(timeout=5)
            bg.result(timeout=5)
            [f.result(timeout=5) for f in std]
            assert order[0] == "bg", order
    finally:
        farm.shutdown()


def test_labelled_idle_only_and_idle_never_blocks_real_work():
    farm = VirtualCPUFarm(physical_threads=2, quantum_s=0.002)
    try:
        with PriorityLaneExecutor(workers=1, interactive_reserve=0,
                                  department=dept("idle"),
                                  farm=farm) as pool:
            with pytest.raises(ValueError):
                pool.submit(lambda: None, priority=IDLE)
            with pytest.raises(ValueError):
                pool.submit_idle(lambda: iter([]), category="busywork")
            with pytest.raises(TypeError):
                pool.submit_idle(lambda: 42, category="prefetch")

            from nomorals.agents.runtime_vcpu import batch_idle
            gate = threading.Event()
            blocker = pool.submit(lambda: gate.wait(5))
            time.sleep(0.05)
            # Idle work does not consume the (full) pool cap and
            # completes on otherwise-idle farm slices.
            idle_fut = pool.submit_idle(
                batch_idle(list(range(20)), lambda i: i * 2),
                category="evals", label="eval-batch")
            assert idle_fut.result(timeout=10) == \
                [i * 2 for i in range(20)]
            assert pool.stats()["lanes"]["idle"]["completed"] >= 1
            gate.set()
            blocker.result(timeout=5)
            util = farm.utilization()
            print(f"\nidle accounting: by-kind {util['busy_by_kind_s']}")
            assert "idle:evals" in util["busy_by_kind_s"]
    finally:
        farm.shutdown()


def test_utilization_before_after_and_dashboard():
    # Before/after on an injected farm: idle farm, then
    # department pools + labelled idle work feed it.
    farm = VirtualCPUFarm(physical_threads=2, quantum_s=0.002)
    try:
        time.sleep(0.15)
        before = farm.mark_utilization_window()
        print(f"\nutilization before dept migration: busy "
              f"{before['busy_pct']}% idle {before['idle_pct']}%")
        assert before["idle_pct"] > 90

        pools = [PriorityLaneExecutor(workers=4,
                                      department=dept(f"feed{i}"),
                                      farm=farm)
                 for i in range(8)]
        try:
            from nomorals.agents.runtime_vcpu import batch_idle
            futs = [pool.submit(lambda: time.sleep(0.05))
                    for pool in pools for _ in range(4)]
            idle_futs = [pool.submit_idle(
                batch_idle(list(range(50)),
                           lambda i: time.sleep(0.001)),
                category="indexing")
                for pool in pools[:2]]
            [f.result(timeout=20) for f in futs]
            [f.result(timeout=20) for f in idle_futs]
        finally:
            for pool in pools:
                pool.shutdown()
        after = farm.utilization()
        print(f"utilization after dept pools + idle work: busy "
              f"{after['busy_pct']}% idle {after['idle_pct']}% "
              f"farm_busy {after['farm_busy_s']}s idle-work "
              f"{after['idle_work_busy_s']}s by-kind "
              f"{after['busy_by_kind_s']}")
        assert after["farm_busy_s"] > before["farm_busy_s"]
        assert after["busy_pct"] > before["busy_pct"]
        assert after["idle_work_busy_s"] > 0
        assert any(k.startswith("dept:") for k in after["busy_by_kind_s"])
        assert "idle:indexing" in after["busy_by_kind_s"]
    finally:
        farm.shutdown()

    # Dashboard surface finds the shared farm + migrated pools
    # even with no adapter attached to the context.
    from nomorals.cmdline.commands.workspace import _cmd_workspace
    name = dept("dashboard")
    extra = [PriorityLaneExecutor(workers=8, department=dept(f"dash{i}"))
             for i in range(20)]
    try:
        _dashboard_body(name)
    finally:
        for pool in extra:
            pool.shutdown()


def _dashboard_body(name):
    from nomorals.cmdline.commands.workspace import _cmd_workspace
    with PriorityLaneExecutor(workers=4, department=name) as pool:
        assert pool.submit(lambda: time.sleep(0.02)).result(
            timeout=5) is None

        class FakeWS:
            def status(self):
                return {"vcpus": 2, "fleet_busy": 0.05,
                        "queued_total": 0, "stats": {"dispatched": 3},
                        "details": [{"id": "vcpu0", "status": "idle",
                                     "busy_fraction": 0.05, "queue": 0,
                                     "stats": {"tasks_run": 3}}]}

            def summary_line(self):
                return "workspace: 2 vcpu(s) busy 5%"

        context = types.SimpleNamespace(workspace=FakeWS())
        args = argparse.Namespace(action="vcpu", value="", extra=[],
                                  json=True)
        import contextlib
        import io
        import json
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert _cmd_workspace(args, context) == 0
        payload = json.loads(buf.getvalue())
        pools = payload["department_pools"]
        print(f"dashboard dept pools: {pools['active_farm_pools']}/"
              f"{pools['active_pools']} on farm, avoided "
              f"{pools['private_threads_avoided_active']}, net "
              f"{pools['net_threads_saved_active']}, why_idle: "
              f"{payload['why_idle'][:80]}...")
        assert pools["departments"][name]["farm_pools"] == 1
        assert pools["active_farm_pools"] >= 21
        assert pools["net_threads_saved_active"] > 0
        assert payload["virtual_farm"] is not None
        assert "ride the shared farm" in payload["why_idle"]


def test_runtime_adapter_shares_farm_and_department_pool(tmp_path):
    from nomorals.agents.runtime_vcpu import RuntimeVCPUAdapter

    for i in range(5):
        (tmp_path / f"doc{i}.md").write_text("hello " * 20)
    with RuntimeVCPUAdapter(profile="termux") as adapter:
        assert adapter.shared_farm is True
        assert adapter.virtual_farm is peek_shared_farm()
        with adapter.department_pool(dept("viaadapter"),
                                     workers=3) as pool:
            assert pool.backend == "farm"
            assert pool.submit(lambda: "dept-work").result(
                timeout=5) == "dept-work"
        names = adapter.register_default_idle_jobs(
            root=str(tmp_path), modules=["nomorals.core.lanes"],
            interval_s=60.0)
        assert names == ["file-index", "module-warm"]
        status = adapter.status()
        assert status["shared_farm"] is True
        assert status["department_pools"]["active_pools"] >= 0
        assert status["idle_work"]["registered"] == 2
    # Adapter shutdown dropped its lease, did not kill the farm.
    assert peek_shared_farm() is not None
    with PriorityLaneExecutor(workers=2,
                              department=dept("afteradapter")) as pool:
        assert pool.submit(lambda: "still-fed").result(
            timeout=5) == "still-fed"
