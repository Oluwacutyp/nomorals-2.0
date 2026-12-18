"""Caps sweep, slice 22: RETRIEVAL / ARENA / CAPTCHA / MEMORY /
PROPERTY / SEARCH / SKILL / STORAGE + ADAPTIVE / LLM / POWER / TRAIN.

Converts 41 caps (CAPTCHA converts 0 — every one of its knobs fails
the 0 = unlimited contract, proved live below). Every 0 semantic
was verified at the enforcement point, not assumed.

Registry: 484 -> 525 caps (187 -> 203 unlimited, 163 -> 170 protective).
"""

from __future__ import annotations

import os
from collections import Counter
from types import SimpleNamespace

import pytest

from nomorals.agents.arena.caps import ARENA_CAPS
from nomorals.core.limits import registered_caps
from nomorals.llm.caps import ADAPTIVE_CAPS, LLM_CAPS
from nomorals.memory.caps import MEMORY_CAPS
from nomorals.power.config import POWER_CAPS
from nomorals.property.limits import KNOBS as PROPERTY_KNOBS
from nomorals.retrieval.caps import RETRIEVAL_CAPS
from nomorals.search.caps import SEARCH_CAPS
from nomorals.skills.caps import SKILL_CAPS
from nomorals.storage.caps import STORAGE_CAPS
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data
from nomorals.training.caps import CAPS as TRAIN_CAPS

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

SLICE22_KEYS = {
    *(env for env, _d, _w, _p in RETRIEVAL_CAPS),
    *(env for env, _d, _w, _p in ARENA_CAPS),
    *(env for env, _d, _w, _p in MEMORY_CAPS),
    *PROPERTY_KNOBS,
    *(env for env, _d, _w, _p in SEARCH_CAPS),
    *(env for env, _d, _w, _p in SKILL_CAPS),
    *(env for env, _d, _w, _p in STORAGE_CAPS),
    *(env for env, _d, _w, _p in LLM_CAPS),
    *(env for env, _d, _w, _p in ADAPTIVE_CAPS),
    *(env for env, _d, _w, _p in POWER_CAPS),
    *TRAIN_CAPS,
}


def test_registry_totals_after_slice22():
    """484 -> 525: +2 retrieval, +1 arena, +3 memory, +7 property,
    +7 search, +8 skill, +3 storage, +2 adaptive, +1 llm, +1 power,
    +6 train. CAPTCHA converts 0.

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


def test_owner_modules_cover_slice22():
    for mod in (
        "nomorals.retrieval.caps",
        "nomorals.agents.arena.caps",
        "nomorals.memory.caps",
        "nomorals.property.limits",
        "nomorals.search.caps",
        "nomorals.skills.caps",
        "nomorals.storage.caps",
        "nomorals.llm.caps",
        "nomorals.power.config",
        "nomorals.training.caps",
    ):
        assert mod in CAP_OWNER_MODULES, mod


def _check_table(table, area, module):
    specs = {s.env_key: s for s in registered_caps()}
    for env, default, _what, protective in table:
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == area, env
        assert specs[env].protective == protective, env
        assert specs[env].module == module, env


def test_retrieval_caps_registered():
    assert len(RETRIEVAL_CAPS) == 2
    _check_table(RETRIEVAL_CAPS, "retrieval", "nomorals.retrieval.caps")


def test_arena_caps_registered():
    assert len(ARENA_CAPS) == 1
    _check_table(ARENA_CAPS, "arena", "nomorals.agents.arena.caps")


def test_memory_caps_registered():
    assert len(MEMORY_CAPS) == 3
    _check_table(MEMORY_CAPS, "memory", "nomorals.memory.caps")


def test_property_caps_registered():
    # KNOBS defaults are None (= unlimited, registered as 0), except
    # the ledger (0) and the address window (80).
    specs = {s.env_key: s for s in registered_caps()}
    assert len(PROPERTY_KNOBS) == 7
    for env, (default, _what) in PROPERTY_KNOBS.items():
        assert env in specs, env
        assert specs[env].default == (0 if default is None else default), env
        assert specs[env].area == "property", env
        assert specs[env].protective is False, env
        assert specs[env].module == "nomorals.property.limits", env


def test_search_caps_registered():
    assert len(SEARCH_CAPS) == 7
    _check_table(SEARCH_CAPS, "search", "nomorals.search.caps")


def test_skill_caps_registered():
    assert len(SKILL_CAPS) == 9
    _check_table(SKILL_CAPS, "skill", "nomorals.skills.caps")


def test_storage_caps_registered():
    assert len(STORAGE_CAPS) == 3
    _check_table(STORAGE_CAPS, "storage", "nomorals.storage.caps")


def test_llm_and_adaptive_caps_registered():
    assert len(LLM_CAPS) == 1
    assert len(ADAPTIVE_CAPS) == 2
    _check_table(LLM_CAPS, "llm", "nomorals.llm.caps")
    _check_table(ADAPTIVE_CAPS, "adaptive", "nomorals.llm.caps")


def test_power_caps_registered():
    assert len(POWER_CAPS) == 1
    _check_table(POWER_CAPS, "power", "nomorals.power.config")


def test_train_caps_registered():
    # The TRAIN table is protective throughout (runaway-cost bounds).
    specs = {s.env_key: s for s in registered_caps()}
    assert len(TRAIN_CAPS) == 6
    for env, default in TRAIN_CAPS.items():
        assert env in specs, env
        assert specs[env].default == default, env
        assert specs[env].area == "train", env
        assert specs[env].protective is True, env
        assert specs[env].module == "nomorals.training.caps", env


def test_slice22_keys_in_env_map():
    """Every registered slice-22 knob has an _ENV_MAP entry."""
    from nomorals.core.config import _ENV_MAP

    missing = [key for key in SLICE22_KEYS if key not in _ENV_MAP]
    assert missing == [], missing


# ── exclusions (verified, with evidence in docs/CAPS_SWEEP_SLICE22.md) ──

RETRIEVAL_EXCLUDED = (
    "NM_RETRIEVAL_MIN_SCORE",  # relevance floor (threshold)
    "NM_RETRIEVAL_MMR_LAMBDA",  # ranking params
    "NM_RETRIEVAL_RRF_K",
    "NM_RETRIEVAL_BM25_K1",
    "NM_RETRIEVAL_BM25_B",
    "NM_RETRIEVAL_HASH_DIM",  # sizing knob; 0 falls back to 512
)

ARENA_EXCLUDED = (
    # Slice 32 converted NM_ARENA_RESEARCHER_HOURS (registration
    # only — arena_hours() already read the knob at call time) —
    # removed from this list.
    "NM_ARENA_INTERVAL_HOURS",  # cadence
    # Slice 28 converted NM_ARENA_RESEARCHER_MAX (the 0-falls-back
    # and hard-clamp-at-20 traps are both fixed there) — removed
    # from this list.
    # Slice 29 converted NM_ARENA_RESEARCHER_DEDUPE_DAYS,
    # NM_ARENA_TICK_BUDGET_S and NM_ARENA_SURVEY_BUDGET_S (the
    # 0-falls-back and tripwire-clamp traps are fixed there) —
    # removed from this list.
    "NM_ARENA_RESEARCH_PAGES",  # max(1, min(…, 8)); 0 means one page
    "NM_ARENA_ENABLED",  # boolean
    "NM_ARENA_BUILD",  # boolean
)

CAPTCHA_EXCLUDED = (
    "NM_CAPTCHA_PER_MINUTE",  # 0 = zero submissions allowed (deny)
    "NM_CAPTCHA_PER_DAY",  # 0 = zero submissions allowed (deny)
    "NM_CAPTCHA_DAILY_CAP_USD",  # 0 disables paid solving (deny)
    "NM_CAPTCHA_MONTHLY_CAP_USD",  # 0 disables paid solving (deny)
    "NM_CAPTCHA_ERROR_COOLDOWN",  # backoff base delay, not a bound
    "NM_CAPTCHA_API_MODE",  # mode string
    "NM_CAPTCHA_SOLVER",  # boolean
)

MEMORY_EXCLUDED = (
    "NM_MEMORY_WEIGHT_FLOOR",  # tuning bounds (thresholds)
    "NM_MEMORY_WEIGHT_CEILING",
    "NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT",  # 0 falls back to default 5
    "NM_MEMORY_MAINTENANCE_INTERVAL",  # cadence
    "NM_MEMORY_CONSOLIDATE_FORGET_MODE",  # mode strings
    "NM_MEMORY_CONSOLIDATION_MODEL_TIER",
    "NM_MEMORY_CONSOLIDATION_TASK_KIND",
    "NM_MEMORY_CORRECTION_MODE",
    "NM_MEMORY_MAINTENANCE_CURATION_MODE",
    "NM_MEMORY_REHEARSAL_MODE",
    "NM_MEMORY_TOMBSTONE_MODE",
    "NM_MEMORY_TOTAL_RECALL_CROSS_CHAT_MODE",
    "NM_MEMORY_TOTAL_RECALL_INGEST_MODE",
    "NM_MEMORY_TOTAL_RECALL_PROVENANCE_MODE",
    "NM_MEMORY_TRUST_EXPLICIT_MODE",
    "NM_MEMORY_TRUST_MODE",
    "NM_MEMORY_WEIGHT_AUDIT_MODE",
    "NM_MEMORY_WEIGHT_MODE",
    "NM_MEMORY_TWO_TIER",  # boolean
    "NM_MEMORY_TOTAL_RECALL_ENABLED",  # boolean
)

SEARCH_EXCLUDED = (
    "NM_SEARCH_FANOUT",  # mode string
    "NM_SEARCH_FUSION",  # mode string
)

SKILL_EXCLUDED = (
    "NM_SKILL_PROMOTE_AFTER",  # threshold; 0 = promote on first success
    "NM_SKILL_ALLOW_ENV",  # boolean
    "NM_SKILL_TEST_WORD",  # no production code reads it (test fixture only)
)

STORAGE_EXCLUDED = (
    "NM_STORAGE_HOUSEKEEPING_BLOB_TMP_OLDER_THAN_SECONDS",  # age threshold; 0 purges all tmp
    "NM_STORAGE_HOUSEKEEPING_INTERVAL_SECONDS",  # cadence
    "NM_STORAGE_FTS",  # boolean
    "NM_STORAGE_HOUSEKEEPING_KV_EXPIRED",  # booleans
    "NM_STORAGE_HOUSEKEEPING_DOCSTORE_EXPIRED",
    "NM_STORAGE_HOUSEKEEPING_QUEUE_FINISHED",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TRASH",
    "NM_STORAGE_HOUSEKEEPING_BLOB_ORPHANS",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TMP",
    "NM_STORAGE_HOUSEKEEPING_FTS",
    "NM_STORAGE_HOUSEKEEPING_ANALYTICS_EXPORTS",
    "NM_STORAGE_HOUSEKEEPING_DB_OPTIMIZE",
)

ADAPTIVE_EXCLUDED = (
    "NM_ADAPTIVE_BUDGET_DOWNGRADE_AT",  # adaptation thresholds
    "NM_ADAPTIVE_BUDGET_TRUNCATE_AT",
    "NM_ADAPTIVE_BUDGET_DEFER_AT",
    "NM_ADAPTIVE_BUDGET_MIN_CONTEXT_TOKENS",  # floor; 0 falls back to 1024
)

LLM_EXCLUDED = (
    "NM_LLM_TIMEOUT",  # 0 rejected by validation (must be > 0)
    "NM_LLM_LOCAL_DRAFT_MAX",  # max(1, …); 0 means one draft token
    "NM_LLM_LOCAL_DRAFT_MIN",  # max(1, …); 0 means one draft token
    "NM_LLM_LOCAL_DRAFT_P_MIN",  # acceptance floor (threshold)
    "NM_LLM_PROVIDER",  # names / paths / modes
    "NM_LLM_ACTIVE_MODEL",
    "NM_LLM_LOCAL_MODEL",
    "NM_LLM_LOCAL_DRAFT_MODEL",
    "NM_LLM_LOCAL_LORA",
    "NM_LLM_LOCAL_HOST",
    "NM_LLM_FALLBACK_CHAIN",
    "NM_LLM_BUDGET_MODE",
    "NM_LLM_SYSTEM_PROMPT",
    "NM_LLM_CACHE_DIR",  # paths
    "NM_LLM_CASSETTE_DIR",
    "NM_LLM_API_KEY",  # a secret
    "NM_LLM_LOCAL_PORT",  # a port
    "NM_LLM_ALLOW_MOCK_FALLBACK",  # booleans
    "NM_LLM_REQUIRE_PROVIDER",
    "NM_LLM_LOCAL_AUTO_START",
    "NM_LLM_VERIFY_AT_STARTUP",
    "NM_LLM_CASSETTE",
    "NM_LLM_REPLAY",
)

POWER_EXCLUDED = (
    "NM_POWER_DEFERRAL_BACKOFF_CAP",  # 0 = zero delay, not "no cap"
    "NM_POWER_BUDGET_BACKOFF_CAP",  # 0 = zero delay, not "no cap"
    "NM_POWER_DEFERRAL_BACKOFF_S",  # base delays (cadence-like)
    "NM_POWER_BUDGET_BACKOFF_S",
    "NM_POWER_BACKOFF_STRATEGY",  # mode string
    "NM_POWER_LOW_BATTERY_PCT",  # threshold
    "NM_POWER_TICK_SPEC",  # scheduler spec string
)


def test_slice22_exclusions_are_not_registered():
    specs = {s.env_key for s in registered_caps()}
    excluded = (
        *RETRIEVAL_EXCLUDED,
        *ARENA_EXCLUDED,
        *CAPTCHA_EXCLUDED,
        *MEMORY_EXCLUDED,
        *SEARCH_EXCLUDED,
        *SKILL_EXCLUDED,
        *STORAGE_EXCLUDED,
        *ADAPTIVE_EXCLUDED,
        *LLM_EXCLUDED,
        *POWER_EXCLUDED,
    )
    assert len(excluded) == 88  # was 92; slice 29 converted
    # NM_ARENA_RESEARCHER_DEDUPE_DAYS, NM_ARENA_TICK_BUDGET_S and
    # NM_ARENA_SURVEY_BUDGET_S (slice 28 converted NM_ARENA_RESEARCHER_MAX)
    assert [key for key in excluded if key in specs] == []


# ── enforcement spot checks ──────────────────────────────────────────


def test_retrieval_overfetch_zero_fetches_all(monkeypatch):
    from nomorals.retrieval.spine import _overfetch

    assert _overfetch(10) == 30  # default multiplier 3
    monkeypatch.setenv("NM_RETRIEVAL_OVERFETCH", "0")
    assert _overfetch(10) == 1_000_000
    monkeypatch.setenv("NM_RETRIEVAL_OVERFETCH", "2")
    assert _overfetch(10) == 20


def test_retrieval_embed_cache_zero_is_unlimited(monkeypatch):
    # The enforcement point is `cap > 0` in spine.py:397; the
    # registered default is 0, and an env opt-in is honoured.
    from nomorals.core.limits import cap_value

    assert cap_value("NM_RETRIEVAL_EMBED_CACHE", 0) == 0
    monkeypatch.setenv("NM_RETRIEVAL_EMBED_CACHE", "50")
    assert cap_value("NM_RETRIEVAL_EMBED_CACHE", 0) == 50


def test_arena_anti_repeat_zero_disables_recording():
    from nomorals.agents.arena import topics

    assert topics.anti_repeat_window(None) == 10  # the default

    class StubDB:
        def __init__(self):
            self.touched = []

        def query(self, sql, params=()):
            self.touched.append(("q", sql))
            return []

        def execute(self, sql, params=()):
            self.touched.append(("x", sql))
            return None

        def query_one(self, sql, params=()):
            self.touched.append(("q1", sql))
            return None

    db = StubDB()
    assert topics.recent_topics(db, 0) == []
    before = len(db.touched)
    topics._record_topic(db, "some topic", 0)
    assert len(db.touched) == before  # window 0: nothing recorded
    topics._record_topic(db, "some topic", 2)
    assert len(db.touched) > before  # window 2: the topic is recorded


def test_search_backend_limit_zero_is_unlimited(monkeypatch):
    from nomorals.search.web import _backend_limit

    assert _backend_limit(100, 50) == 100  # default 0 = unlimited
    monkeypatch.setenv("NM_SEARCH_BACKEND_MAX_RESULTS", "5")
    assert _backend_limit(100, 50) == 5
    monkeypatch.setenv("NM_SEARCH_BACKEND_MAX_RESULTS", "0")
    assert _backend_limit(100, 50) == 100


def test_search_probe_timeout_zero_means_no_deadline(monkeypatch):
    # federated.py:411-472 — env >= 0 overrides; 0 makes the
    # per-probe timeout the whole remaining phase.
    from nomorals.search.federated import _probe_timeout

    assert _probe_timeout(None, 10.0) == 10.0
    assert _probe_timeout(None, 0.0) == 0.0  # 0 = no per-probe deadline


def test_skill_env_cap_zero_is_unlimited(monkeypatch):
    from nomorals.skills.bench import _window
    from nomorals.skills.manifest import env_cap

    assert env_cap("NM_SKILL_MAX_TAGS", 16) == 16
    monkeypatch.setenv("NM_SKILL_MAX_TAGS", "0")
    assert env_cap("NM_SKILL_MAX_TAGS", 16) is None
    monkeypatch.setenv("NM_SKILL_MAX_TAGS", "5")
    assert env_cap("NM_SKILL_MAX_TAGS", 16) == 5
    monkeypatch.setenv("NM_SKILL_BENCH_WINDOW", "0")
    assert _window(None) == -1  # SQLite no-limit


def test_property_clip_zero_is_unlimited(monkeypatch):
    from nomorals.property.limits import cap, clip

    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") is None  # default unlimited
    assert clip("hello world") == "hello world"
    monkeypatch.setenv("NM_PROPERTY_MAX_FIELD_CHARS", "5")
    assert clip("hello world") == "hello"
    assert cap("NM_PROPERTY_ADDRESS_WINDOW_CHARS", 80) == 80
    monkeypatch.setenv("NM_PROPERTY_ADDRESS_WINDOW_CHARS", "0")
    assert cap("NM_PROPERTY_ADDRESS_WINDOW_CHARS", 80) is None


def test_memory_weight_step_zero_is_unlimited():
    from nomorals.core.config import MemorySettings
    from nomorals.memory import MemoryManager
    from nomorals.storage.db import Database

    class Ctx:
        def __init__(self, db, settings=None):
            self.db = db
            self.settings = settings
            self.router = None

    class Settings:
        def __init__(self, **kw):
            self.memory = MemorySettings(**kw)
            self.embedding = None

    def _mgr(**kw):
        db = Database(":memory:")
        db.migrate()
        return MemoryManager(Ctx(db, Settings(**kw)), vector_backend="legacy"), db

    mgr, db = _mgr(weight_max_step=0.0)
    out = mgr.tune_weights(
        {"lexical": 1.0, "semantic": 0, "recency": 0, "importance": 0},
        actor="test", reason="test")
    assert out["lexical"] > 0.5  # step 0: the weight jumps freely
    db.close()

    mgr, db = _mgr()  # default step 0.10
    out = mgr.tune_weights(
        {"lexical": 1.0, "semantic": 0, "recency": 0, "importance": 0},
        actor="test", reason="test")
    assert out["lexical"] < 0.4  # default step: the move is clamped
    db.close()


def test_memory_total_recall_retention_zero_purges_nothing():
    from nomorals.memory.total_recall import purge_expired

    assert purge_expired(None) == {"purged": 0, "retention_days": 0}


def test_storage_queue_retention_zero_keeps_forever():
    from nomorals.storage.health import run_housekeeping

    settings = SimpleNamespace(
        storage=SimpleNamespace(
            housekeeping_kv_expired=False,
            housekeeping_docstore_expired=False,
            housekeeping_queue_finished=True,
            housekeeping_queue_retention_seconds=0.0,
            housekeeping_fts=False,
            housekeeping_analytics_exports=False,
            housekeeping_db_optimize=False,
        ),
        blob_dir=None,
    )
    report = run_housekeeping(None, settings, dry_run=True)
    assert report["legs"]["queue_finished"] == {
        "skipped": "retention 0 = keep forever"}
    assert "analytics_exports" not in report["legs"]


def test_llm_max_tokens_cap_zero_is_unlimited(monkeypatch):
    from nomorals.llm.base import SamplingParams

    monkeypatch.setenv("NM_LLM_MAX_TOKENS_CAP", "10")
    assert SamplingParams(max_tokens=100).clamped().max_tokens == 10
    monkeypatch.setenv("NM_LLM_MAX_TOKENS_CAP", "0")
    assert SamplingParams(max_tokens=100).clamped().max_tokens == 100


def test_adaptive_budget_zero_is_pure_allow():
    from nomorals.llm.adaptive_budget import AdaptiveBudgetConfig

    assert AdaptiveBudgetConfig(
        daily_token_budget=0, daily_cost_usd=0.0).has_budget is False
    assert AdaptiveBudgetConfig(
        daily_token_budget=100, daily_cost_usd=0.0).has_budget is True
    assert AdaptiveBudgetConfig(
        daily_token_budget=0, daily_cost_usd=1.5).has_budget is True


def test_power_max_deferrals_zero_never_escalates():
    from nomorals.power.scheduler import PowerTask

    task = PowerTask(job_id="t", task_type="x", payload={},
                     power_class="light", deferred=99, max_deferrals=0)
    assert task.escalated is False  # 0 = never escalate on count
    task = PowerTask(job_id="t", task_type="x", payload={},
                     power_class="light", deferred=99, max_deferrals=10)
    assert task.escalated is True


def test_power_backoff_cap_zero_is_zero_delay_not_unlimited():
    """Exclusion evidence: BackoffPolicy takes min(cap, …), so a 0
    cap means every delay is 0 — the strictest setting, not "no
    cap" as power/config.py used to claim."""
    from nomorals.power.backoff import BackoffPolicy

    assert BackoffPolicy(base=30.0, cap=0.0).next_delay(3) == 0.0
    assert BackoffPolicy(base=30.0, cap=1800.0).next_delay(3) > 0.0


def test_captcha_zero_rate_limit_denies_everything():
    """Exclusion evidence: `len(stamps) >= per_day` with per_day 0
    is always true — 0 allows zero solves, it does not lift the
    limit. Same for the spend caps (`can_spend` returns False)."""
    from nomorals.tools.captcha import (
        CaptchaError,
        SolveBudget,
        SolverRateLimiter,
    )

    limiter = SolverRateLimiter(None, per_day=0, per_minute=0)
    with pytest.raises(CaptchaError, match="daily solving budget reached"):
        limiter.check()
    budget = SolveBudget(None, daily_cap_usd=0, monthly_cap_usd=5.0)
    ok, reason = budget.can_spend()
    assert ok is False
    assert "paid solving disabled" in reason


def test_train_caps_zero_is_unlimited(monkeypatch):
    from nomorals.training.caps import caps_snapshot, env_int

    assert env_int("NM_TRAIN_MAX_ROWS", 50_000) == 50_000
    monkeypatch.setenv("NM_TRAIN_MAX_ROWS", "0")
    assert env_int("NM_TRAIN_MAX_ROWS", 50_000) == 0
    snap = caps_snapshot()
    assert snap["NM_TRAIN_MAX_ROWS"]["unlimited"] is True
    assert snap["NM_TRAIN_MAX_STEPS"]["value"] == 6000


def test_env_knob_changes_registry_value(monkeypatch):
    """An env knob changes the live registry value (caps_status
    re-reads the environment at call time)."""
    from nomorals.core.limits import caps_status

    monkeypatch.setenv("NM_SEARCH_TITLE_CHARS", "42")
    specs = {e["env_key"]: e for e in caps_status()["caps"]}
    assert specs["NM_SEARCH_TITLE_CHARS"]["current"] == 42
    monkeypatch.setenv("NM_SEARCH_TITLE_CHARS", "0")
    specs = {e["env_key"]: e for e in caps_status()["caps"]}
    assert specs["NM_SEARCH_TITLE_CHARS"]["current"] == 0
    assert specs["NM_SEARCH_TITLE_CHARS"]["unlimited"] is True
