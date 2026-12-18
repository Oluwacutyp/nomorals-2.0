"""Caps sweep, slice 34: the five config-only cap-shaped keys left
over from slice 33, plus the two behaviours slice 30 left untested
(autoscale tick, parity streaming variant).

Config-only keys (slice 33: no proven enforcement/default/0
contract yet — each probed live at its enforcement point here):

* NM_DELEGATION_MAX_WORKERS — CONVERTED. Default 0 = unlimited
  (one thread per submitted run; _UnboundedExecutor). The manager
  froze the knob at construction from boot-time settings, so the
  slice-33 parties freeze fix is applied here too: a live
  delegation_max_workers() resolver (explicit arg wins, live env
  next, settings-file value when env is unset) feeds __init__.
* NM_NEWS_CATCHUP_MAX — CONVERTED. Default 10, 0 = deliver every
  held story (slice 27 already made take() honour 0). catchup_max()
  now re-reads the env knob at call time when set, so it takes
  effect without a restart; when unset the settings value (config
  file or the registered default) applies.
* NM_CHAT_MEDIA_MAX_MB — CONVERTED. Default 20.0 MiB (the settings
  default), 0 = no cap (media_download_allowed() is
  truthiness-guarded). A live media_max_mb_live() resolver feeds
  the four gate call sites; when env is unset the adapter's
  configured value applies. Slice 35 unified the 25.0
  direct-construction defaults on TelegramBotAdapter / TwoBotConfig
  to 20.0, so every path now agrees on the settings default.
* NM_MAX_SUBAGENTS — EXCLUDED in slice 34, CONVERTED in slice 35.
  0 used to mean 'derive' (max_in_flight = max(threads, processes)
  * 2, silently 16 on an 8-thread box). Slice 35 changed the
  executor: None = derive, 0 = unlimited, positive = bound; the
  settings validator already said 0 = unlimited.
* NM_NET_MAX_PROBE_PORTS — EXCLUDED in slice 34, CONVERTED in
  slice 35. 0 used to mean deny-all ("too many ports (1 > 0)").
  Slice 35 made 0 = no port-count check; the settings default
  (100) vs the no-settings fallback (1024) both survive, the
  fallback only applying with no settings object at all.

Registry: 994 -> 997 caps (unlimited 256 -> 257, protective
279 -> 281, areas 96 -> 96). Agents area +2 (delegation, news),

Slice 90 re-pin: 999 -> 1008 caps, unlimited 257 -> 262,
protective 283 unchanged; areas 96 -> 97 (new chat-jobs area).
social +1 (chat media).

Autoscale tick (workspace/workspace.py:autoscale_tick): slice 30
tested only the step resolvers. The tick itself is tested here
with a white-box harness (IDLE vcpus, _busy_ema / queue depth
driven directly): disabled, interval gate, hot scale-up, step-0
whole-jump vs default step, idle scale-down, step-0 shrink to
min, deadband, envelope edges, aggressive memory posture.

Parity streaming (storage/parity.py:check_document_parity_streaming):
slice 30 tested only the non-streaming path. The streaming twin
is tested here with a fake paged cursor: agreement with the
non-streaming comparator (counts, checksums, divergent ids),
paging across boundaries, max_reported 0 lists all, limit=0
routes to streaming (never truncated), out-of-order stores raise,
empty stores.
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
SLICE34_SPECS: tuple[tuple[str, str | None, str, int | float, bool, str], ...] = (
    # agents (2)
    ("nomorals.agents.delegation_manager", "DELEGATION_MAX_WORKERS",
     "NM_DELEGATION_MAX_WORKERS", 0, False, "agents"),
    ("nomorals.agents.news", "NEWS_CATCHUP_MAX",
     "NM_NEWS_CATCHUP_MAX", 10, True, "agents"),
    # social (1)
    ("nomorals.social.chat.telegram", "CHAT_MEDIA_MAX_MB",
     "NM_CHAT_MEDIA_MAX_MB", 20.0, True, "social"),
)

#: Specs bound to a module constant (the fresh-interpreter probes).
BOUND_SPECS = tuple(s for s in SLICE34_SPECS if s[1] is not None)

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

def test_registry_totals_after_slice34():
    """994 -> 997: +2 agents (delegation workers, news catch-up),
    +1 social (chat media MB). Unlimited 256 -> 257 (delegation
    workers default 0); protective 279 -> 281 (news catch-up 10,
    chat media 20.0 — finite defaults with 0 as the unlimited
    opt-in). No new areas (96).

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


def test_slice34_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE34_SPECS) == 3
    for module, _attr, key, default, protective, area in SLICE34_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice34_keys_in_env_map():
    """All three keys were already in _ENV_MAP as settings paths
    (delegation.max_workers / news.catchup_max / chat.media_max_mb)
    — slice 33 verified the mapping; this slice registers them.
    They stay settings paths, not direct: entries, so settings
    resolution is unchanged."""
    from nomorals.core.config import _ENV_MAP

    for _m, _a, key, _d, _p, _ar in SLICE34_SPECS:
        assert key in _ENV_MAP, key
    assert _ENV_MAP["NM_DELEGATION_MAX_WORKERS"] == "delegation.max_workers"
    assert _ENV_MAP["NM_NEWS_CATCHUP_MAX"] == "news.catchup_max"
    assert _ENV_MAP["NM_CHAT_MEDIA_MAX_MB"] == "chat.media_max_mb"


def test_owner_modules_cover_slice34():
    for module, _attr, _key, _d, _p, _ar in SLICE34_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice34_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE34_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1) if default else "7")
        want = default + 1 if default else 7
        assert cap_value(key, default) == want, key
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


# ── delegation workers ───────────────────────────────────────────────

def _delegation_manager(settings_workers=0, **kw):
    from nomorals.agents.delegation import DelegationStore
    from nomorals.agents.delegation_manager import DelegationManager
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(settings=SimpleNamespace(
        delegation=SimpleNamespace(max_workers=settings_workers)))
    manager = DelegationManager(
        DelegationStore(db), db=db, context=ctx,
        run_agent=lambda *a: {"ok": True},
        notifier=lambda *a, **k: {}, **kw)
    return manager, db


def test_delegation_max_workers_resolver(monkeypatch):
    """Live resolver: env wins when set, else the settings value
    (config file), else 0 = unlimited."""
    from nomorals.agents.delegation_manager import delegation_max_workers

    ctx = SimpleNamespace(settings=SimpleNamespace(
        delegation=SimpleNamespace(max_workers=5)))
    monkeypatch.delenv("NM_DELEGATION_MAX_WORKERS", raising=False)
    assert delegation_max_workers(ctx) == 5
    assert delegation_max_workers(None) == 0
    monkeypatch.setenv("NM_DELEGATION_MAX_WORKERS", "2")
    assert delegation_max_workers(ctx) == 2
    monkeypatch.setenv("NM_DELEGATION_MAX_WORKERS", "0")
    assert delegation_max_workers(ctx) == 0


def test_delegation_manager_executor_follows_live_cap(monkeypatch):
    """The manager's executor follows the live knob at
    construction: default 0 -> the unbounded executor; env 2 ->
    a bounded pool of 2; an explicit argument still wins over
    env; a settings-file value applies when env is unset."""
    import concurrent.futures

    from nomorals.agents.delegation_manager import _UnboundedExecutor

    monkeypatch.delenv("NM_DELEGATION_MAX_WORKERS", raising=False)
    m, _db = _delegation_manager(settings_workers=0)
    try:
        assert m.max_workers == 0
        assert isinstance(m._executor, _UnboundedExecutor)
    finally:
        m._executor.shutdown(wait=False)
    monkeypatch.setenv("NM_DELEGATION_MAX_WORKERS", "2")
    m, _db = _delegation_manager(settings_workers=0)
    try:
        assert m.max_workers == 2
        assert isinstance(m._executor, concurrent.futures.ThreadPoolExecutor)
    finally:
        m._executor.shutdown(wait=False)
    m, _db = _delegation_manager(settings_workers=0, max_workers=4)
    try:
        assert m.max_workers == 4  # explicit wins over env 2
    finally:
        m._executor.shutdown(wait=False)
    monkeypatch.delenv("NM_DELEGATION_MAX_WORKERS", raising=False)
    m, _db = _delegation_manager(settings_workers=5)
    try:
        assert m.max_workers == 5  # settings file value, env unset
        assert isinstance(m._executor, concurrent.futures.ThreadPoolExecutor)
    finally:
        m._executor.shutdown(wait=False)


# ── news catch-up ────────────────────────────────────────────────────

def _news_agent(catchup_max=10):
    from nomorals.agents.news import NewsAgent

    agent = object.__new__(NewsAgent)
    agent.settings = SimpleNamespace(
        news=SimpleNamespace(catchup_max=catchup_max))
    agent._pending = []
    agent.db = None
    return agent


def _pending_rows(n):
    return [{"id": f"s{i}", "delivery_state": "undelivered",
             "published": float(i), "interest": 0.9,
             "title": f"t{i}", "url": f"u{i}"} for i in range(n)]


def test_news_catchup_max_resolver(monkeypatch):
    """Live resolver: env wins when set, else the settings value
    (config file or the 10 default); 0 is honoured as unlimited."""
    monkeypatch.delenv("NM_NEWS_CATCHUP_MAX", raising=False)
    assert _news_agent(10).catchup_max() == 10
    assert _news_agent(5).catchup_max() == 5
    monkeypatch.setenv("NM_NEWS_CATCHUP_MAX", "2")
    assert _news_agent(10).catchup_max() == 2
    monkeypatch.setenv("NM_NEWS_CATCHUP_MAX", "0")
    assert _news_agent(10).catchup_max() == 0


def test_news_pick_catchup_binds_and_zero_unlimits(monkeypatch):
    """Catch-up bound, end to end: at cap 2 a 5-story pile shows
    2 and names 3 held; at 0 the same pile shows all 5. The knob
    resolves at call time, so the env change between the two halves
    takes effect without a reimport (the slice-33 parties pattern).
    With env unset the settings value binds instead."""
    agent = _news_agent(10)
    agent._pending = _pending_rows(5)
    monkeypatch.setenv("NM_NEWS_CATCHUP_MAX", "2")
    out = agent.pick_catchup()
    assert len(out["shown"]) == 2
    assert out["not_shown"] == 3
    monkeypatch.setenv("NM_NEWS_CATCHUP_MAX", "0")
    out = agent.pick_catchup()
    assert len(out["shown"]) == 5
    assert out["not_shown"] == 0
    monkeypatch.delenv("NM_NEWS_CATCHUP_MAX", raising=False)
    agent.settings.news.catchup_max = 3
    out = agent.pick_catchup()
    assert len(out["shown"]) == 3
    assert out["not_shown"] == 2


# ── chat media MB ────────────────────────────────────────────────────

def test_chat_media_max_mb_resolver(monkeypatch):
    """Live resolver: env wins when set, else the adapter's
    configured value (20.0 default); 0 = no cap."""
    from nomorals.social.chat.telegram import media_max_mb_live

    monkeypatch.delenv("NM_CHAT_MEDIA_MAX_MB", raising=False)
    assert media_max_mb_live() == 20.0
    assert media_max_mb_live(25.0) == 25.0
    monkeypatch.setenv("NM_CHAT_MEDIA_MAX_MB", "5")
    assert media_max_mb_live(25.0) == 5.0
    monkeypatch.setenv("NM_CHAT_MEDIA_MAX_MB", "0")
    assert media_max_mb_live(25.0) == 0.0
    monkeypatch.setenv("NM_CHAT_MEDIA_MAX_MB", "abc")
    assert media_max_mb_live(25.0) == 20.0  # unparsable -> default


def test_media_download_gate_zero_means_no_cap():
    """The gate itself: 21 MiB is refused at cap 20, admitted at
    19; a 500 MiB file is admitted at cap 0 (no cap). Groups still
    need the opt-in regardless of size."""
    from nomorals.social.chat.telegram import media_download_allowed

    mb = 1024 * 1024
    assert media_download_allowed("photo", 21 * mb, False, 20.0) is False
    assert media_download_allowed("photo", 19 * mb, False, 20.0) is True
    assert media_download_allowed("photo", 500 * mb, False, 0.0) is True
    assert media_download_allowed("photo", 1 * mb, False, 0.0) is True
    assert media_download_allowed("photo", 1 * mb, True, 0.0) is True
    assert media_download_allowed("group", 1 * mb, False, 0.0) is False


def test_bot_adapter_media_gate_uses_live_env(monkeypatch, tmp_path):
    """A real gate call site (_inbound_media, TelegramBotAdapter):
    the adapter is built with a 25 MiB cap and the API is stubbed
    to report a 21 MiB photo with no downloadable path, so the
    gate — not the network — decides. Env 5 refuses it, env 0
    admits it, env unset leaves the adapter's 25 MiB cap in
    charge. No download is attempted in any leg."""
    from nomorals.social.chat.base import ChatKind
    from nomorals.social.chat.telegram import TelegramBotAdapter

    adapter = TelegramBotAdapter(token="123:fake", media_in_groups=True,
                                 media_max_mb=25.0,
                                 media_dir=str(tmp_path))
    adapter._api = lambda method, **kw: {
        "file_size": 21 * 1024 * 1024, "file_path": ""}
    msg = {"photo": [{"file_id": "abc123", "file_size": 21 * 1024 * 1024}]}
    monkeypatch.delenv("NM_CHAT_MEDIA_MAX_MB", raising=False)
    got = adapter._inbound_media(msg, ChatKind.DM)
    assert len(got) == 1 and got[0].path == ""  # under adapter cap
    monkeypatch.setenv("NM_CHAT_MEDIA_MAX_MB", "5")
    assert adapter._inbound_media(msg, ChatKind.DM) == []
    monkeypatch.setenv("NM_CHAT_MEDIA_MAX_MB", "0")
    got = adapter._inbound_media(msg, ChatKind.DM)
    assert len(got) == 1
    monkeypatch.delenv("NM_CHAT_MEDIA_MAX_MB", raising=False)
    adapter.media_max_mb = 10.0
    assert adapter._inbound_media(msg, ChatKind.DM) == []


# ── former exclusions, converted in slice 35 ─────────────────────
# The slice-34 exclusion evidence is now historical: slice 35
# changed the 0 semantics (executor: None = derive, 0 = unlimited;
# port scan: 0 = no port-count check) and registered both keys.
# The full conversion tests live in tests/test_caps_slice35.py;
# these two keep the slice-34 file truthful about the new
# behaviour at the exact points the old tests pinned.

def test_slice34_exclusions_converted_in_slice35():
    """Both former exclusions are registered caps now."""
    keys = {s.env_key for s in registered_caps()}
    assert "NM_MAX_SUBAGENTS" in keys
    assert "NM_NET_MAX_PROBE_PORTS" in keys


def test_max_subagents_zero_is_unlimited_not_derived():
    """0 is unlimited now, not a derive instruction: an 8-thread
    executor with max_in_flight=0 ends up at 0 (unlimited), while
    an unset bound still derives 16."""
    from nomorals.agents.runtime import HybridExecutor

    ex = HybridExecutor(threads=8, processes=0, max_in_flight=0)
    assert ex.max_in_flight == 0
    exd = HybridExecutor(threads=8, processes=0)
    assert exd.max_in_flight == 16
    ex64 = HybridExecutor(threads=8, processes=0, max_in_flight=64)
    assert ex64.max_in_flight == 64


def test_net_probe_ports_zero_no_longer_denies_scans():
    """0 is no port-count check now, not deny-all: a single-port
    scan runs at max_ports=0, and the >100 refusal still holds."""
    from nomorals.tools import network as net_mod

    class _FakeRegistry:
        def __init__(self, context):
            self.context = context
            self.fns = {}

        def register(self, name, **kw):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    def _scan(max_ports, ports="80"):
        ctx = SimpleNamespace(settings=SimpleNamespace(
            net=SimpleNamespace(max_probe_ports=max_ports,
                                allowed_targets="",
                                probe_timeout=0.1, default_ports="")))
        reg = _FakeRegistry(ctx)
        net_mod.register(reg)
        return reg.fns["port_scan"]("127.0.0.1", ports=ports)

    from nomorals.core.errors import ToolError

    assert _scan(0)["open"] == []
    assert _scan(100)["open"] == []
    with pytest.raises(ToolError, match="too many ports"):
        _scan(2, ports="80,81,82")


# ── autoscale tick (slice 30 tested only the resolvers) ─────────────

def _ws(vcpus=2, min_vcpus=1, max_vcpus=4, interval=5.0,
        autoscale=True, memory_pressure=""):
    """A Workspace whose cores are IDLE (no threads started) with
    the scale clock already expired, so one tick() decides now."""
    from nomorals.workspace.vcpu import VcpuStatus
    from nomorals.workspace.workspace import Workspace

    ws = Workspace(context=None, vcpus=vcpus, min_vcpus=min_vcpus,
                   max_vcpus=max_vcpus, autoscale=autoscale,
                   autoscale_interval=interval, auto_start=False,
                   memory_pressure=memory_pressure)
    for v in ws.vcpus():
        # IDLE so the fleet counts them, then paused: spawned vcpus
        # auto-start their worker threads, and a live thread wakes
        # every 0.5 s and executes whatever sits in _queue — direct
        # appends would be consumed mid-test (non-deterministic
        # pressure, vcpus driven to 'error'). Paused cores still
        # count as alive for the fleet averages, never steal, and
        # never pop, so the harness is deterministic.
        v.status = VcpuStatus.IDLE
        v.pause()
    ws._last_scale = 0.0
    return ws


def _set_busy(ws, frac):
    for v in ws.vcpus():
        v._busy_ema = frac


def _fill_queues(ws, depth=4):
    """Saturate every core's queue (pressure 1.0) without starting
    any worker thread — the items sit unprocessed."""
    for v in ws.vcpus():
        v.max_queue = depth
        # Distinct sentinels, not one shared None: steal_from()
        # dedups by id(entry[2]), so a shared payload would make
        # one steal wipe the whole queue.
        v._queue.extend([(-1, i, object()) for i in range(depth)])


def test_autoscale_tick_disabled_returns_empty():
    ws = _ws(autoscale=False)
    try:
        _set_busy(ws, 0.95)
        ws._hot_since = time.time() - 10
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 2
    finally:
        ws.shutdown()


def test_autoscale_tick_interval_gate():
    """Hot fleet, but the last scale was a moment ago: the tick
    waits out the interval instead of scaling twice."""
    ws = _ws()
    try:
        _set_busy(ws, 0.95)
        ws._hot_since = time.time() - 10
        ws._last_scale = time.time()
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 2
    finally:
        ws.shutdown()


def test_autoscale_tick_scales_up_on_hot():
    """Hot fleet (busy 0.95 > up 0.7 by more than the 10%
    deadband) with the hot timer already armed: one core joins,
    and the decision is logged in the scale history."""
    ws = _ws()
    try:
        _set_busy(ws, 0.95)
        ws._hot_since = time.time() - 10
        action = ws.autoscale_tick()
        assert "scaled up +1" in action, action
        assert len(ws.vcpus()) == 3
        assert ws.scale_history(), "scale decision should be logged"
    finally:
        ws.shutdown()


def test_autoscale_tick_first_hot_sample_only_arms(monkeypatch):
    """The first hot tick arms the timer and scales nothing; the
    second, after the interval, scales. (Same shape as the
    existing sweep test, but driven by _busy_ema, not real load.)"""
    ws = _ws()
    try:
        _set_busy(ws, 0.95)
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 2
        ws._last_scale = 0.0
        ws._hot_since = time.time() - 10
        action = ws.autoscale_tick()
        assert "scaled up" in action, action
    finally:
        ws.shutdown()


def test_autoscale_tick_scale_up_step_zero_takes_whole_jump(monkeypatch):
    """Proportional desire is 3 more cores (3 vcpus x hot 2.0);
    the default step of 2 allows only 2, while step 0 (the slice-30
    0 = unlimited) takes the whole jump to 6."""
    for step_env, want in ((None, 5), ("0", 6)):
        ws = _ws(vcpus=3, min_vcpus=1, max_vcpus=8)
        try:
            if step_env is None:
                monkeypatch.delenv("NM_WORKSPACE_SCALE_UP_STEP",
                                   raising=False)
            else:
                monkeypatch.setenv("NM_WORKSPACE_SCALE_UP_STEP", step_env)
            _set_busy(ws, 1.0)
            _fill_queues(ws)
            ws._hot_since = time.time() - 10
            action = ws.autoscale_tick()
            assert f"→ {want}" in action, action
            assert len(ws.vcpus()) == want
        finally:
            ws.shutdown()


def test_autoscale_tick_scales_down_when_idle(monkeypatch):
    """Near-idle fleet (busy 0, pressure 0) idle for over the 45 s
    dwell: one core retires by default; step 0 shrinks straight to
    min_vcpus."""
    for step_env, want in ((None, 2), ("0", 1)):
        ws = _ws(vcpus=3, min_vcpus=1, max_vcpus=4)
        try:
            if step_env is None:
                monkeypatch.delenv("NM_WORKSPACE_SCALE_DOWN_STEP",
                                   raising=False)
            else:
                monkeypatch.setenv("NM_WORKSPACE_SCALE_DOWN_STEP",
                                   step_env)
            _set_busy(ws, 0.0)
            ws._idle_since = time.time() - 60
            action = ws.autoscale_tick()
            assert "scaled down" in action, action
            assert len(ws.vcpus()) == want
        finally:
            ws.shutdown()


def test_autoscale_tick_deadband_no_action():
    """Busy 0.5 sits between the down (0.1) and up (0.7) lines and
    inside the 10% deadband: the tick changes nothing and arms
    neither timer."""
    ws = _ws()
    try:
        _set_busy(ws, 0.5)
        assert ws.autoscale_tick() == ""
        assert ws._hot_since is None
        assert ws._idle_since is None
        assert len(ws.vcpus()) == 2
    finally:
        ws.shutdown()


def test_autoscale_tick_at_envelope_edges():
    """Hot at max_vcpus grows nothing; idle at min_vcpus shrinks
    nothing — the envelope is a hard bound, not a suggestion."""
    ws = _ws(vcpus=4, min_vcpus=1, max_vcpus=4)
    try:
        _set_busy(ws, 0.95)
        ws._hot_since = time.time() - 10
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 4
    finally:
        ws.shutdown()
    ws = _ws(vcpus=1, min_vcpus=1, max_vcpus=4)
    try:
        _set_busy(ws, 0.0)
        ws._idle_since = time.time() - 60
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 1
    finally:
        ws.shutdown()


def test_autoscale_tick_aggressive_posture_needs_more_load():
    """Profile-aware thresholds: an aggressive (low-RAM) posture
    earns a core only at higher load — busy 0.8 scales under the
    default posture but not under aggressive (up line 0.85)."""
    ws = _ws(memory_pressure="aggressive")
    try:
        _set_busy(ws, 0.8)
        ws._hot_since = time.time() - 10
        assert ws.autoscale_tick() == ""
        assert len(ws.vcpus()) == 2
    finally:
        ws.shutdown()
    ws = _ws()
    try:
        _set_busy(ws, 0.8)
        ws._hot_since = time.time() - 10
        action = ws.autoscale_tick()
        assert "scaled up" in action, action
        assert len(ws.vcpus()) == 3
    finally:
        ws.shutdown()


# ── parity streaming (slice 30 tested only the non-streaming path) ─

class _FakePagedStore:
    """An _id-ordered store behind the streaming merge's cursor
    seam: find() honours after_id + limit, one page at a time."""

    def __init__(self, docs, pages=None):
        self.docs = sorted(docs, key=lambda d: d["_id"])
        self.pages = pages
        self.calls = 0

    def find(self, collection, include_expired=False, after_id=None,
             limit=None):
        self.calls += 1
        if self.pages is not None:
            rows = self.pages[self.calls - 1] if self.calls <= len(
                self.pages) else []
            return rows if limit is None else rows[:limit]
        rows = [d for d in self.docs
                if after_id is None or d["_id"] > after_id]
        return rows if limit is None else rows[:limit]


def _parity_docs():
    docs_a = [{"_id": f"a{i}", "v": i} for i in range(1, 8)]
    docs_b = ([{"_id": f"a{i}", "v": i + 100} for i in range(1, 4)]
              + [{"_id": f"a{i}", "v": i} for i in range(4, 8)])
    docs_a = docs_a + [{"_id": "a8", "v": 8}]
    docs_b = [d for d in docs_b if d["_id"] not in ("a6", "a7")]
    return docs_a, docs_b


def test_parity_streaming_agrees_with_nonstreaming():
    """Same verdict, same counts, same checksums, same divergent
    ids as the in-memory comparator — the streaming twin is exact,
    not approximate. (a1..a3 differ, a6/a7 only in a, a8 only in a.)
    """
    from nomorals.storage.parity import (
        check_document_parity, check_document_parity_streaming)

    docs_a, docs_b = _parity_docs()
    plain = check_document_parity(_FakePagedStore(docs_a),
                                  _FakePagedStore(docs_b), "c")
    streamed = check_document_parity_streaming(
        _FakePagedStore(docs_a), _FakePagedStore(docs_b), "c", page=2)
    assert streamed.count_a == plain.count_a == 8
    assert streamed.count_b == plain.count_b == 5
    assert streamed.checksum_a == plain.checksum_a
    assert streamed.checksum_b == plain.checksum_b
    assert streamed.only_in_a == plain.only_in_a == ["a6", "a7", "a8"]
    assert streamed.only_in_b == plain.only_in_b == []
    assert streamed.differing == plain.differing == ["a1", "a2", "a3"]
    assert streamed.ok is False
    assert streamed.truncated is False


def test_parity_streaming_pages_across_boundaries():
    """Seven docs a side, page=2: the merge walks five pages per
    side and still reports exact counts with truncated=False."""
    from nomorals.storage.parity import check_document_parity_streaming

    docs = [{"_id": f"a{i}", "v": i} for i in range(1, 8)]
    store_a = _FakePagedStore(docs)
    store_b = _FakePagedStore(docs)
    report = check_document_parity_streaming(store_a, store_b, "c", page=2)
    assert report.ok is True
    assert (report.count_a, report.count_b) == (7, 7)
    assert report.truncated is False
    assert store_a.calls == 4  # 3 full pages + the empty tail page
    assert store_b.calls == 4


def test_parity_streaming_max_reported_zero_lists_all():
    """max_reported caps the divergent-id lists; 0 lists every
    divergent id (counts stay exact either way)."""
    from nomorals.storage.parity import check_document_parity_streaming

    docs_a, docs_b = _parity_docs()
    capped = check_document_parity_streaming(
        _FakePagedStore(docs_a), _FakePagedStore(docs_b), "c",
        page=2, max_reported=2)
    assert len(capped.differing) == 2
    assert len(capped.only_in_a) == 2
    assert (capped.count_a, capped.count_b) == (8, 5)
    whole = check_document_parity_streaming(
        _FakePagedStore(docs_a), _FakePagedStore(docs_b), "c",
        page=2, max_reported=0)
    assert len(whole.differing) == 3
    assert len(whole.only_in_a) == 3


def test_parity_streaming_limit_zero_routes_to_streaming():
    """limit=0 on the plain entry point means unlimited — it routes
    to the streaming comparator, so a 5-doc collection compares
    exactly with truncated=False; limit=2 on the same data
    truncates instead."""
    from nomorals.storage.parity import check_document_parity

    docs = [{"_id": f"a{i}", "v": i} for i in range(1, 6)]
    whole = check_document_parity(_FakePagedStore(docs),
                                  _FakePagedStore(docs), "c", limit=0)
    assert whole.ok is True
    assert (whole.count_a, whole.count_b) == (5, 5)
    assert whole.truncated is False
    cut = check_document_parity(_FakePagedStore(docs),
                                _FakePagedStore(docs), "c", limit=2)
    assert cut.truncated is True
    assert cut.ok is False


def test_parity_streaming_out_of_order_store_raises():
    """The seam contract is _id-ordered find: a store that breaks
    it fails loudly instead of issuing a false verdict."""
    from nomorals.storage.parity import check_document_parity_streaming

    pages_a = [[{"_id": "a1", "v": 1}, {"_id": "a3", "v": 3}],
               [{"_id": "a2", "v": 2}]]
    pages_b = [[{"_id": "a1", "v": 1}, {"_id": "a2", "v": 2},
                {"_id": "a3", "v": 3}]]
    with pytest.raises(ValueError, match="out of _id order"):
        check_document_parity_streaming(
            _FakePagedStore([], pages=pages_a),
            _FakePagedStore([], pages=pages_b), "c", page=2)


def test_parity_streaming_empty_stores():
    """Two empty collections agree exactly."""
    from nomorals.storage.parity import check_document_parity_streaming

    report = check_document_parity_streaming(
        _FakePagedStore([]), _FakePagedStore([]), "c", page=2)
    assert report.ok is True
    assert (report.count_a, report.count_b) == (0, 0)
    assert report.checksum_a == report.checksum_b
    assert report.truncated is False
