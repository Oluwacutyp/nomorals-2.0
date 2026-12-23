"""Wave 15E: GoldenSwing adopted supervision.

Decision under test: supervised own-process with external
fallback.  No real GoldenSwing/MT5/network/credentials — fake
process, fake clock, fake banner sink throughout.
"""

from __future__ import annotations

import sys

import pytest

from nomorals.connectors.mt5_bridge import (
    BannerCoalescer,
    GoldenSwingConfig,
    GoldenSwingSupervisor,
    MT5BridgeConnector,
    banner_fingerprint,
    notifier_sink,
    resolve_symbol,
)
from nomorals.core.own_processes import (
    OwnProcessRefusal,
    OwnProcessRegistry,
    SupervisedProcess,
    SupervisionPolicy,
)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class FakeProc:
    _next_pid = 41000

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
                stable_after_s=120.0, banner_window_s=600.0)
    base.update(kw)
    return GoldenSwingConfig(**base)


# ── config model: server / symbol, no blindness ──────────────────


def test_exness_xauusd_resolves_to_xauusdm():
    assert resolve_symbol("Exness-MT5Trial10", "XAUUSD") == "XAUUSDm"
    assert resolve_symbol("exness", "xauusd") == "XAUUSDm"
    cfg = gs_config()
    assert cfg.symbol_requested == "XAUUSD"
    assert cfg.resolved_symbol == "XAUUSDm"
    env = cfg.child_env({})
    assert env["NM_GS_SERVER"] == "Exness-MT5Trial10"
    assert env["NM_GS_SYMBOL"] == "XAUUSDm"
    assert env["NM_GS_SYMBOL_REQUESTED"] == "XAUUSD"


def test_explicit_symbol_never_second_guessed_and_no_invented_maps():
    assert resolve_symbol("Exness", "XAUUSD", "XAUUSDm") == "XAUUSDm"
    assert resolve_symbol("Exness", "XAUUSD", "GOLD") == "GOLD"
    assert resolve_symbol("OtherBroker", "XAUUSD") == "XAUUSD"
    assert resolve_symbol("Exness", "EURUSD") == "EURUSD"


def test_config_from_env_and_problems():
    cfg = GoldenSwingConfig.from_env({
        "NM_GS_ENABLED": "1", "NM_GS_MODE": "supervised",
        "NM_GS_COMMAND": "goldenswing run --live",
        "NM_GS_SERVER": "Exness-MT5Trial10",
        "NM_GS_SYMBOL": "XAUUSD"})
    assert cfg.enabled and cfg.mode == "supervised"
    assert cfg.argv() == ["goldenswing", "run", "--live"]
    assert cfg.resolved_symbol == "XAUUSDm"
    assert cfg.problems() == []
    bad = GoldenSwingConfig(enabled=True, mode="supervised")
    assert bad.problems()  # supervised with no command says so
    off = GoldenSwingConfig.from_env({})
    assert not off.enabled and off.mode == "off"


# ── banner fingerprint coalescing ────────────────────────────────


def test_fingerprint_normalises_volatile_bits_only():
    a = banner_fingerprint("gs", "failure", "MT5 connect failed",
                           "pid 12345 at 2026-12-22 23:00:01 code 100000")
    b = banner_fingerprint("gs", "failure", "MT5 connect failed",
                           "pid 999 at 2026-12-22 23:05:44 code 200000")
    assert a == b
    c = banner_fingerprint("gs", "failure", "Symbol XAUUSDm missing", "")
    assert c != a


def test_coalescer_suppresses_repeats_summarises_and_recovers():
    clock, sink = Clock(), Sink()
    coal = BannerCoalescer(sink, window_s=600.0, clock=clock)
    first = coal.ingest("gs-external", "goldenswing_failure",
                        "MT5 connect failed", "terminal wedged")
    assert first["delivered"] and not first["suppressed"]
    for _ in range(4):
        clock.advance(30)
        out = coal.ingest("gs-external", "goldenswing_failure",
                          "MT5 connect failed", "terminal wedged")
        assert out["suppressed"] and not out["delivered"]
    assert len(sink.records) == 1  # no unfiltered repeat banners
    # A distinct failure still delivers immediately.
    other = coal.ingest("gs-external", "goldenswing_failure",
                        "Symbol missing", "XAUUSDm")
    assert other["delivered"]
    # Window lapses: one summary with count + first/last.
    clock.advance(600)
    summaries = coal.flush()
    assert len(summaries) == 1
    summary = sink.records[-1]
    assert summary["meta"]["coalesced"] is True
    assert summary["meta"]["count"] == 5
    assert "Repeated 5 times" in summary["body"]
    # Recovery notice, once; then identical failure is fresh again.
    rec = coal.recover("gs-external", "goldenswing_failure",
                       "MT5 connect failed", "terminal wedged")
    assert rec["recovered"] and sink.kinds()[-1] == "goldenswing_recovery"
    assert not coal.recover(
        fingerprint=first["fingerprint"])["recovered"]
    again = coal.ingest("gs-external", "goldenswing_failure",
                        "MT5 connect failed", "terminal wedged")
    assert again["delivered"] and again["count"] == 1


def test_notifier_sink_adapter_routes_through_publish():
    calls = []

    class FakeNotifier:
        def publish(self, kind, title, body, critical=False):
            calls.append((kind, title, body, critical))
            return {"delivered": True}

    sink = notifier_sink(FakeNotifier())
    coal = BannerCoalescer(sink, window_s=60.0, clock=Clock())
    coal.ingest("gs", "goldenswing_failure", "Down", "boom")
    coal.ingest("gs", "goldenswing_failure", "Down", "boom")
    assert calls == [("goldenswing_failure", "Down", "boom", True)]


# ── supervised own-process: restart, backoff, circuit, override ──


def test_supervised_crash_loop_backoff_circuit_and_owner_force():
    clock, sink, spawner = Clock(), Sink(), Spawner()
    sup = GoldenSwingSupervisor(gs_config(), spawn_fn=spawner,
                                clock=clock, banner_sink=sink)
    out = sup.start()
    assert out["started"] and out["state"] == "running"
    assert out["owned"] and out["healthy"]
    assert out["symbol_resolved"] == "XAUUSDm"
    assert spawner.argv_seen == [["goldenswing", "run"]]

    # Crash 1: banner delivered once, restart scheduled with backoff.
    spawner.procs[0].crash(1)
    status = sup.tick()
    assert status["state"] == "backoff"
    assert status["process"]["next_restart_at"] == clock.t + 1.0
    assert sink.kinds() == ["goldenswing_failure"]
    assert not sup.start()["started"]  # backoff not bypassed plainly
    clock.advance(0.5)
    assert sup.tick()["state"] == "backoff"  # not yet due
    clock.advance(0.5)
    status = sup.tick()
    assert status["state"] == "running" and status["restarts"] == 1
    assert sink.kinds()[-1] == "goldenswing_recovery"

    # Crash 2 inside the window: circuit opens, distinct banner.
    spawner.procs[1].crash(1)
    status = sup.tick()
    assert status["state"] == "circuit_open" and status["circuit_open"]
    assert sink.kinds()[-1] == "goldenswing_circuit_open"
    # Plain start refuses while the circuit is open...
    assert not sup.start()["started"]
    # ...but owner force is unlimited and recorded.
    for _ in range(3):
        out = sup.start(force=True, by="owner")
        assert out["started"] and out["state"] == "running"
        spawner.procs[-1].crash(1)
        sup.tick()
        sup.reset_circuit(by="owner")
    assert len(sup.status()["owner_overrides"]) >= 3
    stopped = sup.stop(by="owner")
    assert stopped["stopped"]


def test_supervised_identical_exit_banners_coalesce():
    clock, sink, spawner = Clock(), Sink(), Spawner()
    cfg = gs_config(max_failures=0, backoff_base_s=0.0)  # never opens
    sup = GoldenSwingSupervisor(cfg, spawn_fn=spawner, clock=clock,
                                banner_sink=sink)
    sup.start()
    for _ in range(4):
        spawner.procs[-1].crash(7)
        sup.tick()          # exit -> banner (coalesced) + backoff
        clock.advance(1)
        sup.tick()          # restart -> recovery clears fingerprint
    failures = [r for r in sink.records
                if r["kind"] == "goldenswing_failure"]
    # Each crash after a recovery is a fresh first occurrence, and
    # no crash ever produced more than one banner.
    assert len(failures) == 4
    assert sup.status()["restarts"] == 4


def test_stable_run_resets_failure_count():
    clock, spawner, events = Clock(), Spawner(), []
    proc = SupervisedProcess(
        ["gs"], label="gs", spawn_fn=spawner, clock=clock,
        policy=SupervisionPolicy(max_failures=2, backoff_base_s=1.0,
                                 stable_after_s=120.0),
        on_event=events.append)
    proc.start()
    spawner.procs[0].crash(1)
    proc.tick()
    assert proc.status()["failures_in_window"] == 1
    clock.advance(1)
    proc.tick()  # restart
    clock.advance(300)  # long healthy run
    spawner.procs[1].crash(1)
    status = proc.tick()
    assert status["state"] == "backoff"  # not circuit: count reset
    assert status["failures_in_window"] == 1


def test_supervised_real_child_is_registered_own_process(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    sup = GoldenSwingSupervisor(
        gs_config(command=(sys.executable, "-c",
                           "import time; time.sleep(30)")),
        registry=registry, banner_sink=Sink())
    out = sup.start()
    assert out["started"] and out["process"]["pid"]
    row = registry.resolve(out["process"]["proc_id"])
    assert row and row["label"] == "goldenswing"
    assert row["state"] == "running"
    stopped = sup.stop(by="owner")
    assert stopped["stopped"]
    assert registry.resolve(out["process"]["proc_id"]) is None or \
        registry.get(out["process"]["proc_id"])["state"] == "killed"


# ── external fallback + off: fence preserved, banners coalesced ──


def test_external_mode_owns_nothing_but_coalesces_banners():
    clock, sink = Clock(), Sink()

    def forbidden_spawn(argv):  # pragma: no cover - must not run
        raise AssertionError("external mode must never spawn")

    sup = GoldenSwingSupervisor(
        gs_config(mode="external", command=()),
        spawn_fn=forbidden_spawn, clock=clock, banner_sink=sink)
    out = sup.start()
    assert out["started"] and out["state"] == "external"
    assert out["owned"] is False and out["healthy"] is None
    for _ in range(3):
        result = sup.ingest_banner("MT5 hello hung",
                                   "attach blocked 150s")
    assert result["suppressed"] and result["count"] == 3
    assert len(sink.records) == 1
    clock.advance(601)
    sup.tick()  # window lapsed: one coalesced summary
    assert len(sink.records) == 2
    assert sink.records[-1]["meta"]["count"] == 3
    rec = sup.report_recovery("MT5 hello hung", "attach blocked 150s")
    assert rec["recovered"]
    stopped = sup.stop()
    assert stopped["stopped"] and stopped["owned"] is False


def test_external_process_stays_outside_kill_fence(tmp_path):
    registry = OwnProcessRegistry(tmp_path / "own.json")
    with pytest.raises(OwnProcessRefusal):
        registry.kill("424242", actor="test")


def test_off_and_disabled_refuse_but_owner_force_launches():
    spawner, sink = Spawner(), Sink()
    sup = GoldenSwingSupervisor(
        gs_config(enabled=False, mode="off"),
        spawn_fn=spawner, clock=Clock(), banner_sink=sink)
    assert not sup.start()["started"]
    assert spawner.procs == []
    out = sup.start(force=True, by="owner")
    assert out["started"] and out["state"] == "running"
    assert sup.status()["owner_overrides"]


# ── connector + runtime wiring ────────────────────────────────────


def test_connector_status_carries_goldenswing_model():
    sink = Sink()
    bridge = MT5BridgeConnector(goldenswing_config=gs_config(
        mode="external", command=()), banner_sink=sink)
    status = bridge.status()
    gs = status["goldenswing"]
    assert gs["server"] == "Exness-MT5Trial10"
    assert gs["symbol_requested"] == "XAUUSD"
    assert gs["symbol_resolved"] == "XAUUSDm"
    bridge.ingest_goldenswing_banner("Down", "boom")
    out = bridge.ingest_goldenswing_banner("Down", "boom")
    assert out["suppressed"] and len(sink.records) == 1


def test_partner_runtime_wiring_pins():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1]
            / "nomorals/agents/partner/runtime.py").read_text()
    assert "canonical_scheduler=getattr(" in text
    assert '"_scheduler", None' in text
    assert "goldenswing_supervisor" in text
    assert "GoldenSwingConfig.from_env()" in text
