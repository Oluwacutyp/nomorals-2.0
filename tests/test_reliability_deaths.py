"""Reliability sweep regressions: silent deaths, stranded states,
supervisor resurrecting owner-stopped / watched-only services, twin
worker threads after stop-timeout, poison frames killing readers."""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest

from nomorals.core.events import Event, EventBus
from nomorals.os.kernel import OSKernel
from nomorals.os.services import ServiceRegistry


def _kernel_with(name, *, restartable=True):
    kernel = OSKernel(bus=EventBus())
    starts = []
    kernel.services.adopt(
        name, object(), health_check=lambda: (False, "down"),
        health_role="liveness", restartable=restartable,
        on_start=lambda _i: starts.append(1))
    kernel.start()
    return kernel, starts


def test_supervisor_never_restarts_restartable_false():
    kernel, starts = _kernel_with("watched", restartable=False)
    try:
        kernel.health.check_all()
        kernel.health.check_all()
        assert kernel.health.is_down("service:watched")
        before = len(starts)
        kernel._supervise_once()
        assert len(starts) == before
        with pytest.raises(RuntimeError):
            kernel.services.restart("watched", supervisor=True)
    finally:
        kernel.stop()


def test_owner_stop_is_sticky_against_supervisor():
    kernel, starts = _kernel_with("svc")
    try:
        kernel.services.stop_service("svc")
        assert kernel.services.is_owner_stopped("svc")
        kernel.health.check_all()
        kernel.health.check_all()
        before = len(starts)
        kernel._supervise_once()
        assert len(starts) == before
        kernel.restart_service("svc")
        assert not kernel.services.is_owner_stopped("svc")
        assert kernel.services.is_started("svc")
    finally:
        kernel.stop()


def test_start_all_reports_only_actually_started():
    registry = ServiceRegistry()

    def boom():
        raise RuntimeError("boom")

    registry.register("bad", boom, autostart=True)
    registry.register("good", object, autostart=True)
    started = registry.start_all()
    assert "bad" not in started
    assert "good" in started
    assert not registry.is_started("bad")


def test_singleton_lookup_builds_exactly_once_under_concurrency():
    registry = ServiceRegistry()
    builds = []

    def factory():
        builds.append(1)
        time.sleep(0.05)
        return object()

    registry.register("slow", factory)
    threads = [threading.Thread(target=lambda: registry.lookup("slow"))
               for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(builds) == 1


def test_concurrent_start_runs_on_start_once():
    registry = ServiceRegistry()
    starts = []

    def on_start(_i):
        time.sleep(0.05)
        starts.append(1)

    registry.register("svc", object, on_start=on_start)
    threads = [threading.Thread(target=lambda: registry.start_service("svc"))
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(starts) == 1


def test_restart_restores_started_dependents():
    registry = ServiceRegistry()
    registry.register("base", object)
    registry.register("top", object, depends_on=("base",))
    registry.start_service("top")
    assert registry.is_started("base") and registry.is_started("top")
    registry.restart("base")
    assert registry.is_started("base")
    assert registry.is_started("top"), "dependent stranded stopped by restart"


def test_eventbus_stop_timeout_never_twins_dispatcher():
    bus = EventBus()
    gate = threading.Event()
    entered = threading.Event()

    def hang(_event):
        entered.set()
        gate.wait(5)

    bus.subscribe("x", hang)
    bus.start()
    first = bus._dispatcher
    bus.publish(Event(topic="x"))
    assert entered.wait(2)
    bus.stop(timeout=0.2)
    bus.start()
    assert bus._dispatcher is first
    gate.set()
    deadline = time.monotonic() + 3
    while first.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not first.is_alive()
    bus.start()
    assert bus._dispatcher is not first
    bus.stop(timeout=2)


def test_journal_replay_survives_corrupt_lines(tmp_path):
    path = tmp_path / "journal.jsonl"
    path.write_text(
        json.dumps({"topic": "a", "seq": 1}) + "\n"
        "5\n"
        '{"topic": "bad", "seq": "NaN"}\n'
        + json.dumps({"topic": "b", "seq": 2}) + "\n")
    bus = EventBus(journal_path=str(path))
    assert [e.topic for e in bus.journal_replay()] == ["a", "b"]


def test_journal_concurrent_publish_lines_stay_valid(tmp_path):
    path = tmp_path / "journal.jsonl"
    bus = EventBus(journal_path=str(path))

    def publish_many(n):
        for i in range(50):
            bus.publish(Event(topic=f"t{n}", data={"i": i, "pad": "x" * 200}))

    threads = [threading.Thread(target=publish_many, args=(n,))
               for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    bus.stop()
    lines = path.read_text().splitlines()
    assert len(lines) == 200
    for line in lines:
        json.loads(line)


def test_kernel_signal_stop_request_is_consumed():
    kernel, _starts = _kernel_with("svc")
    kernel.supervise(interval_s=0.05)
    assert kernel.supervising
    kernel._stop_requested = True
    deadline = time.monotonic() + 3
    while kernel.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not kernel.started
    kernel.stop()


def test_kernel_partial_start_rolls_back():
    kernel = OSKernel(bus=EventBus())
    kernel.services.adopt("svc", object(), autostart=True)

    def explode():
        raise RuntimeError("health exploded")

    kernel.health.check_all = explode  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        kernel.start()
    assert not kernel.started
    assert not kernel.services.is_started("svc"), "half-live service stranded"


def test_scheduler_catchup_one_bad_row_does_not_block_rest():
    """Canonical catch-up: a poison due job (tool raises) is recorded
    failed and the rest of the catch-up still fires (wave 16 —
    was the legacy scheduler's catch-up)."""
    from types import SimpleNamespace

    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database

    fired = []

    class _Tools:
        def call(self, tool, capabilities=None, **args):
            if tool == "poison":
                raise RuntimeError("poison row")
            fired.append(tool)
            return SimpleNamespace(ok=True, value={"ok": True},
                                   error=None)

    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(db=db, tools=_Tools(),
                          settings=SimpleNamespace(), extras={})
    sched = Scheduler(ctx)
    sched.notifier = SimpleNamespace(
        publish=lambda *a, **k: {"delivered": True})
    bad = sched.add("bad job", "every 1h", "tool", {"tool": "poison"})
    good = sched.add("good job", "every 1h", "tool", {"tool": "echo"})
    past = time.time() - 600
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ?", (past,))
    outcomes = sched.catch_up_on_startup()
    assert fired == ["echo"]
    by_id = {o.get("job_id") or o.get("id"): o for o in outcomes}
    assert good["id"] in by_id or len(outcomes) == 2
    assert sched.recent_runs(good["id"])[0]["status"] == "ran"
    assert sched.recent_runs(bad["id"])[0]["ok"] is False


def test_whatsapp_reader_poison_frame_does_not_kill_reader():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    adapter = WhatsAppAdapter()
    server, client = socket.socketpair()
    adapter._sock = client
    seen = []

    def dispatch(obj, handler):
        if obj.get("type") == "poison":
            raise RuntimeError("poison")
        seen.append(obj)

    adapter._dispatch = dispatch  # type: ignore[method-assign]
    reader = threading.Thread(
        target=adapter._reader_loop, args=(lambda m: None,), daemon=True)
    reader.start()
    server.sendall(b'{"type": "poison"}\n{"type": "ok"}\n5\n{"type": "ok2"}\n')
    deadline = time.monotonic() + 3
    while len(seen) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert [o["type"] for o in seen] == ["ok", "ok2"]
    assert reader.is_alive()
    adapter.stop()
    server.close()
    client.close()
    reader.join(timeout=3)


def test_job_worker_base_exception_settles_job():
    from nomorals.core.jobs import JobRegistry

    registry = JobRegistry()

    def die():
        raise SystemExit(3)

    job = registry.submit(die, tool="die")
    deadline = time.monotonic() + 3
    while job.status == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert job.status == "failed"
    assert job.ended_at is not None
