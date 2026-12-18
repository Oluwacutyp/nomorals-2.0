"""Caps sweep, slice 32: cap sweep round 10 — media (T5) / accounts /
agents-trial / music_sources / native / research / scheduler / triage /
training / wisdom / cmdline / console / travel / relay / voice /
skills-dashboard / sync (seam) / arena / impossible / learn.

Converts 34 hardcoded constants into the registered cap registry
(35th planned key, ``NM_SYNC_PULL_LIMIT``, was already registered in
``nomorals/sync/config.py`` — re-registering it raised, so http_peer
reads the knob at call time instead; see the sync seam test):

* media 1 (T5 prompt tokens — the spec lives in ``media/caps.py``,
  not flux.py, because flux needs PyTorch and must not become a caps
  owner: registering there would make ``nm core caps`` report flux
  unavailable on torch-less boxes)
* accounts 2 (temp-mail body chars + message bytes)
* agents 1 (trial assist inflight)
* music_sources 2 (radio sample bytes + seconds)
* native 1 (biometric denials)
* research 1 (deep-research refinements)
* scheduler 1 (missed-firing backfill)
* triage 1 (duplicate candidates per item)
* training 2 (unsloth eval samples + tokens)
* wisdom 1 (practice instruction chars)
* cmdline 2 (env list cap; analytics operator cap, registration-only)
* console 1 (termux max cols)
* travel 6 (nearest-airport radius, landed radius, lost-after-misses,
  live max age, track max age, track max points — last three
  registration-only)
* relay 1 (GitHub issue title)
* voice 5 (model-bundle field lengths)
* skill 1 (bughunter dashboard findings — the script reads the knob
  itself; the spec lives in ``skills/caps.py``)
* arena 1 (researcher hours, registration-only)
* impossible 2 (shelve per call, abstract cap — registration-only)
* learn 2 (flashcard interval days, genetics gametes —
  registration-only)

Also in this slice: the failure-ledger verdict (the 200 is an opt-in
knob value, NOT a default — the memory failure tests now set
``NM_CORE_FAILURES_MAX_ENTRIES=200`` explicitly and a new test proves
250 entries survive by default) and the ``PUBLIC_COMMANDS`` 321→335
pin (six stale hard-coded pins now assert the census constant).

0-traps fixed along the way: the temp-mail ``_clip_body`` slice and
the SMTP SIZE refusal both emptied/refused everything at 0; the
trial-assist semaphore, radio sample clamps, biometric lockout,
research depth clamp, scheduler backfill, triage ``take()``,
termux width, travel radii, relay title, voice length checks and
the dashboard break all had a 0-means-empty (or 0-means-refuse)
shape and now treat 0 as unlimited. The unsloth eval keeps its
``count == 0 → None`` shape (0 samples still means \"nothing
scored\", which is what an empty eval set already meant); the
flux hash tokenizer's ``ids[:0]`` trap is fixed the same way.

Registry: 920 -> 954 caps (unlimited 223 -> 224, protective
268 -> 274, areas 69 -> 81).
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, UTC
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute-or-None, env key, default, protective, area).
# attribute is None for keys whose registration is not bound to a
# module constant: the T5 resolver, the dashboard table entry, and
# the nine registration-only knobs (their resolvers already read env
# at call time).
SLICE32_SPECS: tuple[tuple[str, str | None, str, int | float, bool, str], ...] = (
    # media (1) — resolver in media/caps.py
    ("nomorals.media.caps", None,
     "NM_MEDIA_T5_MAX_TOKENS", 512, True, "media"),
    # accounts (2)
    ("nomorals.accounts.temp_mail", "OWN_DOMAIN_MAX_MESSAGE_BYTES",
     "NM_ACCOUNTS_TEMPMAIL_MAX_MESSAGE_BYTES", 1_000_000, True, "accounts"),
    ("nomorals.accounts.temp_mail", "OWN_DOMAIN_MAX_BODY_CHARS",
     "NM_ACCOUNTS_TEMPMAIL_MAX_BODY_CHARS", 200_000, True, "accounts"),
    # agents (1)
    ("nomorals.agents.trial.flow", "_ASSIST_MAX_INFLIGHT",
     "NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT", 2, False, "agents"),
    # music_sources (2)
    ("nomorals.music_sources.radio", "SAMPLE_MAX_BYTES",
     "NM_MUSIC_RADIO_SAMPLE_MAX_BYTES", 2_000_000, True, "music_sources"),
    ("nomorals.music_sources.radio", "SAMPLE_MAX_SECONDS",
     "NM_MUSIC_RADIO_SAMPLE_MAX_SECONDS", 120, False, "music_sources"),
    # native (1)
    ("nomorals.native.biometric", "_MAX_DENIALS",
     "NM_NATIVE_BIOMETRIC_MAX_DENIALS", 5, True, "native"),
    # research (1)
    ("nomorals.research.pipeline", "_MAX_REFINEMENTS",
     "NM_RESEARCH_MAX_REFINEMENTS", 3, False, "research"),
    # scheduler (1)
    ("nomorals.scheduler.unified_scheduler", "MAX_BACKFILL",
     "NM_SCHEDULER_MAX_BACKFILL", 100, False, "scheduler"),
    # triage (1)
    ("nomorals.triage.similarity", "MAX_CANDIDATES_PER_ITEM",
     "NM_TRIAGE_MAX_CANDIDATES_PER_ITEM", 3, False, "triage"),
    # training (2)
    ("nomorals.training.backends.unsloth", "EVAL_MAX_SAMPLES",
     "NM_TRAINING_EVAL_MAX_SAMPLES", 16, False, "training"),
    ("nomorals.training.backends.unsloth", "EVAL_MAX_TOKENS",
     "NM_TRAINING_EVAL_MAX_TOKENS", 512, False, "training"),
    # wisdom (1)
    ("nomorals.wisdom.practice", "MAX_INSTRUCTION_CHARS",
     "NM_WISDOM_MAX_INSTRUCTION_CHARS", 200, False, "wisdom"),
    # cmdline (2)
    ("nomorals.cmdline.commands.env", "_LIST_CAP",
     "NM_CMDLINE_ENV_LIST_CAP", 200, False, "cmdline"),
    ("nomorals.cmdline.commands.analytics", None,
     "NM_ANALYTICS_MAX_LIMIT", 0, False, "cmdline"),
    # console (1)
    ("nomorals.console.termux", "MAX_COLS",
     "NM_CONSOLE_TERMUX_MAX_COLS", 80, False, "console"),
    # travel (6)
    ("nomorals.travel.tracking", "NEAREST_AIRPORT_MAX_KM",
     "NM_TRAVEL_NEAREST_AIRPORT_MAX_KM", 300.0, False, "travel"),
    ("nomorals.travel.tracking", "LANDED_NEAR_KM",
     "NM_TRAVEL_LANDED_NEAR_KM", 60.0, False, "travel"),
    ("nomorals.travel.tracking", "LOST_AFTER_MISSES",
     "NM_TRAVEL_LOST_AFTER_MISSES", 3, False, "travel"),
    ("nomorals.travel.tracking", None,
     "NM_TRAVEL_LIVE_MAX_AGE_S", 120.0, False, "travel"),
    ("nomorals.travel.tracking", None,
     "NM_TRAVEL_TRACK_MAX_AGE_S", 86400.0, False, "travel"),
    ("nomorals.travel.tracking", None,
     "NM_TRAVEL_TRACK_MAX_POINTS", 500, False, "travel"),
    # relay (1)
    ("nomorals.relay.content", "GITHUB_TITLE_MAX",
     "NM_RELAY_GITHUB_TITLE_MAX", 256, False, "relay"),
    # voice (5)
    ("nomorals.voice.model_bundle", "_MAX_FORMAT_VERSION_LEN",
     "NM_VOICE_MODEL_BUNDLE_MAX_FORMAT_VERSION_LEN", 12, False, "voice"),
    ("nomorals.voice.model_bundle", "_MAX_TOKEN_LEN",
     "NM_VOICE_MODEL_BUNDLE_MAX_TOKEN_LEN", 32, False, "voice"),
    ("nomorals.voice.model_bundle", "_MAX_NAME_LEN",
     "NM_VOICE_MODEL_BUNDLE_MAX_NAME_LEN", 255, False, "voice"),
    ("nomorals.voice.model_bundle", "_MAX_AUTHOR_LEN",
     "NM_VOICE_MODEL_BUNDLE_MAX_AUTHOR_LEN", 20, False, "voice"),
    ("nomorals.voice.model_bundle", "_MAX_PASSWORD_LEN",
     "NM_VOICE_MODEL_BUNDLE_MAX_PASSWORD_LEN", 64, False, "voice"),
    # skill (1) — registered in the SKILL_CAPS table
    ("nomorals.skills.caps", None,
     "NM_SKILLS_DASHBOARD_MAX_FINDINGS", 5000, False, "skill"),
    # arena (1) — registration-only
    ("nomorals.agents.arena_researcher.loop", None,
     "NM_ARENA_RESEARCHER_HOURS", 24.0, False, "arena"),
    # impossible (2) — registration-only
    ("nomorals.impossible.library", None,
     "NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", 40, False, "impossible"),
    ("nomorals.impossible.library", None,
     "NM_IMPOSSIBLE_ABSTRACT_CAP", 500, False, "impossible"),
    # learn (2) — registration-only
    ("nomorals.learn.flashcards", None,
     "NM_LEARN_MAX_INTERVAL_DAYS", 36500.0, False, "learn"),
    ("nomorals.learn.genetics", None,
     "NM_LEARN_MAX_GAMETES", 4096, True, "learn"),
)

#: Specs bound to a module constant (the fresh-interpreter probes).
BOUND_SPECS = tuple(s for s in SLICE32_SPECS if s[1] is not None)

EXPECTED_AREAS = {
    "media": 152, "agents": 137, "social": 61, "core": 42,
    "tools": 44, "books": 33, "craftlibs": 32, "browser": 30,
    "games": 36, "trigger": 26, "security": 16, "connectors": 16,
    "voice": 16, "finance": 15, "studio": 15, "research": 14,
    "sync": 14, "visuals": 16, "commerce": 12, "storage": 11,
    "maps": 11, "context": 11, "documents": 11, "codews": 10,
    "audio": 10, "memory": 10, "health": 9, "skill": 9,
    "scheduler": 8, "marketing": 8, "property": 7, "arena": 7,
    "search": 7, "workspace": 8, "train": 6, "community": 7,
    "travel": 7, "shows": 5, "immune": 5, "api": 5,
    "llm": 4, "hub": 4, "novel": 4, "legal": 4,
    "prompt": 4, "missions": 3, "partner": 3, "scam": 3,
    "characters": 5, "museum": 3, "decoder": 2, "cmdline": 2,
    "accounts": 3, "archive": 2, "retrieval": 2, "adaptive": 2,
    "music": 3, "anime": 2, "archives": 2, "stream": 2,
    "goals": 2, "cognition": 2, "tui": 2, "music_sources": 2,
    "training": 2, "impossible": 2, "learn": 2, "wisdom": 1,
    "power": 1, "resource": 1, "failure": 1, "heal": 1,
    "specialist": 1, "vision": 1, "wiki": 1, "computer": 1,
    "execbox": 1, "native": 1, "triage": 1, "console": 1,
    "relay": 4, "mesh": 1, "plugins": 2, "ta": 2,
    "webgames": 1, "preferences": 3, "autonomy": 1, "commitments": 1,
    "decisions": 1, "focus": 1, "planning": 4, "people": 2,
    "identity": 1, "life": 1, "family": 2, "household": 2,
    "chat-jobs": 1,
}


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice32():
    """920 -> 954: +1 media, +2 accounts, +1 agents, +2 music_sources,
    +1 native, +1 research, +1 scheduler, +1 triage, +2 training,
    +1 wisdom, +2 cmdline, +1 console, +6 travel, +1 relay, +5 voice,
    +1 skill, +1 arena, +2 impossible, +2 learn. Unlimited 223 ->
    224 (analytics operator cap defaults to 0); protective 268 ->
    274 (T5 tokens, temp-mail body/message bytes, radio sample
    bytes, biometric denials, learn gametes)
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
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice32_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE32_SPECS) == 34
    for module, _attr, key, default, protective, area in SLICE32_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice32_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar in SLICE32_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar in SLICE32_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice32():
    for module, _attr, _key, _d, _p, _ar in SLICE32_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice32_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE32_SPECS:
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


# ── T5 resolver (flux itself is torch-gated) ─────────────────────────

def test_t5_resolver_reads_env(monkeypatch):
    """NM_MEDIA_T5_MAX_TOKENS: the spec lives in media/caps.py and
    flux resolves it at call time; the flux constant stays a legacy
    512 default (it is no longer loaded at the enforcement point).
    The constant is read off the source with ast — importing flux
    itself needs PyTorch, which this cell lacks."""
    import ast

    from nomorals.media import caps as media_caps

    flux_src = (Path(__file__).resolve().parent.parent / "nomorals"
                / "media" / "imggen" / "flux.py").read_text()
    tree = ast.parse(flux_src)
    legacy = [node for node in ast.walk(tree)
              if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "T5_MAX_TOKENS"
                      for t in node.targets)]
    assert len(legacy) == 1
    assert isinstance(legacy[0].value, ast.Constant)
    assert legacy[0].value.value == 512
    monkeypatch.delenv("NM_MEDIA_T5_MAX_TOKENS", raising=False)
    assert media_caps.max_t5_tokens() == 512
    monkeypatch.setenv("NM_MEDIA_T5_MAX_TOKENS", "7")
    assert media_caps.max_t5_tokens() == 7
    monkeypatch.setenv("NM_MEDIA_T5_MAX_TOKENS", "0")
    assert media_caps.max_t5_tokens() == 0


# ── registration-only resolvers ──────────────────────────────────────

def test_arena_hours_resolver(monkeypatch):
    """Arena researcher cadence: a cadence, not a cap — 0/non-positive
    falls back to the 24h default, a positive value clamps to
    [6h, 168h]."""
    from nomorals.agents.arena_researcher.loop import arena_hours

    monkeypatch.delenv("NM_ARENA_RESEARCHER_HOURS", raising=False)
    assert arena_hours() == 24.0
    monkeypatch.setenv("NM_ARENA_RESEARCHER_HOURS", "48")
    assert arena_hours() == 48.0
    monkeypatch.setenv("NM_ARENA_RESEARCHER_HOURS", "200")
    assert arena_hours() == 168.0
    monkeypatch.setenv("NM_ARENA_RESEARCHER_HOURS", "0")
    assert arena_hours() == 24.0


def test_analytics_max_limit_resolver(monkeypatch):
    from nomorals.cmdline.commands.analytics import _max_limit

    monkeypatch.delenv("NM_ANALYTICS_MAX_LIMIT", raising=False)
    assert _max_limit() == 0
    monkeypatch.setenv("NM_ANALYTICS_MAX_LIMIT", "50")
    assert _max_limit() == 50
    monkeypatch.setenv("NM_ANALYTICS_MAX_LIMIT", "0")
    assert _max_limit() == 0


def test_impossible_resolvers(monkeypatch):
    """Both impossible knobs return inf at 0 (unlimited)."""
    from nomorals.impossible.library import abstract_cap, max_shelve_per_call

    monkeypatch.delenv("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", raising=False)
    monkeypatch.delenv("NM_IMPOSSIBLE_ABSTRACT_CAP", raising=False)
    assert max_shelve_per_call() == 40
    assert abstract_cap() == 500
    monkeypatch.setenv("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", "7")
    monkeypatch.setenv("NM_IMPOSSIBLE_ABSTRACT_CAP", "9")
    assert max_shelve_per_call() == 7
    assert abstract_cap() == 9
    monkeypatch.setenv("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", "0")
    monkeypatch.setenv("NM_IMPOSSIBLE_ABSTRACT_CAP", "0")
    assert max_shelve_per_call() == float("inf")
    assert abstract_cap() == float("inf")


def test_learn_resolvers(monkeypatch):
    """Flashcard interval ceiling and gamete cap: 0 = unlimited."""
    from nomorals.learn.flashcards import max_interval_days
    from nomorals.learn.genetics import max_gametes

    monkeypatch.delenv("NM_LEARN_MAX_INTERVAL_DAYS", raising=False)
    monkeypatch.delenv("NM_LEARN_MAX_GAMETES", raising=False)
    assert max_interval_days() == 36500.0
    assert max_gametes() == 4096
    monkeypatch.setenv("NM_LEARN_MAX_INTERVAL_DAYS", "30")
    monkeypatch.setenv("NM_LEARN_MAX_GAMETES", "8")
    assert max_interval_days() == 30.0
    assert max_gametes() == 8
    monkeypatch.setenv("NM_LEARN_MAX_INTERVAL_DAYS", "0")
    monkeypatch.setenv("NM_LEARN_MAX_GAMETES", "0")
    assert max_interval_days() == float("inf")
    assert max_gametes() == float("inf")


def test_travel_live_track_resolvers(monkeypatch):
    """Travel live/track knobs: 0 = never stale / keep everything."""
    from nomorals.travel.tracking import (
        configured_live_max_age_s,
        configured_track_max_age_s,
        configured_track_max_points,
    )

    monkeypatch.delenv("NM_TRAVEL_LIVE_MAX_AGE_S", raising=False)
    monkeypatch.delenv("NM_TRAVEL_TRACK_MAX_AGE_S", raising=False)
    monkeypatch.delenv("NM_TRAVEL_TRACK_MAX_POINTS", raising=False)
    assert configured_live_max_age_s() == 120.0
    assert configured_track_max_age_s() == 86400.0
    assert configured_track_max_points() == 500
    monkeypatch.setenv("NM_TRAVEL_LIVE_MAX_AGE_S", "0")
    monkeypatch.setenv("NM_TRAVEL_TRACK_MAX_AGE_S", "0")
    monkeypatch.setenv("NM_TRAVEL_TRACK_MAX_POINTS", "0")
    assert configured_live_max_age_s() == 0
    assert configured_track_max_age_s() == 0
    assert configured_track_max_points() == 0


def test_sync_pull_limit_seam(monkeypatch):
    """NM_SYNC_PULL_LIMIT was already registered in sync/config.py
    (default 500) — http_peer reads the knob at call time instead of
    registering it a second time (the registry rejects a duplicate
    spec)."""
    from nomorals.sync.http_peer import _resolve_pull_limit

    monkeypatch.delenv("NM_SYNC_PULL_LIMIT", raising=False)
    assert _resolve_pull_limit(None) == 500
    monkeypatch.setenv("NM_SYNC_PULL_LIMIT", "7")
    assert _resolve_pull_limit(None) == 7
    monkeypatch.setenv("NM_SYNC_PULL_LIMIT", "0")
    assert _resolve_pull_limit(None) == 0
    assert _resolve_pull_limit(0) == 0
    assert _resolve_pull_limit(3) == 3


# ── behavioural 0-probes ─────────────────────────────────────────────

def test_temp_mail_body_clip_at_zero(monkeypatch):
    """Temp-mail body clip: at cap 5 a 10-char body keeps 5 chars;
    at 0 it keeps everything (the old bare slice emptied it)."""
    from nomorals.accounts import temp_mail as tm_mod

    monkeypatch.setattr(tm_mod, "OWN_DOMAIN_MAX_BODY_CHARS", 5)
    assert tm_mod._clip_body("0123456789") == "01234"
    monkeypatch.setattr(tm_mod, "OWN_DOMAIN_MAX_BODY_CHARS", 0)
    assert tm_mod._clip_body("0123456789") == "0123456789"


def test_trial_assist_max_inflight_resolver(monkeypatch, tmp_path):
    """Trial assist inflight: env wins over profile/default, and 0
    means no semaphore at all on the flow (unlimited)."""
    from nomorals.agents.trial.flow import TrialFlow, _assist_max_inflight

    monkeypatch.setenv("NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT", "7")
    assert _assist_max_inflight() == 7
    monkeypatch.setenv("NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT", "0")
    assert _assist_max_inflight() == 0
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home=str(tmp_path / "home")), db=None)
    flow = TrialFlow(ctx)
    assert flow._assist_sem is None
    monkeypatch.setenv("NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT", "2")
    flow2 = TrialFlow(ctx)
    assert flow2._assist_sem is not None


class _FakeStream:
    """Minimal readable stream for capture_sample: yields the given
    chunks, then EOF."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n: int = -1) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


def test_radio_sample_bytes_cap_at_zero(monkeypatch, tmp_path):
    """Radio sample: at a 10-byte cap only 10 bytes land; at 0 the
    whole stream lands (the old ``max(1, ...)`` + ``min`` shape
    could never lift the byte bound)."""
    from nomorals.music_sources import radio as radio_mod
    from nomorals.music_sources.radio import Station, capture_sample

    station = Station(name="Test FM", city="Testville", country="TS",
                      lat=0.0, lon=0.0,
                      stream_url="http://example.invalid/stream")
    payload = [b"ID3" + b"x" * 97]  # 100 bytes in one chunk
    monkeypatch.setattr(radio_mod, "SAMPLE_MAX_BYTES", 10)
    got = capture_sample(station, dest_dir=tmp_path, seconds=60,
                         read_fn=lambda _url: _FakeStream(list(payload)))
    assert got.ok is True
    assert got.n_bytes == 10
    monkeypatch.setattr(radio_mod, "SAMPLE_MAX_BYTES", 0)
    got = capture_sample(station, dest_dir=tmp_path, seconds=60,
                         read_fn=lambda _url: _FakeStream(list(payload)))
    assert got.ok is True
    assert got.n_bytes == 100


def test_biometric_denials_at_zero(monkeypatch):
    """Biometric lockout: 2 denials arm it at cap 2; at 0 denials
    never arm it."""
    import time

    import nomorals.native.biometric as bio_mod

    monkeypatch.setattr(bio_mod, "_MAX_DENIALS", 2)
    bio_mod._denial_times.clear()
    bio_mod._lockout_until = 0.0
    bio_mod._record_denial()
    assert bio_mod._lockout_until == 0.0
    bio_mod._record_denial()
    assert bio_mod._lockout_until > time.monotonic()
    monkeypatch.setattr(bio_mod, "_MAX_DENIALS", 0)
    bio_mod._denial_times.clear()
    bio_mod._lockout_until = 0.0
    for _ in range(5):
        bio_mod._record_denial()
    assert bio_mod._lockout_until == 0.0


def test_scheduler_backfill_cap_at_zero():
    """Scheduler backfill: an interval job every 60s over 1000s has
    16 missed firings; cap 2 keeps 2, cap 0 keeps all 16."""
    from nomorals.scheduler.unified_scheduler import (
        UnifiedJob, missed_firings)

    job = UnifiedJob(job_id="j", name="tick",
                     recurrence={"type": "interval", "spec": 60},
                     created_at=0.0, last_run=None)
    assert missed_firings(job, 1000.0, cap=2) == [60.0, 120.0]
    assert len(missed_firings(job, 1000.0, cap=0)) == 16
    assert missed_firings(job, 1000.0) == missed_firings(
        job, 1000.0, cap=100)


def _triage_item(number: int, title: str, **over) -> dict:
    item = {
        "repo": "Oluwacutyp/nomorals-2.0",
        "number": number,
        "kind": "issue",
        "title": title,
        "body": "",
        "state": "open",
        "labels": [],
        "author": "someone",
        "comments": 0,
        "created_at": "2026-11-01T00:00:00Z",
        "updated_at": "2026-11-18T00:00:00Z",
    }
    item.update(over)
    return item


def test_triage_candidates_at_zero():
    """Triage duplicates: 6 near-identical pool items, cap 3 keeps
    3, cap 0 returns all 6 (the old ``[:0]`` returned none)."""
    from nomorals.triage import similarity as triage_sim

    now = datetime(2026, 11, 18, tzinfo=UTC)
    base = _triage_item(1, "login crash password valid")
    pool = [_triage_item(n, "login crash password valid extra words here")
            for n in range(2, 8)]
    assert len(triage_sim.duplicate_candidates(pool, base, now=now)) == 3
    assert len(triage_sim.duplicate_candidates(
        pool, base, now=now, limit=0)) == 6


def test_wisdom_instruction_at_zero(monkeypatch):
    """Wisdom practice: a 201-char instruction fails at cap 200 and
    passes at 0."""
    from nomorals.wisdom import practice as wisdom_mod
    from nomorals.wisdom.practice import Phase, PracticeError

    phase = Phase(label="breathe", seconds=60.0,
                  instruction="x" * 201, repeat=1)
    monkeypatch.setattr(wisdom_mod, "MAX_INSTRUCTION_CHARS", 200)
    with pytest.raises(PracticeError):
        phase.validate("test")
    monkeypatch.setattr(wisdom_mod, "MAX_INSTRUCTION_CHARS", 0)
    phase.validate("test")


def test_cmdline_env_list_cap_at_zero(monkeypatch, capsys):
    """``nm env list``: with 5 matching variables, cap 2 shows 2 and
    says so; cap 0 shows all 5."""
    from nomorals.cmdline.commands import env as env_mod

    for i in range(5):
        monkeypatch.setenv(f"NM_S32TEST_VAR{i}", "v")
    args = argparse.Namespace(env_action="list", prefix="NM_S32TEST_",
                              all=False, json=False, show=True)
    monkeypatch.setattr(env_mod, "_LIST_CAP", 2)
    assert env_mod._cmd_env(args, None) == 0
    out = capsys.readouterr().out
    assert "(showing first 2)" in out
    assert out.count("NM_S32TEST_VAR") == 2
    monkeypatch.setattr(env_mod, "_LIST_CAP", 0)
    assert env_mod._cmd_env(args, None) == 0
    out = capsys.readouterr().out
    assert "(showing first" not in out
    assert out.count("NM_S32TEST_VAR") == 5


def test_termux_width_at_zero(monkeypatch):
    """Termux render: a 106-char title line clips to 80 at the
    default cap and stays whole at 0."""
    from nomorals.console import termux as termux_mod

    state = {"title": "x" * 100}
    monkeypatch.setattr(termux_mod, "MAX_COLS", 80)
    assert max(len(line) for line in
               termux_mod.render(state).splitlines()) == 80
    monkeypatch.setattr(termux_mod, "MAX_COLS", 0)
    assert max(len(line) for line in
               termux_mod.render(state).splitlines()) == 106


def test_travel_nearest_airport_at_zero(monkeypatch):
    """Travel nearest airport: at the seeded airport's own coords a
    1 km radius finds it; 20 degrees away a 0.001 km radius finds
    nothing — but radius 0 (unlimited) still finds the nearest
    airport regardless of distance."""
    from nomorals.travel.tracking import _load_coords, nearest_airport

    coords = _load_coords()
    assert coords, "seed airport table must not be empty"
    code, (lat, lon, _name, _city, _country) = next(iter(coords.items()))
    assert nearest_airport(lat, lon, max_km=1.0)["iata"] == code
    far_lat, far_lon = lat + 20.0, lon + 20.0
    assert nearest_airport(far_lat, far_lon, max_km=0.001) is None
    found = nearest_airport(far_lat, far_lon, max_km=0)
    assert found is not None and found["iata"] in coords


def test_relay_title_at_zero(monkeypatch):
    """Relay GitHub title: a 300-char title truncates to 256 chars
    (with an ellipsis) at the default cap and stays whole at 0."""
    from nomorals.relay import content as relay_mod
    from nomorals.relay.content import build_issue_title

    title = "t" * 300
    monkeypatch.setattr(relay_mod, "GITHUB_TITLE_MAX", 256)
    got = build_issue_title("app", title)
    assert len(got) == 256
    assert got.endswith("…")
    monkeypatch.setattr(relay_mod, "GITHUB_TITLE_MAX", 0)
    got = build_issue_title("app", title)
    assert got.endswith("t" * 10)
    assert len(got) > 256


def test_voice_bundle_lengths_at_zero(monkeypatch):
    """Voice model bundle: a 300-char name fails at cap 255 and
    passes at 0 — but a token with illegal characters still fails
    at 0 (the regex is validation, not the length knob)."""
    from nomorals.voice import model_bundle as vb_mod
    from nomorals.voice.model_bundle import (
        ModelBundleError, _validate_fast_fields)

    monkeypatch.setattr(vb_mod, "_MAX_NAME_LEN", 255)
    with pytest.raises(ModelBundleError):
        _validate_fast_fields("1.0.0", "tok1", "n" * 300, "author")
    monkeypatch.setattr(vb_mod, "_MAX_NAME_LEN", 0)
    _validate_fast_fields("1.0.0", "tok1", "n" * 300, "author")
    monkeypatch.setattr(vb_mod, "_MAX_TOKEN_LEN", 0)
    with pytest.raises(ModelBundleError):
        _validate_fast_fields("1.0.0", "bad token!", "name", "author")


def _load_dashboard_module():
    """Import the standalone bughunter dashboard script by path."""
    path = (Path(__file__).resolve().parent.parent / "nomorals" / "skills"
            / "library" / "bughunter" / "skills" / "offensive-osint"
            / "scripts" / "dashboard.py")
    spec = importlib.util.spec_from_file_location(
        "slice32_dashboard", str(path))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dashboard_findings_cap_at_zero(monkeypatch, tmp_path):
    """Bughunter dashboard: 3 files each holding an AWS key — env
    cap 2 truncates after 2 findings, env 0 returns all 3."""
    dash = _load_dashboard_module()
    for i in range(3):
        (tmp_path / f"leak{i}.txt").write_text(
            f"key = AKIA{'A' * 16}\n", encoding="utf-8")
    monkeypatch.setenv("NM_SKILLS_DASHBOARD_MAX_FINDINGS", "2")
    got = dash.run_scan(str(tmp_path))
    assert got["ok"] is True
    assert got["truncated"] is True
    assert len(got["findings"]) == 2
    monkeypatch.setenv("NM_SKILLS_DASHBOARD_MAX_FINDINGS", "0")
    got = dash.run_scan(str(tmp_path))
    assert got["truncated"] is False
    assert len(got["findings"]) == 3


def test_cad_solve_max_iter_threaded(monkeypatch):
    """CAD solver: the dead ``max_iter`` parameter is wired through
    now — ``solve()`` hands its value (or the registered knob when
    None) to every component's ``lm_solve`` call. The rectangle
    converges at the default and at 0 (unlimited); a wrapper
    around ``lm_solve`` proves the explicit value arrives."""
    import nomorals.media.cad.solver as solver_mod
    from nomorals.media.cad import CadDocument, CadEditor, GeomRef
    from nomorals.media.cad.solver import solve

    def _rect_doc() -> CadDocument:
        doc = CadDocument.blank(title="rectangle")
        ed = CadEditor(doc)
        a = ed.add_line((0.0, 0.0), (10.0, 0.0))
        b = ed.add_line((10.0, 0.0), (10.0, 5.0))
        c = ed.add_line((10.0, 5.0), (0.0, 5.0))
        d = ed.add_line((0.0, 5.0), (0.0, 0.0))
        for first, second in ((a, b), (b, c), (c, d), (d, a)):
            ed.constrain("coincident",
                         [GeomRef(first, "end"), GeomRef(second, "start")])
        ed.constrain("horizontal", [GeomRef(a, "whole")])
        ed.constrain("horizontal", [GeomRef(c, "whole")])
        ed.constrain("vertical", [GeomRef(b, "whole")])
        ed.constrain("vertical", [GeomRef(d, "whole")])
        return doc

    assert solve(_rect_doc())["converged"] is True
    assert solve(_rect_doc(), max_iter=0)["converged"] is True

    seen: list[int] = []
    real_lm_solve = solver_mod.lm_solve

    def _recording_lm_solve(f, x0, free, weights, tol, max_iter):
        seen.append(max_iter)
        return real_lm_solve(f, x0, free, weights, tol, max_iter)

    monkeypatch.setattr(solver_mod, "lm_solve", _recording_lm_solve)
    solve(_rect_doc())
    assert seen and all(v == 200 for v in seen), seen
    seen.clear()
    solve(_rect_doc(), max_iter=1)
    assert seen and all(v == 1 for v in seen), seen
    seen.clear()
    solve(_rect_doc(), max_iter=0)
    assert seen and all(v == 0 for v in seen), seen


# ── museum zip caps (slice 31: inspection only) ──────────────────────

class _FakeLibrary:
    """Minimal library stand-in for pure-Museum unit tests."""

    def __init__(self, slugs: list[str]) -> None:
        self._slugs = slugs

    def list_books(self) -> list[dict]:
        return [{"slug": s, "title": s, "chapters": 1, "tags": []}
                for s in self._slugs]


def _seed_downloads(downloads: Path) -> None:
    downloads.mkdir(parents=True, exist_ok=True)
    (downloads / "golden-hour.wav").write_bytes(b"RIFF" + b"\0" * 100)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(3):
            zf.writestr(f"member{i}.txt", "x" * 20)
    (downloads / "three-pack.zip").write_bytes(buf.getvalue())


def _museum(tmp_path: Path):
    from nomorals.museum import Museum

    downloads = tmp_path / "data" / "downloads"
    _seed_downloads(downloads)
    return Museum(
        downloads_root=downloads,
        archives_root=tmp_path / "workspace" / "archives",
        museum_root=tmp_path / "museum",
        library=_FakeLibrary(["dragon-codex"]))


def test_museum_zip_files_cap_at_zero(monkeypatch, tmp_path):
    """Museum zip file cap: a 3-member zip refuses to unpack at cap
    2 and unpacks fine at 0."""
    import nomorals.museum as museum_mod

    museum = _museum(tmp_path)
    monkeypatch.setattr(museum_mod, "_ZIP_MAX_FILES", 2)
    with pytest.raises(ValueError, match="museum caps"):
        museum.unzip_card("downloads-files:three-pack.zip")
    monkeypatch.setattr(museum_mod, "_ZIP_MAX_FILES", 0)
    out = museum.unzip_card("downloads-files:three-pack.zip")
    assert out["files"] == 3


def test_museum_zip_bytes_cap_at_zero(monkeypatch, tmp_path):
    """Museum zip byte cap: the 104-byte wav refuses to zip at a
    10-byte cap and zips fine at 0; the 60-byte three-pack refuses
    to unpack at 10 bytes and unpacks fine at 0."""
    import nomorals.museum as museum_mod

    museum = _museum(tmp_path)
    monkeypatch.setattr(museum_mod, "_ZIP_MAX_BYTES", 10)
    with pytest.raises(ValueError, match="museum caps"):
        museum.zip_card("downloads-audio:golden-hour.wav")
    with pytest.raises(ValueError, match="museum caps"):
        museum.unzip_card("downloads-files:three-pack.zip")
    monkeypatch.setattr(museum_mod, "_ZIP_MAX_BYTES", 0)
    assert museum.zip_card("downloads-audio:golden-hour.wav")["files"] == 1
    assert museum.unzip_card(
        "downloads-files:three-pack.zip")["files"] == 3


# ── missions stage-failure guard (slice 31: inspection only) ────────

def _mission_spec(**over):
    base = {"clips": [{"path": "a.mp4", "start": 0.0, "end": 2.0}],
            "segments": [[0, 2.0]], "fps": 30, "width": 1080,
            "height": 1920, "seed": 0}
    base.update(over)
    return base


def _mission_store_and_ctx(tmp_path):
    from nomorals.missions import MissionStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    store = MissionStore(db)
    home = tmp_path / "home"
    home.mkdir()
    db2 = Database(str(tmp_path / "test.db"))
    db2.migrate()
    ctx = SimpleNamespace(settings=SimpleNamespace(home=str(home)),
                          db=db2)
    return store, ctx


def _enqueue_mission(store, tmp_path):
    from nomorals.missions.render_queue import enqueue_render

    src = tmp_path / "a.mp4"
    src.write_bytes(b"data")
    return enqueue_render(store, sources=[src], spec=_mission_spec())


def _failing_tick(store, ctx):
    from nomorals.missions.render_driver import run_render_tick_once

    def render_fn(*, stage, state):
        raise RuntimeError("ffmpeg blew up")

    return run_render_tick_once(ctx, store=store, render_fn=render_fn)


def test_missions_stage_failure_cap_one(monkeypatch, tmp_path):
    """Missions stage-failure guard: at cap 1 a single failing tick
    fails the mission (the default-3 behaviour is covered by the
    existing gapfix test)."""
    import nomorals.missions.render_driver as driver_mod

    store, ctx = _mission_store_and_ctx(tmp_path)
    mission = _enqueue_mission(store, tmp_path)
    monkeypatch.setattr(driver_mod, "MAX_STAGE_FAILURES", 1)
    result = _failing_tick(store, ctx)
    assert result["failed"] == [mission.id]
    assert store.get(mission.id).status == "failed"


def test_missions_stage_failure_cap_zero_never_fails(monkeypatch, tmp_path):
    """Missions stage-failure guard: at 0 the mission never fails
    on stage-failure count — five failing ticks, still not failed,
    failures still recorded."""
    import nomorals.missions.render_driver as driver_mod

    store, ctx = _mission_store_and_ctx(tmp_path)
    mission = _enqueue_mission(store, tmp_path)
    monkeypatch.setattr(driver_mod, "MAX_STAGE_FAILURES", 0)
    for _ in range(5):
        result = _failing_tick(store, ctx)
    assert result["failed"] == []
    assert store.get(mission.id).status != "failed"
    m = store.get(mission.id)
    render_state = m.state.get("render", {})
    assert render_state.get("consecutive_failures") == 5
    assert "ffmpeg blew up" in render_state.get("last_error", "")
