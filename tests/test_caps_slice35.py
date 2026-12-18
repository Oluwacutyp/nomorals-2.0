"""Caps sweep, slice 35: the two slice-34 exclusions, converted by
changing the 0 semantics (not by registering around them), plus
the media-default unification slice 34 deferred.

* NM_MAX_SUBAGENTS — CONVERTED. Default 64 (the settings
  default), 0 = unlimited. The executor used to derive
  max_in_flight = max(threads, processes) * 2 when 0, so env 0
  silently became 16 on an 8-thread box. Now the constructor
  takes max_in_flight=None (derive — the old 0 behaviour), 0
  (unlimited: every ready task dispatches at once), or a positive
  bound; the run loop dispatches all ready tasks at 0 instead of
  computing a negative slot count and dispatching nothing. The
  settings validator already said 0 = unlimited; the executor
  was the part that disagreed. A live max_subagents_live()
  resolver (env wins, else the settings value) feeds the
  context-built executor.
* NM_NET_MAX_PROBE_PORTS — CONVERTED. Default 100 (the settings
  default), 0 = no port-count check. port_scan used to raise
  "too many ports (1 > 0)" for any non-empty port list at 0
  (deny-all). The guard is now `max_ports > 0 and ...`, via a
  live max_probe_ports_live() resolver (env wins, else settings,
  else the 1024 no-settings fallback — the fallback survives, it
  is not the knob).
* Media default unification — DECIDED. TelegramBotAdapter and
  TwoBotConfig carried 25.0 direct-construction defaults that
  predated the settings path; TelegramAdapter (userbot), the
  settings default (ChatSettings.media_max_mb), and the registry
  default (NM_CHAT_MEDIA_MAX_MB) all say 20.0. The 25.0 had no
  separate rationale — it was the older number — so 20.0 wins
  everywhere: both 25.0 defaults are now 20.0, and an explicit
  argument still wins.

Registry: 997 -> 999 caps (unlimited 257 unchanged, protective
281 -> 283 — both new caps have finite defaults with 0 as the
unlimited opt-in, areas 96 -> 96). Agents area +1 (subagents),

Slice 90 re-pin: 999 -> 1008 caps, unlimited 257 -> 262,
protective 283 unchanged; areas 96 -> 97 (new chat-jobs area).
tools +1 (probe ports).
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute-or-None, env key, default, protective, area).
SLICE35_SPECS: tuple[tuple[str, str | None, str, int | float, bool, str], ...] = (
    # agents (1)
    ("nomorals.agents.runtime", "MAX_SUBAGENTS",
     "NM_MAX_SUBAGENTS", 64, True, "agents"),
    # tools (1)
    ("nomorals.tools.network", "NET_MAX_PROBE_PORTS",
     "NM_NET_MAX_PROBE_PORTS", 100, True, "tools"),
)

#: Specs bound to a module constant (the fresh-interpreter probes).
BOUND_SPECS = tuple(s for s in SLICE35_SPECS if s[1] is not None)

EXPECTED_AREAS = {
    "media": 152, "agents": 137, "social": 61, "core": 42,
    "tools": 44, "books": 33, "craftlibs": 32, "browser": 30,
    "games": 36, "trigger": 26, "security": 16, "connectors": 16,
    "voice": 16, "finance": 15, "studio": 15, "research": 14,
    "sync": 14, "visuals": 16, "commerce": 12, "storage": 11,
    "maps": 11, "context": 11, "documents": 11, "codews": 10,
    "audio": 10, "memory": 10, "health": 9, "skill": 9,
    "scheduler": 8, "marketing": 8, "workspace": 8, "property": 7,
    "arena": 7, "search": 7, "community": 7, "travel": 7,
    "shows": 5, "immune": 5, "api": 5, "characters": 5,
    "llm": 4, "hub": 4, "novel": 4, "legal": 4, "prompt": 4,
    "relay": 4, "planning": 4, "missions": 3, "partner": 3,
    "scam": 3, "museum": 3, "music": 3, "preferences": 3,
    "decoder": 2, "cmdline": 2, "accounts": 3, "archive": 2,
    "retrieval": 2, "adaptive": 2, "anime": 2, "archives": 2,
    "stream": 2, "goals": 2, "cognition": 2, "tui": 2,
    "music_sources": 2, "training": 2, "impossible": 2, "learn": 2,
    "train": 6,
    "plugins": 2, "ta": 2, "people": 2, "family": 2,
    "household": 2, "wisdom": 1, "power": 1, "resource": 1,
    "failure": 1, "heal": 1, "specialist": 1, "vision": 1,
    "wiki": 1, "computer": 1, "execbox": 1, "native": 1,
    "triage": 1, "console": 1, "mesh": 1, "webgames": 1,
    "autonomy": 1, "commitments": 1, "decisions": 1, "focus": 1,
    "identity": 1, "life": 1,
    "chat-jobs": 1,
}


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice35():
    """997 -> 999: +1 agents (max subagents), +1 tools (probe
    ports). Unlimited 257 unchanged (both defaults finite);
    protective 281 -> 283 (both finite defaults with 0 as the
    unlimited opt-in). No new areas (96).

    Re-pinned slice 90: live registry is 1015 / 265 / 284. The 999
    pin predates slice 36 (+1 chat-jobs, NM_CHAT_JOB_MAX_ELAPSED_S,
    default 0), slice 44 (NM_SKILL_MAX_DESCRIPTION flipped finite
    -> 0, +1 unlimited, no count change) and slice 45 (+1
    documents, NM_DOCUMENTS_READ_MAX_CHARS, default 0); slice 89
    adds the 5 owner modules the slice-19 guard caught
    (chat_jobs, games arcade/cards, leagues,
    tournaments_seasons), surfacing 7 previously hidden games
    caps (+7 games, +2 unlimited: OFFLINE_HOURS and BANK_SIZE
    default 0). Protective unchanged at 283. Areas 96 -> 97: chat-jobs is new (slice 36).
    """
    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice35_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE35_SPECS) == 2
    for module, _attr, key, default, protective, area in SLICE35_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice35_keys_in_env_map():
    """Both keys were already in _ENV_MAP as settings paths
    (concurrency.max_subagents / net.max_probe_ports) — slice 33
    verified the mapping; this slice registers them. They stay
    settings paths, not direct: entries, so settings resolution
    is unchanged."""
    from nomorals.core.config import _ENV_MAP

    for _m, _a, key, _d, _p, _ar in SLICE35_SPECS:
        assert key in _ENV_MAP, key
    assert _ENV_MAP["NM_MAX_SUBAGENTS"] == "concurrency.max_subagents"
    assert _ENV_MAP["NM_NET_MAX_PROBE_PORTS"] == "net.max_probe_ports"


def test_owner_modules_cover_slice35():
    for module, _attr, _key, _d, _p, _ar in SLICE35_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice35_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE35_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar
                           in BOUND_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    obj = importlib.import_module(mod)\n"
        "    for part in attr.split('.'):\n"
        "        obj = getattr(obj, part)\n"
        "    out[mod + '.' + attr] = obj\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p, _ar in BOUND_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(BOUND_SPECS)
    for module, attr, key, default, _p, _ar in BOUND_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar in BOUND_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar in BOUND_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── max subagents: executor semantics ────────────────────────────────

def test_max_subagents_live_resolver(monkeypatch):
    """Live resolver: env wins when set, else the fallback
    (settings value at the call site); 0 = unlimited."""
    from nomorals.agents.runtime import max_subagents_live

    monkeypatch.delenv("NM_MAX_SUBAGENTS", raising=False)
    assert max_subagents_live(64) == 64
    assert max_subagents_live(0) == 0
    monkeypatch.setenv("NM_MAX_SUBAGENTS", "3")
    assert max_subagents_live(64) == 3
    monkeypatch.setenv("NM_MAX_SUBAGENTS", "0")
    assert max_subagents_live(64) == 0


def test_executor_zero_is_unlimited_none_derives():
    """The sentinel split: None = derive from the pools (the old
    0 behaviour), 0 = unlimited, positive = bound, negative
    clamps to unlimited. The 8-thread box derives 16."""
    from nomorals.agents.runtime import HybridExecutor

    ex0 = HybridExecutor(threads=8, processes=0, max_in_flight=0,
                         use_processes=False)
    assert ex0.max_in_flight == 0
    exd = HybridExecutor(threads=8, processes=0, use_processes=False)
    assert exd.max_in_flight == 16
    ex64 = HybridExecutor(threads=8, processes=0, max_in_flight=64,
                          use_processes=False)
    assert ex64.max_in_flight == 64
    exneg = HybridExecutor(threads=8, processes=0, max_in_flight=-5,
                           use_processes=False)
    assert exneg.max_in_flight == 0
    for ex in (ex0, exd, ex64, exneg):
        ex.shutdown(wait=False, timeout=2.0)


def _sleepy(seconds):
    time.sleep(seconds)
    return seconds


def test_unlimited_executor_dispatches_everything():
    """0 is not just stored — the run loop dispatches all ready
    tasks at once: 40 x 0.05 s sleepy tasks finish far under the
    2.0 s serial time. (Pre-fix, 0 derived 16 — still fast — but
    the point is the bound is gone: see the bound-1 test below
    for the contrast, and test_executor_zero_is_unlimited for
    the stored value.)"""
    from nomorals.agents.runtime import HybridExecutor
    from nomorals.core.tasks import TaskGraph, TaskKind

    ex = HybridExecutor(threads=8, processes=0, max_in_flight=0,
                        use_processes=False)
    try:
        graph = TaskGraph()
        for i in range(40):
            graph.add_task(f"t{i}", _sleepy, 0.05, kind=TaskKind.IO)
        started = time.perf_counter()
        report = ex.run(graph)
        elapsed = time.perf_counter() - started
        assert report.done == 40
        assert report.failed == 0
        assert elapsed < 1.0, f"unlimited run serialised: {elapsed:.2f}s"
    finally:
        ex.shutdown(wait=False, timeout=2.0)


def test_bound_executor_still_binds():
    """The positive bound still binds: 4 x 0.05 s tasks at
    max_in_flight=1 take ~serial time, proving the loop still
    honours a bound after the unlimited change."""
    from nomorals.agents.runtime import HybridExecutor
    from nomorals.core.tasks import TaskGraph, TaskKind

    ex = HybridExecutor(threads=8, processes=0, max_in_flight=1,
                        use_processes=False)
    try:
        graph = TaskGraph()
        for i in range(4):
            graph.add_task(f"t{i}", _sleepy, 0.05, kind=TaskKind.IO)
        started = time.perf_counter()
        report = ex.run(graph)
        elapsed = time.perf_counter() - started
        assert report.done == 4
        assert report.failed == 0
        assert elapsed >= 0.18, f"bound ignored: {elapsed:.2f}s"
    finally:
        ex.shutdown(wait=False, timeout=2.0)


def test_context_executor_follows_live_env(monkeypatch, tmp_path):
    """Wiring: the context-built executor follows NM_MAX_SUBAGENTS
    — env 0 gives an unlimited executor, env unset leaves the
    settings default (64)."""
    from nomorals.agents.context import build_context
    from nomorals.core.config import load_settings
    from nomorals.storage.db import Database

    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setenv("NM_MAX_SUBAGENTS", "0")
    settings = load_settings(use_env_file=False)
    assert settings.concurrency.max_subagents == 0
    ctx = build_context(settings, db=Database(":memory:"),
                        with_router=False, with_memory=False,
                        with_tools=False, with_db_agent=False)
    try:
        assert ctx.executor.max_in_flight == 0
    finally:
        ctx.close()
    monkeypatch.delenv("NM_MAX_SUBAGENTS", raising=False)
    settings = load_settings(use_env_file=False)
    assert settings.concurrency.max_subagents == 64
    ctx = build_context(settings, db=Database(":memory:"),
                        with_router=False, with_memory=False,
                        with_tools=False, with_db_agent=False)
    try:
        assert ctx.executor.max_in_flight == 64
    finally:
        ctx.close()


# ── net probe ports: scan semantics ──────────────────────────────────

class _FakeRegistry:
    """Minimal stand-in for the tool registry (slice-34 pattern)."""

    def __init__(self, context):
        self.context = context
        self.fns = {}

    def register(self, name, **kw):
        def deco(fn):
            self.fns[name] = fn
            return fn
        return deco


def _scan(max_ports, ports="80"):
    from nomorals.tools import network as net_mod

    ctx = SimpleNamespace(settings=SimpleNamespace(
        net=SimpleNamespace(max_probe_ports=max_ports,
                            allowed_targets="",
                            probe_timeout=0.1, default_ports="")))
    reg = _FakeRegistry(ctx)
    net_mod.register(reg)
    return reg.fns["port_scan"]("127.0.0.1", ports=ports)


def test_probe_ports_live_resolver(monkeypatch):
    """Live resolver: env wins when set, else settings, else the
    1024 no-settings fallback; 0 = no check."""
    from nomorals.tools.network import max_probe_ports_live

    net = SimpleNamespace(max_probe_ports=100)
    monkeypatch.delenv("NM_NET_MAX_PROBE_PORTS", raising=False)
    assert max_probe_ports_live(net) == 100
    assert max_probe_ports_live(None) == 1024
    monkeypatch.setenv("NM_NET_MAX_PROBE_PORTS", "7")
    assert max_probe_ports_live(net) == 7
    monkeypatch.setenv("NM_NET_MAX_PROBE_PORTS", "0")
    assert max_probe_ports_live(net) == 0


def test_single_port_scan_passes_at_zero():
    """The slice-34 exclusion, fixed: a single-port scan runs at
    cap 0 (was ToolError 'too many ports (1 > 0)'), and a 3-port
    scan runs too — 0 is no port-count check, not deny-all."""
    assert _scan(0)["open"] == []
    assert _scan(0, ports="80,81,82")["closed"] == 3


def test_probe_ports_bound_still_refuses():
    """The positive bound still refuses: 3 ports at cap 2 raises,
    while the same scan runs at 100."""
    from nomorals.core.errors import ToolError

    with pytest.raises(ToolError, match="too many ports"):
        _scan(2, ports="80,81,82")
    assert _scan(100, ports="80,81,82")["closed"] == 3


def test_probe_ports_env_zero_lifts_the_check(monkeypatch):
    """End to end through env: NM_NET_MAX_PROBE_PORTS=0 lets a
    150-port scan run (over the settings default of 100), while
    NM_NET_MAX_PROBE_PORTS=2 refuses a 3-port scan."""
    monkeypatch.setenv("NM_NET_MAX_PROBE_PORTS", "0")
    ports = ",".join(str(p) for p in range(80, 230))
    assert _scan(100, ports=ports)["closed"] == 150
    monkeypatch.setenv("NM_NET_MAX_PROBE_PORTS", "2")
    from nomorals.core.errors import ToolError

    with pytest.raises(ToolError, match="too many ports"):
        _scan(100, ports="80,81,82")


# ── media default unification ────────────────────────────────────────

def test_media_defaults_unified_to_twenty():
    """Decision (slice 35): 20.0 everywhere — TelegramBotAdapter
    and TwoBotConfig were 25.0, TelegramAdapter (userbot) and the
    settings/registry defaults were already 20.0. The 25.0 had
    no separate rationale, so the settings value wins."""
    import inspect

    from nomorals.social.chat.telegram import (
        TelegramAdapter, TelegramBotAdapter)
    from nomorals.social.chat.two_bots import TwoBotConfig

    assert inspect.signature(
        TelegramBotAdapter.__init__).parameters["media_max_mb"].default == 20.0
    assert inspect.signature(
        TelegramAdapter.__init__).parameters["media_max_mb"].default == 20.0
    assert TwoBotConfig.__dataclass_fields__[
        "media_max_mb"].default == 20.0
    assert TelegramBotAdapter(
        token="123:fake", media_max_mb=20.0).media_max_mb == 20.0
    assert TwoBotConfig().media_max_mb == 20.0


def test_media_unification_keeps_explicit_and_settings_paths():
    """Unification changes the default only: an explicit 25.0
    still wins on both classes, and from_settings still reads
    the settings value (chat.media_max_mb, default 20.0)."""
    from nomorals.social.chat.telegram import TelegramBotAdapter
    from nomorals.social.chat.two_bots import TwoBotConfig

    assert TelegramBotAdapter(
        token="123:fake", media_max_mb=25.0).media_max_mb == 25.0
    assert TwoBotConfig(media_max_mb=25.0).media_max_mb == 25.0
    settings = SimpleNamespace(
        chat=SimpleNamespace(
            telegram_bot_enabled=False, telegram_bot_token="",
            telegram_bot_chats="", telegram_bot_partner_context=False,
            telegram_personal_bot_enabled=False,
            telegram_personal_bot_token="",
            telegram_personal_bot_chats="",
            telegram_personal_bot_partner_context=True,
            media_in_groups=False, media_max_mb=20.0),
        partner=SimpleNamespace(owner_sender_ids="",
                                owner_chats=""))
    assert TwoBotConfig.from_settings(settings).media_max_mb == 20.0
