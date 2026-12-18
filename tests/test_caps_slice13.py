"""Slice 13 hard-cap sweep: remaining caps into the registry.

Part A — the eight per-package ``limits.py`` modules that were already
env-driven but invisible to the caps-status view are now registered
(books, browser, commerce, connectors, finance, health, legal,
marketing), plus the new ``maps/limits.py``.

Part B — eighteen genuinely enforced hard caps converted to resolvers
with ``0`` = unlimited (or "no client-side enforcement" for provider
ceilings): connectors (AudD floor, Leonardo floor, Slack/X ceilings,
Twilio billing guard, webhook replay window), games (room TTLs, duel
TTL, matchmaking TTL/widen, alt threshold), finance (FX cache TTL,
guard minimum), health (drift window, pattern evidence), browser
(proxy staleness), maps (mark label).

Also pins the deliberate exclusions: keys that are not numeric caps,
or whose ``0`` does not mean unlimited, stay out of the registry.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from types import SimpleNamespace

import pytest

from nomorals.core.limits import caps_status, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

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


def test_registry_totals_after_slice13():
    """Registry totals, kept current by each caps slice.

    Slice 13 left 331 (198 + 115 + 18). Slice 15 added the arena
    house power cap (games 14 -> 15, total 332). Slice 19 adds the
    CORE table (37) + the caps-view knob (1) + the agents wiring (4)
    + the media_edit table (8): 332 -> 382. Slice 20 adds the
    TRIGGER table (26) + SECURITY (16) + MEDIA (3) + AUDIO (10) +
    VISUALS (12): 382 -> 449. Slice 21 adds the ARCHIVE fix (2) +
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
    import nomorals.maps.limits  # noqa: F401 — new owner module

    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    from collections import Counter

    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_owner_modules_cover_slice13():
    for mod in ("nomorals.books.limits", "nomorals.browser.limits",
                "nomorals.commerce.limits", "nomorals.connectors.limits",
                "nomorals.finance.limits", "nomorals.health.limits",
                "nomorals.legal.limits", "nomorals.maps.limits",
                "nomorals.marketing.limits"):
        assert mod in CAP_OWNER_MODULES, mod


def test_part_a_tables_registered_with_right_defaults():
    """Every entry in the eight limits tables is in the registry."""
    import nomorals.books.limits as books
    import nomorals.browser.limits as browser
    import nomorals.commerce.limits as commerce
    import nomorals.connectors.limits as connectors
    import nomorals.finance.limits as finance
    import nomorals.health.limits as health
    import nomorals.legal.limits as legal
    import nomorals.marketing.limits as marketing

    specs = {s.env_key: s for s in registered_caps()}

    for _name, (env, default, _desc) in books.ALL_CAPS.items():
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].area == "books"
        assert specs[env].protective == (_name == "passage_bytes")
    for _name, (env, default, kind, _blurb) in browser.LIMITS.items():
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].area == "browser"
        assert specs[env].protective == (kind in ("attempt", "protective"))
    for env, default, _what, protective in commerce._COMMERCE_CAP_SPECS:
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].protective == protective
    for env, default, _what, protective in connectors._CONNECTOR_CAP_SPECS:
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].protective == protective
    for _knob, (env, _what) in finance.CAP_KNOBS.items():
        assert env in specs, env
        assert specs[env].area == "finance"
    for _knob, (env, default, _what) in finance.WINDOW_KNOBS.items():
        assert env in specs, env
        assert specs[env].default == default
    for env, (_default, _reason) in health.KNOBS.items():
        assert env in specs, env
        assert specs[env].area == "health"
    for env, default, _what, protective in legal._LEGAL_CAP_SPECS:
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].protective == protective
    for env, default, _what, protective in marketing._MARKETING_CAP_SPECS:
        assert env in specs, env
        assert specs[env].default == default
        assert specs[env].protective == protective


def test_deliberate_exclusions_stay_unregistered():
    """Not numeric caps, or 0 does not mean unlimited for them."""
    keys = {s.env_key for s in registered_caps()}
    for key in (
        # CSV schedule / cron specs / toggles / content / paths / modes
        "NM_COMMERCE_DUNNING_SCHEDULE_DAYS",
        "NM_LEGAL_PORTFOLIO_JOB", "NM_LEGAL_REGWATCH_JOB",
        "NM_LEGAL_PORTFOLIO_SPEC", "NM_LEGAL_REGWATCH_SPEC",
        "NM_MARKETING_SEND_BATCH", "NM_MARKETING_AEO_BRAND",
        "NM_MARKETING_AEO_PROMPTS", "NM_MARKETING_AEO_SPEC",
        "NM_MARKETING_GUARDRAILS_SPEC", "NM_MARKETING_SEND_DRAIN_SPEC",
        "NM_HEALTH_DB", "NM_HEALTH_FORM_VISION",
        "NM_BOOKS_READER_PROFILE_CAPS",
        # 0 keeps the default / disables caching — not "unlimited"
        "NM_FINANCE_STAGED_TTL_SECONDS",
        "NM_FINANCE_BALANCE_CACHE_TTL_SECONDS",
    ):
        assert key not in keys, key


def test_slice13_keys_in_env_map():
    """Every registered slice-13 knob is accounted for in _ENV_MAP."""
    from nomorals.core.config import _ENV_MAP

    prefixes = ("NM_BOOKS_", "NM_BROWSER_", "NM_COMMERCE_",
                "NM_CONNECTOR_", "NM_AUDD_", "NM_LEONARDO_",
                "NM_YOUTUBE_", "NM_AWS_", "NM_DROPBOX_", "NM_MQTT_",
                "NM_SLACK_", "NM_TWILIO_", "NM_X_", "NM_WEBHOOKS_",
                "NM_FINANCE_", "NM_HEALTH_", "NM_LEGAL_",
                "NM_MARKETING_", "NM_MAPS_", "NM_GAMES_")
    missing = [s.env_key for s in registered_caps()
               if s.env_key.startswith(prefixes)
               and s.env_key not in _ENV_MAP]
    assert missing == [], missing


def test_caps_status_lists_new_areas(monkeypatch):
    """The /core caps view sees the new areas and honours a knob."""
    monkeypatch.setenv("NM_BOOKS_NOTES_CHARS", "500")
    monkeypatch.setenv("NM_MAPS_MAX_LABEL_CHARS", "0")
    status = caps_status()
    by_key = {e["env_key"]: e for e in status["caps"]}
    assert by_key["NM_BOOKS_NOTES_CHARS"]["current"] == 500
    assert by_key["NM_MAPS_MAX_LABEL_CHARS"]["unlimited"] is True
    assert by_key["NM_MAPS_MAX_LABEL_CHARS"]["current"] == 0


# ── Part B resolvers: default / override / 0 ─────────────────────────

def _check(monkeypatch, fn, key, default, probe):
    monkeypatch.delenv(key, raising=False)
    assert fn() == default
    monkeypatch.setenv(key, str(probe))
    assert fn() == probe
    monkeypatch.setenv(key, "0")
    assert fn() == 0


def test_connector_resolvers(monkeypatch):
    import nomorals.connectors.limits as lim

    _check(monkeypatch, lim.audd_min_file_bytes,
           "NM_AUDD_MIN_FILE_BYTES", 4096, 8192)
    _check(monkeypatch, lim.leonardo_min_dimension,
           "NM_LEONARDO_MIN_DIMENSION", 32, 64)
    _check(monkeypatch, lim.slack_max_message_chars,
           "NM_SLACK_MAX_MESSAGE_CHARS", 40000, 1000)
    _check(monkeypatch, lim.twilio_max_sms_chars,
           "NM_TWILIO_MAX_SMS_CHARS", 1600, 320)
    _check(monkeypatch, lim.x_max_tweet_chars,
           "NM_X_MAX_TWEET_CHARS", 280, 140)
    monkeypatch.delenv("NM_WEBHOOKS_REPLAY_WINDOW_S", raising=False)
    assert lim.webhooks_replay_window_s() == 300.0
    monkeypatch.setenv("NM_WEBHOOKS_REPLAY_WINDOW_S", "60")
    assert lim.webhooks_replay_window_s() == 60.0
    monkeypatch.setenv("NM_WEBHOOKS_REPLAY_WINDOW_S", "0")
    assert lim.webhooks_replay_window_s() == 0.0


def test_games_resolvers(monkeypatch):
    import nomorals.games.limits as lim

    _check(monkeypatch, lim.idle_room_ttl_s,
           "NM_GAMES_IDLE_ROOM_TTL_S", 3600.0, 60.0)
    _check(monkeypatch, lim.stale_reclaim_seconds,
           "NM_GAMES_STALE_RECLAIM_SECONDS", 900.0, 60.0)
    _check(monkeypatch, lim.open_duel_ttl_s,
           "NM_GAMES_OPEN_DUEL_TTL_S", 3600.0, 60.0)
    _check(monkeypatch, lim.math_queue_ttl_s,
           "NM_GAMES_MATH_QUEUE_TTL_S", 600.0, 30.0)
    _check(monkeypatch, lim.math_queue_widen_s,
           "NM_GAMES_MATH_QUEUE_WIDEN_S", 120.0, 10.0)
    _check(monkeypatch, lim.alt_flag_threshold,
           "NM_GAMES_ALT_FLAG_THRESHOLD", 3, 5)


def test_finance_health_browser_maps_resolvers(monkeypatch):
    import nomorals.browser.limits as browser
    import nomorals.finance.limits as finance
    import nomorals.health.limits as health
    import nomorals.maps.limits as maps

    _check(monkeypatch, finance.fx_cache_ttl_s,
           "NM_FINANCE_FX_CACHE_TTL_S", 86400.0, 60.0)
    _check(monkeypatch, finance.guard_min_history,
           "NM_FINANCE_GUARD_MIN_HISTORY", 3, 10)
    _check(monkeypatch, health.drift_min_days,
           "NM_HEALTH_DRIFT_MIN_DAYS", 3, 7)
    _check(monkeypatch, health.patterns_min_evidence,
           "NM_HEALTH_PATTERNS_MIN_EVIDENCE", 3, 5)
    monkeypatch.delenv("NM_BROWSER_PROXY_STALE_AFTER_S", raising=False)
    assert browser.limit("proxy_stale_after_s") == 1800.0
    monkeypatch.setenv("NM_BROWSER_PROXY_STALE_AFTER_S", "60")
    assert browser.limit("proxy_stale_after_s") == 60.0
    monkeypatch.setenv("NM_BROWSER_PROXY_STALE_AFTER_S", "0")
    assert browser.limit("proxy_stale_after_s") == 0.0
    _check(monkeypatch, maps.max_label_chars,
           "NM_MAPS_MAX_LABEL_CHARS", 80, 40)


# ── enforcement: connectors ──────────────────────────────────────────

def _vault():
    from nomorals.accounts.vault import CredentialVault
    from nomorals.storage.db import Database

    return CredentialVault(Database(":memory:"), master_passphrase="test")


def test_slack_ceiling_env_driven(monkeypatch):
    from nomorals.connectors.base import ConnectorError
    from nomorals.connectors.slack import SlackConnector

    conn = SlackConnector(_vault())
    monkeypatch.setattr(conn, "_api", lambda *a, **k: {"ok": True, "ts": "1"})
    monkeypatch.delenv("NM_SLACK_MAX_MESSAGE_CHARS", raising=False)
    with pytest.raises(ConnectorError) as ctx:
        conn.send_message("C1", "x" * 40001, confirmed=True)
    assert "40000" in str(ctx.value)
    monkeypatch.setenv("NM_SLACK_MAX_MESSAGE_CHARS", "50000")
    assert conn.send_message("C1", "x" * 40001, confirmed=True)["ts"] == "1"
    monkeypatch.setenv("NM_SLACK_MAX_MESSAGE_CHARS", "0")
    assert conn.send_message("C1", "x" * 90000, confirmed=True)["ts"] == "1"


def test_twilio_guard_env_driven(monkeypatch):
    from nomorals.connectors.base import ConnectorError
    from nomorals.connectors.twilio import TwilioConnector

    conn = TwilioConnector(_vault())
    monkeypatch.setattr(conn, "_api", lambda *a, **k: {"sid": "SM1"})
    monkeypatch.setattr(conn, "_require_credential",
                        lambda: SimpleNamespace(username="AC123",
                                                password="tok"))
    monkeypatch.delenv("NM_TWILIO_MAX_SMS_CHARS", raising=False)
    with pytest.raises(ConnectorError) as ctx:
        conn.send_sms("+15550002222", "x" * 1601,
                      from_number="+15550001111", confirmed=True)
    assert "1600" in str(ctx.value)
    monkeypatch.setenv("NM_TWILIO_MAX_SMS_CHARS", "0")
    result = conn.send_sms("+15550002222", "x" * 5000,
                           from_number="+15550001111", confirmed=True)
    assert result["sid"] == "SM1"


def test_x_ceiling_env_driven(monkeypatch):
    from nomorals.connectors.base import ConnectorError
    from nomorals.connectors.x import XConnector

    conn = XConnector(_vault())
    monkeypatch.setattr(conn, "_api",
                        lambda *a, **k: {"data": {"id": "1"}})
    monkeypatch.delenv("NM_X_MAX_TWEET_CHARS", raising=False)
    with pytest.raises(ConnectorError) as ctx:
        conn.post_tweet("x" * 281, confirmed=True)
    assert "280" in str(ctx.value)
    monkeypatch.setenv("NM_X_MAX_TWEET_CHARS", "0")
    assert conn.post_tweet("x" * 500, confirmed=True)["id"] == "1"


def test_leonardo_floor_and_ceiling_env_driven(monkeypatch):
    from nomorals.connectors.base import ConnectorError
    from nomorals.connectors.leonardo import LeonardoConnector

    conn = LeonardoConnector(_vault())
    monkeypatch.setattr(conn, "_api",
                        lambda *a, **k: {"sdGenerationJob": {"generationId": "g1"}})
    monkeypatch.setattr(conn, "_wait_for_generation",
                        lambda *a, **k: [{"id": "g1"}])
    monkeypatch.delenv("NM_LEONARDO_MIN_DIMENSION", raising=False)
    monkeypatch.delenv("NM_LEONARDO_MAX_DIMENSION", raising=False)
    with pytest.raises(ConnectorError) as ctx:
        conn.generate_image("x", width=16, height=1024, confirmed=True)
    assert "32-2048" in str(ctx.value)
    monkeypatch.setenv("NM_LEONARDO_MIN_DIMENSION", "0")
    assert conn.generate_image("x", width=16, height=1024,
                               confirmed=True) == [{"id": "g1"}]
    monkeypatch.delenv("NM_LEONARDO_MIN_DIMENSION", raising=False)
    monkeypatch.setenv("NM_LEONARDO_MAX_DIMENSION", "0")
    assert conn.generate_image("x", width=4096, height=1024,
                               confirmed=True) == [{"id": "g1"}]


def test_audd_floor_env_driven(monkeypatch, tmp_path):
    from nomorals.connectors.audd import AudDConnector

    clip = tmp_path / "clip.mp3"
    clip.write_bytes(b"\x00" * 100)
    conn = AudDConnector(_vault())
    monkeypatch.setattr(conn, "_load_credential",
                        lambda: SimpleNamespace(password="tok"))
    monkeypatch.setattr(conn, "_prepare_audio", lambda p: p)
    monkeypatch.setattr(conn, "_api_post",
                        lambda *a, **k: {"result": {"artist": "A",
                                                    "title": "T"}})
    monkeypatch.delenv("NM_AUDD_MIN_FILE_BYTES", raising=False)
    refused = conn.recognize(clip)
    assert refused["ok"] is False
    assert "too short to fingerprint" in refused["reason"]
    monkeypatch.setenv("NM_AUDD_MIN_FILE_BYTES", "0")
    got = conn.recognize(clip)
    assert got["ok"] is True and got["artist"] == "A"


def _stripe_signature(secret: str, payload: bytes, ts: float) -> str:
    msg = f"{int(ts)}.".encode() + payload
    digest = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
    return f"t={int(ts)},v1={digest}"


def test_webhook_replay_window_env_driven(monkeypatch):
    from nomorals.connectors.base import ConnectorValidationError
    from nomorals.connectors.webhooks import verify_signature

    payload = b'{"id": "evt_1"}'
    now = time.time()
    sig = _stripe_signature("whsec_test", payload, now - 1000)
    monkeypatch.delenv("NM_WEBHOOKS_REPLAY_WINDOW_S", raising=False)
    with pytest.raises(ConnectorValidationError) as ctx:
        verify_signature("stripe", payload, sig, "whsec_test", now=now)
    assert "replay window" in str(ctx.value)
    monkeypatch.setenv("NM_WEBHOOKS_REPLAY_WINDOW_S", "0")
    verify_signature("stripe", payload, sig, "whsec_test", now=now)


# ── enforcement: games ───────────────────────────────────────────────

def test_open_duel_ttl_zero_never_expires(monkeypatch):
    from nomorals.games.math_class import MathClass

    mc = MathClass()
    monkeypatch.delenv("NM_GAMES_OPEN_DUEL_TTL_S", raising=False)
    duel = mc.create_open_duel("alice", now=1000.0)
    assert duel.expires_at == pytest.approx(1000.0 + 3600.0)
    assert mc.duel_expired(duel, 1000.0 + 3600.0 + 1) is True
    monkeypatch.setenv("NM_GAMES_OPEN_DUEL_TTL_S", "0")
    forever = mc.create_open_duel("bob", now=1000.0)
    assert forever.expires_at == 0.0
    assert mc.duel_expired(forever, 1000.0 + 10**9) is False
    assert mc.join_open_duel(forever.join_code, "carol",
                             now=1000.0 + 10**9)["ok"] is True


def test_math_queue_ttl_zero_keeps_entries(monkeypatch):
    from nomorals.games.math_commands import MathCommandHandler

    handler = MathCommandHandler()
    now = 5000.0
    handler._duel_queue.append({"player": "alice", "tier": "easy",
                                "at": now - 10**6})
    monkeypatch.delenv("NM_GAMES_MATH_QUEUE_TTL_S", raising=False)
    handler._settle_expired(now)
    assert handler._duel_queue == []
    handler._duel_queue.append({"player": "alice", "tier": "easy",
                                "at": now - 10**6})
    monkeypatch.setenv("NM_GAMES_MATH_QUEUE_TTL_S", "0")
    handler._settle_expired(now)
    assert len(handler._duel_queue) == 1


def test_math_queue_widen_zero_never_widens(monkeypatch):
    from nomorals.games.math_commands import MathCommandHandler

    handler = MathCommandHandler()
    monkeypatch.delenv("NM_GAMES_MATH_QUEUE_WIDEN_S", raising=False)
    first = handler._duel_enqueue("alice", "easy", now=1000.0)
    assert first["kind"] == "duel_queue"
    matched = handler._duel_enqueue("bob", "hard", now=1000.0 + 200)
    assert matched.get("matched") is True
    handler2 = MathCommandHandler()
    monkeypatch.setenv("NM_GAMES_MATH_QUEUE_WIDEN_S", "0")
    first = handler2._duel_enqueue("alice", "easy", now=1000.0)
    assert first["kind"] == "duel_queue"
    queued = handler2._duel_enqueue("bob", "hard", now=1000.0 + 10**6)
    assert queued["kind"] == "duel_queue"
    assert len(handler2._duel_queue) == 2


def test_alt_flag_threshold_env_driven(monkeypatch):
    from nomorals.games.math_economy import MathEconomy

    economy = MathEconomy()
    monkeypatch.delenv("NM_GAMES_ALT_FLAG_THRESHOLD", raising=False)
    for player in ("a", "b", "c"):
        economy.verify_member(player, fingerprint="same-device")
    assert len(economy.flags()) == 3
    economy2 = MathEconomy()
    monkeypatch.setenv("NM_GAMES_ALT_FLAG_THRESHOLD", "0")
    for player in ("a", "b", "c", "d", "e"):
        economy2.verify_member(player, fingerprint="same-device")
    assert economy2.flags() == []
    economy3 = MathEconomy()
    monkeypatch.setenv("NM_GAMES_ALT_FLAG_THRESHOLD", "5")
    for player in ("a", "b", "c"):
        economy3.verify_member(player, fingerprint="same-device")
    assert economy3.flags() == []


# ── enforcement: finance / health / browser / maps ──────────────────

def test_fx_cache_ttl_zero_caches_forever(monkeypatch):
    import time as _time

    from nomorals.finance.fx_rates import RatesTable

    table = RatesTable(base="USD", rates={"EUR": 0.9}, source="test",
                       fetched_at=_time.time() - 10**6)
    monkeypatch.delenv("NM_FINANCE_FX_CACHE_TTL_S", raising=False)
    assert table.fresh() is False
    monkeypatch.setenv("NM_FINANCE_FX_CACHE_TTL_S", "0")
    assert table.fresh() is True


def test_guard_min_history_zero_baselines_on_any_sample(monkeypatch):
    from types import SimpleNamespace as NS

    from nomorals.finance.guard import median_outgoing

    txn = NS(amount_kobo=5000, ts=time.time())
    ledger = NS(transactions=lambda **k: [txn])
    monkeypatch.delenv("NM_FINANCE_GUARD_MIN_HISTORY", raising=False)
    assert median_outgoing(ledger) is None  # only 1 sample < 3
    monkeypatch.setenv("NM_FINANCE_GUARD_MIN_HISTORY", "0")
    assert median_outgoing(ledger) == 5000


def _health_timeline(events):
    def _timeline(*, since=None, event_type=None, limit=500, **_k):
        out = [e for e in events
               if (event_type is None or e.event_type == event_type)
               and (since is None or e.ts >= since)]
        return out[:limit]

    return SimpleNamespace(timeline=_timeline)


def _event(ts, event_type, text="", severity=None):
    return SimpleNamespace(ts=ts, event_type=event_type, text=text,
                           severity=severity)


def test_drift_window_zero_claims_on_one_day(monkeypatch, tmp_path):
    import nomorals.health.drift as D

    now = time.time()
    events = [_event(now - 3600, "sleep", "slept 4h last night")]
    monitor = D.DriftMonitor(_health_timeline(events),
                             db_path=tmp_path / "drift.db")
    monkeypatch.delenv("NM_HEALTH_DRIFT_MIN_DAYS", raising=False)
    assert monitor.check(now=now) is None  # 1 day < 3
    monkeypatch.setenv("NM_HEALTH_DRIFT_MIN_DAYS", "0")
    report = monitor.check(now=now)
    assert report is not None
    assert any(s.kind == "sleep_debt" for s in report.signals)
    assert report.signals[0].days == 1


def test_patterns_evidence_zero_claims_on_one_point(monkeypatch):
    import nomorals.health.patterns as P

    now = time.time()
    events = [
        _event(now - 3600, "mood", severity=1),
        _event(now - 11 * 3600, "sleep", "slept 5h last night"),
    ]
    monkeypatch.delenv("NM_HEALTH_PATTERNS_MIN_EVIDENCE", raising=False)
    assert P.detect_patterns(_health_timeline(events)) == []
    monkeypatch.setenv("NM_HEALTH_PATTERNS_MIN_EVIDENCE", "0")
    found = P.detect_patterns(_health_timeline(events))
    assert any(p.kind == "sleep-mood" for p in found)


def test_proxy_stale_zero_never_stale(monkeypatch):
    from nomorals.browser.proxy_picker import _row

    now = 100000.0
    row = {"id": "p1", "protocol": "http", "host": "h", "port": 8080,
           "health": {"last_checked": now - 10**6, "status": "ok"}}
    monkeypatch.delenv("NM_BROWSER_PROXY_STALE_AFTER_S", raising=False)
    assert _row(row, now=now)["stale"] is True
    monkeypatch.setenv("NM_BROWSER_PROXY_STALE_AFTER_S", "0")
    assert _row(row, now=now)["stale"] is False


def test_maps_label_ceiling_zero_unlimited(monkeypatch):
    from nomorals.maps.marks import MarkError, normalize_label

    monkeypatch.delenv("NM_MAPS_MAX_LABEL_CHARS", raising=False)
    with pytest.raises(MarkError):
        normalize_label("x" * 81)
    monkeypatch.setenv("NM_MAPS_MAX_LABEL_CHARS", "0")
    assert normalize_label("x" * 500) == "x" * 500
