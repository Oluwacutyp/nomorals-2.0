"""Focus 4: GoldenSwing external observation feed + hang detection
+ supervisor status surface.

Proves, on fakes only (no real GoldenSwing, no broker, no live
credentials):

* (i) an external failure banner flows end-to-end: a NEW state
  bundle with a corrupt journal / a failed verification is read by
  the watcher itself and lands as a coalesced owner banner — the
  test never calls ``ingest_banner`` directly;
* (ii) a wedged-but-alive process triggers the hang banner within
  the configured threshold and a healthy process does not
  (supervised via the process hang check, external via the bundle
  watchdog);
* (iii) the status surface reports the true state (supervised
  running, external observed, off, circuit open) — chat verb, CLI
  subcommand, and the shared render;
* (iv) an external process is never killed/restarted by any path
  added here (the kill path is attempted against it and refuses);
* (v) the existing supervised restart / circuit-breaker behaviour
  is unchanged (the Wave 15 suite runs unmodified alongside).
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nomorals.agents.goldenswing_watch import (
    GoldenSwingBundleWatcher,
    ensure_goldenswing_watch_job,
    report_desk_bundle_failure,
)
from nomorals.archives import create_bundle
from nomorals.cmdline import _parser
from nomorals.cmdline.commands.trade import _cmd_trade_supervision
from nomorals.connectors.mt5_bridge import (
    GoldenSwingConfig,
    GoldenSwingSupervisor,
    HeartbeatWatchdog,
    render_supervisor_status,
    stop_registered_goldenswing,
)
from nomorals.core.own_processes import (
    OwnProcessRefusal,
    OwnProcessRegistry,
    SupervisedProcess,
    SupervisionPolicy,
    pid_alive,
    reset_shared_process_registries,
)
from nomorals.finance.commands import control_trade
from nomorals.storage.artifacts import ArtifactStore
from nomorals.storage.blob import BlobStore
from nomorals.storage.db import Database
from nomorals.tools.trading import (
    goldenswing_status_action,
    goldenswing_watch_action,
)

T0 = 1_767_225_600.0  # 2026-01-01T00:00:00Z


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class FakeProc:
    _next_pid = 42000

    def __init__(self):
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self._code = None
        self.terminated = False

    def poll(self):
        return self._code

    def crash(self, code=1):
        self._code = code

    def terminate(self):
        self.terminated = True
        self._code = -15


class Spawner:
    def __init__(self):
        self.procs = []
        self.argv_seen = []

    def __call__(self, argv):
        self.argv_seen.append(list(argv))
        proc = FakeProc()
        self.procs.append(proc)
        return proc


class Sink:
    def __init__(self):
        self.records = []

    def __call__(self, kind, title, body, meta):
        self.records.append({"kind": kind, "title": title,
                             "body": body, "meta": dict(meta)})
        return {"delivered": True}

    def kinds(self):
        return [r["kind"] for r in self.records]


def gs_config(**kw):
    base = dict(enabled=True, mode="supervised",
                command=("goldenswing", "run"),
                server="Exness-MT5Trial10", symbol_requested="XAUUSD",
                max_failures=2, failure_window_s=600.0,
                backoff_base_s=1.0, backoff_max_s=10.0,
                stable_after_s=120.0, banner_window_s=600.0,
                wedged_after_s=10.0, heartbeat_interval_s=0.0)
    base.update(kw)
    return GoldenSwingConfig(**base)


# ── config knobs ──────────────────────────────────────────────────


def test_config_from_env_reads_hang_knobs_and_defaults():
    cfg = GoldenSwingConfig.from_env({
        "NM_GS_ENABLED": "1", "NM_GS_MODE": "external",
        "NM_GS_HEARTBEAT_FILE": "/tmp/gs.beat",
        "NM_GS_HEARTBEAT_INTERVAL_S": "30",
        "NM_GS_WEDGED_AFTER_S": "900",
        "NM_GS_BUNDLE_STALE_AFTER_S": "3600",
        "NM_GS_BUNDLE_BAD_LINES_MAX": "2"})
    assert cfg.heartbeat_file == "/tmp/gs.beat"
    assert cfg.heartbeat_interval_s == 30.0
    assert cfg.wedged_after_s == 900.0
    assert cfg.bundle_stale_after_s == 3600.0
    assert cfg.bundle_bad_lines_max == 2
    plain = GoldenSwingConfig.from_env({})
    assert plain.heartbeat_interval_s == 60.0
    assert plain.wedged_after_s == 600.0
    assert plain.bundle_stale_after_s == 172800.0
    assert plain.bundle_bad_lines_max == 0
    assert plain.status()["wedged_after_s"] == 600.0


# ── HeartbeatWatchdog ─────────────────────────────────────────────


def test_watchdog_no_baseline_is_not_a_hang():
    clock = Clock()
    watch = HeartbeatWatchdog(clock=clock, wedged_after_s=10.0,
                              interval_s=0.0)
    verdict = watch.check()
    assert verdict["detection"] == "no baseline"
    assert not verdict["wedged"]


def test_watchdog_wedges_once_then_recovers_on_a_fresh_beat():
    clock = Clock()
    watch = HeartbeatWatchdog(clock=clock, wedged_after_s=10.0,
                              interval_s=0.0)
    watch.note_beat(source="state-bundle")
    clock.advance(9)
    assert not watch.check()["wedged"]
    clock.advance(2)
    first = watch.check()
    assert first["wedged"] and first["newly_wedged"]
    assert first["age_s"] == 11.0
    second = watch.check()
    assert second["wedged"] and not second["newly_wedged"]
    watch.note_beat(source="state-bundle")  # fresh sign of life
    third = watch.check()
    assert not third["wedged"] and third["recovered"]
    assert not watch.check()["recovered"]  # recovery reports once


def test_watchdog_off_when_threshold_is_zero_and_file_beats_count():
    clock = Clock()
    watch = HeartbeatWatchdog(clock=clock, wedged_after_s=0.0,
                              interval_s=0.0)
    watch.note_beat()
    clock.advance(10 ** 6)
    assert watch.check()["detection"] == "off"
    assert not watch.check()["wedged"]


def test_watchdog_file_mtime_is_a_beat(tmp_path):
    clock = Clock()
    beat_file = tmp_path / "gs.beat"
    beat_file.write_text("beat", encoding="utf-8")
    os.utime(beat_file, (1000.0, 1000.0))
    watch = HeartbeatWatchdog(clock=clock, wedged_after_s=10.0,
                              heartbeat_file=str(beat_file),
                              interval_s=0.0)
    assert watch.last_beat() == (1000.0, "file")
    clock.advance(11)
    assert watch.check()["wedged"]
    os.utime(beat_file, (1011.0, 1011.0))
    assert watch.check()["recovered"]


# ── supervised hang: kill owned, restart, circuit (probe ii + v) ──


def test_supervised_wedge_kills_owned_restarts_and_banners():
    clock, sink, spawner = Clock(), Sink(), Spawner()
    sup = GoldenSwingSupervisor(gs_config(), spawn_fn=spawner,
                                clock=clock, banner_sink=sink)
    assert sup.start()["started"]
    # Healthy: fresh beats keep it running past the threshold.
    clock.advance(5)
    sup._process.beat()
    clock.advance(5)
    assert sup.tick()["state"] == "running"
    assert sink.records == []
    # Wedged: no beat for 10s past the last one — killed, bannered,
    # restart scheduled with the same backoff as an exit.
    clock.advance(11)
    status = sup.tick()
    assert status["state"] == "backoff"
    assert spawner.procs[0].terminated
    assert sink.kinds() == ["goldenswing_hang"]
    assert "wedged" in sink.records[0]["title"].lower()
    assert status["process"]["next_restart_at"] == clock.t + 1.0
    assert status["process"]["failures_in_window"] == 1
    # Restart fires on the backoff; the restart recovers the hang.
    clock.advance(1)
    status = sup.tick()
    assert status["state"] == "running" and status["restarts"] == 1
    assert sink.kinds()[-1] == "goldenswing_recovery"


def test_supervised_repeated_wedges_open_the_circuit():
    clock, sink, spawner = Clock(), Sink(), Spawner()
    sup = GoldenSwingSupervisor(gs_config(), spawn_fn=spawner,
                                clock=clock, banner_sink=sink)
    sup.start()
    for _ in range(2):
        clock.advance(11)  # silence past the 10s threshold
        sup.tick()
        assert spawner.procs[-1].terminated
        clock.advance(1)
        sup.tick()  # restart (first wedge) or circuit (second)
    assert sup.status()["state"] == "circuit_open"
    assert sup.status()["circuit_open"]
    assert sink.kinds().count("goldenswing_hang") == 2
    assert sink.kinds()[-1] == "goldenswing_circuit_open"
    # Owner force reopens, as with exits.
    assert sup.start(force=True, by="owner")["started"]


def test_supervised_wedge_with_real_child_uses_fenced_kill(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    clock = Clock()
    proc = SupervisedProcess(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        label="goldenswing", registry=registry, clock=clock,
        policy=SupervisionPolicy(max_failures=5, backoff_base_s=1.0,
                                 stable_after_s=120.0),
        wedged_after_s=5.0)
    out = proc.start()
    assert out["started"] and out["pid"]
    row = registry.resolve(out["proc_id"])
    assert row and row["state"] == "running"
    clock.advance(6)
    status = proc.tick()
    assert status["state"] == "backoff"
    assert registry.get(out["proc_id"])["state"] in ("killed", "exited")
    assert not pid_alive(out["pid"])  # a zombie is dead, per pid_alive
    proc.stop(by="owner")


def test_supervised_healthy_process_never_wedges(tmp_path):
    clock = Clock()
    beat_file = tmp_path / "gs.beat"
    beat_file.write_text("x", encoding="utf-8")
    os.utime(beat_file, (1000.0, 1000.0))
    proc = SupervisedProcess(
        ["gs"], label="gs", spawn_fn=Spawner(), clock=clock,
        policy=SupervisionPolicy(max_failures=2, backoff_base_s=1.0),
        heartbeat_file=str(beat_file), wedged_after_s=10.0)
    proc.start()
    for step in range(5):
        clock.advance(6)
        os.utime(beat_file, (clock.t, clock.t))  # the child beats
        assert proc.tick()["state"] == "running"
    assert proc.status()["heartbeat"]["detection"] == "on"
    assert proc.status()["heartbeat"]["source"] == "file"
    proc.stop(by="owner")


# ── external hang: banner only, never kill/restart (probes ii, iv) ─


def test_external_wedge_banners_and_recovers_without_touching_anything():
    clock, sink = Clock(), Sink()

    class GuardRegistry:
        def kill(self, *a, **k):
            raise AssertionError("external mode must never kill")

    def forbidden_spawn(argv):  # pragma: no cover - must not run
        raise AssertionError("external mode must never spawn")

    sup = GoldenSwingSupervisor(
        gs_config(mode="external", command=()),
        registry=GuardRegistry(), spawn_fn=forbidden_spawn,
        clock=clock, banner_sink=sink)
    assert sup.start()["started"]
    assert sup.status()["heartbeat"]["detection"] == "no baseline"
    sup.note_external_beat(source="state-bundle")
    clock.advance(11)
    sup.tick()
    assert sink.kinds() == ["goldenswing_hang"]
    assert "never killed" in sink.records[0]["body"]
    # Fresh beat recovers it — still no spawn, no kill.
    sup.note_external_beat(source="state-bundle")
    sup.tick()
    assert sink.kinds()[-1] == "goldenswing_recovery"
    stopped = sup.stop()
    assert stopped["stopped"] and stopped["owned"] is False


def test_stop_registered_kills_only_owned_goldenswing_rows(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    # A running row for something else is never touched.
    registry._processes["proc_other"] = {
        "proc_id": "proc_other", "pid": 999991, "label": "other",
        "state": "running", "spawned_at": 1000.0,
        "start_token": "tok-other"}
    # A goldenswing row for a dead pid refuses (fence), it is not
    # forced: the kill reports the refusal instead of touching a pid.
    registry._processes["proc_gs_dead"] = {
        "proc_id": "proc_gs_dead", "pid": 999992,
        "label": "goldenswing", "state": "running",
        "spawned_at": 1000.0, "start_token": "tok-dead"}
    out = stop_registered_goldenswing(registry, by="test")
    assert out["count"] == 0
    assert len(out["refused"]) == 1
    assert out["refused"][0]["proc_id"] == "proc_gs_dead"
    assert registry.get("proc_other")["state"] == "running"


def test_stop_registered_kills_a_real_owned_child(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    proc, row = registry.spawn(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        label="goldenswing", spawned_by="test")
    out = stop_registered_goldenswing(registry, by="test")
    assert out["count"] == 1
    assert out["stopped"][0]["killed"] is True
    assert registry.get(row["proc_id"])["state"] == "killed"
    assert proc.poll() is not None  # reaped: -15
    assert not pid_alive(proc.pid)  # a zombie is dead, per pid_alive


def test_registry_kill_still_refuses_unknown_targets(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    with pytest.raises(OwnProcessRefusal):
        registry.kill("424242", actor="test")


# ── bundle feed end-to-end (probe i) ───────────────────────────────


def _journal_lines(*, corrupt: bool = False, base: float = T0) -> list[Any]:
    lines: list[Any] = [
        {"ts": _iso(base + 10), "type": "close", "alert_id": "a1",
         "pnl_money": 250.0},
        {"ts": _iso(base + 20), "type": "close", "alert_id": "a2",
         "pnl_money": -50.0},
    ]
    if corrupt:
        lines.append("{torn journal line")
    return lines


def _bundle_bytes(journal_lines: list[Any], *, created: float,
                  tamper: bool = False) -> bytes:
    journal = ("\n".join(
        line if isinstance(line, str) else json.dumps(line)
        for line in journal_lines) + "\n").encode("utf-8")
    dest = Path(tempfile.mkdtemp()) / "gs.zip"
    create_bundle(dest, [("trade_journal.jsonl", journal)],
                  created_by="goldenswing", kind="journal-state",
                  container="zip", created_at=created)
    data = dest.read_bytes()
    if tamper:
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as zin:
            with zipfile.ZipFile(buf, "w",
                                 zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    payload = zin.read(item.filename)
                    if item.filename == "trade_journal.jsonl":
                        payload = payload.replace(b"250.0", b"950.0", 1)
                    zout.writestr(item, payload)
        data = buf.getvalue()
    return data


class _WatchCase:
    def setup_method(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.db = Database(self.home / "context.db")
        self.db.migrate()
        self.store = ArtifactStore(
            self.db, BlobStore(self.db, self.home / "blobs"))
        self.clock = Clock(t=T0 + 100)
        self.sink = Sink()

    def teardown_method(self):
        self._tmp.cleanup()

    def register(self, data: bytes):
        return self.store.put(data, type="file", creator="goldenswing",
                              mime="application/zip")

    def supervisor(self, **kw):
        return GoldenSwingSupervisor(
            gs_config(mode="external", command=(), **kw),
            clock=self.clock, banner_sink=self.sink)


class TestBundleWatch(_WatchCase):
    def test_clean_bundle_no_banner_but_beat_noted(self):
        sup = self.supervisor()
        sup.start()
        watcher = GoldenSwingBundleWatcher(sup, clock=self.clock)
        self.register(_bundle_bytes(_journal_lines(), created=T0))
        result = watcher.check(self.db)
        assert result["found"] and result["new"]
        assert result["findings"] == []
        assert self.sink.records == []
        # The bundle's newest journal ts is the external heartbeat.
        beat, source = sup._ext_watchdog.last_beat()
        assert beat == T0 + 20 and source == "state-bundle"

    def test_corrupt_journal_banners_once_per_bundle(self):
        sup = self.supervisor()
        sup.start()
        watcher = GoldenSwingBundleWatcher(sup, clock=self.clock)
        self.register(_bundle_bytes(_journal_lines(corrupt=True),
                                    created=T0))
        result = watcher.check(self.db)
        assert len(result["findings"]) == 1
        assert result["findings"][0]["kind"] == "journal_unreadable"
        assert len(self.sink.records) == 1
        assert "unreadable" in self.sink.records[0]["title"].lower()
        assert "1 unreadable" in self.sink.records[0]["body"]
        # A second scan of the same bundle banners nothing more.
        again = watcher.check(self.db)
        assert again["findings"] == [] and len(self.sink.records) == 1

    def test_tampered_bundle_banners_verification_failure(self):
        sup = self.supervisor()
        sup.start()
        watcher = GoldenSwingBundleWatcher(sup, clock=self.clock)
        self.register(_bundle_bytes(_journal_lines(), created=T0,
                                    tamper=True))
        result = watcher.check(self.db)
        assert result["findings"][0]["kind"] == "bundle_unverified"
        assert len(self.sink.records) == 1
        assert "failed verification" in self.sink.records[0]["title"]

    def test_no_bundle_is_no_banner(self):
        sup = self.supervisor()
        sup.start()
        watcher = GoldenSwingBundleWatcher(sup, clock=self.clock)
        result = watcher.check(self.db)
        assert result["found"] is False and result["findings"] == []
        assert self.sink.records == []

    def test_stale_output_hangs_then_recovers_on_a_fresh_bundle(self):
        sup = self.supervisor(bundle_stale_after_s=3600.0)
        sup.start()
        watcher = GoldenSwingBundleWatcher(
            sup, clock=self.clock, stale_after_s=3600.0)
        self.register(_bundle_bytes(_journal_lines(), created=T0))
        assert watcher.check(self.db)["stale"] is False
        self.clock.advance(7200)  # 2h past the last activity
        result = watcher.check(self.db)
        assert result["stale"] is True
        assert result["findings"][0]["kind"] == "bundle_stale"
        assert self.sink.kinds()[-1] == "goldenswing_hang"
        assert "may be wedged" in self.sink.records[-1]["body"]
        # A fresh bundle recovers the stale banner (and notes a beat).
        self.register(_bundle_bytes(
            _journal_lines(base=T0 + 8000), created=T0 + 8000))
        result = watcher.check(self.db)
        assert result["stale"] is False
        assert self.sink.kinds()[-1] == "goldenswing_recovery"

    def test_watch_action_resolves_watcher_and_supervisor(self):
        sup = self.supervisor()
        sup.start()
        ctx = SimpleNamespace(
            extras={"goldenswing_supervisor": sup}, db=self.db)
        # Journal timestamps near real now: the action-built watcher
        # runs on real time, and a January bundle would honestly
        # read as stale in December.
        now = time.time()
        self.register(_bundle_bytes(
            _journal_lines(corrupt=True, base=now - 60), created=now - 60))
        out = goldenswing_watch_action(ctx)
        assert out["ok"] and len(out["findings"]) == 1
        assert "journal_unreadable" in out["rendered"]
        # The watcher is kept in extras, so a second call sees the
        # same bundle and does not re-banner.
        out2 = goldenswing_watch_action(ctx)
        assert out2["findings"] == []
        assert len(self.sink.records) == 1

    def test_desk_bundle_failure_reports_only_real_failures(self):
        sup = self.supervisor()
        reported = report_desk_bundle_failure(
            sup, {"desk": True, "error": "desk bundle failed "
                  "verification: manifest.json missing"})
        assert reported["reported"] is True
        assert len(self.sink.records) == 1
        assert "desk bundle" in self.sink.records[0]["title"]
        assert report_desk_bundle_failure(
            sup, {"desk": False})["reported"] is False
        assert report_desk_bundle_failure(
            sup, {"desk": True, "landed": True})["reported"] is False
        assert report_desk_bundle_failure(
            None, {"desk": True, "error": "x"})["reported"] is False
        assert len(self.sink.records) == 1

    def test_ensure_watch_job_registers_idempotently(self):
        class FakeScheduler:
            def __init__(self):
                self.jobs = []

            def list_jobs(self):
                return list(self.jobs)

            def add(self, name, spec, kind, payload, **policies):
                job = {"id": f"job-{len(self.jobs)}", "name": name,
                       "spec": spec, "kind": kind, "payload": payload}
                self.jobs.append(job)
                return dict(job)

        sched = FakeScheduler()
        first = ensure_goldenswing_watch_job(sched)
        assert first["status"] == "created"
        assert first["name"] == "goldenswing watch"
        assert first["payload"]["args"]["action"] == "goldenswing_watch"
        second = ensure_goldenswing_watch_job(sched)
        assert second["status"] == "unchanged"
        assert len(sched.jobs) == 1


# ── status surface (probe iii) ─────────────────────────────────────


def test_render_covers_all_four_states():
    clock, sink, spawner = Clock(), Sink(), Spawner()
    # Supervised running.
    sup = GoldenSwingSupervisor(gs_config(), spawn_fn=spawner,
                                clock=clock, banner_sink=sink)
    sup.start()
    card = render_supervisor_status(sup.status())
    assert "mode: supervised" in card and "state: running" in card
    assert "heartbeat:" in card and "circuit: closed" in card
    assert "banners: 0 delivered" in card and "last banner: none" in card
    # Circuit open.
    spawner.procs[0].crash(1)
    sup.tick()
    clock.advance(1)
    sup.tick()
    spawner.procs[1].crash(1)
    sup.tick()
    card = render_supervisor_status(sup.status())
    assert "state: circuit_open" in card and "circuit: OPEN" in card
    assert "last banner:" in card and "circuit open" in card.lower()
    # External observed.
    ext = GoldenSwingSupervisor(
        gs_config(mode="external", command=()),
        clock=clock, banner_sink=sink)
    ext.start()
    ext.ingest_banner("MT5 hello hung", "attach blocked 150s")
    card = render_supervisor_status(ext.status())
    assert "mode: external" in card and "state: external" in card
    assert "observed, never owned/killed" in card
    assert "banners: 1 delivered" in card
    assert "MT5 hello hung" in card
    # Off.
    off = GoldenSwingSupervisor(gs_config(enabled=False, mode="off"),
                                clock=clock, banner_sink=sink)
    card = render_supervisor_status(off.status())
    assert "mode: off" in card and "last banner: none" in card


def test_status_shape_carries_heartbeat_and_last_banner():
    clock, sink = Clock(), Sink()
    sup = GoldenSwingSupervisor(gs_config(mode="external", command=()),
                                clock=clock, banner_sink=sink)
    sup.start()
    status = sup.status()
    assert set(status["heartbeat"]) >= {
        "last_beat", "age_s", "source", "wedged_after_s",
        "detection", "wedged"}
    assert status["last_banner"] is None
    sup.ingest_banner("Down", "boom")
    assert sup.status()["last_banner"]["title"] == "Down"
    assert sup.status()["banners"]["delivered_count"] == 1


def test_chat_supervision_verbs():
    clock, sink = Clock(), Sink()
    sup = GoldenSwingSupervisor(gs_config(mode="external", command=()),
                                clock=clock, banner_sink=sink)
    assert sup.start()["started"]
    ctx = SimpleNamespace(extras={"goldenswing_supervisor": sup},
                          settings=None, db=None, exness=None)
    card = control_trade("supervision", ctx)
    assert "mode: external" in card and "state: external" in card
    started = control_trade("supervision start", ctx)
    assert "state: external" in started
    stopped = control_trade("supervision stop", ctx)
    assert "state: stopped" in stopped
    assert "never touched" in stopped
    reset = control_trade("supervision reset", ctx)
    assert "mode: external" in reset
    assert "status | start | stop | reset" in control_trade(
        "supervision bogus", ctx)
    assert "supervision" in control_trade("", ctx)


def test_chat_supervision_builds_supervisor_from_env_when_absent():
    ctx = SimpleNamespace(extras={}, settings=None, db=None,
                          exness=None)
    card = control_trade("supervision", ctx)
    assert "GoldenSwing supervision:" in card
    assert "mode: off" in card
    assert ctx.extras["goldenswing_supervisor"] is not None


def test_cli_parse_and_dispatch(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    reset_shared_process_registries()
    args = _parser().parse_args(
        ["trade", "supervision", "status"])
    assert args.trade_action == "supervision"
    assert args.supervision_action == "status"
    assert _parser().parse_args(
        ["trade", "supervision", "start", "--force"]).force is True
    ctx = SimpleNamespace(extras={}, settings=None, db=None)
    ns = SimpleNamespace(supervision_action="status", json=False)
    assert _cmd_trade_supervision(ns, ctx) == 0
    ns = SimpleNamespace(supervision_action="reset", json=False)
    assert _cmd_trade_supervision(ns, ctx) == 1
    ns = SimpleNamespace(supervision_action="stop", json=False)
    assert _cmd_trade_supervision(ns, ctx) == 0
    reset_shared_process_registries()


def test_goldenswing_status_action_reads_live_supervisor():
    clock, sink = Clock(), Sink()
    sup = GoldenSwingSupervisor(gs_config(mode="external", command=()),
                                clock=clock, banner_sink=sink)
    sup.start()
    ctx = SimpleNamespace(extras={"goldenswing_supervisor": sup})
    out = goldenswing_status_action(ctx)
    assert out["ok"] and out["mode"] == "external"
    assert "mode: external" in out["rendered"]


# ── boot smoke (runtime boot block, fakes only) ────────────────────


def test_boot_sequence_constructs_supervisor_watcher_and_job():
    """The runtime boot block's GoldenSwing sequence, run the way
    boot runs it: config from env, supervisor started (external —
    observes, spawns nothing), watcher built, watch job registered
    on a duck scheduler.  A broken import or a bad call here is a
    broken boot, so it is pinned in a test, not just by reading."""
    import nomorals.agents.partner.runtime  # noqa: F401 - must import
    import nomorals.agents.partner.runtime_system  # noqa: F401
    from nomorals.agents.goldenswing_watch import (
        GoldenSwingBundleWatcher,
        ensure_goldenswing_watch_job,
    )
    from nomorals.connectors.mt5_bridge import (
        GoldenSwingConfig,
        GoldenSwingSupervisor,
        notifier_sink,
    )

    class FakeScheduler:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **policies):
            job = {"id": f"job-{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload}
            self.jobs.append(job)
            return dict(job)

    clock, sink = Clock(), Sink()
    cfg = GoldenSwingConfig.from_env({
        "NM_GS_ENABLED": "1", "NM_GS_MODE": "external"})
    sup = GoldenSwingSupervisor(cfg, clock=clock, banner_sink=sink)
    assert sup.start(monitor_interval_s=0.05)["started"]
    watcher = GoldenSwingBundleWatcher(
        sup, bad_lines_max=cfg.bundle_bad_lines_max,
        stale_after_s=cfg.bundle_stale_after_s)
    assert watcher.status()["seen_bundles"] == 0
    sched = FakeScheduler()
    job = ensure_goldenswing_watch_job(sched)
    assert job["status"] == "created"
    assert job["payload"]["args"]["action"] == "goldenswing_watch"
    sup.stop()
    assert notifier_sink(sink) is not None


# ── runtime wiring pins ────────────────────────────────────────────


def test_partner_runtime_wiring_pins():
    text = (Path(__file__).resolve().parents[1]
            / "nomorals/agents/partner/runtime.py").read_text()
    assert "goldenswing_bundle_watcher" in text
    assert "ensure_goldenswing_watch_job" in text
    system = (Path(__file__).resolve().parents[1]
              / "nomorals/agents/partner/runtime_system.py").read_text()
    assert "report_desk_bundle_failure" in system
    watch = (Path(__file__).resolve().parents[1]
             / "nomorals/agents/goldenswing_watch.py").read_text()
    assert "ingest_banner" in watch
