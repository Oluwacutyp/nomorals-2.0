"""Command lanes: no command starvation (wave-3).

Deterministic commands never queue behind group/brain/mission
backlog, owner commands ride a reserved lane, brain-needing
commands get a fair department, per-conversation/resource order
holds, and profile sizing changes width only — never the command
surface or depth.  Isolated: no network, no credentials, no real
traffic; slow work is simulated with sleeps on separate pools.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.agents.partner.command_lanes import (
    BRAIN,
    DETERMINISTIC,
    CommandLaneDispatcher,
    _saturation_proof,
    classify_command_lane,
    command_lane_sizing,
)
from nomorals.core.lanes import BACKGROUND, PriorityLaneExecutor
from nomorals.core.profile import EnvironmentProfile, LiveSignals
from nomorals.core.runtune import build_tune


def _tune(kind: str):
    profile = EnvironmentProfile(
        kind=kind, min_vcpus=1, target_vcpus=2, max_vcpus=4,
        cpu=4 if kind in ("termux", "mobile", "embedded") else 32,
        memory_mb=4096 if kind in ("termux", "mobile", "embedded")
        else 65536,
        detail=f"{kind} test profile")
    from nomorals.core.config import Settings
    settings = Settings()
    return build_tune(settings, profile=profile,
                      live=LiveSignals(pressure="none"),
                      environ={}), settings


# ── sizing: profile-aware width, never reduced capability ──────────

@pytest.mark.parametrize("kind", ["embedded", "termux", "mobile",
                                  "vps", "pc", "workstation"])
def test_sizing_every_profile_keeps_owner_reserve(kind):
    tune, settings = _tune(kind)
    sizing = command_lane_sizing(tune, settings=settings, env={})
    assert sizing.profile_kind == kind
    assert sizing.fast_workers >= 2
    assert sizing.fast_reserve >= 1, "owner reserve floor"
    assert sizing.brain_workers >= 2
    assert sizing.brain_reserve >= 1
    assert sizing.aging_s > 0, "aging/fairness on every profile"


def test_sizing_scales_up_on_workstation_vs_termux():
    small = command_lane_sizing(_tune("termux")[0], env={})
    large = command_lane_sizing(_tune("workstation")[0], env={})
    assert large.fast_workers > small.fast_workers
    assert large.brain_workers > small.brain_workers
    assert large.fast_reserve >= small.fast_reserve >= 1


def test_sizing_env_override_always_wins():
    tune, settings = _tune("termux")
    sizing = command_lane_sizing(
        tune, settings=settings,
        env={"NM_COMMAND_FAST_WORKERS": "9",
             "NM_COMMAND_BRAIN_WORKERS": "7",
             "NM_COMMAND_OWNER_RESERVE": "3"})
    assert (sizing.fast_workers, sizing.brain_workers) == (9, 7)
    assert sizing.fast_reserve == 3
    assert 1 <= sizing.brain_reserve <= 3  # capped at pool quarter


def test_sizing_envelope_consumed_defensively():
    # No envelope fields at all: falls back to tune fields.
    tune, _ = _tune("pc")
    assert command_lane_sizing(tune, env={}).fast_workers >= 2
    # Envelope as dict / callable / object shapes all consumed.
    for holder in ({"command_fast_workers": 11},
                   SimpleNamespace(command_fast_workers=11)):
        fake = SimpleNamespace(
            profile=SimpleNamespace(kind="pc"), threads=16,
            max_parallel_chats=4, memory_pressure="moderate",
            sizing_envelope=(lambda h=holder: h))
        assert command_lane_sizing(fake, env={}).fast_workers >= 11
    # A broken envelope never breaks sizing.
    fake = SimpleNamespace(
        profile=SimpleNamespace(kind="termux"), threads=4,
        max_parallel_chats=2, memory_pressure="aggressive",
        sizing_envelope=lambda: (_ for _ in ()).throw(RuntimeError()))
    assert command_lane_sizing(fake, env={}).fast_reserve >= 1


def test_live_pressure_shrinks_brain_never_fast_or_reserve():
    base = SimpleNamespace(
        profile=SimpleNamespace(kind="workstation"), threads=32,
        max_parallel_chats=4, memory_pressure="relaxed")
    pressured = SimpleNamespace(
        profile=SimpleNamespace(kind="workstation"), threads=32,
        max_parallel_chats=4, memory_pressure="aggressive",
        live_signals={"cpu_load": 0.99})
    a = command_lane_sizing(base, env={})
    b = command_lane_sizing(pressured, env={})
    assert b.fast_workers == a.fast_workers
    assert b.fast_reserve == a.fast_reserve >= 1
    assert b.brain_workers < a.brain_workers
    assert b.brain_workers >= 2, "brain department never designed away"


# ── classification: derived, same surface on every profile ─────────

def test_classification_derived_from_brain_gate():
    # Brain-admin kinds are deterministic by construction.
    assert classify_command_lane("model") == DETERMINISTIC
    assert classify_command_lane("doctor") == DETERMINISTIC
    # Rule-4 / live-session kinds need the brain.
    assert classify_command_lane("wisdom") == BRAIN
    assert classify_command_lane("videocall") == BRAIN
    # Unknown kinds fail closed to the brain department, still run.
    assert classify_command_lane("no-such-kind-xyz") == BRAIN
    assert classify_command_lane("") == BRAIN


# ── latency under saturation, small + large profile ────────────────

@pytest.mark.parametrize("kind", ["termux", "workstation"])
def test_saturation_latency(kind):
    result = _saturation_proof(kind)
    lat = result["latency_ms"]
    assert lat["deterministic"] < 100, result
    assert lat["owner_deterministic"] < 100, result
    assert lat["owner_brain"] < 100, result
    # Brain command is fair-laned: bounded wait behind its own
    # department's slow commands, never behind group/mission pools.
    assert lat["brain"] < 5000, result
    assert result["baseline_queued_s"] >= 0.3


def test_deterministic_never_waits_behind_saturated_backlog():
    backlog = PriorityLaneExecutor(workers=4, interactive_reserve=0)
    release = threading.Event()
    for _ in range(16):
        backlog.submit(lambda: release.wait(5), priority=BACKGROUND)
    try:
        with CommandLaneDispatcher(
                command_lane_sizing(_tune("termux")[0], env={})) as d:
            start = time.monotonic()
            assert d.run(lambda: "ok", lane=DETERMINISTIC,
                         chat_key="g1", timeout=5) == "ok"
            assert time.monotonic() - start < 0.1
    finally:
        release.set()
        backlog.shutdown(wait=False)


# ── ordering / parallelism / fairness ──────────────────────────────

def test_same_conversation_fifo_different_conversations_parallel():
    with CommandLaneDispatcher(
            command_lane_sizing(_tune("pc")[0], env={})) as d:
        order: list[int] = []
        lock = threading.Lock()

        def rec(n: int) -> None:
            time.sleep(0.01)
            with lock:
                order.append(n)

        futs = [d.submit(rec, i, lane=DETERMINISTIC, chat_key="same")
                for i in range(10)]
        [f.result(timeout=10) for f in futs]
        assert order == list(range(10))

        start = time.monotonic()
        futs = [d.submit(time.sleep, 0.2, lane=DETERMINISTIC,
                         chat_key=f"chat-{i}") for i in range(6)]
        [f.result(timeout=10) for f in futs]
        assert time.monotonic() - start < 0.6, "parallel across chats"


def test_resource_key_serialises_state_conflicts_only():
    with CommandLaneDispatcher(
            command_lane_sizing(_tune("pc")[0], env={})) as d:
        running = 0
        peak_same = 0
        lock = threading.Lock()

        def work() -> None:
            nonlocal running, peak_same
            with lock:
                running += 1
                peak_same = max(peak_same, running)
            time.sleep(0.05)
            with lock:
                running -= 1

        futs = [d.submit(work, lane=BRAIN, resource="memory-db")
                for _ in range(4)]
        [f.result(timeout=10) for f in futs]
        assert peak_same == 1, "same resource never overlaps"


def test_brain_commands_not_starved_by_deterministic_flood():
    with CommandLaneDispatcher(
            command_lane_sizing(_tune("termux")[0], env={})) as d:
        for i in range(20):
            d.submit(lambda: time.sleep(0.05), lane=DETERMINISTIC,
                     chat_key=f"flood-{i}")
        start = time.monotonic()
        assert d.run(lambda: "brain-ok", lane=BRAIN,
                     chat_key="brain-1", timeout=10) == "brain-ok"
        assert time.monotonic() - start < 1.0


def test_owner_unbounded_and_jumps_queue():
    with CommandLaneDispatcher(
            command_lane_sizing(_tune("termux")[0], env={})) as d:
        for i in range(30):
            d.submit(lambda: time.sleep(0.2), lane=DETERMINISTIC,
                     chat_key=f"q-{i}")
        start = time.monotonic()
        for i in range(5):  # owner lane has no artificial cap
            assert d.run(lambda: i, lane=DETERMINISTIC, owner=True,
                         chat_key=f"owner-{i}", timeout=5) == i
        assert time.monotonic() - start < 0.5


def test_failure_isolation():
    with CommandLaneDispatcher(
            command_lane_sizing(_tune("pc")[0], env={})) as d:
        bad = d.submit(lambda: 1 / 0, lane=DETERMINISTIC,
                       chat_key="bad")
        good = d.submit(lambda: "fine", lane=DETERMINISTIC,
                        chat_key="good")
        with pytest.raises(ZeroDivisionError):
            bad.result(timeout=5)
        assert good.result(timeout=5) == "fine"


# ── CLI surface ────────────────────────────────────────────────────

def test_cli_lane_classification():
    from nomorals.cmdline.dispatch import cli_command_lane
    # Settings-only commands never boot the brain: deterministic.
    assert cli_command_lane("config") == DETERMINISTIC
    assert cli_command_lane("doctor") == DETERMINISTIC
    assert cli_command_lane("no-such-command-xyz") == BRAIN


def test_cli_dispatch_many_parallel_and_ordered_results():
    from nomorals.cmdline.dispatch import dispatch_many
    start = time.monotonic()
    results = dispatch_many(["config", "config", "config"])
    elapsed = time.monotonic() - start
    assert len(results) == 3
    assert all(r.strip() for r in results)
    # Same command serialises by resource key but still completes;
    # output capture is per-thread (no interleaving corruption).
    assert results[0] == results[1] == results[2]
    assert elapsed < 30


def test_runtime_intake_routes_commands_to_lanes():
    """PartnerRuntime._submit_command_lane: group deterministic and
    owner commands are taken by the lanes (never the group actor
    queue); non-commands and stale replays are not."""
    from nomorals.agents.partner.runtime import PartnerRuntime

    runtime = object.__new__(PartnerRuntime)
    runtime.context = SimpleNamespace(tools=None, extras={})
    runtime.settings = SimpleNamespace()
    runtime._command_lanes = None
    processed: list[str] = []
    runtime._process = lambda msg: processed.append(msg.text)
    runtime._track_inflight = lambda fut: fut.result(timeout=10)
    runtime._is_owner_sender = lambda msg: bool(msg.meta.get("owner"))

    def msg(text, **meta):
        return SimpleNamespace(
            text=text, meta=meta,
            chat=SimpleNamespace(key="telegram:-100", kind="group"))

    # /model is brain-admin => deterministic fast lane, even in a group.
    runtime._parsed_command = lambda m: (
        SimpleNamespace(kind="model") if m.text.startswith("/model")
        else SimpleNamespace(kind="wisdom")
        if m.text.startswith("/wisdom") else None)
    try:
        assert runtime._submit_command_lane(msg("/model status"))
        assert runtime._submit_command_lane(
            msg("/wisdom ask x", owner=True))
        assert not runtime._submit_command_lane(msg("plain chat"))
        assert not runtime._submit_command_lane(
            msg("/model status", stale_replay=True))
        assert processed == ["/model status", "/wisdom ask x"]
        stats = runtime._command_lanes.stats()
        assert stats["submitted"]["deterministic"] == 1
        assert stats["submitted"]["brain"] == 1
        assert stats["submitted"]["owner"] == 1
    finally:
        if runtime._command_lanes is not None:
            runtime._command_lanes.shutdown(wait=False)


def test_env_command_fast_lane_width_wins():
    tune, settings = _tune("termux")
    sizing = command_lane_sizing(
        tune, settings=settings,
        env={"NM_COMMAND_FAST_LANE_WIDTH": "5"})
    # Width 5 deterministic slots + owner reserve on top.
    assert sizing.fast_workers == 5 + sizing.fast_reserve
    assert sizing.fast_reserve >= 1


def test_nm_profile_runtime_beside_per_person(capsys):
    import argparse

    from nomorals.cmdline.commands.profile import _cmd_profile
    from nomorals.core.config import Settings

    args = argparse.Namespace(profile_action="runtime",
                              profile_rest=[], json=False, chat="")
    rc = _cmd_profile(args, SimpleNamespace(settings=Settings()))
    out = capsys.readouterr().out
    assert rc == 0
    assert "command lanes:" in out
    assert "command_fast_lane_width" in out  # sizing envelope shown
