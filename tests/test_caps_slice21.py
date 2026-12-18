"""Caps sweep, slice 21: the archive zip-bomb guard fix + the
CONTEXT / NOVEL / SCHEDULER / VOICE cap clusters.

- Archive: ``nomorals/tools/archive.py`` preflighted the zip-bomb
  caps with no ``> 0`` guard, so the 0 = unlimited default refused
  every non-empty archive (slice 20 left this for its own slice).
  The fix is deliberate: 0 = unlimited stays the default — the
  Archivist engine underneath already treats 0 as unlimited at
  every enforcement point, and this module's own comment always
  said 0 = unlimited — and both knobs are now registered caps, so
  the old protective bounds (10000 files / 2048 MiB) are an env
  opt-in, not the default.
- CONTEXT (11) / NOVEL (4) / SCHEDULER (7) / VOICE (11) caps
  registered; every 0 semantic verified at the enforcement point.

Registry: 449 -> 484 caps (173 -> 187 unlimited, 157 -> 163 protective).
"""

from __future__ import annotations

import importlib
import os
import random
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.agents.limits import SCHEDULER_CAPS
from nomorals.books.limits import NOVEL_CAPS
from nomorals.context.caps import CONTEXT_CAPS
from nomorals.core.limits import registered_caps
from nomorals.tools import archive as A
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data
from nomorals.voice.standalone import _CAPS as VOICE_CAPS
from nomorals.voice.standalone import _VOICE_CAP_DEFAULTS

# ── registry completeness ────────────────────────────────────────────

EXPECTED_AREAS = {
    "media": 152, "characters": 5, "core": 42, "books": 33,
    "craftlibs": 32, "browser": 30, "connectors": 16, "studio": 15,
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

SLICE21_KEYS = {
    "NM_ARCHIVE_MAX_EXTRACT_FILES",
    "NM_ARCHIVE_MAX_EXTRACT_MB",
    *(env for env, _d, _w, _p in CONTEXT_CAPS),
    *(env for env, _d, _w, _p in NOVEL_CAPS),
    *(env for env, _d, _w, _p in SCHEDULER_CAPS),
    *(_VOICE_CAP_DEFAULTS),
}


def test_registry_totals_after_slice21():
    """449 -> 484: +2 archive, +11 context, +4 novel, +7 scheduler, +11 voice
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


def test_owner_modules_cover_slice21():
    for mod in ("nomorals.tools.archive", "nomorals.context.caps", "nomorals.voice.standalone"):
        assert mod in CAP_OWNER_MODULES, mod


def test_context_caps_table_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(CONTEXT_CAPS) == 11
    for env, default, _what, protective in CONTEXT_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "context", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.context.caps", env


def test_novel_caps_table_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(NOVEL_CAPS) == 4
    for env, default, _what, protective in NOVEL_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "novel", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.books.limits", env


def test_scheduler_caps_table_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SCHEDULER_CAPS) == 7
    for env, default, _what, protective in SCHEDULER_CAPS:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "scheduler", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.agents.limits", env


def test_voice_caps_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(VOICE_CAPS) == 11
    assert set(_VOICE_CAP_DEFAULTS) == {env for _w, env, _r in VOICE_CAPS}
    for _what, env, _rule in VOICE_CAPS:
        default, protective = _VOICE_CAP_DEFAULTS[env]
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "voice", env
        assert specs[env].protective == protective, env
        assert specs[env].module == "nomorals.voice.standalone", env


def test_archive_caps_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    for env in ("NM_ARCHIVE_MAX_EXTRACT_FILES", "NM_ARCHIVE_MAX_EXTRACT_MB"):
        assert specs[env].default == 0, env
        assert specs[env].area == "archive", env
        assert specs[env].protective is False, env
        assert specs[env].module == "nomorals.tools.archive", env


def test_slice21_keys_in_env_map():
    """Every registered slice-21 knob has a direct: _ENV_MAP entry."""
    from nomorals.core.config import _ENV_MAP

    missing = [key for key in SLICE21_KEYS if key not in _ENV_MAP]
    assert missing == [], missing


# ── exclusions (verified, with evidence in docs/CAPS_SWEEP_SLICE21.md) ──

CONTEXT_EXCLUDED = (
    "NM_CONTEXT_COMPACT_KEEP_LAST_N",  # 0 keeps nothing verbatim
    "NM_CONTEXT_COMPACT_SUMMARY_TOKENS",  # 0 = auto (quarter span, min 64)
    "NM_CONTEXT_BRAIN_BUDGET",  # mode string, not a bound
)

NOVEL_EXCLUDED = (
    "NM_NOVEL_SEARCH_ENRICH",  # 0 = disable; -1 = unlimited
    "NM_NOVEL_SEARCH_WORKERS",  # parallelism count, max(1, …)
    "NM_NOVEL_CLEAR_SCORE",
    "NM_NOVEL_CLEAR_MARGIN",
    "NM_NOVEL_TENSION_MIN",
    "NM_NOVEL_REPEAT_MAX",
    "NM_NOVEL_VOICE_DRIFT_MAX",
    "NM_NOVEL_HUMAN_LIKENESS_MIN",
    "NM_NOVEL_AI_TELLS_MAX_PER_1K",  # thresholds; 0 is strictest
    "NM_NOVEL_QA_ATTEMPTS",  # 0 = no rework attempts
    "NM_NOVEL_WORDS",  # sizing knob, max(100, …)
    "NM_NOVEL_ARC_CHAPTERS",  # sizing knob, max(1, …)
    "NM_NOVEL_EXTENDED_FACTOR",  # a multiplier
    "NM_NOVEL_SOURCES",  # source-pool flag string
)

SCHEDULER_EXCLUDED = (
    "NM_SCHEDULER_CLAIM_STALE_S",  # staleness threshold
    "NM_SCHEDULER_MISSED_GRACE_S",  # grace threshold
    "NM_SCHEDULER_REDELIVER_S",  # cadence
    "NM_SCHEDULER_TICK_S",  # cadence
    "NM_SCHEDULER_DETACHED_CAP",  # no single default (profile-adapted)
    "NM_SCHEDULER_DUE_BATCH",  # no single default (profile-adapted)
    "NM_SCHEDULER_MAX_CONCURRENT",  # parallelism count, max(1, …)
    "NM_SCHEDULER_WALL_S",  # 0 is clamped by MIN_WALL_S, not unlimited
    "NM_SCHEDULER_ENABLED",  # boolean
    "NM_SCHEDULER_TOOL_GRANT_MODE",  # mode string
)

VOICE_EXCLUDED = (
    "NM_VOICE_CACHE_DIR",  # a path
    "NM_VOICE_PUBLIC",
    "NM_VOICE_PRIVATE",  # voice names
    "NM_VOICE_TTS_PROVIDER",
    "NM_VOICE_TTS_ENGINE",
    "NM_VOICE_STT_PROVIDER",
    "NM_VOICE_STT_MODEL",  # provider/engine names
    "NM_VOICE_BUNDLE_SECRET",  # a secret
)


def test_slice21_exclusions_are_not_registered():
    specs = {s.env_key for s in registered_caps()}
    excluded = (*CONTEXT_EXCLUDED, *NOVEL_EXCLUDED, *SCHEDULER_EXCLUDED, *VOICE_EXCLUDED)
    assert len(excluded) == 35
    assert [key for key in excluded if key in specs] == []


# ── archive fix ──────────────────────────────────────────────────────


def _context() -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=tempfile.mkdtemp()),
        extras={},
        router=None,
    )


def _zip_with(root: Path, name: str, entries: int, payload: bytes = b"x") -> Path:
    zpath = root / name
    with zipfile.ZipFile(zpath, "w") as zf:
        for i in range(entries):
            zf.writestr(f"f{i}.txt", payload)
    return zpath


def test_valid_archive_extracts_at_default_zero_caps():
    """The slice-20 bug, live: a 1-entry archive was refused at the
    default because the preflight compared against the 0 caps."""
    ctx = _context()
    root = Path(ctx.settings.workspace_dir)
    _zip_with(root, "one.zip", 1, b"hello world")
    assert A.MAX_EXTRACT_FILES == 0
    assert A.MAX_EXTRACT_BYTES == 0
    out = A.zip_extract(ctx, "one.zip")
    assert out["files"] == 1
    assert (Path(out["destination"]) / "f0.txt").read_text() == "hello world"


def test_bomb_refused_when_cap_set():
    """With a cap opted in, a bomb-shaped archive is still refused
    with the named zip-bomb error — and nothing is written."""
    from nomorals.core.errors import ToolError

    ctx = _context()
    root = Path(ctx.settings.workspace_dir)
    _zip_with(root, "many.zip", 6)
    with mock.patch.object(A, "MAX_EXTRACT_FILES", 5), pytest.raises(ToolError) as excinfo:
        A.zip_extract(ctx, "many.zip")
    msg = str(excinfo.value)
    assert "zip-bomb" in msg and "5" in msg
    assert not (root / "extracted").exists()

    rng = random.Random(11)
    with zipfile.ZipFile(root / "fat.zip", "w") as zf:
        for i in range(3):
            zf.writestr(f"f{i}.bin", bytes(rng.randrange(256) for _ in range(50)))
    with mock.patch.object(A, "MAX_EXTRACT_BYTES", 100), pytest.raises(ToolError) as excinfo:
        A.zip_extract(ctx, "fat.zip")
    assert "zip-bomb" in str(excinfo.value)
    assert not (root / "extracted").exists()


def test_zero_explicitly_lifts_the_cap():
    """0 is the documented unlimited opt-out: a 6-entry archive
    extracts when the file cap is explicitly 0, and a fat archive
    extracts when the byte cap is explicitly 0."""
    ctx = _context()
    root = Path(ctx.settings.workspace_dir)
    _zip_with(root, "many.zip", 6)
    with mock.patch.object(A, "MAX_EXTRACT_FILES", 0):
        out = A.zip_extract(ctx, "many.zip", destination="out-files")
    assert out["files"] == 6
    rng = random.Random(11)
    with zipfile.ZipFile(root / "fat.zip", "w") as zf:
        for i in range(3):
            zf.writestr(f"f{i}.bin", bytes(rng.randrange(256) for _ in range(50)))
    with mock.patch.object(A, "MAX_EXTRACT_BYTES", 0):
        out = A.zip_extract(ctx, "fat.zip", destination="out-bytes")
    assert out["files"] == 3


def test_protective_bounds_opt_in_via_env():
    """The old 10000 / 2048 MiB bounds still work as an opt-in:
    with them set, a small archive extracts (bounds not tripped)."""
    try:
        with mock.patch.dict(
            os.environ,
            {"NM_ARCHIVE_MAX_EXTRACT_FILES": "10000", "NM_ARCHIVE_MAX_EXTRACT_MB": "2048"},
        ):
            mod = importlib.reload(A)
            assert mod.MAX_EXTRACT_FILES == 10_000
            assert mod.MAX_EXTRACT_BYTES == 2048 * 1024 * 1024
            ctx = _context()
            root = Path(ctx.settings.workspace_dir)
            _zip_with(root, "one.zip", 1, b"hello world")
            out = mod.zip_extract(ctx, "one.zip")
            assert out["files"] == 1
    finally:
        importlib.reload(A)  # restore real env-derived constants
    assert A.MAX_EXTRACT_FILES == 0
    assert A.MAX_EXTRACT_BYTES == 0


# ── enforcement spot checks ──────────────────────────────────────────


def test_context_zero_caps_are_unlimited():
    from nomorals.context.cache import cache_plan
    from nomorals.context.engine import _capped, _capped_text
    from nomorals.context.sections import Section

    assert _capped([1, 2, 3], 0) == [1, 2, 3]
    assert _capped_text("hello", 0) == "hello"
    assert _capped([1, 2, 3], 2) == [1, 2]
    sections = [Section(name=f"s{i}", content="x" * 10) for i in range(3)]
    plan = cache_plan(sections, max_breakpoints=0)
    assert len(plan.breakpoints) == 3  # 0 = after every stable block
    plan = cache_plan(sections, max_breakpoints=1)
    assert len(plan.breakpoints) == 1


def test_scheduler_interval_floor_lifts_at_zero(monkeypatch):
    from nomorals.agents.scheduler import _parse_interval

    with pytest.raises(ValueError, match="at least"):
        _parse_interval("5s")  # default floor is 10s
    monkeypatch.setenv("NM_SCHEDULER_MIN_INTERVAL_S", "0")
    assert _parse_interval("5s") == 5.0


def test_scheduler_result_limit_zero_is_unlimited(monkeypatch):
    from nomorals.agents.scheduler import Scheduler

    sched = Scheduler.__new__(Scheduler)
    sched.result_limit = 2000
    assert sched._truncate_result("x" * 3000) == "x" * 2000
    sched.result_limit = 0
    assert sched._truncate_result("x" * 3000) == "x" * 3000


def test_voice_piper_zero_is_unlimited():
    from nomorals.voice.lifecycle import (
        LifecyclePolicy,
        ModelLifecycleManager,
    )

    mgr = ModelLifecycleManager(LifecyclePolicy(max_loaded=0))
    for i in range(5):
        mgr.acquire(f"voice-{i}", loader=lambda: object())
    assert len(mgr.loaded_keys()) == 5  # nothing evicted at cap 0
    mgr2 = ModelLifecycleManager(LifecyclePolicy(max_loaded=2))
    for i in range(5):
        mgr2.acquire(f"voice-{i}", loader=lambda: object())
    assert len(mgr2.loaded_keys()) == 2


def test_voice_longform_zero_is_one_chunk():
    from nomorals.voice.longform import split_sentences

    text = "First sentence. Second sentence. Third sentence."
    assert split_sentences(text, max_chars=0) == [text]
    assert len(split_sentences(text, max_chars=20)) > 1


def test_voice_ingest_policy_protective_defaults():
    from nomorals.voice.model_files import IngestPolicy

    policy = IngestPolicy()
    assert policy.max_audio_bytes == 256 * 1024 * 1024
    assert policy.max_model_bytes == 2 * 1024 * 1024 * 1024


def test_novel_search_fetch_cap_zero_is_unlimited(monkeypatch):
    from nomorals.books.limits import cap

    monkeypatch.delenv("NM_NOVEL_SEARCH_FETCH", raising=False)
    assert cap("NM_NOVEL_SEARCH_FETCH", 0) == 0
    monkeypatch.setenv("NM_NOVEL_SEARCH_FETCH", "5")
    assert cap("NM_NOVEL_SEARCH_FETCH", 0) == 5


def test_voice_failure_ledger_voice_key_bounds(monkeypatch):
    """Regression (slice 21): a second ``_max_failures`` definition in
    ``voice/failures.py`` shadowed the voice-key reader, so
    ``NM_VOICE_FAILURE_LEDGER_MAX`` was never enforced (the
    standalone test failed 6 != 2 on the pristine base)."""
    from nomorals.voice import failures

    failures.clear_failures()
    try:
        monkeypatch.delenv("NM_VOICE_FAILURE_LEDGER_MAX", raising=False)
        monkeypatch.delenv("NM_CORE_FAILURES_MAX_ENTRIES", raising=False)
        for i in range(3):
            failures.record_failure("t", ValueError(str(i)))
        assert len(failures.recent_failures(0)) == 3
        # Voice key wins when set …
        monkeypatch.setenv("NM_VOICE_FAILURE_LEDGER_MAX", "2")
        failures.record_failure("t", ValueError("voice-capped"))
        kept = failures.recent_failures(0)
        assert len(kept) == 2
        assert kept[0].message == "voice-capped"
        # … and the core-wide backstop applies when it is unset.
        monkeypatch.delenv("NM_VOICE_FAILURE_LEDGER_MAX", raising=False)
        monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "1")
        failures.record_failure("t", ValueError("core-capped"))
        kept = failures.recent_failures(0)
        assert len(kept) == 1
        assert kept[0].message == "core-capped"
    finally:
        failures.clear_failures()
