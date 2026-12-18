"""Caps sweep, slice 33: cap sweep round 11 — the unregistered-knob
tranche (registration-only) + the parties track-limit freeze fix.

Re-measurement first: the union scan still shows 187 enforced
constants, but probing proved every one of them is either a seam
(a module constant that is only the fallback default for an
already-registered, env-read knob) or an exclusion with evidence
(timeouts / TTLs / thresholds / fractions / physical-format
limits / clamps whose 0 cannot mean unlimited / page sizes /
sentinels). The full per-item verdict is in
docs/CAPS_SWEEP_SLICE33.md. The genuine remaining caps were
40 env-driven knobs that no slice had ever registered — every one
verified at its enforcement point (default, env override, 0 =
unlimited) — plus the 2 scheduler knobs, found already registered
in nomorals.agents.limits (their specs are asserted below, not
re-registered):

* tools 1 (tool result chars)
* mesh 1 (task payload bytes, protective)
* social 1 (webnav live sessions)
* workspace 2 (inbox total + per-file bytes, protective)
* music 1 (lyric-video QA bytes)
* plugins 2 (unpacked + download bytes, protective)
* ta 2 (evidence field chars, max bars)
* travel 1 (refresh row ceiling)
* webgames 1 (slot ceiling)
* relay 3 (board limit, reason cap, comment preview)
* preferences 3 (rank limit, signals limit, reader max adjustment)
* games 2 (onboarding boost caps, XP + coins)
* accounts 1 (account list cap)
* autonomy 1 (project steps per tick)
* characters 2 (max memories, max reflections)
* scheduler 0 new — run-history limit and result limit were
  already registered in nomorals.agents.limits (protective)
* community 1 (party track-request limit — also the one
  behavioural fix this slice: the old module-level env read froze
  the knob at import, so it now resolves at call time)
* commitments 1, decisions 1, focus 1 (list caps)
* planning 4 (list, MC iterations, MC steps, failures)
* people 2 (max results, max notes), identity 1, life 1
  (max results)
* family 2, household 2 (list + audit caps)

Registry: 954 -> 994 caps (unlimited 224 -> 256, protective
274 -> 279, areas 81 -> 96).
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from collections import Counter
from types import SimpleNamespace

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute-or-None, env key, default, protective, area).
# attribute is None for keys whose registration is not bound to a
# module constant: all 40 new keys are registration-only (their resolvers
# already read env at call time) except the parties track limit,
# whose module constant IS the registered value.
SLICE33_SPECS: tuple[tuple[str, str | None, str, int | float, bool, str], ...] = (
    # tools (1)
    ("nomorals.tools.registry", None,
     "NM_TOOL_MAX_RESULT_CHARS", 200_000, False, "tools"),
    # mesh (1)
    ("nomorals.mesh.tasks", None,
     "NM_MESH_MAX_PAYLOAD_BYTES", 1_048_576, True, "mesh"),
    # social (1)
    ("nomorals.social.chat.webnav", None,
     "NM_WEBNAV_MAX_SESSIONS", 0, False, "social"),
    # workspace (2)
    ("nomorals.workspace.inbox", None,
     "NM_WORKSPACE_INBOX_MAX_BYTES", 2_147_483_648, True, "workspace"),
    ("nomorals.workspace.inbox", None,
     "NM_WORKSPACE_INBOX_MAX_FILE_BYTES", 52_428_800, True, "workspace"),
    # music (1)
    ("nomorals.music.lyric_video.common", None,
     "NM_LYRIC_VIDEO_MAX_BYTES", 0, False, "music"),
    # plugins (2)
    ("nomorals.plugins.registry", None,
     "NM_PLUGIN_MAX_BYTES", 104_857_600, True, "plugins"),
    ("nomorals.plugins.registry", None,
     "NM_PLUGIN_MAX_DOWNLOAD_BYTES", 104_857_600, True, "plugins"),
    # ta (2) — registered in the TA_CAPS table
    ("nomorals.ta.caps", None,
     "NM_TA_EVIDENCE_MAX_CHARS", 0, False, "ta"),
    ("nomorals.ta.caps", None,
     "NM_TA_MAX_BARS", 0, False, "ta"),
    # travel (1)
    ("nomorals.travel.refresh", None,
     "NM_TRAVEL_REFRESH_MAX_ROWS", 0, False, "travel"),
    # webgames (1)
    ("nomorals.webgames.runner", None,
     "NM_WEBGAMES_MAX_SLOTS", 0, False, "webgames"),
    # relay (3)
    ("nomorals.relay.config", None,
     "NM_RELAY_BOARD_LIMIT", 0, False, "relay"),
    ("nomorals.relay.config", None,
     "NM_RELAY_REASON_CAP", 500, False, "relay"),
    ("nomorals.relay.config", None,
     "NM_RELAY_COMMENT_PREVIEW", 500, False, "relay"),
    # preferences (3) — registered in the PREFS_CAPS table
    ("nomorals.preferences.caps", None,
     "NM_PREFS_RANK_LIMIT", 0, False, "preferences"),
    ("nomorals.preferences.caps", None,
     "NM_PREFS_SIGNALS_LIMIT", 0, False, "preferences"),
    ("nomorals.preferences.caps", None,
     "NM_PREFS_READER_MAX_ADJ", 0.0, False, "preferences"),
    # games (2)
    ("nomorals.games.onboarding", None,
     "NM_GAMES_ONBOARDING_BOOST_CAP_XP", 0, False, "games"),
    ("nomorals.games.onboarding", None,
     "NM_GAMES_ONBOARDING_BOOST_CAP_COINS", 0, False, "games"),
    # accounts (1)
    ("nomorals.tools.accounts", None,
     "NM_ACCOUNTS_MAX_LIST", 0, False, "accounts"),
    # autonomy (1)
    ("nomorals.agents.cognition", None,
     "NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK", 0, False, "autonomy"),
    # characters (2)
    ("nomorals.characters.character", None,
     "NM_CHARACTERS_MAX_MEMORIES", 0, False, "characters"),
    ("nomorals.characters.character", None,
     "NM_CHARACTERS_MAX_REFLECTIONS", 0, False, "characters"),
    # scheduler (2)
    ("nomorals.agents.limits", None,
     "NM_SCHEDULER_RUN_HISTORY_LIMIT", 200, True, "scheduler"),
    ("nomorals.agents.limits", None,
     "NM_SCHEDULER_RESULT_LIMIT", 2000, True, "scheduler"),
    # community (1) — the one bound constant
    ("nomorals.community.parties", "TRACK_REQUEST_LIMIT",
     "NM_PARTY_TRACK_REQUEST_LIMIT", 0, False, "community"),
    # commitments (1)
    ("nomorals.commitments.service", None,
     "NM_COMMITMENTS_MAX_LIST", 0, False, "commitments"),
    # decisions (1)
    ("nomorals.decisions.service", None,
     "NM_DECISIONS_MAX_LIST", 0, False, "decisions"),
    # focus (1)
    ("nomorals.focus.service", None,
     "NM_FOCUS_MAX_LIST", 0, False, "focus"),
    # planning (4) — registered in the PLANNING_CAPS table
    ("nomorals.planning.caps", None,
     "NM_PLANNING_MAX_LIST", 0, False, "planning"),
    ("nomorals.planning.caps", None,
     "NM_PLANNING_MAX_MC_ITERATIONS", 0, False, "planning"),
    ("nomorals.planning.caps", None,
     "NM_PLANNING_MAX_MC_STEPS", 0, False, "planning"),
    ("nomorals.planning.caps", None,
     "NM_PLANNING_MAX_FAILURES", 0, False, "planning"),
    # people (2)
    ("nomorals.people.service", None,
     "NM_PEOPLE_MAX_RESULTS", 0, False, "people"),
    ("nomorals.people.service", None,
     "NM_PEOPLE_MAX_NOTES", 0, False, "people"),
    # identity (1)
    ("nomorals.identity.service", None,
     "NM_IDENTITY_MAX_RESULTS", 0, False, "identity"),
    # life (1)
    ("nomorals.life.service", None,
     "NM_LIFE_MAX_RESULTS", 0, False, "life"),
    # family (2)
    ("nomorals.cmdline.commands.family", None,
     "NM_FAMILY_MAX_LIST", 0, False, "family"),
    ("nomorals.cmdline.commands.family", None,
     "NM_FAMILY_MAX_AUDIT", 0, False, "family"),
    # household (2)
    ("nomorals.household.service", None,
     "NM_HOUSEHOLD_MAX_LIST", 0, False, "household"),
    ("nomorals.household.service", None,
     "NM_HOUSEHOLD_MAX_AUDIT", 0, False, "household"),
)

#: Specs bound to a module constant (the fresh-interpreter probes).
BOUND_SPECS = tuple(s for s in SLICE33_SPECS if s[1] is not None)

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
    "identity": 1, "life": 1, "chat-jobs": 1,
}


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice33():
    """954 -> 994: +1 tools, +1 mesh, +1 social, +2 workspace,
    +1 music, +2 plugins, +2 ta, +1 travel, +1 webgames, +3 relay,
    +3 preferences, +2 games, +1 accounts, +1 autonomy,
    +2 characters, +1 community, +1 commitments,
    +1 decisions, +1 focus, +4 planning, +2 people, +1 identity,
    +1 life, +2 family, +2 household (the 2 scheduler knobs were
    already registered, so they add 0). Unlimited 224 -> 256 (every
    new key except the eight finite-default ones defaults to 0);
    protective 274 -> 279 (mesh payload, inbox total + per-file,
    plugin unpacked + download).

    Post-33 (slice 49 re-pin): 999 -> 1001 — NM_CHAT_JOB_MAX_ELAPSED_S
    (slice 36, chat-jobs, default 0) and NM_DOCUMENTS_READ_MAX_CHARS
    (slice 45, documents, default 0). Unlimited 257 -> 260: those two
    plus NM_SKILL_MAX_DESCRIPTION flipped finite -> 0 by slice 44
    (align skill enforcement defaults with documented settings).
    Protective stays 279 (neither new key is protective).
    Re-pinned slice 89: live registry is 1015 / 265 / 284. Slice 89
    adds the 5 owner modules the slice-19 guard caught (chat_jobs,
    games arcade/cards, leagues, tournaments_seasons), surfacing 7
    previously hidden games caps (+7 games, +2 unlimited:
    OFFLINE_HOURS and BANK_SIZE default 0). Protective 284 on the rebased tree.
    Rebase onto main 7b6a339: re-derived live as 1015 / 265 / 284
    (games 36, agents 137) — the pre-89 live totals on this chain
    are 1007 / 262 / 284, so +8 count (+7 surfaced caps +1
    phone-osint cap, NM_AGENTS_PHONE_PRESENCE_LIMIT, default 0)
    and +3 unlimited (+2 surfaced +1 phone-osint).
    """
    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice33_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE33_SPECS) == 42
    for module, _attr, key, default, protective, area in SLICE33_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice33_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar in SLICE33_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    # The two plugin keys were already in _ENV_MAP as settings
    # paths ("plugins.max_bytes" / "plugins.max_download_bytes");
    # every key this slice adds uses the direct: form — except
    # NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK, which has a real
    # Settings field (autonomy.max_project_steps_per_tick): its
    # direct: entry shadowed the generic NM_AUTONOMY_<FIELD> mapping
    # and load_settings silently dropped the env var (slice 49), so
    # it maps to the dotted field instead.
    for _m, _a, key, _d, _p, _ar in SLICE33_SPECS:
        if key in ("NM_PLUGIN_MAX_BYTES", "NM_PLUGIN_MAX_DOWNLOAD_BYTES",
                   "NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK"):
            continue
        assert _ENV_MAP[key].startswith("direct:"), key
    assert _ENV_MAP["NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK"] == \
        "autonomy.max_project_steps_per_tick"


def test_owner_modules_cover_slice33():
    for module, _attr, _key, _d, _p, _ar in SLICE33_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice33_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE33_SPECS:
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

# ── registration-only resolvers ──────────────────────────────────────

def test_tool_max_result_chars_resolver(monkeypatch):
    """Tool result chars: default 200000; 0 = unlimited (no cap —
    _maybe_truncate returns the whole result at limit <= 0)."""
    from nomorals.tools.registry import (
        _default_max_result_chars, _maybe_truncate)

    monkeypatch.delenv("NM_TOOL_MAX_RESULT_CHARS", raising=False)
    assert _default_max_result_chars() == 200_000
    monkeypatch.setenv("NM_TOOL_MAX_RESULT_CHARS", "5")
    assert _default_max_result_chars() == 5
    monkeypatch.setenv("NM_TOOL_MAX_RESULT_CHARS", "0")
    assert _default_max_result_chars() == 0
    assert _maybe_truncate("x" * 10, 0) == "x" * 10
    assert _maybe_truncate("x" * 10, 5) != "x" * 10


def test_mesh_payload_limit_resolver(monkeypatch):
    """Mesh payload: default 1 MiB; 0 = unlimited; oversize raises
    at dispatch (the guard is ``if _limit and size > _limit``)."""
    from nomorals.mesh.tasks import _payload_limit

    monkeypatch.delenv("NM_MESH_MAX_PAYLOAD_BYTES", raising=False)
    assert _payload_limit() == 1_048_576
    monkeypatch.setenv("NM_MESH_MAX_PAYLOAD_BYTES", "7")
    assert _payload_limit() == 7
    monkeypatch.setenv("NM_MESH_MAX_PAYLOAD_BYTES", "0")
    assert _payload_limit() == 0


def test_webnav_max_sessions_resolver(monkeypatch):
    """Webnav sessions: default 0 = unlimited (no semaphore); a
    positive value bounds live Chromium sessions."""
    from nomorals.social.chat.webnav import (
        _nav_slot_semaphore, max_nav_sessions)

    monkeypatch.delenv("NM_WEBNAV_MAX_SESSIONS", raising=False)
    assert max_nav_sessions() == 0
    assert _nav_slot_semaphore() is None
    monkeypatch.setenv("NM_WEBNAV_MAX_SESSIONS", "3")
    assert max_nav_sessions() == 3
    assert _nav_slot_semaphore() is not None
    monkeypatch.setenv("NM_WEBNAV_MAX_SESSIONS", "0")
    assert max_nav_sessions() == 0
    assert _nav_slot_semaphore() is None


def test_workspace_inbox_caps_resolvers(monkeypatch):
    """Inbox intake ceilings: per-file 50 MiB, whole-inbox 2 GiB;
    0 = unlimited on both."""
    from nomorals.workspace.inbox import max_file_bytes, max_inbox_bytes

    monkeypatch.delenv("NM_WORKSPACE_INBOX_MAX_FILE_BYTES", raising=False)
    monkeypatch.delenv("NM_WORKSPACE_INBOX_MAX_BYTES", raising=False)
    assert max_file_bytes() == 52_428_800
    assert max_inbox_bytes() == 2_147_483_648
    monkeypatch.setenv("NM_WORKSPACE_INBOX_MAX_FILE_BYTES", "7")
    monkeypatch.setenv("NM_WORKSPACE_INBOX_MAX_BYTES", "9")
    assert max_file_bytes() == 7
    assert max_inbox_bytes() == 9
    monkeypatch.setenv("NM_WORKSPACE_INBOX_MAX_FILE_BYTES", "0")
    monkeypatch.setenv("NM_WORKSPACE_INBOX_MAX_BYTES", "0")
    assert max_file_bytes() == 0
    assert max_inbox_bytes() == 0


def test_lyric_video_max_bytes_resolver(monkeypatch):
    """Lyric-video QA gate: default 0 = unlimited; opt in with a
    byte value (e.g. the 50 MiB Telegram limit)."""
    from nomorals.music.lyric_video import lyric_video_max_bytes

    monkeypatch.delenv("NM_LYRIC_VIDEO_MAX_BYTES", raising=False)
    assert lyric_video_max_bytes() == 0
    monkeypatch.setenv("NM_LYRIC_VIDEO_MAX_BYTES", "52428800")
    assert lyric_video_max_bytes() == 52_428_800
    monkeypatch.setenv("NM_LYRIC_VIDEO_MAX_BYTES", "0")
    assert lyric_video_max_bytes() == 0


def test_plugin_caps_resolvers(monkeypatch):
    """Plugin size caps: both default 100 MiB; 0 = unlimited.
    shipping.py shares the NM_PLUGIN_MAX_BYTES knob."""
    from nomorals.plugins.registry import (
        max_download_bytes, max_plugin_bytes)

    monkeypatch.delenv("NM_PLUGIN_MAX_BYTES", raising=False)
    monkeypatch.delenv("NM_PLUGIN_MAX_DOWNLOAD_BYTES", raising=False)
    assert max_plugin_bytes() == 104_857_600
    assert max_download_bytes() == 104_857_600
    monkeypatch.setenv("NM_PLUGIN_MAX_BYTES", "7")
    monkeypatch.setenv("NM_PLUGIN_MAX_DOWNLOAD_BYTES", "9")
    assert max_plugin_bytes() == 7
    assert max_download_bytes() == 9
    monkeypatch.setenv("NM_PLUGIN_MAX_BYTES", "0")
    monkeypatch.setenv("NM_PLUGIN_MAX_DOWNLOAD_BYTES", "0")
    assert max_plugin_bytes() == 0
    assert max_download_bytes() == 0


def test_ta_resolvers(monkeypatch):
    """TA evidence chars (0 = no truncation) and max bars (0 =
    unlimited fetch)."""
    from nomorals.ta.evidence import _cap as _ta_cap, _max_chars
    from nomorals.ta.feeds import _max_bars

    monkeypatch.delenv("NM_TA_EVIDENCE_MAX_CHARS", raising=False)
    monkeypatch.delenv("NM_TA_MAX_BARS", raising=False)
    assert _max_chars() == 0
    assert _ta_cap("x" * 10, _max_chars()) == "x" * 10
    assert _max_bars(100) == 100
    monkeypatch.setenv("NM_TA_EVIDENCE_MAX_CHARS", "5")
    monkeypatch.setenv("NM_TA_MAX_BARS", "10")
    assert _max_chars() == 5
    assert _ta_cap("x" * 10, _max_chars()) == "x" * 5
    assert _max_bars(100) == 10
    monkeypatch.setenv("NM_TA_EVIDENCE_MAX_CHARS", "0")
    monkeypatch.setenv("NM_TA_MAX_BARS", "0")
    assert _max_chars() == 0
    assert _max_bars(100) == 100


def test_travel_refresh_max_rows_resolver(monkeypatch):
    """Travel refresh row ceiling: default 0 = no ceiling."""
    from nomorals.travel.refresh import configured_max_rows

    monkeypatch.delenv("NM_TRAVEL_REFRESH_MAX_ROWS", raising=False)
    assert configured_max_rows() == 0
    monkeypatch.setenv("NM_TRAVEL_REFRESH_MAX_ROWS", "5000")
    assert configured_max_rows() == 5000
    monkeypatch.setenv("NM_TRAVEL_REFRESH_MAX_ROWS", "0")
    assert configured_max_rows() == 0


def test_webgames_slots_resolver(monkeypatch):
    """Webgames slots: default 0 = unlimited; a set ceiling clamps
    the requested count."""
    from nomorals.webgames.runner import RunConfig, max_slots_setting

    monkeypatch.delenv("NM_WEBGAMES_MAX_SLOTS", raising=False)
    assert max_slots_setting() == 0
    assert RunConfig().slots_allowed(5) == 5
    monkeypatch.setenv("NM_WEBGAMES_MAX_SLOTS", "2")
    assert max_slots_setting() == 2
    assert RunConfig().slots_allowed(5) == 2
    monkeypatch.setenv("NM_WEBGAMES_MAX_SLOTS", "0")
    assert max_slots_setting() == 0
    assert RunConfig().slots_allowed(5) == 5


def test_relay_caps_resolvers(monkeypatch):
    """Relay board/reason/preview: board 0 = all tickets, reason and
    preview 500 chars with 0 = whole text."""
    from nomorals.relay.config import RelayConfig

    cfg = RelayConfig.from_env({})
    assert cfg.board_limit == 0
    assert cfg.reason_cap == 500
    assert cfg.comment_preview == 500
    assert cfg.clip_reason("r" * 600) == "r" * 500
    assert cfg.clip_preview("c" * 600).startswith("c" * 500)
    cfg = RelayConfig.from_env({
        "NM_RELAY_BOARD_LIMIT": "3",
        "NM_RELAY_REASON_CAP": "7",
        "NM_RELAY_COMMENT_PREVIEW": "9",
    })
    assert cfg.board_limit == 3
    assert cfg.reason_cap == 7
    assert cfg.comment_preview == 9
    assert cfg.clip_reason("r" * 600) == "r" * 7
    cfg = RelayConfig.from_env({
        "NM_RELAY_BOARD_LIMIT": "0",
        "NM_RELAY_REASON_CAP": "0",
        "NM_RELAY_COMMENT_PREVIEW": "0",
    })
    assert cfg.board_limit == 0
    assert cfg.clip_reason("r" * 600) == "r" * 600
    assert cfg.clip_preview("c" * 600) == "c" * 600


def test_prefs_caps_resolvers(monkeypatch):
    """Preferences display limits (0 = unlimited) and the reader
    adjustment clamp (0.0 = unlimited)."""
    from nomorals.preferences.config import (
        rank_limit, reader_max_adj, signals_limit)

    monkeypatch.delenv("NM_PREFS_RANK_LIMIT", raising=False)
    monkeypatch.delenv("NM_PREFS_SIGNALS_LIMIT", raising=False)
    monkeypatch.delenv("NM_PREFS_READER_MAX_ADJ", raising=False)
    assert rank_limit() == 0
    assert signals_limit() == 0
    assert reader_max_adj() == 0.0
    monkeypatch.setenv("NM_PREFS_RANK_LIMIT", "7")
    monkeypatch.setenv("NM_PREFS_SIGNALS_LIMIT", "9")
    monkeypatch.setenv("NM_PREFS_READER_MAX_ADJ", "0.25")
    assert rank_limit() == 7
    assert signals_limit() == 9
    assert reader_max_adj() == 0.25
    monkeypatch.setenv("NM_PREFS_RANK_LIMIT", "0")
    monkeypatch.setenv("NM_PREFS_SIGNALS_LIMIT", "0")
    monkeypatch.setenv("NM_PREFS_READER_MAX_ADJ", "0")
    assert rank_limit() == 0
    assert signals_limit() == 0
    assert reader_max_adj() == 0.0


def test_games_boost_caps_resolvers(monkeypatch):
    """Onboarding boost caps: unset / 0 = unlimited, a positive
    integer is a flat daily cap, 'decay' is the legacy schedule."""
    from nomorals.games.onboarding import (
        boost_cap_coins, boost_cap_xp, resolve_boost_cap)

    monkeypatch.delenv("NM_GAMES_ONBOARDING_BOOST_CAP_XP", raising=False)
    monkeypatch.delenv("NM_GAMES_ONBOARDING_BOOST_CAP_COINS", raising=False)
    assert resolve_boost_cap("NM_GAMES_ONBOARDING_BOOST_CAP_XP") is None
    assert boost_cap_xp(1) is None
    assert boost_cap_coins(1) is None
    monkeypatch.setenv("NM_GAMES_ONBOARDING_BOOST_CAP_XP", "500")
    monkeypatch.setenv("NM_GAMES_ONBOARDING_BOOST_CAP_COINS", "700")
    assert resolve_boost_cap("NM_GAMES_ONBOARDING_BOOST_CAP_XP") == 500
    assert boost_cap_xp(1) == 500
    assert boost_cap_coins(1) == 700
    monkeypatch.setenv("NM_GAMES_ONBOARDING_BOOST_CAP_XP", "decay")
    assert resolve_boost_cap("NM_GAMES_ONBOARDING_BOOST_CAP_XP") == "decay"
    monkeypatch.setenv("NM_GAMES_ONBOARDING_BOOST_CAP_XP", "0")
    monkeypatch.setenv("NM_GAMES_ONBOARDING_BOOST_CAP_COINS", "0")
    assert resolve_boost_cap("NM_GAMES_ONBOARDING_BOOST_CAP_XP") is None
    assert boost_cap_xp(1) is None
    assert boost_cap_coins(1) is None


def test_accounts_max_list_resolver(monkeypatch):
    """Account list cap: 0 = all (the default)."""
    from nomorals.tools.accounts import _env_cap

    monkeypatch.delenv("NM_ACCOUNTS_MAX_LIST", raising=False)
    assert _env_cap("NM_ACCOUNTS_MAX_LIST") == 0
    monkeypatch.setenv("NM_ACCOUNTS_MAX_LIST", "7")
    assert _env_cap("NM_ACCOUNTS_MAX_LIST") == 7
    monkeypatch.setenv("NM_ACCOUNTS_MAX_LIST", "0")
    assert _env_cap("NM_ACCOUNTS_MAX_LIST") == 0


def test_autonomy_max_project_steps_resolver(monkeypatch):
    """Autonomy project steps per tick: settings win, else the env
    knob, else 0 = unlimited."""
    from nomorals.autonomy.knobs import knob_int

    monkeypatch.delenv("NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK",
                       raising=False)
    assert knob_int(None, "max_project_steps_per_tick", 0) == 0
    monkeypatch.setenv("NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK", "7")
    assert knob_int(None, "max_project_steps_per_tick", 0) == 7
    settings = SimpleNamespace(
        autonomy=SimpleNamespace(max_project_steps_per_tick=9))
    assert knob_int(settings, "max_project_steps_per_tick", 0) == 9
    monkeypatch.setenv("NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK", "0")
    assert knob_int(None, "max_project_steps_per_tick", 0) == 0


def test_characters_caps_resolvers(monkeypatch):
    """Character memory/reflection caps: default unlimited (None);
    0 also means unlimited; a positive value trims."""
    from nomorals.characters.character import max_memories, max_reflections

    monkeypatch.delenv("NM_CHARACTERS_MAX_MEMORIES", raising=False)
    monkeypatch.delenv("NM_CHARACTERS_MAX_REFLECTIONS", raising=False)
    assert max_memories() is None
    assert max_reflections() is None
    monkeypatch.setenv("NM_CHARACTERS_MAX_MEMORIES", "5")
    monkeypatch.setenv("NM_CHARACTERS_MAX_REFLECTIONS", "7")
    assert max_memories() == 5
    assert max_reflections() == 7
    monkeypatch.setenv("NM_CHARACTERS_MAX_MEMORIES", "0")
    monkeypatch.setenv("NM_CHARACTERS_MAX_REFLECTIONS", "0")
    assert max_memories() is None
    assert max_reflections() is None


def test_scheduler_history_and_result_limits():
    """Scheduler run-history pruning and stored-result truncation:
    cap 2 keeps 2 rows, cap 0 keeps everything; result limit 5
    keeps 5 chars, 0 keeps the whole result."""
    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    ns = SimpleNamespace(db=db)
    Scheduler._ensure_tables(ns)
    for i in range(5):
        db.execute(
            "INSERT INTO schedule_runs (id, job_id, started_at, finished_at, seconds, ok, result, retry_attempt, trigger_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (f"r{i}", "j", float(i), float(i), 1.0, 1, "ok", 0, "tick"),
        )
    assert db.query("SELECT COUNT(*) AS n FROM schedule_runs")[0]["n"] == 5
    Scheduler._prune_runs(SimpleNamespace(db=db, run_history_limit=2), "j")
    assert db.query("SELECT COUNT(*) AS n FROM schedule_runs")[0]["n"] == 2
    db.execute("DELETE FROM schedule_runs")
    for i in range(5):
        db.execute(
            "INSERT INTO schedule_runs (id, job_id, started_at, finished_at, seconds, ok, result, retry_attempt, trigger_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (f"r{i}", "j", float(i), float(i), 1.0, 1, "ok", 0, "tick"),
        )
    Scheduler._prune_runs(SimpleNamespace(db=db, run_history_limit=0), "j")
    assert db.query("SELECT COUNT(*) AS n FROM schedule_runs")[0]["n"] == 5
    assert Scheduler._truncate_result(
        SimpleNamespace(result_limit=5), "x" * 10) == "x" * 5
    assert Scheduler._truncate_result(
        SimpleNamespace(result_limit=0), "x" * 10) == "x" * 10


def test_party_track_request_limit_resolver(monkeypatch):
    """Parties track-request limit: the slice-33 freeze fix — the
    knob now resolves at call time, so changing the env between
    calls changes the answer without a reimport."""
    from nomorals.community.parties import track_request_limit

    monkeypatch.delenv("NM_PARTY_TRACK_REQUEST_LIMIT", raising=False)
    assert track_request_limit() == 0
    monkeypatch.setenv("NM_PARTY_TRACK_REQUEST_LIMIT", "2")
    assert track_request_limit() == 2
    monkeypatch.setenv("NM_PARTY_TRACK_REQUEST_LIMIT", "0")
    assert track_request_limit() == 0
    monkeypatch.setenv("NM_PARTY_TRACK_REQUEST_LIMIT", "5")
    assert track_request_limit() == 5


def test_service_list_caps_resolvers(monkeypatch):
    """Commitments / decisions / focus / household list caps:
    0 = all (the default); _capped truncates only when set."""
    from nomorals.commitments.service import _capped as _c_capped
    from nomorals.commitments.service import _env_cap as _c_cap
    from nomorals.decisions.service import _env_cap as _d_cap
    from nomorals.focus.service import _env_cap as _f_cap
    from nomorals.household.service import _env_cap as _h_cap

    for key in ("NM_COMMITMENTS_MAX_LIST", "NM_DECISIONS_MAX_LIST",
                "NM_FOCUS_MAX_LIST", "NM_HOUSEHOLD_MAX_LIST"):
        monkeypatch.delenv(key, raising=False)
    assert _c_cap("NM_COMMITMENTS_MAX_LIST") == 0
    assert _d_cap("NM_DECISIONS_MAX_LIST") == 0
    assert _f_cap("NM_FOCUS_MAX_LIST") == 0
    assert _h_cap("NM_HOUSEHOLD_MAX_LIST") == 0
    monkeypatch.setenv("NM_COMMITMENTS_MAX_LIST", "7")
    monkeypatch.setenv("NM_DECISIONS_MAX_LIST", "7")
    monkeypatch.setenv("NM_FOCUS_MAX_LIST", "7")
    monkeypatch.setenv("NM_HOUSEHOLD_MAX_LIST", "7")
    assert _c_cap("NM_COMMITMENTS_MAX_LIST") == 7
    assert _d_cap("NM_DECISIONS_MAX_LIST") == 7
    assert _f_cap("NM_FOCUS_MAX_LIST") == 7
    assert _h_cap("NM_HOUSEHOLD_MAX_LIST") == 7
    assert _c_capped([1, 2, 3], 0) == ([1, 2, 3], False)
    assert _c_capped([1, 2, 3], 2) == ([1, 2], True)


def test_planning_caps_resolvers(monkeypatch):
    """Planning list / MC / failures caps: all default 0 =
    unlimited (or no clamp, for iterations)."""
    from nomorals.planning.config import (
        cap_list, max_failures, max_list, mc_max_iterations,
        mc_max_steps)

    for key in ("NM_PLANNING_MAX_LIST", "NM_PLANNING_MAX_MC_ITERATIONS",
                "NM_PLANNING_MAX_MC_STEPS", "NM_PLANNING_MAX_FAILURES"):
        monkeypatch.delenv(key, raising=False)
    assert max_list() == 0
    assert mc_max_iterations() == 0
    assert mc_max_steps() == 0
    assert max_failures() == 0
    assert cap_list([1, 2, 3]) == ([1, 2, 3], False)
    monkeypatch.setenv("NM_PLANNING_MAX_LIST", "2")
    monkeypatch.setenv("NM_PLANNING_MAX_MC_ITERATIONS", "100")
    monkeypatch.setenv("NM_PLANNING_MAX_MC_STEPS", "50")
    monkeypatch.setenv("NM_PLANNING_MAX_FAILURES", "3")
    assert max_list() == 2
    assert mc_max_iterations() == 100
    assert mc_max_steps() == 50
    assert max_failures() == 3
    assert cap_list([1, 2, 3]) == ([1, 2], True)
    monkeypatch.setenv("NM_PLANNING_MAX_LIST", "0")
    assert max_list() == 0


def test_people_identity_life_caps_resolvers(monkeypatch):
    """People / identity / life result caps: 0 = all (the
    default)."""
    from nomorals.identity.service import identity_config
    from nomorals.life.service import life_config
    from nomorals.people.service import people_config

    for key in ("NM_PEOPLE_MAX_RESULTS", "NM_PEOPLE_MAX_NOTES",
                "NM_IDENTITY_MAX_RESULTS", "NM_LIFE_MAX_RESULTS"):
        monkeypatch.delenv(key, raising=False)
    assert people_config()["max_results"] == 0
    assert people_config()["max_notes"] == 0
    assert identity_config()["max_results"] == 0
    assert life_config()["max_results"] == 0
    monkeypatch.setenv("NM_PEOPLE_MAX_RESULTS", "7")
    monkeypatch.setenv("NM_PEOPLE_MAX_NOTES", "9")
    monkeypatch.setenv("NM_IDENTITY_MAX_RESULTS", "11")
    monkeypatch.setenv("NM_LIFE_MAX_RESULTS", "13")
    assert people_config()["max_results"] == 7
    assert people_config()["max_notes"] == 9
    assert identity_config()["max_results"] == 11
    assert life_config()["max_results"] == 13


def test_family_household_caps_resolvers(monkeypatch):
    """Family / household list + audit caps: 0 = all (the
    default)."""
    from nomorals.cmdline.commands.family import _cap as _fam_cap
    from nomorals.household.service import _env_cap as _hh_cap

    for key in ("NM_FAMILY_MAX_LIST", "NM_FAMILY_MAX_AUDIT",
                "NM_HOUSEHOLD_MAX_LIST", "NM_HOUSEHOLD_MAX_AUDIT"):
        monkeypatch.delenv(key, raising=False)
    assert _fam_cap("NM_FAMILY_MAX_LIST") == 0
    assert _fam_cap("NM_FAMILY_MAX_AUDIT") == 0
    assert _hh_cap("NM_HOUSEHOLD_MAX_LIST") == 0
    assert _hh_cap("NM_HOUSEHOLD_MAX_AUDIT") == 0
    monkeypatch.setenv("NM_FAMILY_MAX_LIST", "7")
    monkeypatch.setenv("NM_FAMILY_MAX_AUDIT", "9")
    monkeypatch.setenv("NM_HOUSEHOLD_MAX_LIST", "11")
    monkeypatch.setenv("NM_HOUSEHOLD_MAX_AUDIT", "13")
    assert _fam_cap("NM_FAMILY_MAX_LIST") == 7
    assert _fam_cap("NM_FAMILY_MAX_AUDIT") == 9
    assert _hh_cap("NM_HOUSEHOLD_MAX_LIST") == 11
    assert _hh_cap("NM_HOUSEHOLD_MAX_AUDIT") == 13


# ── behavioural 0-probes ─────────────────────────────────────────────

def test_party_track_cap_binds_and_zero_unlimits(monkeypatch, tmp_path):
    """Parties track-request cap, end to end: at cap 2 a member's
    third request is refused (and named in the outbox); at 0 the
    same member queues a third track. The knob resolves at call
    time, so the env change between the two halves takes effect
    without a reimport (the slice-33 freeze fix)."""
    import time

    from nomorals.community.events import EventStore
    from nomorals.community.parties import PartyManager, PartyStore

    def _manager(gid):
        store = PartyStore(tmp_path / gid)
        events = EventStore(tmp_path / f"{gid}-events")
        return PartyManager(store=store, event_store=events)

    now = time.time()
    monkeypatch.setenv("NM_PARTY_TRACK_REQUEST_LIMIT", "2")
    m = _manager("telegram:111")
    party = m.create_party("telegram:111", "Friday", now - 60, host="alice")
    assert party is not None
    assert m.start_party(party) is True
    assert m.request_track(party, "alice", "Song A") is not None
    assert m.request_track(party, "alice", "Song B") is not None
    assert m.request_track(party, "alice", "Song C") is None
    assert any("request cap reached (2)" in t for t in party.outbox)
    monkeypatch.setenv("NM_PARTY_TRACK_REQUEST_LIMIT", "0")
    assert m.request_track(party, "alice", "Song C") is not None


def test_games_boost_cap_binds_at_payout(monkeypatch):
    """Onboarding boost: day-1 base 100 XP earns a 100 XP bonus
    with no cap; an opted-in flat cap of 50 pays 50 and reports
    the 50 held back (never silent)."""
    from nomorals.games.onboarding import apply_boost

    monkeypatch.delenv("NM_GAMES_ONBOARDING_BOOST_CAP_XP", raising=False)
    monkeypatch.delenv("NM_GAMES_ONBOARDING_BOOST_CAP_COINS", raising=False)
    got = apply_boost(100, 0, day=1)
    assert got["bonus_xp"] == 100
    assert got["capped_xp"] == 0
    assert got["cap_applied"] is False
    got = apply_boost(100, 0, day=1, cap_xp=50)
    assert got["bonus_xp"] == 50
    assert got["capped_xp"] == 50
    assert got["cap_applied"] is True


# ── exclusions (verified, with evidence) ─────────────────────────────

def test_slice33_exclusions_not_registered():
    """Not caps under the registry contract (see the slice-33 doc
    for the per-key evidence):
    - NM_CORE_BARCODE_MAX_CANDIDATES: THREE per-call defaults
      (10000 / 1000 EAN / 5000 C128) — no single default (slice 19
      already excluded it for two; the third call site at
      barcode.py:869 confirms it).
    - NM_CORE_DISPLAY_MAX_CHARS: call sites pass 300 / 500 / 0 —
      no single default.
    - NM_CORE_EGRESS_MAX_REDIRECTS: 0 means 'no redirects', not
      unlimited (egress.py: the redirect loop runs
      ``range(max_redirects + 1)``).
    - NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT: 0 falls back to the
      default 5 (brain.py:1681), not unlimited.
    - NM_TRIGGER_WATCH_SEARCH_LIMIT: a search page size clamped
      with ``max(1, ...)`` — 0 does not mean unlimited.
    - NM_MIND_MAX_INFLIGHT: 0 falls back to profile derivation
      (coremind.py:1637), not unlimited.
    - NM_CAPTCHA_DAILY_CAP_USD / NM_CAPTCHA_MONTHLY_CAP_USD: 0
      disables paid solving entirely; NM_CAPTCHA_PER_DAY /
      NM_CAPTCHA_PER_MINUTE: ``len(stamps) >= 0`` is always true,
      so 0 denies every solve — the opposite of unlimited.
    - NM_LLM_LOCAL_DRAFT_MAX: ``max(1, int(...))`` — 0 means one
      draft token, not unlimited.
    - NM_SCHEDULER_MAX_CONCURRENT / NM_SCHEDULER_DETACHED_CAP /
      NM_SCHEDULER_DUE_BATCH: profile-adapted defaults (termux 1/2
      vs laptop 2/4/8; batch 32 vs 128) — no single default; and
      max_concurrent floors with ``max(1, ...)``.
    - NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION: a fraction (1 =
      accept anything), not a count bound.
    - NM_TA_COINBASE_PAGE_CANDLES: a page chunk clamped to the
      exchange maximum of 300.
    - NM_PREFS_FILTER_THRESHOLD: a learned-score floor (-1.5); 0
      changes the verdict, never lifts a bound.
    """
    keys = {s.env_key for s in registered_caps()}
    for key in (
            "NM_CORE_BARCODE_MAX_CANDIDATES",
            "NM_CORE_DISPLAY_MAX_CHARS",
            "NM_CORE_EGRESS_MAX_REDIRECTS",
            "NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT",
            "NM_TRIGGER_WATCH_SEARCH_LIMIT",
            "NM_MIND_MAX_INFLIGHT",
            "NM_CAPTCHA_DAILY_CAP_USD",
            "NM_CAPTCHA_MONTHLY_CAP_USD",
            "NM_CAPTCHA_PER_DAY",
            "NM_CAPTCHA_PER_MINUTE",
            "NM_LLM_LOCAL_DRAFT_MAX",
            "NM_SCHEDULER_MAX_CONCURRENT",
            "NM_SCHEDULER_DETACHED_CAP",
            "NM_SCHEDULER_DUE_BATCH",
            "NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION",
            "NM_TA_COINBASE_PAGE_CANDLES",
            "NM_PREFS_FILTER_THRESHOLD"):
        assert key not in keys, key
