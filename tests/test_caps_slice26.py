"""Caps sweep, slice 26: maps/community/core/media/music/shows/games/
memory/llm hardcoded constants.

Converts 62 hardcoded constants into the registered cap registry
(maps 10 + community 6 + core 7 + media 13 + music 2 + shows 5 +
games 8 + memory 4 + llm 7), each probed at its enforcement point:
a plain ``items[:N]`` slice returns nothing when N is 0, so every
first-N site goes through ``core.limits.take`` (0 = all) and every
``[-N:]`` retention site through ``tail``; clip sites gain a ``cap
and ...`` guard; pass-through limits (SQL LIMIT, API per-page, the
ffmpeg frame count, the radio search) get their backend's own
unlimited translation at the call site; default-arg bindings are
passed explicitly in the probes.

One of the 62 (the photo descriptor's MAX_ITEMS) is an
identical-spec re-registration of NM_MEDIA_PHOTO_MAX_ITEMS, first
registered in nomorals.media.caps — so 61 new registry keys.

Timeouts/durations/TTLs (0 = hang, or refuse everything), domain
and math constants (a 5th RGBA channel, the T5 context), thresholds
and ratios (0 flips a classification or divides by zero), and
definition-only legacy are excluded with evidence below.

Registry: 658 -> 719 caps (206 -> 209 unlimited, 188 -> 203
protective).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area,
#  registry module when the first registrant lives elsewhere)
SLICE26_SPECS: tuple[tuple[str, str, str, int | float, bool, str, str | None], ...] = (
    # maps (10)
    ("nomorals.maps.coords", "MAX_ZOOM",
     "NM_MAPS_COORDS_MAX_ZOOM", 22, True, "maps", None),
    ("nomorals.maps.gazetteer", "GAZETTEER_MAX_ZOOM",
     "NM_MAPS_GAZETTEER_MAX_ZOOM", 14, True, "maps", None),
    ("nomorals.maps.geojson", "MAX_FEATURES",
     "NM_MAPS_GEOJSON_MAX_FEATURES", 10_000, True, "maps", None),
    ("nomorals.maps.geojson", "MAX_POSITIONS",
     "NM_MAPS_GEOJSON_MAX_POSITIONS", 100_000, True, "maps", None),
    ("nomorals.maps.overlays", "MAX_OVERLAY_FEATURES",
     "NM_MAPS_OVERLAYS_MAX_OVERLAY_FEATURES", 500, True, "maps", None),
    ("nomorals.maps.overlays", "MAX_OVERLAY_POINTS",
     "NM_MAPS_OVERLAYS_MAX_OVERLAY_POINTS", 20_000, True, "maps", None),
    ("nomorals.maps.render", "MAX_OUTPUT_PX",
     "NM_MAPS_RENDER_MAX_OUTPUT_PX", 4096, True, "maps", None),
    ("nomorals.maps.render", "MAX_RENDER_TILES",
     "NM_MAPS_RENDER_MAX_RENDER_TILES", 256, True, "maps", None),
    ("nomorals.maps.routing", "MAX_CORRIDOR_TILES",
     "NM_MAPS_ROUTING_MAX_CORRIDOR_TILES", 1024, True, "maps", None),
    ("nomorals.maps.routing", "SNAP_MAX_M",
     "NM_MAPS_ROUTING_SNAP_MAX_M", 500.0, False, "maps", None),
    # community (6)
    ("nomorals.community.digest", "DIGEST_LIMIT",
     "NM_COMMUNITY_DIGEST_LIMIT", 20, False, "community", None),
    ("nomorals.community.group_real_estate", "INDEX_MIN",
     "NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MIN", 600, False,
     "community", None),
    ("nomorals.community.group_real_estate", "INDEX_MAX",
     "NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MAX", 2500, False,
     "community", None),
    ("nomorals.community.group_real_estate", "BASE_CAP_DAYS",
     "NM_COMMUNITY_GROUP_REAL_ESTATE_BASE_CAP_DAYS", 7, False,
     "community", None),
    ("nomorals.community.growth", "CLUSTER_LIMIT",
     "NM_COMMUNITY_GROWTH_CLUSTER_LIMIT", 5, False, "community", None),
    ("nomorals.community.parties", "STREAK_BONUS_CAP",
     "NM_COMMUNITY_PARTIES_STREAK_BONUS_CAP", 10, False,
     "community", None),
    # core (7)
    ("nomorals.core.decoder", "MATERIALIZE_LIMIT",
     "NM_DECODER_MATERIALIZE_BYTES", 33_554_432, True, "decoder", None),
    ("nomorals.core.failure_registry", "_DEFAULT_LIMIT",
     "NM_FAILURE_STATUS_LIMIT", 20, False, "failure", None),
    ("nomorals.core.process_isolation", "MAX_PIPE_BYTES",
     "NM_CORE_PROCESS_ISOLATION_MAX_PIPE_BYTES", 0, False, "core", None),
    ("nomorals.core.http", "DEFAULT_MAX_BODY_BYTES",
     "NM_CORE_HTTP_MAX_BODY_BYTES", 0, False, "core", None),
    ("nomorals.core.http", "DEFAULT_MAX_DECOMPRESSED_BYTES",
     "NM_CORE_HTTP_MAX_DECOMPRESSED_BYTES", 0, False, "core", None),
    ("nomorals.core.inference_jobs", "DEFAULT_MAX_ATTEMPTS",
     "NM_CORE_INFERENCE_JOBS_MAX_ATTEMPTS", 3, False, "core", None),
    ("nomorals.core.self_heal", "_PROBE_MAX_OUTSTANDING",
     "NM_HEAL_PROBE_MAX_OUTSTANDING", 4, False, "heal", None),
    # media (13)
    ("nomorals.media.contentops.beats", "_MAX_BPM",
     "NM_MEDIA_CONTENTOPS_BEATS_MAX_BPM", 200.0, False, "media", None),
    ("nomorals.media.contentops.publish.x", "_MAX_TWEET_VIDEO_SECONDS",
     "NM_MEDIA_CONTENTOPS_PUBLISH_X_MAX_TWEET_VIDEO_SECONDS", 140, True,
     "media", None),
    ("nomorals.media.directed.render_critique", "_MAX_CRITIQUES",
     "NM_MEDIA_DIRECTED_RENDER_CRITIQUE_MAX_CRITIQUES", 200, False,
     "media", None),
    ("nomorals.media.dj_engine", "_TASTE_W_MAX",
     "NM_MEDIA_DJ_ENGINE_TASTE_W_MAX", 3.0, False, "media", None),
    ("nomorals.media.download_failures", "_MAX_ENTRIES",
     "NM_MEDIA_DOWNLOAD_FAILURES_MAX_ENTRIES", 200, False, "media", None),
    ("nomorals.media.download_service", "PLATFORM_CAP_BYTES",
     "NM_MEDIA_DOWNLOAD_PLATFORM_CAP_BYTES", 52_428_800, True,
     "media", None),
    ("nomorals.media.effects.composition", "_HTML_MAX_BYTES",
     "NM_MEDIA_EFFECTS_COMPOSITION_HTML_MAX_BYTES", 2_000_000, True,
     "media", None),
    ("nomorals.media.film_sources", "_MAX_CHANGES",
     "NM_MEDIA_FILM_SOURCES_MAX_CHANGES", 100, False, "media", None),
    ("nomorals.media.g2p_learned.model", "_MAX_DECODE_STEPS",
     "NM_MEDIA_G2P_LEARNED_MAX_DECODE_STEPS", 20, False, "media", None),
    ("nomorals.media.photo_editor.descriptor", "MAX_ITEMS",
     "NM_MEDIA_PHOTO_MAX_ITEMS", 1_000_000, True, "media",
     "nomorals.media.caps"),
    ("nomorals.media.source_registry", "_MAX_CANDIDATES",
     "NM_MEDIA_SOURCE_REGISTRY_MAX_CANDIDATES", 200, False,
     "media", None),
    ("nomorals.media.source_registry", "_MAX_SHED",
     "NM_MEDIA_SOURCE_REGISTRY_MAX_SHED", 50, False, "media", None),
    ("nomorals.media.typography.preview", "DEFAULT_MAX_CONCURRENT",
     "NM_FONT_PREVIEW_MAX_CONCURRENT", 4, False, "media", None),
    # music (2)
    ("nomorals.music.ambiguous", "DEFAULT_RECENT_LIMIT",
     "NM_MUSIC_RECENT_LIMIT", 50, False, "music", None),
    ("nomorals.music.radio", "_SEARCH_LIMIT",
     "NM_MUSIC_RADIO_SEARCH_LIMIT", 8, False, "music", None),
    # shows (5)
    ("nomorals.shows.scheduling", "MAX_CATCHUP_EPISODES",
     "NM_SHOWS_MAX_CATCHUP_EPISODES", 7, False, "shows", None),
    ("nomorals.shows.scheduling", "MAX_PULSE_SEGMENTS",
     "NM_SHOWS_MAX_PULSE_SEGMENTS", 8, False, "shows", None),
    ("nomorals.shows.scheduling", "MAX_RESEARCH_SEGMENTS",
     "NM_SHOWS_MAX_RESEARCH_SEGMENTS", 3, False, "shows", None),
    ("nomorals.shows.scheduling", "MAX_SEGMENT_CHARS",
     "NM_SHOWS_MAX_SEGMENT_CHARS", 2000, True, "shows", None),
    ("nomorals.shows.scheduling", "MAX_INTERVAL_SECONDS",
     "NM_SHOWS_MAX_INTERVAL_SECONDS", 604_800, False, "shows", None),
    # games (8)
    ("nomorals.games.analysis", "_SCAN_LIMIT",
     "NM_GAMES_ANALYSIS_SCAN_LIMIT", 200, False, "games", None),
    ("nomorals.games.analysis", "_PATTERN_LIMIT",
     "NM_GAMES_ANALYSIS_PATTERN_LIMIT", 50, False, "games", None),
    ("nomorals.games.analysis", "_FORM_LIMIT",
     "NM_GAMES_ANALYSIS_FORM_LIMIT", 8, False, "games", None),
    ("nomorals.games.mastery", "_DEFAULT_SCORE_CAP",
     "NM_GAMES_MASTERY_DEFAULT_SCORE_CAP", 300, False, "games", None),
    ("nomorals.games.matchmaking", "_RD_CAP",
     "NM_GAMES_MATCHMAKING_RD_CAP", 350.0, False, "games", None),
    ("nomorals.games.relay", "_ACCEPT_FAIL_LIMIT",
     "NM_GAMES_RELAY_ACCEPT_FAIL_LIMIT", 5, False, "games", None),
    ("nomorals.games.film", "_MAX_MOMENTS",
     "NM_GAMES_FILM_MAX_MOMENTS", 8, False, "games", None),
    ("nomorals.games.replay", "_MAX_EVENTS",
     "NM_GAMES_REPLAY_MAX_EVENTS", 24, False, "games", None),
    # memory (4)
    ("nomorals.memory.ephemeral_notes", "BURN_LOG_MAX",
     "NM_MEMORY_EPHEMERAL_NOTES_BURN_LOG_MAX", 200, False,
     "memory", None),
    ("nomorals.memory.ephemeral_notes", "MAX_NOTE_CHARS",
     "NM_MEMORY_EPHEMERAL_NOTES_MAX_NOTE_CHARS", 100_000, True,
     "memory", None),
    ("nomorals.memory.manager", "CORE_BLOCK_LIMIT",
     "NM_MEMORY_MANAGER_CORE_BLOCK_LIMIT", 2000, False, "memory", None),
    ("nomorals.memory.proactive", "PROACTIVE_LIMIT",
     "NM_MEMORY_PROACTIVE_LIMIT", 3, False, "memory", None),
    # llm (7)
    ("nomorals.llm.prompt_compiler", "MAX_EXAMPLE_CHARS",
     "NM_PROMPT_MAX_EXAMPLE_CHARS", 2000, False, "prompt", None),
    ("nomorals.llm.prompt_compiler", "MAX_PROMPT_CHARS",
     "NM_PROMPT_MAX_CHARS", 20_000, False, "prompt", None),
    ("nomorals.llm.prompt_compiler", "DEFAULT_MAX_DEMOS",
     "NM_PROMPT_MAX_DEMOS", 4, False, "prompt", None),
    ("nomorals.llm.prompt_compiler", "DEFAULT_MAX_COUNTER_EXAMPLES",
     "NM_PROMPT_MAX_COUNTER_EXAMPLES", 2, False, "prompt", None),
    ("nomorals.llm.specialists", "MAX_FEATURES",
     "NM_SPECIALIST_MAX_FEATURES", 64, False, "specialist", None),
    ("nomorals.llm.guardrails", "DEFAULT_MAX_OUTPUT_CHARS",
     "NM_LLM_GUARDRAILS_MAX_OUTPUT_CHARS", 20_000, False, "llm", None),
    ("nomorals.llm.guardrails", "_MAX_RECENT",
     "NM_LLM_GUARDRAILS_MAX_RECENT", 20, False, "llm", None),
)

EXPECTED_AREAS = {
    "media": 152, "core": 42, "books": 33, "craftlibs": 32,
    "characters": 5, "browser": 30, "connectors": 16, "studio": 15,
    "games": 36, "finance": 15, "sync": 14, "commerce": 12,
    "documents": 11, "health": 9, "marketing": 8, "agents": 137,
    "legal": 4, "hub": 4, "maps": 11, "trigger": 26,
    "security": 16, "audio": 10, "visuals": 16, "archive": 2,
    "context": 11, "novel": 4, "scheduler": 8, "voice": 16,
    "retrieval": 2, "arena": 7, "memory": 10, "property": 7,
    "search": 7, "skill": 9, "social": 61, "tools": 44,
    "storage": 11, "adaptive": 2, "llm": 4, "power": 1,
    "train": 6, "research": 14, "scam": 3, "resource": 1,
    "community": 7, "decoder": 2, "failure": 1, "heal": 1,
    "music": 3, "shows": 5, "prompt": 4, "specialist": 1,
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

def test_registry_totals_after_slice26():
    """658 -> 719: +10 maps, +6 community, +7 core (decoder 1,
    failure 1, heal 1, core 4), +13 media, +2 music, +5 shows,
    +8 games, +4 memory, +7 llm (prompt 4, specialist 1, llm 2);
    61 new keys (the photo descriptor re-registers an existing
    one). Unlimited 206 -> 209, protective 188 -> 203.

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
    import nomorals.maps.limits  # noqa: F401 — new owner module

    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice26_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE26_SPECS) == 62
    for module, _attr, key, default, protective, area, reg_module in SLICE26_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == (reg_module or module), key


def test_slice26_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar, _r in SLICE26_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar, _r in SLICE26_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice26():
    for module, _attr, _key, _d, _p, _ar, _r in SLICE26_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice26_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar, _r in SLICE26_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    """Import every constant-owning module once in a clean
    interpreter with the given env and report each converted
    constant's value."""
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar, _r
                           in SLICE26_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    out[mod + '.' + attr] = getattr(importlib.import_module(mod), attr)\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p, _ar, _r in SLICE26_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE26_SPECS)
    for module, attr, key, default, _p, _ar, _r in SLICE26_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar, _r in SLICE26_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar, _r in SLICE26_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── 0-lifts-the-limit behavioural probes ─────────────────────────────
# Every site below is probed at its default and at 0 (via
# monkeypatch.setattr on the module constant — enforcement reads
# the module global at call time). Sites with no cheap in-process
# seam (map zoom/gazetteer/overlay/render/routing geometry, digest
# sections, growth clusters, real-estate index, party streaks,
# decoder spooling, pipe bytes, HTTP body reads, beats BPM, X video
# seconds, critique deque maxlen, platform download cap, g2p decode
# steps, descriptor item count, source-registry eviction, font
# preview concurrency, matchmaking RD growth, film moments,
# manager core-block setting, specialist feature refusal, guardrail
# output truncation) are covered by the env->constant subprocess
# probe above, not by a behavioural probe here; that gap is
# stated, not hidden.

def test_maps_style_layer_survives_zero_max_zoom(monkeypatch):
    """MAX_ZOOM=0 broke ``import nomorals.maps`` outright: the style
    layer's default max zoom was the cap itself (0), so a layer
    with min_zoom 8 failed validation at import. 0 = unlimited
    now means "no ceiling below the standard max" for layers."""
    from nomorals.maps import style

    monkeypatch.setattr(style, "MAX_ZOOM", 0)
    layer = style.StyleLayer(source_layer="waterway", kind="line",
                             stroke="#3366cc", min_zoom=8, max_zoom=18)
    assert layer.max_zoom == 18
    assert style.StyleLayer(source_layer="waterway", kind="line",
                            stroke="#3366cc", min_zoom=8).max_zoom == 22
    monkeypatch.setattr(style, "MAX_ZOOM", 22)
    with pytest.raises(style.StyleError, match="past the cap"):
        style.StyleLayer(source_layer="waterway", kind="line",
                         stroke="#3366cc", min_zoom=8, max_zoom=23)


def test_geojson_walk_caps_unlimited_at_zero(monkeypatch):
    from nomorals.maps import geojson

    walk = geojson._Walk()
    assert walk.count_position() is True
    assert walk.count_position() is True
    monkeypatch.setattr(geojson, "MAX_POSITIONS", 2)
    assert walk.count_position() is False
    assert walk.errors and "cap" in walk.errors[-1]
    monkeypatch.setattr(geojson, "MAX_POSITIONS", 0)
    walk2 = geojson._Walk()
    assert all(walk2.count_position() for _ in range(5))
    assert walk2.errors == []
    # Feature cap: the third feature over the cap errors and is
    # not walked; at 0 every feature walks.
    monkeypatch.setattr(geojson, "MAX_FEATURES", 2)
    walk3 = geojson._Walk()
    feat = {"type": "Feature", "geometry": None, "properties": {}}
    walk3.feature(feat, "$.f0")
    walk3.feature(feat, "$.f1")
    walk3.feature(feat, "$.f2")
    assert len(walk3.errors) == 1 and "cap" in walk3.errors[0]
    monkeypatch.setattr(geojson, "MAX_FEATURES", 0)
    walk4 = geojson._Walk()
    for i in range(4):
        walk4.feature(feat, f"$.f{i}")
    assert walk4.errors == []


def test_inference_jobs_row_max_attempts_unlimited_at_zero(monkeypatch):
    from nomorals.core import inference_jobs

    assert inference_jobs._row_max_attempts({}) == 3
    assert inference_jobs._row_max_attempts({"max_attempts": 5}) == 5
    assert inference_jobs._row_max_attempts({"max_attempts": -1}) == 3
    monkeypatch.setattr(inference_jobs, "DEFAULT_MAX_ATTEMPTS", 0)
    assert inference_jobs._row_max_attempts({}) == 0
    assert inference_jobs._row_max_attempts({"max_attempts": 5}) == 5


def test_ambiguous_recent_limit_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.music import ambiguous

    def _fill(limit):
        store = ambiguous.RecentPlays(
            tmp_path / f"recent-{limit}.json", recent_limit=limit)
        for i in range(3):
            store.record("chat", {"title": f"song {i}", "artist": "a"})
        return len(store.recent("chat"))

    assert _fill(2) == 2
    assert _fill(0) == 3
    # The default-arg binding is the module constant: an explicit
    # 0 passed through the constructor honours it too.
    store = ambiguous.RecentPlays(tmp_path / "recent-d.json")
    assert store.recent_limit == 50


def test_radio_search_limit_unlimited_at_zero(monkeypatch):
    from nomorals.music import radio

    seen: list[int] = []

    def _fake_search(query, limit):
        seen.append(limit)
        return [SimpleNamespace(key=f"k{i}") for i in range(3)]

    station = radio.RadioStation(chat_id="c", search=_fake_search)
    assert station._search("q", 2) == station._search("q", 2)
    assert seen[-1] == 2
    # 0 = unlimited: the search layer gets 1000, not 0.
    station._search("q", 0)
    assert seen[-1] == 1000
    # The start() call site passes the module constant through.
    monkeypatch.setattr(radio, "_SEARCH_LIMIT", 0)
    found = station.start("q")
    assert found is not None and seen[-1] == 1000
    monkeypatch.setattr(radio, "_SEARCH_LIMIT", 5)
    station.start("q")
    assert seen[-1] == 5


def test_shows_resolvers_unlimited_at_zero(monkeypatch):
    from nomorals.shows import scheduling

    for name, env, default in (
            ("max_catchup_episodes", "NM_SHOWS_MAX_CATCHUP_EPISODES", 7),
            ("max_pulse_segments", "NM_SHOWS_MAX_PULSE_SEGMENTS", 8),
            ("max_research_segments", "NM_SHOWS_MAX_RESEARCH_SEGMENTS", 3),
            ("max_interval_seconds", "NM_SHOWS_MAX_INTERVAL_SECONDS",
             604_800)):
        fn = getattr(scheduling, name)
        monkeypatch.delenv(env, raising=False)
        assert fn() == default, name
        monkeypatch.setenv(env, "0")
        assert fn() is None, name
        monkeypatch.setenv(env, str(default + 1))
        assert fn() == default + 1, name


def test_games_analysis_scan_and_pattern_unlimited_at_zero(monkeypatch):
    from nomorals.games import analysis

    def _row(i):
        return {
            "players": json.dumps([{"key": "p1"}]),
            "state": json.dumps({
                "you": {"hp": 10, "max_hp": 50},
                "house": {"hp": 0},
            }),
            "updated_at": float(i),
        }

    class _FakeDB:
        def __init__(self):
            self.calls: list[tuple[str, tuple]] = []

        def query(self, sql, params=()):
            self.calls.append((sql, params))
            return [_row(i) for i in range(5)]

    db = _FakeDB()
    monkeypatch.setattr(analysis, "_SCAN_LIMIT", 2)
    monkeypatch.setattr(analysis, "_PATTERN_LIMIT", 0)
    fights = analysis._arena_fights(db, "p1")
    assert "LIMIT ?" in db.calls[-1][0]
    assert db.calls[-1][1] == (2,)
    assert len(fights) == 5  # the fake db ignores LIMIT; the
    # pattern cap is what bounds the returned fights here
    monkeypatch.setattr(analysis, "_PATTERN_LIMIT", 2)
    assert len(analysis._arena_fights(db, "p1")) == 2
    monkeypatch.setattr(analysis, "_SCAN_LIMIT", 0)
    monkeypatch.setattr(analysis, "_PATTERN_LIMIT", 0)
    db.calls.clear()
    fights = analysis._arena_fights(db, "p1")
    assert "LIMIT" not in db.calls[-1][0]
    assert db.calls[-1][1] == ()
    assert len(fights) == 5


def test_games_mastery_score_cap_unlimited_at_zero(monkeypatch):
    from nomorals.games import mastery

    stats = {"played": 1, "won": 0, "best_score": 150}
    # Default cap 300: 10 + int(100 * 150 / 300) = 60.
    assert mastery.mastery_points("unknown_game", stats) == 60
    monkeypatch.setattr(mastery, "_DEFAULT_SCORE_CAP", 0)
    # No denominator: 10 + min(100, 150) = 110.
    assert mastery.mastery_points("unknown_game", stats) == 110
    # A game with its own cap in _GAME_SCORE_CAPS is unaffected:
    # sudoku's cap is 1400, so 10 + int(100 * 150 / 1400) = 20.
    assert mastery.mastery_points("sudoku", stats) == 20


def test_games_relay_accept_fail_unlimited_at_zero(monkeypatch):
    from nomorals.games import relay

    inst = relay.GameRelay.__new__(relay.GameRelay)
    now = time.time()
    inst._accept_fails = {"c": [now] * 5}
    assert inst._accept_blocked("c") is True
    monkeypatch.setattr(relay, "_ACCEPT_FAIL_LIMIT", 0)
    assert inst._accept_blocked("c") is False
    monkeypatch.setattr(relay, "_ACCEPT_FAIL_LIMIT", 6)
    assert inst._accept_blocked("c") is False


def test_ephemeral_notes_seal_and_burn_log_unlimited_at_zero(
        monkeypatch, tmp_path):
    from nomorals.memory import ephemeral_notes as en

    store = en.BurnNoteStore(tmp_path)
    monkeypatch.setattr(en, "MAX_NOTE_CHARS", 100)
    with pytest.raises(ValueError, match="cap is 100"):
        en.seal_note(store, "x" * 101)
    monkeypatch.setattr(en, "MAX_NOTE_CHARS", 0)
    link = en.seal_note(store, "x" * 101)
    assert link and "note_id" in link
    # Burn-log trim: 3 burns, cap 2 keeps the last 2; 0 keeps all.
    monkeypatch.setattr(en, "BURN_LOG_MAX", 2)
    for i in range(3):
        store._burn(f"n{i}", "test", now=1000.0 + i)
    assert len(store.burned_log()) == 2
    monkeypatch.setattr(en, "BURN_LOG_MAX", 0)
    for i in range(3, 6):
        store._burn(f"n{i}", "test", now=1000.0 + i)
    assert len(store.burned_log()) == 5


def test_proactive_surface_limit_unlimited_at_zero(monkeypatch):
    from nomorals.memory import proactive

    class _Memory:
        def recall(self, text, limit=None, origin=None):
            # surface() asks for limit * 2, or None at 0.
            assert limit in (None, 4, 6), limit
            return SimpleNamespace(records=[
                SimpleNamespace(score=0.9, content=f"m{i}", kind="note")
                for i in range(5)])

    assert len(proactive.surface("hello", _Memory(), limit=2)) == 2
    assert len(proactive.surface("hello", _Memory(), limit=0)) == 5
    # The limit default arg binds at import (the slice pattern),
    # so the monkeypatched default is passed explicitly.
    monkeypatch.setattr(proactive, "PROACTIVE_LIMIT", 0)
    assert len(proactive.surface(
        "hello", _Memory(), limit=proactive.PROACTIVE_LIMIT)) == 5


def test_prompt_compiler_select_demos_and_clip_unlimited_at_zero(
        monkeypatch):
    from nomorals.llm import prompt_compiler as pc

    def _ex(i, grade):
        return pc.GradedExample(inputs={"s": "x"}, output=f"o{i}",
                                grade=grade, id=f"e{i}")

    train = [_ex(0, 0.9), _ex(1, 0.8), _ex(2, 0.7),
             _ex(3, -0.5), _ex(4, -0.9)]
    demos, counters = pc._select_demos(train, 2, 1)
    assert [d.id for d in demos] == ["e0", "e1"]
    assert [c.id for c in counters] == ["e4"]
    demos, counters = pc._select_demos(train, 0, 0)
    assert [d.id for d in demos] == ["e0", "e1", "e2"]
    assert [c.id for c in counters] == ["e4", "e3"]
    # _clip: 0 = never truncate an example's output.
    assert pc._clip("x" * 10, 5) == "xxxxx […]"
    monkeypatch.setattr(pc, "MAX_EXAMPLE_CHARS", 0)
    assert pc._clip("x" * 10) == "x" * 10
    monkeypatch.setattr(pc, "MAX_EXAMPLE_CHARS", 3)
    assert pc._clip("x" * 10) == "xxx […]"


def test_guardrails_recent_ring_unlimited_at_zero(monkeypatch):
    from nomorals.llm import guardrails

    def _fill(cap):
        monkeypatch.setattr(guardrails, "_MAX_RECENT", cap)
        g = guardrails.Guardrails(bus=False)
        for i in range(3):
            g._journal(guardrails.RailFinding(
                rail="r", verdict="allow", detail=f"d{i}"), "test")
        return len(g._recent)

    assert _fill(2) == 2
    assert _fill(0) == 3


def test_decoder_materialize_limit_resolver(monkeypatch):
    from nomorals.core import decoder

    monkeypatch.delenv("NM_DECODER_MATERIALIZE_BYTES", raising=False)
    assert decoder.materialize_limit() == 33_554_432
    monkeypatch.setenv("NM_DECODER_MATERIALIZE_BYTES", "0")
    assert decoder.materialize_limit() == 0
    monkeypatch.setenv("NM_DECODER_MATERIALIZE_BYTES", "100")
    assert decoder.materialize_limit() == 100
    monkeypatch.setenv("NM_DECODER_MATERIALIZE_BYTES", "junk")
    assert decoder.materialize_limit() == 33_554_432


def test_failure_registry_status_limit(monkeypatch):
    from nomorals.core import failure_registry as fr

    monkeypatch.delenv("NM_FAILURE_STATUS_LIMIT", raising=False)
    assert fr._status_limit(None) == 20
    assert fr._status_limit(0) == 0
    assert fr._status_limit(7) == 7
    monkeypatch.setattr(fr, "_DEFAULT_LIMIT", 5)
    assert fr._status_limit(None) == 5


def test_dj_engine_taste_weights_unlimited_at_zero(monkeypatch):
    from nomorals.media import dj_engine

    def _run(cap):
        monkeypatch.setattr(dj_engine, "_TASTE_W_MAX", cap)
        model = dj_engine.LearnedTaste(weights=[10.0], bias=0.0)
        model._update([1.0], 1)
        return model._weights[0]

    assert _run(3.0) == 3.0
    assert _run(0) > 3.0


def test_composition_html_layer_unlimited_at_zero(monkeypatch):
    from nomorals.media.effects import composition

    monkeypatch.setattr(composition, "_HTML_MAX_BYTES", 10)
    with pytest.raises(composition.CompositionError, match="exceeds 10"):
        composition.Layer(kind="html", html="x" * 11)
    monkeypatch.setattr(composition, "_HTML_MAX_BYTES", 0)
    layer = composition.Layer(kind="html", html="x" * 11)
    assert len(layer.html) == 11


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # timeouts / durations / TTLs, not caps (slice-21 precedent):
    # 0 would mean "no timeout" (hang forever) or "refuse
    # everything" (a 0-second window), not "unlimited work".
    ("nomorals/core/self_heal.py", "_PROBE_TIMEOUT",
     "NM_HEAL_PROBE_TIMEOUT"),
    ("nomorals/media/picklist.py", "PICK_TTL",
     "NM_MEDIA_PICKLIST_TTL"),
    ("nomorals/media/picklist.py", "PICK_TOMBSTONE_TTL",
     "NM_MEDIA_PICKLIST_TOMBSTONE_TTL"),
    ("nomorals/media/play_album.py", "_FETCH_TIMEOUT",
     "NM_MEDIA_PLAY_ALBUM_FETCH_TIMEOUT"),
    ("nomorals/media/sources.py", "_HTTP_TIMEOUT",
     "NM_MEDIA_SOURCES_HTTP_TIMEOUT"),
    ("nomorals/media/spotify_meta.py", "_HTTP_TIMEOUT",
     "NM_MEDIA_SPOTIFY_META_HTTP_TIMEOUT"),
    ("nomorals/media/edit_engine/render3d_rust.py", "_PROVISION_TIMEOUT",
     "NM_MEDIA_RENDER3D_RUST_PROVISION_TIMEOUT"),
    ("nomorals/music/mylist.py", "TRACK_MESSAGE_TTL",
     "NM_MUSIC_MYLIST_TRACK_MESSAGE_TTL"),
    ("nomorals/music/sources.py", "SOURCE_TIMEOUT",
     "NM_MUSIC_SOURCES_SOURCE_TIMEOUT"),
    ("nomorals/llm/power.py", "_PROBE_TTL",
     "NM_LLM_POWER_PROBE_TTL"),
    # domain / math / architecture constants: 0 has no meaning as
    # "unlimited" — MERCATOR_MAX_LAT is the Web-Mercator edge,
    # MAX_COMPS is the RGBA channel count (there is no 5th
    # channel). (Slice 32 converted T5_MAX_TOKENS after all: the
    # encoder uses relative position bias, so there is no absolute
    # table capping the length — the "fixed context" claim was
    # wrong. Removed from this list; the key is
    # NM_MEDIA_T5_MAX_TOKENS.)
    ("nomorals/maps/coords.py", "MERCATOR_MAX_LAT",
     "NM_MAPS_COORDS_MERCATOR_MAX_LAT"),
    ("nomorals/media/textures/tiles.py", "MAX_COMPS",
     "NM_MEDIA_TEXTURES_TILES_MAX_COMPS"),
    # thresholds / ratios / floors: 0 flips a classification, breaks
    # the math (a scoring denominator), or zeroes a segment — it
    # never lifts a bound.
    ("nomorals/media/directed/render_critique.py", "_PLANT_DRIFT_LIMIT",
     "NM_MEDIA_DIRECTED_RENDER_CRITIQUE_PLANT_DRIFT_LIMIT"),
    ("nomorals/media/directed/render_critique.py", "_STEP_LIMIT",
     "NM_MEDIA_DIRECTED_RENDER_CRITIQUE_STEP_LIMIT"),
    ("nomorals/media/directed/validate.py", "_V_MAX_WARN",
     "NM_MEDIA_DIRECTED_VALIDATE_V_MAX_WARN"),
    ("nomorals/media/directed/validate.py", "_V_MAX_ERROR",
     "NM_MEDIA_DIRECTED_VALIDATE_V_MAX_ERROR"),
    ("nomorals/media/directed/validate.py", "_ROOT_V_MAX",
     "NM_MEDIA_DIRECTED_VALIDATE_ROOT_V_MAX"),
    ("nomorals/media/directed/motion_score.py", "_MAX_STRETCH",
     "NM_MEDIA_DIRECTED_MOTION_SCORE_MAX_STRETCH"),
    ("nomorals/media/photo_editor/effects.py", "STROKE_CHAMFER_MAX",
     "NM_MEDIA_PHOTO_EDITOR_EFFECTS_STROKE_CHAMFER_MAX"),
    ("nomorals/media/trendclip/scoring.py", "HIGH_ENERGY_MIN",
     "NM_MEDIA_TRENDCLIP_SCORING_HIGH_ENERGY_MIN"),
    ("nomorals/media/trendclip/scoring.py", "QUICK_HIT_MIN",
     "NM_MEDIA_TRENDCLIP_SCORING_QUICK_HIT_MIN"),
    ("nomorals/media/trendclip/scoring.py", "TOP_PICK_MIN",
     "NM_MEDIA_TRENDCLIP_SCORING_TOP_PICK_MIN"),
    ("nomorals/memory/proactive.py", "PROACTIVE_THRESHOLD",
     "NM_MEMORY_PROACTIVE_THRESHOLD"),
    ("nomorals/shows/scheduling.py", "MIN_INTERVAL_SECONDS",
     "NM_SHOWS_MIN_INTERVAL_SECONDS"),
    ("nomorals/llm/local_server.py", "_LORA_MAX_BASE_FRACTION",
     "NM_LLM_LOCAL_SERVER_LORA_MAX_BASE_FRACTION"),
    ("nomorals/llm/providers/openai_compat.py", "_IN_LEG_RETRY_AFTER_MAX_S",
     "NM_LLM_OPENAI_COMPAT_IN_LEG_RETRY_AFTER_MAX_S"),
    ("nomorals/maps/routing.py", "SEAM_JOIN_MAX_M",
     "NM_MAPS_ROUTING_SEAM_JOIN_MAX_M"),
    ("nomorals/maps/routing.py", "CORRIDOR_WIDEN_MAX_DEG",
     "NM_MAPS_ROUTING_CORRIDOR_WIDEN_MAX_DEG"),
    # no unlimited representation: SamplingParams.clamped()
    # (llm/base.py) forces max(1, max_tokens), so 0 collapses to a
    # 1-token reply; to_openai() always sends max_tokens. None
    # support is out of slice scope.
    ("nomorals/llm/adjudicate.py", "_JUDGE_MAX_TOKENS",
     "NM_LLM_ADJUDICATE_JUDGE_MAX_TOKENS"),
    # RATE_LIMIT_PER_HOUR was here (definition-only legacy); slice
    # 29 deleted the constant - see test_caps_slice29.
)


# EXCLUDED_BUT_KEY_REGISTERED was here with one entry: the spawn
# actor default DEFAULT_MAX_ACTORS (definition-only legacy, key
# NM_MEDIA_SPAWN_MAX_ACTORS already registered elsewhere). Slice 29
# deleted the constant, so the tuple and its still-exists test are
# gone too - see test_caps_slice29.


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    import re

    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key
