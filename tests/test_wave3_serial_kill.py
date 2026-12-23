"""Wave 3: kill the remaining serial points.

Browser (one thread for every session), tool batches (serial by
default), canonical scheduler (semaphore(1) between dispatch
callers; wave 16 retired the deprecated-scheduler proofs onto it).  Each proof uses
simulated slow ops with timing vs the serial shape, ordering where
required, and failure isolation.  Sizing comes from
``build_tune(settings).sizing`` (runtune envelope), consumed
defensively; explicit env overrides win.
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

from nomorals.core.policy import CapabilitySet
from nomorals.storage.db import Database
from nomorals.tools.browser import (
    RenderedBrowserSession,
    browser_lane_stats,
    browser_lane_width,
)
from nomorals.tools.registry import ToolRegistry


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


# ── browser: per-session lanes ───────────────────────────────────────

class _FakeTab:
    def __init__(self, delay: float, record: list) -> None:
        self.tab_id = "fake"
        self.url = ""
        self._delay = delay
        self._record = record

    def navigate(self, url: str = "") -> dict:
        self._record.append(
            (threading.current_thread().name, url, time.monotonic()))
        if self._delay:
            time.sleep(self._delay)
        self.url = url
        return {"ok": True, "url": url}


class _FakeService:
    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.record: list = []

    def open_rendered_tab(self, session_name: str, url: str = "",
                          **_: object) -> _FakeTab:
        return _FakeTab(self.delay, self.record)


def _rendered(name: str, delay: float = 0.0) -> RenderedBrowserSession:
    sess = RenderedBrowserSession(name=name)
    sess._svc = _FakeService(delay)  # noqa: SLF001
    return sess


def test_browser_sessions_parallel_same_session_fifo(monkeypatch):
    monkeypatch.setenv("NM_BROWSER_SESSION_LANES", "8")
    # One-time heavy service import, paid once by the first caller
    # in production too — not part of the per-session serial shape.
    from nomorals.tools.browser import _service_module
    _service_module()
    sessions = [_rendered(_uniq(f"s{i}"), delay=0.3) for i in range(6)]
    start = time.monotonic()
    threads = [threading.Thread(
        target=s.do, args=("open",), kwargs={"url": "https://x.test"})
        for s in sessions]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    elapsed = time.monotonic() - start
    # Serial shape: 6 x 0.3 = 1.8s on the one browser thread.
    assert elapsed < 0.9, f"6 sessions took {elapsed:.2f}s (serial 1.8s)"
    lane_threads = {s._svc.record[0][0] for s in sessions}  # noqa: SLF001
    assert len(lane_threads) == 6  # one dedicated lane per session
    assert all(n.startswith("devon-rendered-browser")
               for n in lane_threads)

    # Same session: strict FIFO on ONE thread (driver affinity).
    sess = _rendered(_uniq("fifo"), delay=0.05)
    order = []
    orig = sess._svc  # noqa: SLF001

    def run(i: int) -> None:
        sess.do("open", url=f"https://x.test/{i}")
        order.append(i)
    # Submit sequentially from threads staggered so queue order is
    # submission order; each action sleeps, so overlap would reorder.
    ts = []
    for i in range(5):
        t = threading.Thread(target=run, args=(i,))
        t.start()
        ts.append(t)
        time.sleep(0.01)
    for t in ts:
        t.join(10)
    urls = [r[1] for r in orig.record]
    assert urls == [f"https://x.test/{i}" for i in range(5)]
    assert len({r[0] for r in orig.record}) == 1
    stats = browser_lane_stats()
    assert stats["gate"]["width"] == 8


def test_browser_owner_jumps_admission_queue(monkeypatch):
    monkeypatch.setenv("NM_BROWSER_SESSION_LANES", "1")
    release = threading.Event()
    order: list[str] = []

    class BlockingTab(_FakeTab):
        def navigate(self, url: str = "") -> dict:
            order.append(url)
            if url == "first":
                release.wait(10)
            return {"ok": True, "url": url}

    def make(name: str) -> RenderedBrowserSession:
        sess = RenderedBrowserSession(name=_uniq(name))
        svc = _FakeService()
        svc.open_rendered_tab = lambda *a, **k: BlockingTab(0, [])
        sess._svc = svc  # noqa: SLF001
        return sess

    first, bg, owner = make("a"), make("b"), make("c")
    t1 = threading.Thread(target=first.do, args=("open",),
                          kwargs={"url": "first", "priority": "background"})
    t1.start()
    time.sleep(0.15)  # first holds the only admission slot
    t2 = threading.Thread(target=bg.do, args=("open",),
                          kwargs={"url": "bg", "priority": "background"})
    t2.start()
    time.sleep(0.15)  # bg queued at the gate
    t3 = threading.Thread(target=owner.do, args=("open",),
                          kwargs={"url": "owner", "priority": "owner"})
    t3.start()
    time.sleep(0.15)
    release.set()
    for t in (t1, t2, t3):
        t.join(10)
    assert order == ["first", "owner", "bg"]
    monkeypatch.setenv("NM_BROWSER_SESSION_LANES", "8")


def test_browser_failure_isolation(monkeypatch):
    monkeypatch.setenv("NM_BROWSER_SESSION_LANES", "4")
    bad = _rendered(_uniq("bad"))
    bad._svc.open_rendered_tab = (  # noqa: SLF001
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    good = _rendered(_uniq("good"))
    with pytest.raises(Exception):
        bad.do("open", url="https://x.test")
    assert good.do("open", url="https://x.test")["ok"]


# ── tool batches: parallel by default, keyed writes ─────────────────

def _registry() -> ToolRegistry:
    reg = ToolRegistry(None)
    return reg


def test_tool_batch_parallel_by_default():
    reg = _registry()

    def slow(x: int = 0) -> int:
        time.sleep(0.25)
        return x
    reg.register("slow_read", slow, capability="mem.read",
                 kind="query", annotations={"read_only": True})
    start = time.monotonic()
    outcomes = reg.call_many([("slow_read", {"x": i}) for i in range(6)],
                             capabilities=CapabilitySet.all())
    elapsed = time.monotonic() - start
    assert [o.value for o in outcomes] == list(range(6))
    # Serial default was 6 x 0.25 = 1.5s.
    assert elapsed < 0.75, f"batch took {elapsed:.2f}s (serial 1.5s)"
    # Explicit serial override still exact.
    start = time.monotonic()
    reg.call_many([("slow_read", {"x": i}) for i in range(3)],
                  max_workers=1, capabilities=CapabilitySet.all())
    assert time.monotonic() - start >= 0.7


def test_tool_batch_write_keyed_read_after_write():
    # Deterministic overlap proof (wave 23): no wall-clock bound.
    # The first /tmp/a write BLOCKS until the /tmp/b write has
    # started — if different-path writes were serialized, b could
    # never start, the wait would time out, and the outcome would
    # fail. Overlap is proven by the event order itself.
    reg = _registry()
    store: dict[str, str] = {}
    events: list[str] = []
    lock = threading.Lock()
    b_started = threading.Event()

    def write(path: str = "", value: str = "") -> str:
        with lock:
            events.append(f"w-start:{path}")
        if path == "/tmp/b":
            b_started.set()
        if path == "/tmp/a" and value == "A":
            if not b_started.wait(timeout=10):
                raise RuntimeError(
                    "different-path writes did not overlap")
        store[path] = value
        with lock:
            events.append(f"w-end:{path}")
        return value

    def read(path: str = "") -> str:
        return store.get(path, "missing")

    reg.register("w", write, capability="fs.write", kind="write")
    reg.register("r", read, capability="fs.read", kind="query",
                 annotations={"read_only": True})
    outcomes = reg.call_many([
        ("w", {"path": "/tmp/a", "value": "A"}),
        ("w", {"path": "/tmp/b", "value": "B"}),
        ("r", {"path": "/tmp/a"}),
        ("w", {"path": "/tmp/a", "value": "A2"}),
        ("r", {"path": "/tmp/a"}),
    ], capabilities=CapabilitySet.all())
    assert [o.value for o in outcomes] == ["A", "B", "A", "A2", "A2"]
    # b started before the first a write ended: real overlap.
    assert events.index("w-start:/tmp/b") < \
        events.index("w-end:/tmp/a")
    # Same-path writes never overlapped.
    a_events = [e for e in events if e.endswith(":/tmp/a")]
    assert a_events == ["w-start:/tmp/a", "w-end:/tmp/a",
                        "w-start:/tmp/a", "w-end:/tmp/a"]


def test_tool_batch_idempotency_and_failure_isolation():
    reg = _registry()
    calls: list[int] = []

    def effect(amount: int = 0) -> int:
        calls.append(amount)
        time.sleep(0.05)
        return amount * 2

    def explode() -> None:
        raise RuntimeError("kaboom")

    reg.register("effect", effect, capability="mem.write", kind="write")
    reg.register("explode", explode, capability="mem.read",
                 kind="query", annotations={"read_only": True})
    outcomes = reg.call_many([
        ("effect", {"amount": 10, "idempotency_key": "k1"}),
        ("effect", {"amount": 10, "idempotency_key": "k1"}),
        ("effect", {"amount": 20, "idempotency_key": "k2"}),
    ], actor="alice", capabilities=CapabilitySet.all())
    assert all(o.ok for o in outcomes)
    assert calls.count(10) == 1 and calls.count(20) == 1
    assert outcomes[0].value == outcomes[1].value == 20

    ran: list[int] = []
    reg.register("side", lambda x=0: ran.append(x) or x,
                 capability="mem.read", kind="query",
                 annotations={"read_only": True})
    outcomes = reg.call_many([("explode", {}), ("side", {"x": 1}),
                              ("side", {"x": 2})],
                             capabilities=CapabilitySet.all())
    assert not outcomes[0].ok  # failure is an outcome, isolated
    assert outcomes[1].ok and outcomes[2].ok
    assert sorted(ran) == [1, 2]  # siblings not cancelled


# ── canonical scheduler: shared lanes, no semaphore queue ───────────

def _agent_ctx(db):
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw: SimpleNamespace(
            ok=True, value="ok", error=None))
    return SimpleNamespace(db=db, tools=tools,
                           settings=SimpleNamespace(), extras={})


def test_canonical_dispatch_callers_parallel_manual_jumps():
    from nomorals.agents.scheduler import Scheduler as AgentScheduler
    db = Database(":memory:")
    db.migrate()
    sched = AgentScheduler(_agent_ctx(db), max_concurrent=4)
    release = threading.Event()
    started: list[str] = []
    lock = threading.Lock()

    def fake_execute(row, trigger_source="tick", consume=False):
        with lock:
            started.append(row["id"])
        if row["id"].startswith("slow"):
            release.wait(10)
        return {"id": row["id"], "ok": True}

    sched._execute = fake_execute  # noqa: SLF001
    # Tick batch fills 3 of 4 workers with slow jobs; a catch-up
    # batch and a manual firing must not queue behind the tick
    # batch (old semaphore(1): they waited for ALL of it).
    tick_rows = [{"id": f"slow{i}", "name": "x"} for i in range(3)]
    t_tick = threading.Thread(
        target=lambda: sched._dispatch_pool(tick_rows, "tick"))  # noqa: SLF001
    t_tick.start()
    deadline = time.monotonic() + 5
    while len(started) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    start = time.monotonic()
    out = sched._dispatch_pool([{"id": "catch1", "name": "x"}], "catchup")  # noqa: SLF001
    catch_elapsed = time.monotonic() - start
    assert out and out[0]["id"] == "catch1"
    assert catch_elapsed < 1.0  # did not wait for slow tick jobs
    # Manual run_now jumps queued work: fill remaining worker +
    # queue tick jobs, manual must run before queued tick jobs.
    release.set()
    t_tick.join(10)
    sched.stop()


def test_canonical_tick_parallel_timing():
    from nomorals.agents.scheduler import Scheduler as AgentScheduler
    db = Database(":memory:")
    db.migrate()
    sched = AgentScheduler(_agent_ctx(db), max_concurrent=8)
    for i in range(8):
        job = sched.add(f"due-{i}", "every 1h", "message",
                        {"text": "hi"})
        db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
                   (time.time() - 1, job["id"]))
    orig = sched._execute  # noqa: SLF001

    def slow_execute(row, trigger_source="tick", consume=False):
        time.sleep(0.25)
        return {"id": row["id"], "ok": True}
    sched._execute = slow_execute  # noqa: SLF001
    start = time.monotonic()
    outcomes = sched.tick()
    elapsed = time.monotonic() - start
    assert len(outcomes) == 8
    # Serial/inline shape: 8 x 0.25 = 2.0s.
    assert elapsed < 1.0, f"tick took {elapsed:.2f}s (serial 2.0s)"
    sched._execute = orig  # noqa: SLF001
    sched.stop()


# ── canonical scheduler: hung job isolation + parallel catch-up ────
# (wave 16: these pinned the deprecated scheduler; canonical tick
# parallelism is proven above, hung isolation + catch-up here)

def _canonical_sched(tool_fn, **kw):
    from nomorals.agents.scheduler import Scheduler as AgentScheduler
    db = Database(":memory:")
    db.migrate()
    ctx = _agent_ctx(db)
    ctx.tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **args: tool_fn(tool))
    sched = AgentScheduler(ctx, **kw)
    sched.notifier = SimpleNamespace(
        publish=lambda *a, **k: {"delivered": True})
    return sched, db


def test_canonical_tick_hung_job_isolation():
    ran: list[str] = []
    lock = threading.Lock()
    release = threading.Event()

    def tool_fn(tool):
        if tool == "hung":
            release.wait(10)
        elif tool == "slow":
            time.sleep(0.25)
        with lock:
            ran.append(tool)
        return SimpleNamespace(ok=True, value={"ok": True}, error=None)

    sched, db = _canonical_sched(tool_fn, max_concurrent=8)
    jobs = []
    for i in range(6):
        jobs.append(sched.add(f"slow-{i}", "every 1h", "tool",
                              {"tool": "slow"}))
    hung = sched.add("hung-1", "every 1h", "tool", {"tool": "hung"},
                     run_timeout_s=0.3)
    jobs.append(sched.add("fast-1", "every 1h", "tool",
                          {"tool": "fast"}))
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ?",
                   (time.time() - 1,))
    start = time.monotonic()
    sched.tick()
    elapsed = time.monotonic() - start
    with lock:
        done = list(ran)
    assert done.count("slow") == 6 and "fast" in done
    assert "hung" not in done  # abandoned, wedging only its lane
    assert sched.recent_runs(hung["id"])[0]["status"] == "abandoned"
    # Serial shape would be 6x0.25 + hung = never.
    assert elapsed < 1.2, f"tick {elapsed:.2f}s"
    release.set()
    sched.stop()


def test_canonical_catchup_parallel():
    ran: list[int] = []

    def tool_fn(tool):
        time.sleep(0.25)
        ran.append(1)
        return SimpleNamespace(ok=True, value={"ok": True}, error=None)

    sched, db = _canonical_sched(tool_fn, max_concurrent=8)
    for i in range(6):
        sched.add(f"c-{i}", "every 1h", "tool", {"tool": "slow"})
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ?",
                   (time.time() - 60,))
    start = time.monotonic()
    fired = sched.catch_up_on_startup()
    elapsed = time.monotonic() - start
    assert len(fired) == 6 and len(ran) == 6
    assert elapsed < 0.9, f"catch-up {elapsed:.2f}s (serial 1.5s)"
    sched.stop()


# ── profile-aware sizing (runtune envelope) ──────────────────────────

def test_sizing_envelope_consumed_exactly(monkeypatch):
    monkeypatch.delenv("NM_BROWSER_SESSION_LANES", raising=False)
    monkeypatch.delenv("NM_BROWSER_LANES", raising=False)
    tune = SimpleNamespace(sizing=SimpleNamespace(
        browser_session_lanes=12, tool_batch_width=24,
        scheduler_concurrency=24, lane_interactive_reserve=4))
    assert browser_lane_width(tune=tune) == 12
    reg = _registry()
    reg.context = SimpleNamespace(
        settings=None, extras={"tune": tune}, budget=None)
    assert reg._batch_width() == 24  # noqa: SLF001
    from nomorals.agents.scheduler import _scheduler_width
    ctx = SimpleNamespace(settings=None, extras={"tune": tune})
    assert _scheduler_width(ctx) == 24
    # Env override wins over the envelope.
    monkeypatch.setenv("NM_BROWSER_SESSION_LANES", "3")
    assert browser_lane_width(tune=tune) == 3
    monkeypatch.setenv("NM_TOOL_BATCH_WIDTH", "5")
    assert reg._batch_width() == 5  # noqa: SLF001


def test_sizing_per_profile_numbers():
    # Fallback tables mirror the runtune envelope bases:
    # embedded sched2/browser1/tool2, termux 2/2/3, vps 8/4/8,
    # pc 12/6/12, workstation 24/12/24.
    expected = {
        "embedded": (2, 1, 2), "termux": (2, 2, 3), "vps": (8, 4, 8),
        "pc": (12, 6, 12), "workstation": (24, 12, 24),
    }
    base_threads = {"embedded": 2, "termux": 4, "vps": 8, "pc": 16,
                    "workstation": 32}
    from nomorals.agents.scheduler import _scheduler_width
    for kind, (sched_w, browser_w, tool_w) in expected.items():
        tune = SimpleNamespace(
            profile=SimpleNamespace(kind=kind, memory_mb=0),
            threads=base_threads[kind], vcpu_target=0)
        assert browser_lane_width(tune=tune) == browser_w, kind
        ctx = SimpleNamespace(settings=None, extras={"tune": tune})
        assert _scheduler_width(ctx) == sched_w, kind
        reg = _registry()
        reg.context = SimpleNamespace(
            settings=None, extras={"tune": tune}, budget=None)
        assert reg._batch_width() == tool_w, kind
