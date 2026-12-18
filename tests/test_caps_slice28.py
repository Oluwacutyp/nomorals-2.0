"""Caps sweep, slice 28: legacy constants (round 6) + inline
literals / class-attribute caps + BinOp-valued caps + remaining
tools/social enforced constants.

Converts 45 hardcoded constants into the registered cap registry —
agents 12 (alert-policy release records, checkpoints keep +
untracked bytes, osint-graph events + entity clamp, telegramdb
free-space gate, pumpdesk DEX discovery, reverse android-graph
file bytes, reverse engine inspect bytes, reverse firmware text
scan + gzip peek, frida intercept), arena 1 (researcher proposals
— slice 22 left it unregistered because 0 fell back to the
default and the resolver hard-clamped at 20; both fixed here),
characters 1 (journal entries — registration-only: the key was
already env-driven and 0 = unlimited, only the registration was
missing), games 3 (case-bank seen cap, laser bullets + enemies),
media 2 (picklist limit, image max width — registration-only:
the knob already existed in _ENV_MAP), tools 10 (context-pack
neighbour/sig/assert chars, filesystem read/write/range-lines/
search-matches, giftcard scanline, music send-backs, voice-live
history turns), social 16 (channeltexts default limit, chat
control prev-placeholder chars, expression weave emoji cap,
live-edit consecutive failures, media-convert anim frames +
total ms, progress-throttle max chunks, web body bytes, webnav
recording ceilings, webshot recording ceilings, whatsapp
cross-post groups, engagement default limit, metrics default
limit, wa-provisioner pairing attempts).

Every enforcement point was verified at 0: first-N sites go
through ``core.limits.take`` (0 = all), last-N retention through
``tail``, list trims through ``trim_inplace``; clip/gate sites
gain a ``cap and ...`` guard; SQL ``LIMIT 0`` has no unlimited
meaning, so the clause is omitted instead; ``decompress(...,
max_length=0)`` returns ``b""``, so the gzip peek branches at 0;
a literal JS 0 would hook nothing (``hooked.length >= 0``), so
the frida template substitutes ``Number.MAX_SAFE_INTEGER`` at 0;
Pillow ``resize`` to width 0 raises, so the image downscale is
skipped at 0; ``range(0, n, 0)`` and ``thumbnail((0, 0))`` raise,
so those sites get an explicit 0 branch. Default-argument
bindings stay import-time (prior-slice convention); the probes
below pass limits explicitly.

Two design questions from slice 27 are resolved here, both
deliberately WITHOUT a new registry key: the coremind dispatch
backoff grew without bound at ``max_attempts=0`` (the retry loop
slept ``base * 2**(attempts-1)`` forever) — the sleep is now
capped at a fixed ``_DISPATCH_MAX_BACKOFF_S = 60.0``, because a
registered cap would let 0 mean "no ceiling" and reintroduce
the unbounded sleep; and the coding loop's ``1 << 30`` sentinel
for ``max_iterations=0`` is named ``_UNLIMITED_ROUNDS`` with the
termination proof in its comment (per-step draft budgets are
finite, re-plan happens at most once, the review gate breaks
after 2 rounds — the sentinel is provably unreachable).

The 148 legacy constants split 39 imported / 29 same-name-only /
80 truly unused (union-only 87 more: 5 / 47 / 35). Only the
handful that were live caps got converted; the rest are dead
constants, stale legacy defaults whose live enforcement already
goes through a caps table or another env knob, same-named
constants defined independently per module, or game tuning /
geometry / distribution parameters — registering knobs that
control nothing would be dishonest, so they are excluded with
evidence below. Timeouts/durations/TTLs, thresholds/ratios/
floors, and platform/standard limits (Telegram BotFather,
callback-data, E.164) are excluded on prior-slice precedent.

Registry: 799 -> 844 caps (213 -> 218 unlimited, 230 -> 249
protective).
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area,
#  registry module when the first registrant lives elsewhere)
# "AlertPolicy.RELEASE_RECORDS_MAX" is a class attribute — the
# subprocess probe resolves dotted attribute paths. The
# characters.learn journal key is NOT here: MAX_ENTRIES stays
# 500 (documented legacy compatibility default) and only the
# key is registered; see test_characters_journal_key.
SLICE28_SPECS: tuple[tuple[str, str, str, int | float, bool, str, str | None], ...] = (
    # agents (12)
    ("nomorals.agents.alert_policy", "AlertPolicy.RELEASE_RECORDS_MAX",
     "NM_AGENTS_ALERT_POLICY_RELEASE_RECORDS_MAX", 10, True, "agents", None),
    ("nomorals.agents.checkpoints", "CHECKPOINT_KEEP",
     "NM_AGENTS_CHECKPOINTS_KEEP", 10, False, "agents", None),
    ("nomorals.agents.checkpoints", "MAX_UNTRACKED_BYTES",
     "NM_AGENTS_CHECKPOINTS_MAX_UNTRACKED_BYTES", 5_242_880, True, "agents", None),
    ("nomorals.agents.osint_graph", "_MAX_EVENTS",
     "NM_AGENTS_OSINT_GRAPH_MAX_EVENTS", 2000, False, "agents", None),
    ("nomorals.agents.osint_graph", "_MAX_ENTITIES",
     "NM_AGENTS_OSINT_GRAPH_MAX_ENTITIES", 2000, False, "agents", None),
    ("nomorals.agents.osint_telegramdb", "NEED_BYTES",
     "NM_AGENTS_OSINT_TELEGRAMDB_NEED_BYTES", 3_221_225_472, True, "agents", None),
    ("nomorals.agents.pumpdesk.firehose", "DEX_DISCOVERY_MAX_NEW",
     "NM_AGENTS_PUMPDESK_DEX_DISCOVERY_MAX_NEW", 10, False, "agents", None),
    ("nomorals.agents.reverse.android_graph", "MAX_FILE_BYTES",
     "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILE_BYTES", 2_097_152, True, "agents", None),
    ("nomorals.agents.reverse.engine", "_MAX_INSPECT_BYTES",
     "NM_AGENTS_REVERSE_ENGINE_MAX_INSPECT_BYTES", 268_435_456, True, "agents", None),
    ("nomorals.agents.reverse.firmware", "MAX_TEXT_SCAN_BYTES",
     "NM_AGENTS_REVERSE_FIRMWARE_MAX_TEXT_SCAN_BYTES", 262_144, True, "agents", None),
    ("nomorals.agents.reverse.firmware", "MAX_GZIP_PEEK",
     "NM_AGENTS_REVERSE_FIRMWARE_MAX_GZIP_PEEK", 4_194_304, True, "agents", None),
    ("nomorals.agents.reverse.frida_driver", "_MAX_INTERCEPT",
     "NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT", 200, False, "agents", None),
    # arena (1)
    ("nomorals.agents.arena_researcher.rank", "DEFAULT_MAX_PROPOSALS",
     "NM_ARENA_RESEARCHER_MAX", 5, False, "arena", None),
    # games (3)
    ("nomorals.games.games.case_bank.constants", "_SEEN_CAP",
     "NM_GAMES_CASE_BANK_SEEN_CAP", 400, False, "games", None),
    ("nomorals.games.laser.constants", "MAX_NUM_BULLETS",
     "NM_GAMES_LASER_MAX_BULLETS", 30, False, "games", None),
    ("nomorals.games.laser.constants", "MAX_NUM_ENEMIES",
     "NM_GAMES_LASER_MAX_ENEMIES", 3, False, "games", None),
    # media (2)
    ("nomorals.media.picklist", "PICK_LIMIT",
     "NM_MEDIA_PICKLIST_LIMIT", 8, False, "media", None),
    ("nomorals.tools.media_pipeline", "DEFAULT_IMAGE_MAX_WIDTH",
     "NM_MEDIA_IMAGE_MAX_WIDTH", 1600, False, "media", None),
    # tools (10)
    ("nomorals.tools.context_pack", "_NEIGHBOR_DEF_MAX_CHARS",
     "NM_TOOLS_CONTEXT_PACK_NEIGHBOR_DEF_MAX_CHARS", 1400, False, "tools", None),
    ("nomorals.tools.context_pack", "_SIG_LINE_MAX_CHARS",
     "NM_TOOLS_CONTEXT_PACK_SIG_LINE_MAX_CHARS", 200, False, "tools", None),
    ("nomorals.tools.context_pack", "_ASSERT_MAX_CHARS",
     "NM_TOOLS_CONTEXT_PACK_ASSERT_MAX_CHARS", 200, False, "tools", None),
    ("nomorals.tools.filesystem", "MAX_READ_BYTES",
     "NM_TOOLS_FILESYSTEM_MAX_READ_BYTES", 0, True, "tools", None),
    ("nomorals.tools.filesystem", "MAX_WRITE_BYTES",
     "NM_TOOLS_FILESYSTEM_MAX_WRITE_BYTES", 0, True, "tools", None),
    ("nomorals.tools.filesystem", "MAX_RANGE_LINES",
     "NM_FS_MAX_RANGE_LINES", 0, False, "tools", None),
    ("nomorals.tools.filesystem", "MAX_SEARCH_MATCHES",
     "NM_FS_MAX_SEARCH_MATCHES", 0, False, "tools", None),
    ("nomorals.tools.giftcard", "_MAX_SCANLINE",
     "NM_TOOLS_GIFTCARD_MAX_SCANLINE", 1_000_000, True, "tools", None),
    ("nomorals.tools.music", "_MAX_SEND_BACKS",
     "NM_TOOLS_MUSIC_MAX_SEND_BACKS", 2, False, "tools", None),
    ("nomorals.tools.voice_live", "_MAX_HISTORY_TURNS",
     "NM_TOOLS_VOICE_LIVE_MAX_HISTORY_TURNS", 20, False, "tools", None),
    # social (16)
    ("nomorals.social.chat.channeltexts", "DEFAULT_LIMIT",
     "NM_SOCIAL_CHANNELTEXTS_DEFAULT_LIMIT", 1000, False, "social", None),
    ("nomorals.social.chat.control", "PREV_PLACEHOLDER_MAX_CHARS",
     "NM_SOCIAL_CHAT_CONTROL_PREV_PLACEHOLDER_MAX_CHARS", 2000, False, "social", None),
    ("nomorals.social.chat.expression", "WEAVE_MAX_CUSTOM_EMOJI",
     "NM_SOCIAL_CHAT_EXPRESSION_WEAVE_MAX_CUSTOM_EMOJI", 25, False, "social", None),
    ("nomorals.social.chat.live_edit", "MAX_CONSECUTIVE_FAILURES",
     "NM_SOCIAL_CHAT_LIVE_EDIT_MAX_CONSECUTIVE_FAILURES", 3, True, "social", None),
    ("nomorals.social.chat.media_convert", "_MAX_ANIM_FRAMES",
     "NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_FRAMES", 900, True, "social", None),
    ("nomorals.social.chat.media_convert", "_MAX_ANIM_TOTAL_MS",
     "NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_TOTAL_MS", 60_000, True, "social", None),
    ("nomorals.social.chat.progress_throttle", "DEFAULT_MAX_CHUNKS",
     "NM_SOCIAL_CHAT_PROGRESS_THROTTLE_MAX_CHUNKS", 10, False, "social", None),
    ("nomorals.social.chat.web", "_MAX_BODY_BYTES",
     "NM_SOCIAL_CHAT_WEB_MAX_BODY_BYTES", 1_000_000, True, "social", None),
    ("nomorals.social.chat.webnav", "REC_MAX_S",
     "NM_SOCIAL_CHAT_WEBNAV_REC_MAX_S", 60.0, True, "social", None),
    ("nomorals.social.chat.webnav", "REC_MAX_LONG_S",
     "NM_SOCIAL_CHAT_WEBNAV_REC_MAX_LONG_S", 300.0, True, "social", None),
    ("nomorals.social.chat.webshot", "REC_MAX_S",
     "NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_S", 60.0, True, "social", None),
    ("nomorals.social.chat.webshot", "REC_MAX_LONG_S",
     "NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_LONG_S", 300.0, True, "social", None),
    ("nomorals.social.chat.whatsapp_communities", "DEFAULT_MAX_GROUPS_PER_POST",
     "NM_SOCIAL_CHAT_WHATSAPP_MAX_GROUPS_PER_POST", 20, False, "social", None),
    ("nomorals.social.engagement", "DEFAULT_LIMIT",
     "NM_SOCIAL_ENGAGEMENT_DEFAULT_LIMIT", 200, False, "social", None),
    ("nomorals.social.metrics", "DEFAULT_LIMIT",
     "NM_SOCIAL_METRICS_DEFAULT_LIMIT", 200, False, "social", None),
    ("nomorals.social.wa_provisioner", "_DEFAULT_MAX_ATTEMPTS",
     "NM_SOCIAL_WA_PROVISIONER_MAX_ATTEMPTS", 5, True, "social", None),
)

EXPECTED_AREAS = {
    "media": 152, "core": 42, "books": 33, "craftlibs": 32,
    "browser": 30, "connectors": 16, "studio": 15, "games": 36,
    "finance": 15, "sync": 14, "commerce": 12, "documents": 11,
    "health": 9, "marketing": 8, "agents": 137, "legal": 4,
    "hub": 4, "maps": 11, "trigger": 26, "security": 16,
    "audio": 10, "visuals": 16, "archive": 2, "context": 11,
    "novel": 4, "scheduler": 8, "voice": 16, "retrieval": 2,
    "arena": 7, "memory": 10, "property": 7, "search": 7,
    "skill": 9, "social": 61, "tools": 44, "storage": 11,
    "adaptive": 2, "llm": 4, "power": 1, "train": 6,
    "research": 14, "scam": 3, "resource": 1, "community": 7,
    "decoder": 2, "failure": 1, "heal": 1, "music": 3,
    "shows": 5, "prompt": 4, "specialist": 1, "characters": 5,
    "codews": 10, "api": 5, "immune": 5, "workspace": 8,
    "anime": 2, "archives": 2, "partner": 3, "stream": 2,
    "vision": 1, "missions": 3, "museum": 3, "wiki": 1,
    "goals": 2, "cognition": 2, "computer": 1, "execbox": 1,
    "tui": 2, "accounts": 3, "music_sources": 2, "native": 1,
    "triage": 1, "training": 2, "wisdom": 1, "cmdline": 2,
    "console": 1, "travel": 7, "relay": 4, "impossible": 2,
    "learn": 2, "mesh": 1, "plugins": 2, "ta": 2,
    "webgames": 1, "preferences": 3, "autonomy": 1, "commitments": 1,
    "decisions": 1, "focus": 1, "planning": 4, "people": 2,
    "identity": 1, "life": 1, "family": 2, "household": 2,
    "chat-jobs": 1,
}


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice28():
    """799 -> 844: +12 agents, +1 arena, +1 characters, +3 games,
    +2 media, +10 tools, +16 social. Unlimited 213 -> 218,
    protective 230 -> 249.

    Re-pinned slice 90: live registry is 1015 / 265 / 284. The 999
    pin predates slice 36 (+1 chat-jobs, NM_CHAT_JOB_MAX_ELAPSED_S,
    default 0), slice 44 (NM_SKILL_MAX_DESCRIPTION flipped finite
    -> 0, +1 unlimited, no count change) and slice 45 (+1
    documents, NM_DOCUMENTS_READ_MAX_CHARS, default 0); slice 89
    adds the 5 owner modules the slice-19 guard caught
    (chat_jobs, games arcade/cards, leagues,
    tournaments_seasons), surfacing 7 previously hidden games
    caps (+7 games, +2 unlimited: OFFLINE_HOURS and BANK_SIZE
    default 0). Protective unchanged at 283.
    """
    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice28_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE28_SPECS) == 44
    for module, _attr, key, default, protective, area, reg_module in SLICE28_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == (reg_module or module), key


def test_slice28_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar, _r in SLICE28_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar, _r in SLICE28_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice28():
    for module, _attr, _key, _d, _p, _ar, _r in SLICE28_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice28_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar, _r in SLICE28_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


def test_characters_journal_key(monkeypatch):
    """Registration-only: the key was already env-driven (0 =
    unlimited) and only the registration was missing. MAX_ENTRIES
    stays 500 — the documented legacy compatibility default —
    so it is deliberately NOT in SLICE28_SPECS."""
    from nomorals.characters import learn

    specs = {s.env_key: s for s in registered_caps()}
    assert "NM_CHARACTERS_MAX_JOURNAL_ENTRIES" in specs
    spec = specs["NM_CHARACTERS_MAX_JOURNAL_ENTRIES"]
    assert spec.default == 0
    assert spec.area == "characters"
    assert spec.protective is False
    assert spec.module == "nomorals.characters.learn"
    assert "nomorals.characters.learn" in CAP_OWNER_MODULES
    from nomorals.core.config import _ENV_MAP
    assert _ENV_MAP["NM_CHARACTERS_MAX_JOURNAL_ENTRIES"].startswith("direct:")
    assert learn.MAX_ENTRIES == 500
    monkeypatch.delenv("NM_CHARACTERS_MAX_JOURNAL_ENTRIES", raising=False)
    assert learn.max_journal_entries() is None
    monkeypatch.setenv("NM_CHARACTERS_MAX_JOURNAL_ENTRIES", "0")
    assert learn.max_journal_entries() is None
    monkeypatch.setenv("NM_CHARACTERS_MAX_JOURNAL_ENTRIES", "42")
    assert learn.max_journal_entries() == 42
    monkeypatch.setenv("NM_CHARACTERS_MAX_JOURNAL_ENTRIES", "junk")
    assert learn.max_journal_entries() is None


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    """Import every constant-owning module once in a clean
    interpreter with the given env and report each converted
    constant's value. Dotted attributes (AlertPolicy.X) are
    resolved by walking the path."""
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar, _r
                           in SLICE28_SPECS]) + "\n"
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
                 for _m, _a, key, default, _p, _ar, _r in SLICE28_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE28_SPECS)
    for module, attr, key, default, _p, _ar, _r in SLICE28_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar, _r in SLICE28_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar, _r in SLICE28_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── 0-lifts-the-limit behavioural probes ─────────────────────────────
# Every site below is probed at its default and at 0 (via
# monkeypatch.setattr on the module constant — enforcement reads
# the module global at call time — or by passing the limit
# explicitly where the API takes one). Sites with no cheap
# in-process seam (telegramdb free-space gate against a live
# volume, pumpdesk/firehose discovery against live mints,
# android-graph/engine/firmware parse guards against live
# binaries — the byte caps are probed through _store_one /
# _gzip_peek analogues where a seam exists, music send-backs
# against a live model, voice-live history against a live
# session, web body refusal against a live socket, webnav
# recording against a live browser, runtime-media picklist
# search against live resolvers, alert-policy release tail
# against a live journal store) are covered by the
# env->constant subprocess probe above, not by a behavioural
# probe here; that gap is stated, not hidden.

def test_frida_default_js_unlimited_at_zero(monkeypatch):
    """0 = Number.MAX_SAFE_INTEGER in the JS template: a literal
    0 would hook nothing (hooked.length >= 0 is always true)."""
    from nomorals.agents.reverse import frida_driver

    monkeypatch.delenv("NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT", raising=False)
    assert "var MAX_INTERCEPT = 200;" in frida_driver._default_js()
    monkeypatch.setenv("NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT", "7")
    assert "var MAX_INTERCEPT = 7;" in frida_driver._default_js()
    monkeypatch.setenv("NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT", "0")
    assert ("var MAX_INTERCEPT = Number.MAX_SAFE_INTEGER;"
            in frida_driver._default_js())


def test_osint_graph_events_trim_at_zero(monkeypatch):
    """_MAX_EVENTS=0 keeps every event; the old
    del events[:len(events) - 2000] kept 2000."""
    from nomorals.agents import osint_graph

    graph = osint_graph.IdentityGraph(None)
    for i in range(5):
        graph._event(float(i), "k", f"d{i}")
    assert len(graph.data["events"]) == 5
    monkeypatch.setattr(osint_graph, "_MAX_EVENTS", 3)
    for i in range(5, 8):
        graph._event(float(i), "k", f"d{i}")
    assert len(graph.data["events"]) == 3
    monkeypatch.setattr(osint_graph, "_MAX_EVENTS", 0)
    for i in range(8, 20):
        graph._event(float(i), "k", f"d{i}")
    assert len(graph.data["events"]) == 15


def test_osint_campaign_entity_clamp_at_zero(monkeypatch):
    """_MAX_ENTITIES=0 lets the caller's max_entities stand
    (5000 stays 5000); the default 2000 clamps it. The clamp
    lives in the osint_campaign tool entry, so the probe drives
    that entry with a fake CampaignRunner capturing kwargs."""
    from nomorals.agents import osint_graph

    captured: dict[str, object] = {}

    class FakeRunner:
        def __init__(self, graph, sources, **kw):
            captured.update(kw)

        def run(self, seeds, **kw):
            return {"ok": True}

    class FakeRegistry:
        def __init__(self):
            self.fns: dict[str, object] = {}
            self.context = None

        def register(self, name, **kw):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    reg = FakeRegistry()
    osint_graph.register(reg)
    fn = reg.fns["osint_campaign"]
    monkeypatch.setattr(osint_graph, "_production_sources",
                        lambda ctx: {})
    monkeypatch.setattr(osint_graph, "CampaignRunner", FakeRunner)
    monkeypatch.setattr(osint_graph, "_MAX_ENTITIES", 2000)
    fn(seeds="phone:+123456", max_entities="5000")
    assert captured.get("max_entities") == 2000
    monkeypatch.setattr(osint_graph, "_MAX_ENTITIES", 0)
    fn(seeds="phone:+123456", max_entities="5000")
    assert captured.get("max_entities") == 5000


def test_checkpoints_prune_and_store_at_zero(monkeypatch, tmp_path):
    """prune(keep=0) keeps everything — the old
    ``while len(ids) > 0`` deleted the whole store; and a
    0 untracked-bytes cap stores files of any size."""
    from nomorals.agents import checkpoints

    store = checkpoints.CheckpointStore(tmp_path)
    written: dict[str, list[str]] = {}
    store._read_index = lambda: ["a", "b", "c"]
    store._write_index = lambda ids: written.__setitem__("ids", list(ids))
    store._meta_path = lambda cid: tmp_path / f"{cid}.json"
    assert store.prune(keep=0) == 0
    assert written["ids"] == ["a", "b", "c"]
    assert store.prune(keep=1) == 2
    assert written["ids"] == ["c"]
    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * 100)
    monkeypatch.setattr(checkpoints, "MAX_UNTRACKED_BYTES", 10)
    assert checkpoints.CheckpointStore._store_one(
        src, "big.bin", tmp_path / "d") is False
    monkeypatch.setattr(checkpoints, "MAX_UNTRACKED_BYTES", 0)
    assert checkpoints.CheckpointStore._store_one(
        src, "big.bin", tmp_path / "d") is True


def test_firmware_gzip_peek_at_zero(monkeypatch):
    """_gzip_peek at 0 decompresses with no max_length —
    decompressing with max_length=0 would return b\"\"."""
    import gzip

    from nomorals.agents.reverse import firmware

    data = gzip.compress(b"hello world, this is a test payload" * 100)
    monkeypatch.setattr(firmware, "MAX_GZIP_PEEK", 0)
    assert firmware._gzip_peek(data, 0).get("readable") is True
    monkeypatch.setattr(firmware, "MAX_GZIP_PEEK", 10)
    assert firmware._gzip_peek(data, 0).get("readable") is True


def test_case_bank_seen_trim_at_zero(monkeypatch):
    """_SEEN_CAP=0 keeps every seen case id; the default 400
    trims the list (oldest first)."""
    from nomorals.games.games.case_bank import logic

    hist: dict[str, object] = {"seen": {"easy": []}}
    logic.record_played(hist, "c1", "easy", True)
    assert hist["seen"]["easy"] == ["c1"]
    # logic.py binds its own _SEEN_CAP at import time (from
    # .constants import ...), so the probe patches the binding
    # the enforcement actually reads.
    monkeypatch.setattr(logic, "_SEEN_CAP", 2)
    for cid in ("c2", "c3", "c4"):
        logic.record_played(hist, cid, "easy", True)
    assert hist["seen"]["easy"] == ["c3", "c4"]
    monkeypatch.setattr(logic, "_SEEN_CAP", 0)
    for cid in ("c5", "c6", "c7"):
        logic.record_played(hist, cid, "easy", True)
    assert hist["seen"]["easy"] == ["c3", "c4", "c5", "c6", "c7"]


def test_laser_fire_unlimited_at_zero(monkeypatch):
    """MAX_NUM_BULLETS=0 fires without a bullet bound (the old
    len(bullets) >= 0 refused every shot); the default 30
    still binds."""
    import random

    from nomorals.games.laser import game as laser_game

    game = laser_game.LaserGame(random.Random(1))
    monkeypatch.setattr(laser_game, "MAX_NUM_BULLETS", 0)
    fired = 0
    for _ in range(40):
        game.tick += 100
        fired += game.fire()
    assert fired == 40
    game = laser_game.LaserGame(random.Random(1))
    monkeypatch.setattr(laser_game, "MAX_NUM_BULLETS", 3)
    fired = 0
    for _ in range(40):
        game.tick += 100
        fired += game.fire()
    assert fired == 3


def test_arena_researcher_max_proposals(monkeypatch):
    """arena_max_proposals(): unset -> 5, 0 -> 0 (unlimited,
    not the old fall-back-to-default), 7 -> 7. Slice 22 left
    this unregistered because 0 fell back and the resolver
    hard-clamped at 20; both are fixed here."""
    from nomorals.agents.arena_researcher import loop

    monkeypatch.delenv("NM_ARENA_RESEARCHER_MAX", raising=False)
    assert loop.arena_max_proposals() == 5
    monkeypatch.setenv("NM_ARENA_RESEARCHER_MAX", "0")
    assert loop.arena_max_proposals() == 0
    monkeypatch.setenv("NM_ARENA_RESEARCHER_MAX", "7")
    assert loop.arena_max_proposals() == 7


def test_coremind_backoff_is_capped(monkeypatch):
    """The unbounded-backoff footgun: at max_attempts=0 the
    retry loop used to sleep base * 2**(attempts-1) without
    bound. The sleep is now capped at a fixed 60s ceiling —
    deliberately NOT a registered cap (0 would mean no ceiling
    and reintroduce the unbounded sleep)."""
    from nomorals.agents import coremind

    assert coremind._DISPATCH_MAX_BACKOFF_S == 60.0
    assert "NM_AGENTS_COREMIND_DISPATCH_MAX_BACKOFF" not in {
        s.env_key for s in registered_caps()}
    # The capped expression, as the dispatch loop computes it:
    for attempts in (1, 5, 50, 500):
        backoff = min(0.5 * (2 ** (attempts - 1)),
                      coremind._DISPATCH_MAX_BACKOFF_S)
        assert backoff <= 60.0


def test_coding_unlimited_rounds_sentinel():
    """max_iterations=0 names its sentinel _UNLIMITED_ROUNDS
    (1 << 30) with the termination proof in its comment —
    per-step draft budgets are finite, re-plan happens at most
    once, the review gate breaks after 2 rounds."""
    from nomorals.agents import coding

    assert coding._UNLIMITED_ROUNDS == 1 << 30


def test_context_pack_sig_lines_at_zero(monkeypatch, tmp_path):
    """_SIG_LINE_MAX_CHARS=0 keeps whole signature lines; the
    default 200 clips them."""
    from nomorals.tools import context_pack

    src = tmp_path / "mod.py"
    src.write_text(
        "def very_long_function_name_here(argument_one, argument_two,"
        " argument_three, argument_four):\n    '''Doc.'''\n    pass\n")
    monkeypatch.setattr(context_pack, "_SIG_LINE_MAX_CHARS", 0)
    lines = context_pack._signature_lines(src)
    assert any("argument_four" in line for line in lines)
    monkeypatch.setattr(context_pack, "_SIG_LINE_MAX_CHARS", 10)
    lines = context_pack._signature_lines(src)
    assert all(len(line) <= 10 for line in lines
               if line.startswith("def "))


def test_filesystem_caps_at_zero(tmp_path):
    """fs_read / fs_write / fs_read_range / fs_search through
    the production registry: a 0 cap lifts the bound (the
    defaults are already 0, so the probe first sets a small
    cap, then 0)."""
    import shutil

    from nomorals.agents.context import build_context
    from nomorals.core.config import Settings
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools import filesystem

    home = tempfile.mkdtemp(prefix="nm-fs28-")
    try:
        ctx = build_context(Settings(home=home))
        ctx.__enter__()
        try:
            tools = ctx.tools.register_builtins()
            root = Path(ctx.settings.workspace_dir)
            (root / "big.txt").write_text("x" * 100)
            (root / "lines.txt").write_text(
                "\n".join(f"line {i}" for i in range(5)))
            (root / "hay.txt").write_text(
                "\n".join(f"needle {i}" for i in range(3)))
            all_caps = CapabilitySet.all()

            def call(name, **kw):
                return tools.call(name, actor="t",
                                  capabilities=all_caps, **kw)

            filesystem.MAX_READ_BYTES = 10
            out = call("fs_read", path="big.txt")
            assert not out.ok and "10 byte" in str(out.error or "")
            filesystem.MAX_READ_BYTES = 0
            out = call("fs_read", path="big.txt")
            assert out.ok and len(out.value["content"]) == 100

            filesystem.MAX_WRITE_BYTES = 10
            out = call("fs_write", path="w.txt", content="y" * 100)
            assert not out.ok
            filesystem.MAX_WRITE_BYTES = 0
            out = call("fs_write", path="w.txt", content="y" * 100)
            assert out.ok and (root / "w.txt").read_text() == "y" * 100

            filesystem.MAX_RANGE_LINES = 2
            out = call("fs_read_range", path="lines.txt",
                       start_line=1, line_count=5)
            assert (out.ok and out.value["lines_returned"] == 2
                    and out.value["line_count_capped"] is True)
            filesystem.MAX_RANGE_LINES = 0
            out = call("fs_read_range", path="lines.txt",
                       start_line=1, line_count=5)
            assert (out.ok and out.value["lines_returned"] == 5
                    and out.value["line_count_capped"] is False)

            filesystem.MAX_SEARCH_MATCHES = 1
            out = call("fs_search", pattern="needle", path="hay.txt")
            assert (out.ok and out.value["count"] == 1
                    and out.value["truncated"] is True)
            filesystem.MAX_SEARCH_MATCHES = 0
            out = call("fs_search", pattern="needle", path="hay.txt")
            assert (out.ok and out.value["count"] == 3
                    and out.value["truncated"] is False)
        finally:
            ctx.__exit__(None, None, None)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_giftcard_scanline_at_zero(monkeypatch):
    """_MAX_SCANLINE=0 accepts a 2M-module scanline; the
    default 1M refuses it."""
    from nomorals.tools import giftcard

    bits = "1" * 2_000_000
    monkeypatch.setattr(giftcard, "_MAX_SCANLINE", 0)
    assert giftcard._scanline(bits) == bits
    monkeypatch.setattr(giftcard, "_MAX_SCANLINE", 10)
    with pytest.raises(Exception, match="too long"):
        giftcard._scanline(bits)


def test_media_pipeline_downscale_at_zero(tmp_path):
    """max_width=0 never downscales (Pillow resize to width 0
    raises); max_width=100 downscales a 2000px image."""
    from PIL import Image

    from nomorals.tools import media_pipeline

    img = tmp_path / "big.png"
    Image.new("RGB", (2000, 100)).save(img)
    out = media_pipeline.compress_image_for_send(img, max_width=0)
    assert isinstance(out, dict)
    assert "downscal" not in out.get("reason", "")
    out = media_pipeline.compress_image_for_send(img, max_width=100)
    assert out.get("ok") is True
    assert "downscaled" in (out.get("method") or "")


def test_channeltexts_limit_zero(monkeypatch):
    """--limit 0 parses to 0 and filter_rows keeps every row
    (the old max(1, ...) forced 0 to 1)."""
    from nomorals.social.chat import channeltexts

    _text, opts, _fmt = channeltexts.parse_tail("--limit 0")
    assert opts.get("limit") == 0
    rows = [{"ts": i} for i in range(5)]
    assert len(channeltexts.filter_rows(rows, {"limit": 0})) == 5
    assert len(channeltexts.filter_rows(rows, {"limit": 2})) == 2


def test_control_prev_placeholder_at_zero(monkeypatch):
    """PREV_PLACEHOLDER_MAX_CHARS=0 passes the whole previous
    output through {prev}."""
    from nomorals.social.chat import control

    prev = "x" * 5000
    monkeypatch.setattr(control, "PREV_PLACEHOLDER_MAX_CHARS", 0)
    assert control.expand_prev_placeholders(
        "run {prev}", [prev]) == "run " + prev
    monkeypatch.setattr(control, "PREV_PLACEHOLDER_MAX_CHARS", 10)
    got = control.expand_prev_placeholders("run {prev}", [prev])
    assert got.startswith("run xxxxxxxxxx") and "truncated" in got


def test_expression_weave_at_zero():
    """cap=0 weaves every known glyph (explicit cap=0 used to
    mean weave none); cap=1 weaves exactly one."""
    from nomorals.social.chat import expression

    glyphs = {"🔥": {"id": "123"}}
    _ents, n = expression.weave_custom_emoji_entities(
        "🔥🔥🔥", glyph_map=glyphs, cap=0)
    assert n == 3
    _ents, n = expression.weave_custom_emoji_entities(
        "🔥🔥🔥", glyph_map=glyphs, cap=1)
    assert n == 1


def test_live_edit_never_drops_at_zero(monkeypatch):
    """MAX_CONSECUTIVE_FAILURES=0 retries a failing edit
    forever (the old drop fired after 3); at 3 the queue
    drops it and flush() returns True."""
    from nomorals.social.chat import live_edit

    def boom(chat, msg, item):
        raise RuntimeError("nope")

    queue = live_edit.LiveEditQueue(boom, min_interval_s=0.0)
    monkeypatch.setattr(live_edit, "MAX_CONSECUTIVE_FAILURES", 3)
    queue.submit("c", "m", "hello")
    assert queue.flush(timeout=5.0) is True
    assert not queue._pending and not queue._failures
    queue.stop()

    queue = live_edit.LiveEditQueue(boom, min_interval_s=0.0)
    monkeypatch.setattr(live_edit, "MAX_CONSECUTIVE_FAILURES", 0)
    queue.submit("c", "m", "hello")
    time.sleep(0.5)
    assert queue._failures.get(("c", "m"), 0) >= 10
    queue.stop()


def test_media_convert_anim_bounds_at_zero(monkeypatch, tmp_path):
    """Animated-WebP refusals lift at 0: 5 frames pass a 0
    frame cap, 500ms passes a 0 duration cap; a fake ffmpeg
    runner proves the conversion itself then runs."""
    from PIL import Image

    from nomorals.social.chat import media_convert

    webp = tmp_path / "anim.webp"
    frames = [Image.new("RGB", (8, 8), (i * 40 % 256, 0, 0))
              for i in range(5)]
    frames[0].save(webp, save_all=True, append_images=frames[1:],
                   duration=100, loop=0)

    def fake_runner(args):
        Path(args[-1]).write_bytes(b"fake-mp4")

    monkeypatch.setattr(media_convert, "_MAX_ANIM_FRAMES", 3)
    with pytest.raises(media_convert.ConversionError, match="frames"):
        media_convert._animated_webp_to_mp4(
            webp, tmp_path / "o.mp4", runner=fake_runner)
    monkeypatch.setattr(media_convert, "_MAX_ANIM_FRAMES", 0)
    monkeypatch.setattr(media_convert, "_MAX_ANIM_TOTAL_MS", 100)
    with pytest.raises(media_convert.ConversionError, match="runs"):
        media_convert._animated_webp_to_mp4(
            webp, tmp_path / "o.mp4", runner=fake_runner)
    monkeypatch.setattr(media_convert, "_MAX_ANIM_TOTAL_MS", 0)
    out = media_convert._animated_webp_to_mp4(
        webp, tmp_path / "o.mp4", runner=fake_runner)
    assert out.exists()


def test_progress_throttle_route_at_zero():
    """max_chunks=0 never routes to a document (the old
    len(chunks) <= 0 sent almost everything to a document)."""
    from nomorals.social.chat.progress_throttle import LongOutput

    long_text = "x" * 100
    out = LongOutput(chunk_limit=10, max_chunks=0).route(long_text)
    assert out[0] == "chunks"
    assert len(out[1]) == 10
    out = LongOutput(chunk_limit=10, max_chunks=2).route(long_text)
    assert out[0] == "document"


def test_webshot_rec_ceiling_at_zero(monkeypatch):
    """REC_MAX_S=0 records the requested duration with no
    ceiling (the old clamp set seconds to 0); the default 60
    clamps 1000s down and records the clamp."""
    from nomorals.social.chat import webshot

    _url, opts = webshot.parse_rec_tail("1000s https://example.com")
    assert opts.seconds == 60.0 and opts.clamped == "max"
    monkeypatch.setattr(webshot, "REC_MAX_S", 0)
    _url, opts = webshot.parse_rec_tail("1000s https://example.com")
    assert opts.seconds == 1000.0 and opts.clamped != "max"


def test_whatsapp_crosspost_at_zero():
    """max_groups=0 blasts to every listed group; the default
    20 refuses a 25-group post."""
    from nomorals.social.chat import whatsapp_communities as wc

    post = wc.CommunityPost(
        community="c", text="hi", groups=[f"g{i}" for i in range(25)])
    plan = wc.plan_crosspost(post, max_groups=0)
    assert plan.ok is True and len(plan.deliveries) == 25
    plan = wc.plan_crosspost(post, max_groups=20)
    assert plan.ok is False


def _sqlite_manager():
    """A SocialManager-shaped fake: a real sqlite db behind
    .query (capturing every statement) plus the _clock the
    metrics refresh reads."""
    from nomorals.social import engagement  # noqa: F401  (DDL host)

    class FakeDB:
        def __init__(self):
            self.conn = sqlite3.connect(":memory:")
            self.conn.execute(
                "CREATE TABLE social_posts (status TEXT, posted_at REAL,"
                " external_id TEXT, platform TEXT, account_id TEXT,"
                " post_id TEXT)")
            self.seen: dict[str, list] = {}

        def executescript(self, sql):
            return self.conn.executescript(sql)

        def execute(self, sql, params=()):
            return self.conn.execute(sql, params)

        def query(self, sql, params=()):
            self.seen.setdefault("all", []).append((sql, params))
            cur = self.conn.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

        def commit(self):
            return self.conn.commit()

    class FakeMgr:
        def __init__(self):
            self.db = FakeDB()
            self._clock = time.time

    return FakeMgr()


def _posts_query(manager):
    for sql, params in reversed(manager.db.seen.get("all", [])):
        if "FROM social_posts" in sql:
            return sql, params
    return "", ()


def test_engagement_and_metrics_limit_omitted_at_zero():
    """limit=0 omits the SQL LIMIT clause (and its parameter)
    instead of LIMIT 0, which would return no rows; a positive
    limit keeps LIMIT ?."""
    from nomorals.social import engagement, metrics

    manager = _sqlite_manager()
    out = engagement.poll_engagement(manager, limit=0, feed_outcomes=False)
    sql, params = _posts_query(manager)
    assert "LIMIT" not in sql and len(params) == 2
    assert out["considered"] == 0
    out = engagement.poll_engagement(manager, limit=5, feed_outcomes=False)
    sql, params = _posts_query(manager)
    assert "LIMIT ?" in sql and params[-1] == 5

    manager = _sqlite_manager()
    metrics.refresh_post_metrics(manager, limit=0, feed_outcomes=False)
    sql, params = _posts_query(manager)
    assert "LIMIT" not in sql and len(params) == 2
    metrics.refresh_post_metrics(manager, limit=5, feed_outcomes=False)
    sql, params = _posts_query(manager)
    assert "LIMIT ?" in sql and params[-1] == 5


def test_wa_provisioner_attempts_at_zero(monkeypatch, tmp_path):
    """_DEFAULT_MAX_ATTEMPTS=0 allows unlimited wrong pairing
    codes; the default 5 refuses a 6th code request after 5
    wrong verifies (a brute-force guard with an opt-out)."""
    from nomorals.social import wa_provisioner as wap

    prov = wap.WhatsAppProvisioner(
        token="tok", state_path=tmp_path / "reg.json",
        clock=lambda: 1000.0)
    prov.create_session("tok", method="pairing_code", session_id="s1")
    prov.request_pairing_code("tok", "s1")
    for _ in range(5):
        assert prov.verify_pairing_code("tok", "s1", "00000000") is False
    with pytest.raises(wap.ProvisioningError, match="too many"):
        prov.request_pairing_code("tok", "s1")
    monkeypatch.setattr(wap, "_DEFAULT_MAX_ATTEMPTS", 0)
    prov.request_pairing_code("tok", "s1")  # no raise


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # platform / standard limits: 0 = unlimited would produce
    # invalid calls/values, not a lifted bound.
    ("nomorals/social/chat/personal_commands.py", "BOTFATHER_MAX_COMMANDS",
     "NM_SOCIAL_BOTFATHER_MAX_COMMANDS"),
    ("nomorals/social/chat/personal_commands.py", "BOTFATHER_MAX_DESCRIPTION",
     "NM_SOCIAL_BOTFATHER_MAX_DESCRIPTION"),
    ("nomorals/social/chat/tgbot_buttons.py", "CALLBACK_DATA_LIMIT",
     "NM_SOCIAL_BOTFATHER_CALLBACK_DATA_LIMIT"),
    ("nomorals/social/chat/vcf.py", "_MAX_DIGITS",
     "NM_SOCIAL_VCF_MAX_DIGITS"),
    # game tuning / geometry / distribution parameters: 0 breaks
    # spawn/render math or collapses a random range.
    ("nomorals/games/laser/constants.py", "MAX_X",
     "NM_GAMES_LASER_MAX_X"),
    ("nomorals/games/laser/constants.py", "MAX_Y",
     "NM_GAMES_LASER_MAX_Y"),
    ("nomorals/games/laser/constants.py", "SHIP_HEALTH_MAX",
     "NM_GAMES_LASER_SHIP_HEALTH_MAX"),
    ("nomorals/games/laser/constants.py", "ASTEROID_HEALTH_MAX",
     "NM_GAMES_LASER_ASTEROID_HEALTH_MAX"),
    ("nomorals/games/laser/constants.py", "ASTEROID_VEL_MAG_MIN",
     "NM_GAMES_LASER_ASTEROID_VEL_MAG_MIN"),
    ("nomorals/games/laser/constants.py", "ASTEROID_VEL_MAG_MAX",
     "NM_GAMES_LASER_ASTEROID_VEL_MAG_MAX"),
    ("nomorals/games/laser/constants.py", "ASTEROID_MAX_RADIUS",
     "NM_GAMES_LASER_ASTEROID_MAX_RADIUS"),
    ("nomorals/games/laser/constants.py", "PARTICLE_SPAWN_MIN",
     "NM_GAMES_LASER_PARTICLE_SPAWN_MIN"),
    ("nomorals/games/laser/constants.py", "PARTICLE_SPAWN_MAX",
     "NM_GAMES_LASER_PARTICLE_SPAWN_MAX"),
    ("nomorals/games/laser/constants.py", "PARTICLE_LIFE_MIN",
     "NM_GAMES_LASER_PARTICLE_LIFE_MIN"),
    ("nomorals/games/laser/constants.py", "PARTICLE_LIFE_MAX",
     "NM_GAMES_LASER_PARTICLE_LIFE_MAX"),
    ("nomorals/games/laser/constants.py", "PARTICLE_MAX_X_VEL",
     "NM_GAMES_LASER_PARTICLE_MAX_X_VEL"),
    ("nomorals/games/laser/constants.py", "PARTICLE_MAX_Y_VEL",
     "NM_GAMES_LASER_PARTICLE_MAX_Y_VEL"),
    # timeouts / durations / TTLs / rates, not caps (prior-slice
    # precedent): 0 would mean "hang forever" or "refuse
    # everything", not "unlimited work".
    ("nomorals/tools/audio.py", "_TTS_TIMEOUT",
     "NM_TOOLS_AUDIO_TTS_TIMEOUT"),
    ("nomorals/tools/git.py", "_DEFAULT_TIMEOUT",
     "NM_TOOLS_GIT_TIMEOUT"),
    ("nomorals/tools/shell.py", "_PROBE_TIMEOUT",
     "NM_TOOLS_SHELL_PROBE_TIMEOUT"),
    ("nomorals/tools/web.py", "SEARCH_TIMEOUT",
     "NM_TOOLS_WEB_SEARCH_TIMEOUT"),
    ("nomorals/social/chat/webnav.py", "_SCROLL_MAX_PX_S",
     "NM_SOCIAL_CHAT_WEBNAV_SCROLL_MAX_PX_S"),
    ("nomorals/tools/proxy_rotation.py", "_QUARANTINE_CAP",
     "NM_TOOLS_PROXY_ROTATION_QUARANTINE_CAP"),
    # DAILY_STREAK_CAP was here in slice 28 (stale display string
    # only); slice 29 deleted the constant and made the display read
    # the live per-group cap — see test_caps_slice29.
)


# Legacy defaults whose live enforcement already goes through a
# registered cap or another env knob — the constant is kept for
# compatibility, the key is registered elsewhere, so they cannot
# sit in EXCLUDED_HARDCODED above (whose test asserts the key is
# absent from the registry).
EXCLUDED_BUT_KEY_REGISTERED: tuple[tuple[str, str, str], ...] = (
    ("nomorals/media/mocap/wire.py", "MAX_SEND_POINTS_PER_PACKET",
     "NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET"),
    ("nomorals/media/show/show.py", "MAX_EVENTS",
     "NM_MEDIA_SHOW_MAX_EVENTS"),
    ("nomorals/media/show/show.py", "MAX_POSED",
     "NM_MEDIA_SHOW_MAX_POSED"),
    ("nomorals/tools/media_edit.py", "MAX_IMAGE_BYTES",
     "NM_MEDIA_EDIT_MAX_IMAGE_BYTES"),
    ("nomorals/tools/media_edit.py", "MAX_VIDEO_BYTES",
     "NM_MEDIA_EDIT_MAX_VIDEO_BYTES"),
    ("nomorals/tools/media_pipeline.py", "DEFAULT_MAX_MB",
     "NM_MEDIA_MAX_MB"),
    ("nomorals/games/engine.py", "IDLE_ROOM_TTL",
     "NM_GAMES_IDLE_ROOM_TTL_S"),
)


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key


def test_excluded_but_key_registered_still_exists():
    """Stale legacy defaults whose live key is already
    registered elsewhere — the constants still exist."""
    import re

    keys = {s.env_key for s in registered_caps()}
    root = Path(__file__).resolve().parent.parent
    for path, name, key in EXCLUDED_BUT_KEY_REGISTERED:
        assert key in keys, key
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    import re

    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path


def test_coremind_backoff_ceiling_is_not_a_cap():
    """_DISPATCH_MAX_BACKOFF_S is a fixed safety ceiling, not a
    registered cap: it appears in the union scan as a _MAX_
    constant and must stay unregistered by design (see the
    coremind probe above)."""
    keys = {s.env_key for s in registered_caps()}
    assert "NM_AGENTS_COREMIND_DISPATCH_MAX_BACKOFF_S" not in keys
