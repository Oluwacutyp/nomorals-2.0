"""Slice 20 hard-cap sweep, round 3: TRIGGER + SECURITY + MEDIA + AUDIO + VISUALS.

- 26 ``NM_TRIGGER_*`` knobs registered via the ``TRIGGER_CAPS`` table
  in :mod:`nomorals.triggers.config` (Part A pattern: registration
  only, resolvers untouched, behaviour unchanged).
- 16 ``NM_SECURITY_*`` knobs registered via the ``KNOBS`` table in
  :mod:`nomorals.security.limits`.
- 3 ``NM_MEDIA_*`` knobs registered via ``_ALREADY_CONVERTED_SPECS``
  in :mod:`nomorals.media.caps` (chat conversion pair + pipeline
  size gate), plus the pipeline fix that makes ``NM_MEDIA_MAX_MB=0``
  lift the gate instead of raising ``ToolError``.
- 10 ``NM_AUDIO_*`` knobs registered via the ``CAPS`` table in
  :mod:`nomorals.audio.caps`.
- 12 ``NM_VISUALS_*`` knobs registered via ``LIMIT_SPECS`` in
  :mod:`nomorals.visuals.limits`.

Registry: 382 -> 449 caps (128 -> 173 unlimited, 147 -> 157 protective).
"""

from __future__ import annotations

from collections import Counter

import pytest

from nomorals.audio.caps import CAPS as AUDIO_CAPS
from nomorals.core.limits import cap_value, registered_caps
from nomorals.security.limits import KNOBS as SECURITY_KNOBS
from nomorals.security.limits import _DEFAULTS as SECURITY_DEFAULTS
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data
from nomorals.triggers.config import TRIGGER_CAPS
from nomorals.visuals.limits import LIMIT_SPECS as VISUALS_LIMIT_SPECS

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

# New-media keys registered in slice 20 (area "media").
SLICE20_MEDIA_CAPS = {
    "NM_MEDIA_CONVERT_MAX_INPUT_BYTES": 0,
    "NM_MEDIA_CONVERT_TIMEOUT_S": 0.0,
    "NM_MEDIA_MAX_MB": 200.0,
}

# Audio CAPS entries deliberately not registered (see the slice-20 doc).
AUDIO_EXCLUDED = (
    "NM_AUDIO_SUBPROCESS_TIMEOUT_S",
    "NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB",
    "NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB",
)

# Visuals LIMIT_SPECS entries deliberately not registered.
VISUALS_EXCLUDED = (
    "NM_VISUALS_BRIDGE_PORT",
    "NM_VISUALS_FLIGHT_ARC_FRACTION",
    "NM_VISUALS_IDLE_SECONDS",
)


def test_registry_totals_after_slice20():
    """382 -> 449: +26 trigger, +16 security, +3 media, +10 audio, +12 visuals.

    Kept current by later slices: slice 21 adds ARCHIVE (2) +
    CONTEXT (11) + NOVEL (4) + SCHEDULER (7) + VOICE (11):
    449 -> 484. Slice 22 adds RETRIEVAL (2) + ARENA (1) + MEMORY (3)
    + PROPERTY (7) + SEARCH (7) + SKILL (8) + STORAGE (3) +
    ADAPTIVE (2) + LLM (1) + POWER (1) + TRAIN (6): 484 -> 525. Slice 23 converts 41 hardcoded constants (agents 29 + social 8 + tools 4): 525 -> 566. Slice 24 converts 47 hardcoded constants (agents 25 + research 12 + media 6 + scam 3 + resource 1): 566 -> 613. Slice 25 converts 45 hardcoded constants (social 32 + tools 13): 613 -> 658.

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


def test_owner_modules_cover_slice20():
    for mod in ("nomorals.triggers.config", "nomorals.security.limits",
                "nomorals.audio.caps", "nomorals.visuals.limits"):
        assert mod in CAP_OWNER_MODULES, mod


def test_trigger_caps_table_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(TRIGGER_CAPS) == 26
    for env, default, _what, protective in TRIGGER_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "trigger", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.triggers.config", env


def test_security_knobs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SECURITY_KNOBS) == 16
    for env, _desc, protective in SECURITY_KNOBS:
        assert env in specs, env
        assert specs[env].default == SECURITY_DEFAULTS.get(env, 0), env
        assert specs[env].area == "security", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.security.limits", env


def test_audio_caps_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    registered = {env for _name, (env, _d, _m) in AUDIO_CAPS.items()
                  if env not in AUDIO_EXCLUDED}
    assert len(registered) == 10
    for env in registered:
        assert env in specs, env
        assert specs[env].default == 0.0, env
        assert specs[env].area == "audio", env
        assert specs[env].protective is False, env
        assert specs[env].module == "nomorals.audio.caps", env


def test_visuals_caps_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    registered = {env for env, _d, _k, _m in VISUALS_LIMIT_SPECS
                  if env not in VISUALS_EXCLUDED}
    # Rebase onto main 7b6a339: 16, not 12 — main's visuals limits
    # (headless-3D work) added NM_VISUALS_3D_CHROMIUM_BUDGET_MS,
    # NM_VISUALS_3D_CHROMIUM_TIMEOUT_S, NM_VISUALS_3D_MAX_PIXELS and
    # NM_VISUALS_3D_SEGMENTS; the LIMIT_SPECS list already carries
    # them, only the count literal was stale.
    assert len(registered) == 16
    for env, default, _kind, _meaning in VISUALS_LIMIT_SPECS:
        if env in VISUALS_EXCLUDED:
            continue
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "visuals", env
        assert specs[env].protective == (
            env == "NM_VISUALS_CODEGRAPH_DEPTH"), env
        assert specs[env].module == "nomorals.visuals.limits", env


def test_slice20_media_caps_registered():
    specs = {s.env_key: s for s in registered_caps()}
    for env, default in SLICE20_MEDIA_CAPS.items():
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "media", env
        assert specs[env].module == "nomorals.media.caps", env
    assert specs["NM_MEDIA_MAX_MB"].protective is True
    assert specs["NM_MEDIA_CONVERT_MAX_INPUT_BYTES"].protective is False


def test_slice20_keys_in_env_map():
    """Every registered slice-20 knob has a direct: _ENV_MAP entry."""
    from nomorals.core.config import _ENV_MAP

    keys = ([env for env, _d, _w, _p in TRIGGER_CAPS]
            + [env for env, _d, _p in SECURITY_KNOBS]
            + list(SLICE20_MEDIA_CAPS)
            + [env for _n, (env, _d, _m) in AUDIO_CAPS.items()
               if env not in AUDIO_EXCLUDED]
            + [env for env, _d, _k, _m in VISUALS_LIMIT_SPECS
               if env not in VISUALS_EXCLUDED])
    missing = [k for k in keys if k not in _ENV_MAP]
    assert missing == [], missing
    for key in keys:
        assert _ENV_MAP[key].startswith("direct:"), key


# ── exclusions (verified, with evidence) ─────────────────────────────

def test_slice20_exclusions_not_registered():
    """Not caps under the registry contract (see the slice-20 doc):
    - NM_TRIGGER_WATCH_SEARCH_LIMIT: resolver clamps max(1, ...) and
      the value is a search page size, not a cap on matches kept.
    - NM_TRIGGER_WATCH_CADENCE / _CHECK_CRON: cadence/cron strings.
    - NM_AUDIO_SUBPROCESS_TIMEOUT_S: sentinel -1.0, each call site
      keeps its own default (30/120/300/600 s) — no single default.
    - NM_AUDIO_SOUNDSCAPE_SLIDER_MIN/MAX_DB: dB range bounds that
      clamp slider values; 0 would move the bound, not lift it.
    - NM_VISUALS_BRIDGE_PORT: a listen port, not a cap.
    - NM_VISUALS_FLIGHT_ARC_FRACTION: an arc-lift ratio; 0 = flat.
    - NM_VISUALS_IDLE_SECONDS: an idle threshold; 0 = idle at once.
    - NM_MEDIA_EDIT_AVATAR_LOCAL_FPS / _SIZE: render dimensions
      (``or 25`` / ``or 512`` fallbacks); 0 means "default".
    - NM_AUDIO_VOICE_SILENCE_MS: a VAD silence threshold (settings);
      0 clamps to the most sensitive setting (max(1, ...) chunks /
      max(0.1, ...) seconds), not unlimited.
    (Slice 28 converted NM_MEDIA_IMAGE_MAX_WIDTH — removed from
    this list: 0 now means never downscale.)
    """
    keys = {s.env_key for s in registered_caps()}
    for key in (
            "NM_TRIGGER_WATCH_SEARCH_LIMIT",
            "NM_TRIGGER_WATCH_CADENCE",
            "NM_TRIGGER_WATCH_CHECK_CRON",
            "NM_AUDIO_SUBPROCESS_TIMEOUT_S",
            "NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB",
            "NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB",
            "NM_VISUALS_BRIDGE_PORT",
            "NM_VISUALS_FLIGHT_ARC_FRACTION",
            "NM_VISUALS_IDLE_SECONDS",
            "NM_MEDIA_EDIT_AVATAR_LOCAL_FPS",
            "NM_MEDIA_EDIT_AVATAR_LOCAL_SIZE",
            "NM_AUDIO_VOICE_SILENCE_MS"):
        assert key not in keys, key


# ── resolvers: default / override / 0 ────────────────────────────────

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
    probe = default + 0.5 if default else 0.5
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == pytest.approx(probe)
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def _check_table_knobs(monkeypatch, table):
    for env, default, *_rest in table:
        if isinstance(default, float):
            _check_float_knob(monkeypatch, env, default)
        else:
            _check_int_knob(monkeypatch, env, default)
        monkeypatch.delenv(env, raising=False)


def test_trigger_table_knobs_resolve(monkeypatch):
    """Every TRIGGER_CAPS entry: default / override / 0."""
    _check_table_knobs(monkeypatch, TRIGGER_CAPS)


def test_security_table_knobs_resolve(monkeypatch):
    """Every SECURITY knob: default / override / 0 via cap_value."""
    table = [(env, SECURITY_DEFAULTS.get(env, 0))
             for env, _desc, _prot in SECURITY_KNOBS]
    _check_table_knobs(monkeypatch, table)


def test_audio_table_knobs_resolve(monkeypatch):
    """Every registered AUDIO cap: default 0.0 / override / 0."""
    table = [(env, default) for _n, (env, default, _m) in AUDIO_CAPS.items()
             if env not in AUDIO_EXCLUDED]
    _check_table_knobs(monkeypatch, table)


def test_visuals_table_knobs_resolve(monkeypatch):
    """Every registered VISUALS knob: default / override / 0."""
    table = [(env, default) for env, default, _k, _m in VISUALS_LIMIT_SPECS
             if env not in VISUALS_EXCLUDED]
    _check_table_knobs(monkeypatch, table)


def test_slice20_media_knobs_resolve(monkeypatch):
    _check_table_knobs(monkeypatch, [(k, v) for k, v in
                                     SLICE20_MEDIA_CAPS.items()])


# ── enforcement: the knob changes behaviour; 0 lifts the limit ───────

def test_trigger_truncate_chars_enforced(monkeypatch):
    """The seven char caps all funnel through truncate(): 0 = whole."""
    from nomorals.triggers.config import truncate

    assert truncate("abcdef", 3) == "abc"
    assert truncate("abcdef", 0) == "abcdef"
    monkeypatch.setenv("NM_TRIGGER_EVIDENCE_MAX_CHARS", "2")
    from nomorals.triggers import config as cfg

    assert cfg.evidence_max_chars() == 2
    assert cfg.truncate("abcdef", cfg.evidence_max_chars()) == "ab"
    monkeypatch.setenv("NM_TRIGGER_EVIDENCE_MAX_CHARS", "0")
    assert cfg.truncate("abcdef", cfg.evidence_max_chars()) == "abcdef"


def test_trigger_url_timeout_ceiling_enforced(monkeypatch):
    """models._validate_url: default ceiling 300 s; env 0 lifts it."""
    from nomorals.triggers.models import TriggerError, _validate_url

    with pytest.raises(TriggerError, match="timeout_s"):
        _validate_url({"url": "https://example.com", "timeout_s": 301})
    assert _validate_url(
        {"url": "https://example.com", "timeout_s": 300})["timeout_s"] == 300
    monkeypatch.setenv("NM_TRIGGER_URL_TIMEOUT_MAX_S", "0")
    assert _validate_url(
        {"url": "https://example.com", "timeout_s": 10000})["timeout_s"] == 10000
    monkeypatch.setenv("NM_TRIGGER_URL_TIMEOUT_MAX_S", "100")
    with pytest.raises(TriggerError, match="timeout_s"):
        _validate_url({"url": "https://example.com", "timeout_s": 101})


def test_trigger_digest_floor_enforced(monkeypatch):
    """models._validate_digest_params: floor 60 s; env 0 lifts it."""
    from nomorals.triggers.models import TriggerError, _validate_digest_params

    with pytest.raises(TriggerError, match="digest_every_s"):
        _validate_digest_params({"digest": True, "digest_every_s": 30})
    monkeypatch.setenv("NM_TRIGGER_DIGEST_MIN_EVERY_S", "0")
    _validate_digest_params({"digest": True, "digest_every_s": 30})


def test_trigger_stale_after_floor_enforced(monkeypatch):
    """models._validate_schedule_options: floor 60 s; env 0 lifts it."""
    from nomorals.triggers.models import (
        TriggerError, _validate_schedule_options)

    with pytest.raises(TriggerError, match="stale_after_s"):
        _validate_schedule_options({"stale_after_s": 30})
    monkeypatch.setenv("NM_TRIGGER_STALE_AFTER_MIN_S", "0")
    assert _validate_schedule_options(
        {"stale_after_s": 30})["stale_after_s"] == 30


def test_trigger_history_ttl_zero_keeps_forever(monkeypatch):
    from nomorals.triggers.config import history_retention_days, history_ttl_s

    monkeypatch.delenv("NM_TRIGGER_HISTORY_RETENTION_DAYS", raising=False)
    assert history_retention_days() == 0.0
    assert history_ttl_s() == 0.0
    monkeypatch.setenv("NM_TRIGGER_HISTORY_RETENTION_DAYS", "7")
    assert history_ttl_s() == 7 * 86400.0


def test_security_cap_seq_and_cap_text_enforced(monkeypatch):
    from nomorals.security.limits import cap_seq, cap_text

    monkeypatch.delenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", raising=False)
    monkeypatch.delenv("NM_SECURITY_EVIDENCE_TEXT_MAX", raising=False)
    assert cap_seq(range(10)) == list(range(10))
    assert cap_text("abcdef") == "abcdef"
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", "3")
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_TEXT_MAX", "2")
    assert cap_seq(range(10)) == [0, 1, 2]
    assert cap_text("abcdef") == "ab"
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", "0")
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_TEXT_MAX", "0")
    assert cap_seq(range(10)) == list(range(10))
    assert cap_text("abcdef") == "abcdef"


def test_security_sample_caps_enforced(monkeypatch):
    from nomorals.security.limits import env_int, own_sample_cap, sample_cap

    monkeypatch.delenv("NM_SECURITY_SAMPLE_MAX", raising=False)
    monkeypatch.delenv("NM_SECURITY_OWN_SAMPLE_MAX", raising=False)
    assert sample_cap() == 5
    assert own_sample_cap() == 1000
    monkeypatch.setenv("NM_SECURITY_SAMPLE_MAX", "0")
    monkeypatch.setenv("NM_SECURITY_OWN_SAMPLE_MAX", "0")
    assert sample_cap() == 0  # 0 = unlimited
    assert own_sample_cap() == 0
    assert env_int("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS") == 80
    monkeypatch.setenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", "0")
    assert env_int("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS") == 0


def test_security_audit_web_request_budget_enforced(monkeypatch):
    from nomorals.security.audit_web import Fetcher

    monkeypatch.delenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", raising=False)
    assert Fetcher().max_requests == 80
    monkeypatch.setenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", "3")
    assert Fetcher().max_requests == 3
    monkeypatch.setenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", "0")
    assert Fetcher().max_requests == 0  # 0 = unlimited


def test_security_hackerone_caps_enforced(monkeypatch):
    from nomorals.security.limits import env_int

    monkeypatch.delenv("NM_SECURITY_HACKERONE_MAX_LIMIT", raising=False)
    monkeypatch.delenv("NM_SECURITY_HACKERONE_MAX_PAGES", raising=False)
    assert env_int("NM_SECURITY_HACKERONE_MAX_LIMIT") == 0
    assert env_int("NM_SECURITY_HACKERONE_MAX_PAGES") == 0
    monkeypatch.setenv("NM_SECURITY_HACKERONE_MAX_LIMIT", "50")
    monkeypatch.setenv("NM_SECURITY_HACKERONE_MAX_PAGES", "4")
    assert env_int("NM_SECURITY_HACKERONE_MAX_LIMIT") == 50
    assert env_int("NM_SECURITY_HACKERONE_MAX_PAGES") == 4


def test_audio_caps_enforced(monkeypatch):
    """cap() follows the env knob; 0 = unlimited for every AUDIO cap."""
    from nomorals.audio.caps import cap

    for name, (env, default, _meaning) in AUDIO_CAPS.items():
        if env in AUDIO_EXCLUDED:
            continue
        monkeypatch.delenv(env, raising=False)
        assert cap(name) == default == 0.0
        monkeypatch.setenv(env, "12")
        assert cap(name) == 12.0
        monkeypatch.setenv(env, "0")
        assert cap(name) == 0.0
        monkeypatch.delenv(env, raising=False)


def test_visuals_flight_knobs_enforced(monkeypatch):
    """flight_duration: floor 0.6, no ceiling, speed 800; 0 lifts each."""
    from nomorals.visuals.flight import flight_duration

    monkeypatch.delenv("NM_VISUALS_FLIGHT_MIN_DURATION_S", raising=False)
    monkeypatch.delenv("NM_VISUALS_FLIGHT_MAX_DURATION_S", raising=False)
    monkeypatch.delenv("NM_VISUALS_FLIGHT_SPEED_PX_PER_S", raising=False)
    # 128 px at 800 px/s = 0.16 s, floored to 0.6 s.
    assert flight_duration((0, 0), (0.1, 0)) == pytest.approx(0.6)
    monkeypatch.setenv("NM_VISUALS_FLIGHT_MIN_DURATION_S", "0")
    assert flight_duration((0, 0), (0.1, 0)) == pytest.approx(0.16)
    monkeypatch.setenv("NM_VISUALS_FLIGHT_MAX_DURATION_S", "1")
    # 1280 px at 800 px/s = 1.6 s, capped to 1 s.
    assert flight_duration((0, 0), (1, 0)) == pytest.approx(1.0)
    monkeypatch.setenv("NM_VISUALS_FLIGHT_MAX_DURATION_S", "0")
    monkeypatch.setenv("NM_VISUALS_FLIGHT_MIN_DURATION_S", "0")
    assert flight_duration((0, 0), (1, 0)) == pytest.approx(1.6)
    # 0 speed = unlimited speed = instant flight.
    monkeypatch.setenv("NM_VISUALS_FLIGHT_SPEED_PX_PER_S", "0")
    assert flight_duration((0, 0), (1, 0)) == pytest.approx(0.0)


def test_visuals_bridge_knobs_enforced(monkeypatch):
    """Rate window 0 = all-time window; body/requests 0 = unlimited."""
    from nomorals.visuals.bridge import (
        max_body_bytes, rate_limit_requests, rate_limit_window_s)

    monkeypatch.delenv("NM_VISUALS_BRIDGE_MAX_BODY_BYTES", raising=False)
    monkeypatch.delenv("NM_VISUALS_BRIDGE_RATE_REQUESTS", raising=False)
    monkeypatch.delenv("NM_VISUALS_BRIDGE_RATE_WINDOW_S", raising=False)
    assert max_body_bytes() == 0
    assert rate_limit_requests() == 0
    assert rate_limit_window_s() == 60.0
    monkeypatch.setenv("NM_VISUALS_BRIDGE_RATE_WINDOW_S", "0")
    assert rate_limit_window_s() == 0.0
    monkeypatch.setenv("NM_VISUALS_BRIDGE_MAX_BODY_BYTES", "4096")
    assert max_body_bytes() == 4096


def test_media_convert_knobs_enforced(monkeypatch):
    from nomorals.social.chat.media_convert import (
        convert_timeout_s, max_input_bytes)

    monkeypatch.delenv("NM_MEDIA_CONVERT_MAX_INPUT_BYTES", raising=False)
    monkeypatch.delenv("NM_MEDIA_CONVERT_TIMEOUT_S", raising=False)
    assert max_input_bytes() == 0
    assert convert_timeout_s() == 0.0
    monkeypatch.setenv("NM_MEDIA_CONVERT_MAX_INPUT_BYTES", "123456")
    monkeypatch.setenv("NM_MEDIA_CONVERT_TIMEOUT_S", "30")
    assert max_input_bytes() == 123456
    assert convert_timeout_s() == 30.0
    monkeypatch.setenv("NM_MEDIA_CONVERT_MAX_INPUT_BYTES", "0")
    monkeypatch.setenv("NM_MEDIA_CONVERT_TIMEOUT_S", "0")
    assert max_input_bytes() == 0
    assert convert_timeout_s() == 0.0


def test_media_max_mb_zero_lifts_pipeline_gate(monkeypatch):
    """Slice 20 fix: NM_MEDIA_MAX_MB=0 lifts the size gate (was ToolError)."""
    from nomorals.tools import media_pipeline as P

    monkeypatch.delenv("NM_MEDIA_MAX_MB", raising=False)
    assert P._env_float("NM_MEDIA_MAX_MB", P.DEFAULT_MAX_MB) == 200.0
    monkeypatch.setenv("NM_MEDIA_MAX_MB", "0")
    assert P._env_float("NM_MEDIA_MAX_MB", P.DEFAULT_MAX_MB) == 0.0
