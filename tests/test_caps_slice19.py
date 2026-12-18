"""Slice 19 hard-cap sweep, round 2: the CORE cluster + wiring gaps.

- 37 already-env-driven ``NM_CORE_*`` knobs registered via the
  ``CORE_CAPS`` table in :mod:`nomorals.core.limits` (Part A pattern:
  registration only, call sites untouched, behaviour unchanged).
- 8 ``NM_MEDIA_EDIT_*`` knobs registered via ``MEDIA_EDIT_CAPS``.
- Wiring gaps fixed: ``nomorals.agents.limits`` (slice 17's 4 caps)
  was never in ``CAP_OWNER_MODULES`` so ``nm core caps`` did not
  list them; ``NM_GAMES_ARENA_HOUSE_POWER_CAP`` (slice 15) was
  missing from ``_ENV_MAP``.
- Display gap fixed: ``nm core caps`` text view showed the first 40
  caps; the limit is now itself a registered cap
  (``NM_CORE_CAPS_SHOW``, default 40, 0 = all) with an honest
  remainder line.

Registry: 332 -> 382 caps (128 unlimited, 147 protective).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from nomorals.core.limits import CORE_CAPS, cap_value, registered_caps
from nomorals.media_edit.limits import MEDIA_EDIT_CAPS
from nomorals.tools.core_surfaces import (
    CAP_OWNER_MODULES,
    caps_data,
    format_core_reply,
)

# ── registry completeness ────────────────────────────────────────────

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


def test_registry_totals_after_slice19():
    """332 -> 382: +37 core table, +1 caps-view knob, +4 agents, +8 media_edit.

    Kept current by later slices: slice 20 adds TRIGGER (26) +
    SECURITY (16) + MEDIA (3) + AUDIO (10) + VISUALS (12): 382 -> 449.
    Slice 21 adds ARCHIVE (2) + CONTEXT (11) + NOVEL (4) +
    SCHEDULER (7) + VOICE (11): 449 -> 484. Slice 22 adds
    RETRIEVAL (2) + ARENA (1) + MEMORY (3) + PROPERTY (7) +
    SEARCH (7) + SKILL (8) + STORAGE (3) + ADAPTIVE (2) + LLM (1)
    + POWER (1) + TRAIN (6): 484 -> 525. Slice 23 converts 41 hardcoded constants (agents 29 + social 8 + tools 4): 525 -> 566. Slice 24 converts 47 hardcoded constants (agents 25 + research 12 + media 6 + scam 3 + resource 1): 566 -> 613. Slice 25 converts 45 hardcoded constants (social 32 + tools 13): 613 -> 658.

    Re-pinned slice 89: live registry is 1015 / 265 / 284. The 999
    pin predates slice 36 (+1 chat-jobs, NM_CHAT_JOB_MAX_ELAPSED_S,
    default 0), slice 44 (NM_SKILL_MAX_DESCRIPTION flipped finite
    -> 0, +1 unlimited, no count change) and slice 45 (+1
    documents, NM_DOCUMENTS_READ_MAX_CHARS, default 0); slice 89
    adds the 5 owner modules the slice-19 guard caught
    (chat_jobs, games arcade/cards, leagues,
    tournaments_seasons), surfacing 7 previously hidden games
    caps (+7 games, +2 unlimited: OFFLINE_HOURS and BANK_SIZE
    default 0). Protective 284 on the rebased tree.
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
    from collections import Counter

    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_owner_modules_cover_slice19():
    for mod in ("nomorals.agents.limits", "nomorals.media_edit.limits",
                "nomorals.tools.core_surfaces"):
        assert mod in CAP_OWNER_MODULES, mod


def test_register_cap_sites_are_owner_modules():
    """Guard: every module that calls register_cap is in
    CAP_OWNER_MODULES, so no converted cap can hide from the view
    the way slice 17's agents caps did."""
    root = Path(__file__).resolve().parent.parent / "nomorals"
    call = re.compile(r"(?:^|[^.\w])(?:_register_cap|register_cap)\s*\(")
    missing = []
    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(errors="ignore")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("def ") or stripped.startswith("#"):
                continue
            if call.search(line):
                module = ".".join(
                    path.relative_to(root.parent).with_suffix("").parts)
                if module not in CAP_OWNER_MODULES:
                    missing.append(f"{module}: {stripped[:80]}")
                break
    assert missing == [], missing


def test_core_caps_table_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(CORE_CAPS) == 37
    for env, default, _what, protective in CORE_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "core", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.core.limits", env


def test_media_edit_caps_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(MEDIA_EDIT_CAPS) == 8
    for env, default, _what in MEDIA_EDIT_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "media", env
        assert specs[env].module == "nomorals.media_edit.limits", env


def test_slice19_keys_in_env_map():
    """Every registered slice-19 knob has a direct: _ENV_MAP entry."""
    from nomorals.core.config import _ENV_MAP

    missing = [s.env_key for s in registered_caps()
               if s.env_key.startswith(("NM_CORE_", "NM_AGENTS_",
                                        "NM_MEDIA_EDIT_"))
               and s.env_key not in _ENV_MAP]
    assert missing == [], missing


def test_agents_caps_visible_in_caps_data():
    keys = {c["env_key"] for c in caps_data()["caps"]}
    for key in ("NM_AGENTS_DEFAULT_COST_USD", "NM_AGENTS_DEFAULT_WALL_S",
                "NM_AGENTS_DEFAULT_TOKENS", "NM_AGENTS_DEFAULT_CHILDREN"):
        assert key in keys, key


def test_arena_house_power_cap_in_env_map():
    from nomorals.core.config import _ENV_MAP

    assert _ENV_MAP["NM_GAMES_ARENA_HOUSE_POWER_CAP"] == \
        "direct:nomorals/games/limits.py"


# ── exclusions (verified, with evidence) ─────────────────────────────

def test_slice19_exclusions_not_registered():
    """Not caps under the registry contract (see the slice-19 doc):
    - NM_CORE_DISPLAY_MAX_CHARS: call sites pass 300 / 500 / 0 —
      no single default (slice-13 SEND_BATCH precedent).
    - NM_CORE_BARCODE_MAX_CANDIDATES: two per-call defaults
      (1000 EAN / 5000 C128) — no single default.
    - NM_CORE_BARCODE_MAX_C: no code reads it (stale _ENV_MAP entry).
    - NM_CORE_EGRESS_MAX_REDIRECTS: 0 means 'no redirects', not
      unlimited (egress.py: the redirect loop runs
      ``range(max_redirects + 1)``) — the registry would lie.
    """
    keys = {s.env_key for s in registered_caps()}
    for key in ("NM_CORE_DISPLAY_MAX_CHARS",
                "NM_CORE_BARCODE_MAX_CANDIDATES",
                "NM_CORE_BARCODE_MAX_C",
                "NM_CORE_EGRESS_MAX_REDIRECTS"):
        assert key not in keys, key


# ── enforcement: the knob changes behaviour; 0 lifts the limit ───────

def _check_int_knob(monkeypatch, key, default):
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = 7 if default == 0 else default + 1
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == probe
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def _check_float_knob(monkeypatch, key, default):
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = default + 0.5
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == pytest.approx(probe)
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def test_core_table_knobs_resolve(monkeypatch):
    """Every CORE_CAPS entry: default / override / 0 via cap_value."""
    for env, default, _what, _prot in CORE_CAPS:
        if isinstance(default, float):
            _check_float_knob(monkeypatch, env, default)
        else:
            _check_int_knob(monkeypatch, env, default)
        monkeypatch.delenv(env, raising=False)


def test_jobs_knobs_enforced(monkeypatch):
    from nomorals.core.jobs import max_missed_heartbeats, terminal_job_ttl_s

    monkeypatch.delenv("NM_CORE_JOBS_MAX_MISSED_HEARTBEATS", raising=False)
    monkeypatch.delenv("NM_CORE_JOBS_TERMINAL_TTL_S", raising=False)
    assert max_missed_heartbeats() == 5
    assert terminal_job_ttl_s() == 1800.0
    monkeypatch.setenv("NM_CORE_JOBS_MAX_MISSED_HEARTBEATS", "9")
    monkeypatch.setenv("NM_CORE_JOBS_TERMINAL_TTL_S", "60")
    assert max_missed_heartbeats() == 9
    assert terminal_job_ttl_s() == 60.0
    monkeypatch.setenv("NM_CORE_JOBS_MAX_MISSED_HEARTBEATS", "0")
    monkeypatch.setenv("NM_CORE_JOBS_TERMINAL_TTL_S", "0")
    assert max_missed_heartbeats() == 0
    assert terminal_job_ttl_s() == 0.0


def test_events_bus_knobs_enforced(monkeypatch):
    from nomorals.core.events import _global_bus_from_env

    monkeypatch.delenv("NM_CORE_EVENTS_MAX_QUEUE", raising=False)
    monkeypatch.delenv("NM_CORE_EVENTS_HISTORY", raising=False)
    monkeypatch.delenv("NM_CORE_EVENTS_DEAD_LETTER", raising=False)
    monkeypatch.delenv("NM_CORE_EVENTS_JOURNAL_BYTES", raising=False)
    bus = _global_bus_from_env()
    assert bus._queue.maxsize == 0  # 0 = unbounded queue
    assert bus._history_limit == 0
    assert bus._dead_letter_limit == 0
    assert bus._journal_max_bytes == 0
    monkeypatch.setenv("NM_CORE_EVENTS_MAX_QUEUE", "7")
    monkeypatch.setenv("NM_CORE_EVENTS_HISTORY", "11")
    monkeypatch.setenv("NM_CORE_EVENTS_DEAD_LETTER", "3")
    monkeypatch.setenv("NM_CORE_EVENTS_JOURNAL_BYTES", "4096")
    bus = _global_bus_from_env()
    assert bus._queue.maxsize == 7
    assert bus._history_limit == 11
    assert bus._dead_letter_limit == 3
    assert bus._journal_max_bytes == 4096


def test_tool_render_knobs_enforced(monkeypatch):
    from nomorals.core.tool_render import render_tool_value

    value = {f"key{i}": i for i in range(100)}
    monkeypatch.delenv("NM_CORE_TOOL_RENDER_MAX_LINES", raising=False)
    text = render_tool_value(value)
    assert len(text.splitlines()) == 61  # 60 lines + "… (N more fields)"
    assert "more fields" in text
    monkeypatch.setenv("NM_CORE_TOOL_RENDER_MAX_LINES", "2")
    assert len(render_tool_value(value).splitlines()) == 3
    monkeypatch.setenv("NM_CORE_TOOL_RENDER_MAX_LINES", "0")
    text = render_tool_value(value)
    assert len(text.splitlines()) == 100
    assert "more fields" not in text


def test_barcode_holes_knob_enforced(monkeypatch):
    from nomorals.core.barcode import recover_code128

    monkeypatch.setenv("NM_CORE_BARCODE_MAX_HOLES", "1")
    with pytest.raises(ValueError, match="too many holes"):
        recover_code128("A??DE")
    monkeypatch.setenv("NM_CORE_BARCODE_MAX_HOLES", "0")
    assert len(recover_code128("A??DE")["candidates"]) == 1369
    monkeypatch.delenv("NM_CORE_BARCODE_MAX_HOLES", raising=False)
    assert recover_code128("A??DE")["candidates"]  # default cap is 3


def test_egress_knobs_enforced(monkeypatch):
    from nomorals.core.egress import EgressToken
    from nomorals.core.policy import TimedGrant

    def _token():
        return EgressToken("t1", TimedGrant("net.out", ttl_s=60),
                           domains=["example.com"])

    monkeypatch.delenv("NM_CORE_EGRESS_MAX_REQUESTS", raising=False)
    monkeypatch.delenv("NM_CORE_EGRESS_MAX_BYTES", raising=False)
    token = _token()
    assert token.max_requests == 100
    assert token.max_bytes == 10_000_000
    monkeypatch.setenv("NM_CORE_EGRESS_MAX_REQUESTS", "2")
    monkeypatch.setenv("NM_CORE_EGRESS_MAX_BYTES", "123")
    token = _token()
    assert token.max_requests == 2
    assert token.max_bytes == 123
    monkeypatch.setenv("NM_CORE_EGRESS_MAX_REQUESTS", "0")
    monkeypatch.setenv("NM_CORE_EGRESS_MAX_BYTES", "0")
    token = _token()
    assert token.max_requests == 0  # 0 = unlimited
    assert token.max_bytes == 0


def test_failures_pdf_progress_knobs_enforced(monkeypatch):
    from nomorals.core.failures import _max_failures
    from nomorals.core.pdf import _resolve_max_pages
    from nomorals.core.progress_events import max_attempts_per_source

    monkeypatch.delenv("NM_CORE_FAILURES_MAX_ENTRIES", raising=False)
    monkeypatch.delenv("NM_CORE_PDF_MAX_PAGES", raising=False)
    monkeypatch.delenv("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE",
                       raising=False)
    assert _max_failures() == 0
    assert _resolve_max_pages(None) == 0
    assert max_attempts_per_source() == 3
    monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "5")
    monkeypatch.setenv("NM_CORE_PDF_MAX_PAGES", "3")
    monkeypatch.setenv("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE", "9")
    assert _max_failures() == 5
    assert _resolve_max_pages(None) == 3
    assert max_attempts_per_source() == 9
    monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "0")
    monkeypatch.setenv("NM_CORE_PDF_MAX_PAGES", "0")
    monkeypatch.setenv("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE", "0")
    assert _max_failures() == 0
    assert _resolve_max_pages(None) == 0
    assert max_attempts_per_source() == 0


def test_media_edit_knobs_enforced(monkeypatch):
    from nomorals.media_edit.limits import (
        caption_max_event_s,
        caption_max_words,
        ffmpeg_timeout_s,
        max_video_bytes,
    )

    monkeypatch.delenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", raising=False)
    monkeypatch.delenv("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", raising=False)
    monkeypatch.delenv("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", raising=False)
    monkeypatch.delenv("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S", raising=False)
    assert max_video_bytes() == 0
    assert caption_max_words() == 4  # style default, not a cap
    assert caption_max_event_s() == 2.0
    assert ffmpeg_timeout_s() == 0.0
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", "123")
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", "9")
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", "5")
    monkeypatch.setenv("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S", "30")
    assert max_video_bytes() == 123
    assert caption_max_words() == 9
    assert caption_max_event_s() == 5.0
    assert ffmpeg_timeout_s() == 30.0
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", "0")
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", "0")
    assert caption_max_words() == 0  # 0 disables the grouping rule
    assert caption_max_event_s() == 0.0


def test_media_edit_smart_crop_mode_not_a_cap():
    keys = {s.env_key for s in registered_caps()}
    assert "NM_MEDIA_EDIT_SMART_CROP_MODE" not in keys


# ── caps-view display knob ───────────────────────────────────────────

def test_caps_show_default_is_40_with_honest_remainder(monkeypatch):
    monkeypatch.delenv("NM_CORE_CAPS_SHOW", raising=False)
    text = format_core_reply(caps_data(), title="core caps")
    assert text.splitlines()[1].startswith("│ caps: 1015 ·")
    assert "│  … +975 more " in text
    assert "NM_CORE_CAPS_SHOW=0" in text
    assert text.count("│  NM_") == 40


def test_caps_show_zero_shows_all(monkeypatch):
    monkeypatch.setenv("NM_CORE_CAPS_SHOW", "0")
    text = format_core_reply(caps_data(), title="core caps")
    assert "… +" not in text  # no remainder line: everything is shown
    assert "NM_X_MAX_TWEET_CHARS" in text  # a late-registry key
    assert text.count("│  NM_") == 1015


def test_caps_show_small_number(monkeypatch):
    monkeypatch.setenv("NM_CORE_CAPS_SHOW", "2")
    text = format_core_reply(caps_data(), title="core caps")
    assert text.count("│  NM_") == 2
    assert "… +1013 more " in text
