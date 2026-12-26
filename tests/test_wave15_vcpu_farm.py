"""Wave 15 F: vCPU farm — virtual cores on tiny hosts, borrowing,
labelled idle work, utilization proof.

Latency numbers are printed (run with -s) and recorded in
docs/VCPU_FARM.md.  Simulated hosts: 1-2 physical threads.
"""
import argparse
import threading
import time
import types

import pytest

from nomorals.core.lanes import (
    BACKGROUND,
    STANDARD,
    LaneFull,
    VirtualCPUFarm,
)
from nomorals.workspace.remote_vcpu import (
    BorrowFarm,
    PeerCapacity,
    PeerDown,
    RemoteFarm,
    RemoteWorker,
    process_pool_peer,
    remote_farm_peer,
)


def test_100_groups_on_2_physical_threads():
    with VirtualCPUFarm(physical_threads=2) as farm:
        order = {g: [] for g in range(100)}
        lock = threading.Lock()

        def job(g, n):
            time.sleep(0.002)
            with lock:
                order[g].append(n)
            return (g, n)

        t0 = time.monotonic()
        futs = [farm.submit(job, g, n, group=f"g{g}", key=f"g{g}")
                for g in range(100) for n in range(3)]
        results = [f.result(timeout=10) for f in futs]
        elapsed = time.monotonic() - t0
        stats = farm.stats()
        print(f"\n100 groups x3 jobs on 2 threads: {elapsed:.3f}s "
              f"wait p50 {stats['wait_p50_ms']}ms "
              f"p95 {stats['wait_p95_ms']}ms max {stats['wait_max_ms']}ms "
              f"vcores {stats['virtual_cores']} "
              f"busy {stats['utilization']['busy_pct']}%")
        assert len(results) == 300
        assert all(order[g] == [0, 1, 2] for g in range(100))  # FIFO/key
        assert stats["virtual_cores"] >= 100
        assert elapsed < 2.0  # serial would be 0.6s of sleep + overhead


def test_owner_never_waits_behind_farm_on_1_thread():
    with VirtualCPUFarm(physical_threads=1) as farm:
        gate = threading.Event()
        farm.submit(lambda: gate.wait(5), priority=BACKGROUND,
                    group="busy")
        queued = [farm.submit(lambda: None, priority=BACKGROUND,
                              group=f"g{i}") for i in range(20)]
        t0 = time.monotonic()
        owner = farm.submit_owner(lambda: "owner")
        assert owner.result(timeout=2) == "owner"
        owner_latency = time.monotonic() - t0
        print(f"\nowner latency under saturation (1 thread): "
              f"{owner_latency * 1000:.2f}ms")
        assert owner_latency < 0.2
        # Owner overflow: second owner job while reserved lane busy.
        gate2 = threading.Event()
        first = farm.submit_owner(lambda: gate2.wait(5))
        time.sleep(0.05)
        t0 = time.monotonic()
        second = farm.submit_owner(lambda: "owner-2")
        assert second.result(timeout=2) == "owner-2"
        assert time.monotonic() - t0 < 0.2
        assert farm.utilization()["owner_overflow_threads"] >= 1
        gate.set()
        gate2.set()
        first.result(timeout=5)
        [f.result(timeout=5) for f in queued]


def test_work_stealing_balances_skewed_vcore():
    with VirtualCPUFarm(physical_threads=2) as farm:
        t0 = time.monotonic()
        futs = [farm.submit(lambda: time.sleep(0.01), group="hot")
                for _ in range(40)]
        [f.result(timeout=10) for f in futs]
        elapsed = time.monotonic() - t0
        util = farm.utilization()
        print(f"\nskewed vcore 40x10ms on 2 threads: {elapsed:.3f}s "
              f"(serial 0.40s) worker_jobs {util['worker_jobs']} "
              f"steals {util['steals']}")
        assert elapsed < 0.32
        assert util["steals"] > 0
        assert all(n >= 10 for n in util["worker_jobs"])  # balanced


def test_aging_prevents_starvation():
    with VirtualCPUFarm(physical_threads=1, aging_s=0.02) as farm:
        gate = threading.Event()
        farm.submit(lambda: gate.wait(5), priority=STANDARD)
        order = []
        bg = farm.submit(lambda: order.append("bg"), priority=BACKGROUND,
                         group="bg")
        time.sleep(0.3)  # bg ages past the standard band
        std = [farm.submit(lambda i=i: order.append(f"std{i}"),
                           priority=STANDARD, group=f"s{i}")
               for i in range(5)]
        gate.set()
        bg.result(timeout=5)
        [f.result(timeout=5) for f in std]
        assert order[0] == "bg", order


def test_backpressure_per_vcore_owner_unbounded():
    with VirtualCPUFarm(physical_threads=1) as farm:
        farm.core("group:full", max_pending=2)
        gate = threading.Event()
        farm.submit(lambda: gate.wait(5), priority=STANDARD)
        farm.submit(lambda: None, group="full")
        farm.submit(lambda: None, group="full")
        with pytest.raises(LaneFull):
            farm.submit(lambda: None, group="full")
        other = farm.submit(lambda: "other", group="roomy")
        owner = farm.submit_owner(lambda: "owner")
        assert owner.result(timeout=2) == "owner"  # never rejected
        gate.set()
        assert other.result(timeout=5) == "other"


def test_cooperative_time_slicing_1_thread():
    with VirtualCPUFarm(physical_threads=1, quantum_s=0.002) as farm:
        done = []

        def long_work():
            for i in range(60):
                time.sleep(0.001)
                yield i
            done.append("long")
            return "long-result"

        fut = farm.submit_cooperative(long_work, group="long")
        time.sleep(0.01)
        std = farm.submit(lambda: done.append("std") or "std",
                          group="std")
        assert std.result(timeout=5) == "std"
        assert fut.result(timeout=5) == "long-result"
        assert done == ["std", "long"]  # sliced, did not monopolise
        assert farm.stats()["cores"]["group:long"]["slices"] > 1


def test_idle_work_labelled_preemptible_and_utilization(tmp_path):
    from nomorals.agents.runtime_vcpu import (
        IdleWorkRegistry,
        file_index_idle,
    )
    for i in range(30):
        (tmp_path / f"f{i}.txt").write_text(f"content {i}" * 20)
    with VirtualCPUFarm(physical_threads=1, quantum_s=0.002) as farm:
        # Before: idle farm, idle% ~100 — Stephanie's complaint.
        time.sleep(0.2)
        before = farm.mark_utilization_window()
        print(f"\nutilization before idle work: busy "
              f"{before['busy_pct']}% idle {before['idle_pct']}%")
        assert before["idle_pct"] > 90

        index = {}
        registry = IdleWorkRegistry(farm)
        registry.register(
            "index-docs", category="indexing",
            factory=lambda: file_index_idle(str(tmp_path), index))
        fut = registry.run_once("index-docs")
        # Owner + standard arrive while idle work runs: no waiting.
        t0 = time.monotonic()
        owner = farm.submit_owner(lambda: "owner")
        assert owner.result(timeout=2) == "owner"
        assert time.monotonic() - t0 < 0.2
        std = farm.submit(lambda: "std", group="real")
        assert std.result(timeout=5) == "std"
        result = fut.result(timeout=10)
        after = farm.utilization()
        print(f"utilization after idle work: busy {after['busy_pct']}% "
              f"idle {after['idle_pct']}% idle-work "
              f"{after['idle_work_busy_s']}s "
              f"share {after['idle_work_share_of_busy_pct']}% "
              f"by-kind {after['busy_by_kind_s']} "
              f"preemptions {after['preemptions']}")
        assert result["indexed"] == 30 and len(index) == 30
        assert after["idle_work_busy_s"] > 0
        assert "idle:indexing" in after["busy_by_kind_s"]
        assert registry.status()["jobs"][0]["completed"] == 1

        # Preemption: a long speculative idle job yields its slice
        # the moment standard work arrives (1 physical thread).
        from nomorals.agents.runtime_vcpu import batch_idle
        order = []
        idle_fut = farm.submit_idle(
            batch_idle(list(range(200)),
                       lambda i: (time.sleep(0.001), order.append(i))[1]),
            category="speculative", label="speculative-prefetch")
        time.sleep(0.02)
        t0 = time.monotonic()
        std = farm.submit(lambda: "std-first", group="real2")
        assert std.result(timeout=5) == "std-first"
        std_latency = time.monotonic() - t0
        assert not idle_fut.done()  # std jumped the idle job
        print(f"standard latency vs running idle job: "
              f"{std_latency * 1000:.2f}ms preemptions "
              f"{farm.utilization()['preemptions']}")
        assert std_latency < 0.2
        assert farm.utilization()["preemptions"] >= 1
        assert len(idle_fut.result(timeout=10)) == 200

        # Unlabelled / non-cooperative idle work is refused.
        with pytest.raises(ValueError):
            farm.submit_idle(lambda: iter([]), category="busywork")
        with pytest.raises(TypeError):
            farm.submit_idle(lambda: 42, category="prefetch")


def test_borrow_fake_peers_and_peer_death_exactly_once():
    with VirtualCPUFarm(physical_threads=1) as farm:
        executions = []
        lock = threading.Lock()

        def peer_runner(fn, args, kwargs, token):
            time.sleep(0.005)
            return fn(*args, **kwargs)

        peers = [PeerCapacity(f"peer{i}", peer_runner, max_concurrent=10)
                 for i in range(2)]
        bf = BorrowFarm(farm, peers=peers, always_borrow=True)
        futs = [bf.submit_routed(
            lambda i=i: (executions.append(i), i * 2)[1], group=f"g{i}")
            for i in range(20)]
        outcomes = [f.result(timeout=10) for f in futs]
        print(f"\nborrow: routes "
              f"{ {o.route for o in outcomes} } stats {bf.stats}")
        assert all(o.route == "borrowed" for o in outcomes)
        assert sorted(executions) == list(range(20))

        # Peer dies before starting -> local fallback, exactly once.
        def dead(fn, args, kwargs, token):
            raise PeerDown("peer gone")

        bf2 = BorrowFarm(farm, peers=[PeerCapacity("dead", dead)],
                         always_borrow=True)
        calls = []
        out = bf2.submit_routed(
            lambda: (calls.append(1), "done")[1]).result(timeout=5)
        assert out.route == "local-fallback" and out.result == "done"
        assert calls == [1]  # executed exactly once, locally

        # Idempotency key: second submit dedupes, never re-executes.
        calls2 = []
        job = lambda: (calls2.append(1), "once")[1]  # noqa: E731
        first = bf.submit_routed(job, idempotency_key="k-1",
                                 idempotent=True).result(timeout=5)
        second = bf.submit_routed(job, idempotency_key="k-1",
                                  idempotent=True).result(timeout=5)
        assert first.result == second.result == "once"
        assert second.deduped and calls2 == [1]

        # Ambiguous peer failure + non-idempotent: no silent re-run.
        def ambiguous(fn, args, kwargs, token):
            fn(*args, **kwargs)  # executed, then ack lost
            raise RuntimeError("ack lost")

        bf3 = BorrowFarm(farm, peers=[PeerCapacity("amb", ambiguous)],
                         always_borrow=True)
        calls3 = []
        out = bf3.submit_routed(
            lambda: (calls3.append(1), "x")[1]).result(timeout=5)
        assert out.error and "not re-run" in out.error
        assert calls3 == [1]

        # Owner never borrowed; no peers = honest local.
        out = bf.submit_routed(lambda: "owner", priority=0).result(5)
        assert out.route == "local" and out.result == "owner"
        bare = BorrowFarm(farm)
        assert bare.status()["borrowing_available"] is False
        out = bare.submit_routed(lambda: "local").result(timeout=5)
        assert out.route == "local" and out.result == "local"

        # Per-key FIFO across routes.
        order = []
        futs = [bf.submit_routed(
            lambda i=i: (time.sleep(0.01), order.append(i))[1],
            key="chat-1") for i in range(6)]
        [f.result(timeout=10) for f in futs]
        assert order == list(range(6))


def test_borrow_process_pool_and_remote_farm_peers():
    with VirtualCPUFarm(physical_threads=1) as farm:
        bf = BorrowFarm(farm, peers=[process_pool_peer(max_workers=2)],
                        always_borrow=True)
        out = bf.submit_routed(pow, 2, 10).result(timeout=30)
        assert out.route == "borrowed" and out.result == 1024

        remote = RemoteFarm(local_workers=1)
        remote.register(RemoteWorker("mesh-1", max_concurrent=2))
        try:
            bf2 = BorrowFarm(farm, peers=[remote_farm_peer(remote)],
                             always_borrow=True)
            out = bf2.submit_routed(lambda: "via-mesh").result(timeout=10)
            assert out.route == "borrowed" and out.result == "via-mesh"
        finally:
            remote.shutdown(wait=False)


def test_capability_invariant_tiny_vs_big_host():
    manifests = {}
    for threads in (1, 8):
        with VirtualCPUFarm(physical_threads=threads) as farm:
            futs = [farm.submit(lambda i=i: i * i, group=f"g{i % 20}",
                                key=f"g{i % 20}") for i in range(60)]
            assert [f.result(timeout=10) for f in futs] == \
                [i * i for i in range(60)]
            manifests[threads] = farm.capability_manifest()
    small = {k: v for k, v in manifests[1].items()
             if k != "physical_threads"}
    big = {k: v for k, v in manifests[8].items()
           if k != "physical_threads"}
    assert small == big  # same capability, only scheduling adapts


def test_adapter_consumers_and_cmdline_dashboard(tmp_path, capsys):
    from nomorals.agents.runtime_vcpu import RuntimeVCPUAdapter
    from nomorals.cmdline.commands.workspace import _cmd_workspace

    for i in range(10):
        (tmp_path / f"doc{i}.md").write_text("hello " * 50)
    with RuntimeVCPUAdapter(profile="termux",
                            physical_threads=2) as adapter:
        futs = [adapter.submit_group(lambda i=i: i, group=f"g{i % 20}")
                for i in range(40)]
        assert [f.result(timeout=10) for f in futs] == list(range(40))
        assert adapter.submit_owner(lambda: "owner").result(5) == "owner"
        from nomorals.agents.runtime_vcpu import file_index_idle
        index = {}
        adapter.idle_registry.register(
            "index", category="indexing",
            factory=lambda: file_index_idle(str(tmp_path), index))
        assert adapter.idle_registry.run_once("index") \
            .result(timeout=10)["indexed"] == 10
        status = adapter.status()
        assert status["virtual_farm"]["virtual_cores"] >= 20
        assert status["utilization"]["idle_work_busy_s"] > 0

        # Dashboard surface: nm workspace vcpu / metrics vcpu / status
        class FakeWS:
            def status(self):
                return {"vcpus": 2, "fleet_busy": 0.05,
                        "queued_total": 0,
                        "stats": {"dispatched": 3},
                        "details": [
                            {"id": "vcpu0", "status": "idle",
                             "busy_fraction": 0.05, "queue": 0,
                             "stats": {"tasks_run": 3}}]}

            def summary_line(self):
                return "workspace: 2 vcpu(s) busy 5%"

        context = types.SimpleNamespace(workspace=FakeWS())
        adapter.attach_to_context(context)
        for action, value in (("vcpu", ""), ("metrics", "vcpu"),
                              ("idle", ""), ("status", "")):
            args = argparse.Namespace(action=action, value=value,
                                      extra=[], json=False)
            assert _cmd_workspace(args, context) == 0
            out = capsys.readouterr().out
            assert "idle" in out, (action, out)
        args = argparse.Namespace(action="vcpu", value="", extra=[],
                                  json=True)
        assert _cmd_workspace(args, context) == 0
        out = capsys.readouterr().out
        assert '"idle_pct"' in out and '"virtual_farm"' in out
