"""Wave 11D spine: workspace + browser serial/head-of-line fixes.

Hermetic: fakes/temp dirs only, no network, no real browsing.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest


# ── workspace / vcpu ────────────────────────────────────────────────

def test_vcpu_cancelled_queued_task_never_runs():
    from nomorals.workspace.vcpu import VirtualCPU
    core = VirtualCPU(0, max_queue=8)
    gate = threading.Event()
    ran: list[int] = []
    blocker = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    victim = core.submit(lambda: ran.append(1))
    assert victim.cancel()
    gate.set()
    blocker.result(timeout=5)
    time.sleep(0.1)
    assert ran == []
    assert core.stats["tasks_aborted"] >= 1
    core.stop()


def test_vcpu_owner_reserve_admits_past_saturation():
    from nomorals.workspace.vcpu import VirtualCPU
    core = VirtualCPU(1, max_queue=4)
    gate = threading.Event()
    first = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    for _ in range(3):
        core.submit(lambda: None)
    t0 = time.perf_counter()
    owner = core.submit(lambda: "owner", priority=10,
                        admission_timeout=0.5)
    assert time.perf_counter() - t0 < 0.4
    gate.set()
    assert owner.result(timeout=5) == "owner"
    first.result(timeout=5)
    core.stop()


def test_vcpu_submit_many_atomic_and_capped():
    from nomorals.workspace.vcpu import VirtualCPU
    core = VirtualCPU(2, max_queue=2)
    gate = threading.Event()
    blocker = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    with pytest.raises(ValueError):
        core.submit_many([(lambda: 1,), {"fn": "nope"}])
    assert core.queue_depth() == 0
    with pytest.raises(RuntimeError, match="queue full"):
        core.submit_many([(lambda: 1,), (lambda: 2,), (lambda: 3,)])
    assert core.queue_depth() == 0
    gate.set()
    blocker.result(timeout=5)
    core.stop()


def test_vcpu_aging_prevents_starvation(monkeypatch):
    monkeypatch.setenv("NM_WORKSPACE_AGING_INTERVAL_S", "0.05")
    from nomorals.workspace.vcpu import VirtualCPU
    core = VirtualCPU(3, max_queue=16)
    gate = threading.Event()
    blocker = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    order: list[str] = []
    core.submit(lambda: order.append("old-low"), priority=0)
    time.sleep(0.3)  # ages past priority 5
    core.submit(lambda: order.append("fresh-high"), priority=5)
    gate.set()
    blocker.result(timeout=5)
    deadline = time.time() + 5
    while len(order) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert order == ["old-low", "fresh-high"]
    core.stop()


def test_workspace_scale_down_does_not_block_dispatch():
    from nomorals.workspace.workspace import Workspace
    ws = Workspace(vcpus=3, min_vcpus=1, max_vcpus=4, autoscale=False)
    try:
        gate = threading.Event()
        futs = [ws.submit(lambda: gate.wait(5))[1] for _ in range(3)]
        time.sleep(0.1)
        scaler = threading.Thread(
            target=lambda: ws.scale_to(1, drain=True))
        scaler.start()
        time.sleep(0.1)
        # Dispatch must not wait behind the draining retire (lock).
        t0 = time.perf_counter()
        _name, fut = ws.submit(lambda: "ok", priority=10)
        assert time.perf_counter() - t0 < 1.0
        gate.set()
        assert fut.result(timeout=5) == "ok"
        scaler.join(timeout=10)
        for f in futs:
            f.result(timeout=5)
        assert len(ws.vcpus()) == 1
    finally:
        ws.shutdown()


def test_workspace_owner_override_lifts_envelope():
    from nomorals.workspace.workspace import Workspace
    ws = Workspace(vcpus=1, min_vcpus=1, max_vcpus=2, autoscale=False)
    try:
        assert ws.scale_to(5) == 2          # envelope clamps autoscaler
        assert ws.scale_to(5, owner_override=True) == 5
        with pytest.raises(ValueError, match="already live"):
            ws.add_vcpu(name=ws.vcpus()[0].name)
    finally:
        ws.shutdown()


def test_router_executed_failure_never_reexecuted():
    from nomorals.workspace.spawn import ConversationRouter
    router = ConversationRouter()
    calls: list[int] = []
    def boom() -> None:
        calls.append(1)
        raise RuntimeError("deterministic")
    fut = router.submit_turn("chat", boom, sender="u")
    with pytest.raises(RuntimeError):
        fut.result(timeout=5)
    assert len(calls) == 1
    router.shutdown()
    with pytest.raises(RuntimeError, match="shut down"):
        router.submit_turn("chat", lambda: 1)


def test_router_bounded_overtake():
    from nomorals.workspace.spawn import ConversationRouter
    router = ConversationRouter()
    gate = threading.Event()
    order: list[str] = []
    first = router.submit_turn(
        "chat", lambda: gate.wait(5), sender="u")
    time.sleep(0.05)
    head = router.submit_turn(
        "chat", lambda: order.append("head"), sender="u")
    cmds = [router.submit_turn(
        "chat", (lambda i=i: order.append(f"cmd{i}")),
        sender="u", command=True, cheap=True) for i in range(6)]
    gate.set()
    first.result(timeout=5)
    head.result(timeout=5)
    for c in cmds:
        c.result(timeout=5)
    # Head is overtaken at most 3 times, then runs.
    assert order.index("head") <= 3
    router.shutdown()


def test_inbox_parallel_sweep_and_finish_recovery(tmp_path: Path):
    from nomorals.workspace.inbox import Inbox
    inbox = Inbox(tmp_path)
    for i in range(6):
        note = tmp_path / f"n{i}.txt"
        note.write_text(f"hello {i}", encoding="utf-8")
        inbox.intake(note)
    t0 = time.perf_counter()
    report = inbox.sweep(workers=3)
    assert report["swept"] and report["pending_found"] == 6
    assert sum(report["counts"].values()) == 6
    assert time.perf_counter() - t0 < 10


def test_remote_farm_reserve_and_bounded_runner():
    from nomorals.workspace.remote_vcpu import RemoteFarm, RemoteWorker
    farm = RemoteFarm()
    farm.register(RemoteWorker(name="w", max_concurrent=1))
    gate = threading.Event()
    def make(i: int):
        def run() -> int:
            gate.wait(5)
            return i
        return run
    futs = [farm.submit(make(i)) for i in range(3)]
    time.sleep(0.1)
    # Inflight reserved at submit: picker sees the load immediately.
    assert farm.to_dict()["inflight"]["w"] == 3
    gate.set()
    assert sorted(f.result(timeout=5).result for f in futs) == [0, 1, 2]
    farm.shutdown()


def test_workspace_department_qa_and_speed():
    from nomorals.workspace import department
    assert department.qa_self_check()["ok"]
    assert department.speed_proof()["ok"]
    assert not department.capability_matrix()["uncovered"]
    from nomorals.workspace.tools import workspace_department_tool
    assert workspace_department_tool("capabilities")["ok"]


# ── browser ─────────────────────────────────────────────────────────

def test_concurrency_owner_reserve_and_atomic_release():
    from nomorals.browser.concurrency import (
        ConcurrencyError, DomainConcurrency)
    limiter = DomainConcurrency(max_per_domain=0, global_cap=2)
    assert limiter.try_acquire("a.example")
    assert limiter.try_acquire("b.example")          # full cap kept
    assert not limiter.try_acquire("x.example")      # cap reached
    assert limiter.try_acquire("c.example", owner=True)  # reserve slot
    limiter.release("a.example")
    limiter.release("b.example")
    limiter.release("c.example", owner=True)
    with pytest.raises(ConcurrencyError):
        limiter.release("a.example")


def test_concurrency_one_deadline_budget():
    from nomorals.browser.concurrency import DomainConcurrency
    limiter = DomainConcurrency(max_per_domain=1, global_cap=1)
    assert limiter.try_acquire("a.example")
    t0 = time.perf_counter()
    assert not limiter.try_acquire("a.example", timeout=0.3)
    assert time.perf_counter() - t0 < 0.55  # not 2x the budget
    limiter.release("a.example")


def test_launch_lanes_parallel_owner_lane():
    from nomorals.browser.provision import run_browser_work
    t0 = time.perf_counter()
    threads = [threading.Thread(
        target=lambda: run_browser_work(lambda: time.sleep(0.2)))
        for _ in range(4)]
    for t in threads:
        t.start()
    time.sleep(0.05)
    assert run_browser_work(lambda: "owner", owner=True) == "owner"
    for t in threads:
        t.join(timeout=5)
    assert time.perf_counter() - t0 < 0.7


def test_downloads_parallel_dup_dest_pause(tmp_path: Path):
    from nomorals.browser.downloads import DownloadError, DownloadQueue
    def fetcher(job: dict) -> dict:
        time.sleep(0.15)
        Path(job["dest"]).write_bytes(b"x" * 64)
        return {"ok": True, "path": job["dest"], "size_bytes": 64,
                "backend": "fake"}
    queue = DownloadQueue(tmp_path / "q.json", fetcher=fetcher)
    for i in range(4):
        queue.enqueue(f"https://example.com/{i}", tmp_path / f"f{i}.bin")
    with pytest.raises(DownloadError, match="already targeted"):
        queue.enqueue("https://example.com/dup", tmp_path / "f0.bin")
    t0 = time.perf_counter()
    done = queue.run_all(workers=4)
    assert all(j.status == "done" for j in done)
    assert time.perf_counter() - t0 < 0.5
    assert DownloadQueue(tmp_path / "q.json").queue_stats()["jobs"] == 4


def test_shared_tab_lease_rechecked_at_execution():
    from nomorals.browser.shared_tab import SharedTab
    class FakeTab:
        tab_id = "fake"
        url = "about:blank"
        title = "fake"
        def __init__(self) -> None:
            self.clicked = 0
            self.gate = threading.Event()
        def slow(self) -> str:
            self.gate.wait(5)
            return "slow"
        def click(self) -> str:
            self.clicked += 1
            return "clicked"
        def close(self) -> None:
            pass
    fake = FakeTab()
    shared = SharedTab.wrap(fake, call_timeout_s=5)
    shared.acquire_for_agent()
    slow = threading.Thread(target=lambda: shared.call("slow"))
    slow.start()
    time.sleep(0.1)
    errors: list[Exception] = []
    def do_click() -> None:
        try:
            shared.click()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    clicker = threading.Thread(target=do_click)
    clicker.start()
    time.sleep(0.1)
    shared.release_from_agent()
    fake.gate.set()
    slow.join(timeout=5)
    clicker.join(timeout=5)
    assert fake.clicked == 0 and len(errors) == 1
    shared.close()


def test_browser_jobs_fair_lanes_owner_first():
    from nomorals.browser.jobs import BrowserJobManager
    manager = BrowserJobManager(max_concurrent=1)
    order: list[str] = []
    gate = threading.Event()
    def make(name: str, wait: bool = False):
        def runner(job) -> dict:
            if wait:
                gate.wait(5)
            order.append(name)
            return {"stopped_reason": "done", "trace": []}
        return runner
    first, _ = manager.start("https://a.example", "g",
                             make("first", wait=True))
    bg, _ = manager.start("https://b.example", "g", make("bg"))
    own, _ = manager.start("https://c.example", "g", make("owner"),
                           owner=True)
    time.sleep(0.1)
    gate.set()
    for job in (first, bg, own):
        job.wait(timeout=5)
    assert order.index("owner") < order.index("bg")
    assert manager.manager_stats()["started"] == 3


def test_browser_department_qa_and_speed():
    from nomorals.browser import department
    assert department.qa_self_check()["ok"]
    assert department.speed_proof()["ok"]
    matrix = department.capability_matrix()
    assert not matrix["uncovered"] and not matrix["modules_uncovered"]
    from nomorals.browser.tools import browser_department_tool
    assert browser_department_tool("capabilities")["ok"]
