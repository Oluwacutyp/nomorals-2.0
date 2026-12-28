"""Layered configuration.

Precedence, lowest to highest:

1. Built-in defaults (``DEFAULTS`` below)
2. Profile preset (``workstation`` / ``laptop`` / ``termux``)
3. TOML config file (``$NM_HOME/config.toml`` or ``--config``)
4. ``.env`` file in ``$NM_HOME`` (working-directory ``.env`` only with
   the explicit ``NM_LOAD_CWD_ENV=1`` opt-in)
5. Environment variables (``NM_<SECTION>_<KEY>``) — real environment
   beats the ``.env`` file
6. Explicit overrides passed to :func:`load_settings`
7. Stored runtime overrides (kv_store, e.g. the ``/model`` provider
   switch) — applied above Settings at router build, recorded in
   provenance as ``stored:kv``

Every layer that touches a key is recorded in
``Settings.provenance`` (winner + shadowed history, secrets masked),
so :func:`explain_config` can always answer "what is in effect and
why" instead of a status surface guessing.

The result is an immutable-ish, typed dataclass tree. Reads are attribute access;
nothing reaches for ``os.environ`` after construction.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Iterable, Mapping
from dataclasses import MISSING, dataclass, field, fields, is_dataclass, replace
from functools import cache, lru_cache
from pathlib import Path
from typing import Any, TypeVar

from .easyenv import is_secret_name as _is_secret_key
from .easyenv import mask_secret as _mask
from .easyenv import parse_env_file as _parse_env_file
from .errors import ConfigError

__all__ = [
    "Settings",
    "get_settings",
    "load_settings",
    "reset_settings",
    "set_settings",
    "env_var_path",
    "config_env_status",
    "dotted_path_exists",
    "is_direct_env_key",
    "direct_env_consumer",
    "diff_settings",
    "config_schema",
    "ConfigWatcher",
    "watch_settings",
    "start_global_watcher",
    "redacted_dict",
    "validate_settings",
    "explain_config",
    "config_truth",
    "record_provenance",
]

T = TypeVar("T")


# ── Defaults ───────────────────────────────────────────────────────────────────


@dataclass
class LogSettings:
    level: str = "INFO"
    file: str = "logs/nomorals.log"
    max_bytes: int = 10 * 1024 * 1024
    backup_count: int = 5
    json: bool = False
    redact: bool = True


@dataclass
class StorageSettings:
    path: str = "data/nomorals.db"
    wal: bool = True
    busy_timeout_ms: int = 5000
    synchronous: str = "NORMAL"
    blob_dir: str = "data/blobs"
    fts: bool = True
    # Document-store backend (Mongo program): "sqlite" keeps every domain
    # on the SQLite rung; "mongo" makes the document-store seam
    # (storage/docstore.py) serve ported domains — KV first — from MongoDB
    # when it is reachable, degrading loudly to SQLite when it is not.
    # Pinned per install by config; never auto-flapped per boot.
    backend: str = "sqlite"
    # Mongo endpoint (env NM_MONGO_URI). Empty = local default
    # mongodb://127.0.0.1:27017. On Termux/Android-class profiles an
    # explicit URI is required before Mongo is honored at all.
    mongo_uri: str = ""
    mongo_db: str = "nomorals"
    # Dual-write shadow mode: while Mongo serves, also write the SQLite
    # rung and parity-check the two (storage/parity.py). Reads stay on
    # Mongo; the shadow is proof + hot spare, never a second primary.
    mongo_shadow: bool = False
    # Cadence of the shadow-parity housekeeping beat (the durable
    # ``storage-shadow-parity`` scheduler job sweeps + parity-checks the
    # shadow pair). The beat is inert when shadow mode is off.
    shadow_parity_interval_seconds: float = 3600.0
    # Retention housekeeping beat (storage/health.py): one durable
    # ``storage-housekeeping`` job. 0 = off. Each sweep is individually
    # switchable; deletion-by-age retentions are 0 = keep forever
    # (unlimited, the default for trash/orphans/exports). Expired-TTL
    # rows and finished queue rows purge by default — that is their
    # already-designed semantics — and both can be switched off.
    housekeeping_interval_seconds: float = 3600.0
    housekeeping_kv_expired: bool = True
    housekeeping_docstore_expired: bool = True
    housekeeping_queue_finished: bool = True
    # Finished (done/dead) queue rows older than this purge; 0 = keep
    # forever. Default 7 days of queue history.
    housekeeping_queue_retention_seconds: float = 7 * 86400.0
    housekeeping_blob_trash: bool = True
    housekeeping_blob_trash_retention_seconds: float = 0.0  # 0 = never empty
    housekeeping_blob_orphans: bool = False  # opt-in: deletes unindexed files
    housekeeping_blob_tmp: bool = True
    housekeeping_blob_tmp_older_than_seconds: float = 3600.0
    housekeeping_fts: bool = True  # drift report + optimize (no deletes)
    housekeeping_analytics_exports: bool = True
    housekeeping_analytics_exports_retention_seconds: float = 0.0  # 0 = never
    housekeeping_db_optimize: bool = False


@dataclass
class BackupSettings:
    """Two backup systems, two retention knobs — labelled, never conflated.

    ``keep``/``interval_seconds``/``git_*`` govern the LOCAL snapshot
    system (storage/backup.py ``BackupManager``: ``nm backup``,
    ``/backup run local``, ``backup_now system=local``).
    ``coordinator_*`` govern the ENCRYPTED OFFSITE coordinator
    (backup/coordinator.py: daily generation + monthly drill,
    ``/backup run``/``ship``, ``backup_now system=coordinator``).
    ``keep <= 0`` = keep every local snapshot (unlimited);
    ``interval_seconds = 0`` = no scheduled local snapshots;
    a negative ``coordinator_keep_*`` = unlimited for that rule.
    """

    dir: str = "backups"
    keep: int = 14
    compress: bool = True
    git_repo: str = ""
    git_branch: str = "backups"
    git_author: str = "NoMorals Core <nm@localhost>"
    interval_seconds: int = 6 * 3600
    include_blobs: bool = True
    coordinator_cron: str = "0 2 * * *"
    coordinator_drill_cron: str = "0 3 1 * *"
    coordinator_keep_last: int = 7
    coordinator_keep_daily: int = 30
    coordinator_keep_monthly: int = 12


@dataclass
class ConcurrencySettings:
    threads: int = 8
    processes: int = 0  # 0 -> default_process_workers(): NM_PROCESS_WORKERS env, else max(2, cpu_count - 1); termux preset forces 0 (moot: pools off there)
    use_processes: bool = True
    max_subagents: int = 64
    network_permits: int = 16
    disk_permits: int = 8
    gpu_permits: int = 1
    async_loop_threads: int = 2


@dataclass
class BudgetSettings:
    wall_seconds: float = 3600.0
    tokens: int = 2_000_000
    children: int = 256
    cost_usd: float = 0.0  # 0 = unlimited
    retries: int = 3


@dataclass
class AdaptiveBudgetSettings:
    """Cost-adaptive token budgeting (nomorals.llm.adaptive_budget).

    Daily + per-operation token/cost budgets with threshold-driven
    adaptation (downgrade tier / truncate context / defer non-urgent
    work) and an honest budget-exceeded block.  0 budgets == unlimited
    (pure allow).  Env: NM_ADAPTIVE_BUDGET_TOKENS,
    NM_ADAPTIVE_BUDGET_COST_USD, NM_ADAPTIVE_BUDGET_DOWNGRADE_AT,
    NM_ADAPTIVE_BUDGET_TRUNCATE_AT, NM_ADAPTIVE_BUDGET_DEFER_AT,
    NM_ADAPTIVE_BUDGET_MIN_CONTEXT_TOKENS.
    """
    daily_token_budget: int = 0
    daily_cost_usd: float = 0.0
    per_operation: dict[str, dict[str, float]] = field(default_factory=dict)
    warn_threshold: float = 0.5
    downgrade_threshold: float = 0.5
    truncate_threshold: float = 0.8
    defer_threshold: float = 0.8
    critical_truncate_threshold: float = 0.95
    full_context_tokens: int = 8192
    min_context_tokens: int = 1024
    cheap_price_cap_per_1m: float = 1.0
    background_operations: tuple[str, ...] = (
        "research", "background", "summarize", "judge", "index",
    )


@dataclass
class ProviderSettings:
    # Empty = no provider configured. The LLM layer (load_settings) falls
    # back to the scripted mock with a loud warning unless strict mode
    # (llm.require_provider) is opted in.
    name: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout: float = 120.0
    max_retries: int = 3
    temperature: float = 0.7
    max_tokens: int = 4096
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMSettings:
    # Empty = no provider configured. load_settings() falls back to the
    # scripted mock with a LOUD warning (never silently) so a fresh
    # install still boots; set require_provider=True (NM_LLM_REQUIRE_PROVIDER=1)
    # to restore the old hard-fail on an empty provider instead.
    # Modes: set provider to a real provider, or to "mock" explicitly
    # with allow_mock_fallback=True to use the scripted mock.
    provider: str = ""
    fallback_chain: list[str] = field(default_factory=list)
    #: Keyed-provider auto-inclusion (NM_LLM_AUTO_INCLUDE_KEYED):
    #: "default" appends every keyed provider with a resolved key
    #: (Groq, Gemini, ...) after the explicit chain, "off" keeps
    #: the explicit chain only, a comma list ("groq,gemini") names
    #: exactly those.  Resolution lives in llm/provider_keys.py.
    auto_include_keyed: str = "default"
    active_model: str = ""
    #: Daily LLM spend cap USD (NM_DAILY_BUDGET_USD in .env or env).
    #: 0 = not configured: spendable providers are budget-gated,
    #: zero-cost (free/local) providers always serve.
    daily_budget_usd: float = 0.0
    #: "required" (default) or "unlimited" (NM_LLM_BUDGET_MODE):
    #: explicit opt-in to uncapped spend.
    budget_mode: str = "required"""
    hf_token: str = ""
    hf_base_url: str = "https://router.huggingface.co/hf-inference"
    hf_endpoint_url: str = ""
    hf_model: str = "huihui-ai/Qwen2.5-7B-Instruct-abliterated-v2"
    openai_base_url: str = "http://localhost:11434/v1"
    openai_api_key: str = ""
    openai_model: str = "dolphin-2.9-llama3-8b"
    llama_cpp_url: str = "http://localhost:8080"
    timeout: float = 120.0
    cache_dir: str = "models"
    system_prompt: str = ""
    local_model: str = ""  # path or name of a downloaded GGUF; drives the
                          # power-mode router cascade when present
    local_auto_start: bool = False  # NM_LLM_LOCAL_AUTO_START=1: boot starts
                                    # llama-server on local_model automatically
    local_host: str = "127.0.0.1"  # NM_LLM_LOCAL_HOST
    local_port: int = 8080  # NM_LLM_LOCAL_PORT; must match llama_cpp_url
    local_draft_model: str = ""  # NM_LLM_LOCAL_DRAFT_MODEL: small GGUF draft
                                 # model for speculative decoding (llama-server
                                 # --draft-model); empty = off
    local_draft_max: int = 4  # NM_LLM_LOCAL_DRAFT_MAX: draft tokens per step
    local_draft_min: int = 1  # NM_LLM_LOCAL_DRAFT_MIN
    local_draft_p_min: float = 0.9  # NM_LLM_LOCAL_DRAFT_P_MIN: acceptance floor
    verify_at_startup: bool = True  # NM_LLM_VERIFY_AT_STARTUP=0: skip provider
                                   # probe at boot (faster startup, but bad
                                   # model names surface at chat time instead)
    #: Groq's model IDs churn (they retired llama-3.3-70b-versatile & co. on
    #: 2026-08-16) — the default must be a live ID, and NM_GROQ_MODEL exists
    #: so a drift event is a .env edit, not a re-release.
    groq_model: str = "openai/gpt-oss-120b"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    #: Ordered fallback models for Groq, comma-separated (NM_GROQ_MODELS).
    #: When the configured model fails with a model-scoped error (its own
    #: rate limit, a parse rejection, a dead id), the provider walks this
    #: list before the provider itself is counted failed. Empty = the
    #: provider's built-in known-good roster (gpt-oss-120b → gpt-oss-20b
    #: → qwen…).
    groq_models: str = ""
    #: OpenRouter fallback. Model IDs (esp. :free ones) churn — set
    #: NM_OPENROUTER_MODEL explicitly, e.g. "qwen/qwen3-8b:free".
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    #: Ordered fallback models for OpenRouter, comma-separated
    #: (NM_OPENROUTER_MODELS) — same model-walk semantics as groq_models.
    #: Empty = the provider's built-in fallback (the openrouter/free alias).
    openrouter_models: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    #: Venice (venice.ai) — privacy-first, uncensored OpenAI-compatible
    #: API. Model IDs churn — set NM_VENICE_MODEL explicitly; the
    #: default below is the live catalog's flagship id (2026-11-24).
    venice_api_key: str = ""
    venice_model: str = "venice-uncensored-1-2"
    #: Ordered fallback models for Venice, comma-separated
    #: (NM_VENICE_MODELS) — same model-walk semantics as groq_models.
    #: Empty = the provider's built-in roster.
    venice_models: str = ""
    venice_base_url: str = "https://api.venice.ai/api/v1"
    # Anthropic / DeepSeek / Gemini / Ollama / OpenAI: first-class fields
    # (provisioning round) so /keys set + /model can wire them live
    # instead of dead-ending on env-only reads.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6"
    anthropic_base_url: str = "https://api.anthropic.com/v1/messages"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""
    house_binding: str = "binding"  # binding|tier — persona.model honored at call time
    local_lora: str = ""

    #: comma-separated GGUF LoRA adapter(s) the llama.cpp server stacks on
    #: the promoted base model (NM_LLM_LOCAL_LORA; written by
    #: nm models --promote-local <base> --lora <file>)
    #: opt-in ONLY: when no real provider configures, boot with the scripted
    #: mock instead of booting model-less. Default off — a silent mock pretending
    #: to answer is worse than an honest "no model configured". (The
    #: empty-provider fallback in load_settings records itself in
    #: mock_fallback_active instead, with a loud warning.)
    allow_mock_fallback: bool = False
    #: Strict opt-in (NM_LLM_REQUIRE_PROVIDER=1): an empty llm.provider is
    #: a hard ConfigError at load time instead of falling back to the
    #: scripted mock with a loud warning. Default off — a fresh install
    #: must boot out of the box.
    require_provider: bool = False
    #: Internal marker, set by load_settings() only (no env var): True
    #: when the empty-provider fallback to the scripted mock fired.
    #: Kept separate from allow_mock_fallback so that flag keeps meaning
    #: "the operator opted into the mock" and its default stays False.
    mock_fallback_active: bool = False


@dataclass
class EmbeddingSettings:
    provider: str = "auto"
    model: str = ""
    dimensions: int = 512
    batch_size: int = 32
    cache: bool = True


@dataclass
class ProvisioningSettings:
    """Unified provisioning (/models) options — all configurable,
    no hard caps (0/empty = unlimited where a limit applies)."""
    profile_gate: str = "respect"      # respect|force
    verify_depth: str = "smoke"        # quick|smoke|full
    concurrency: int = 1               # parallel installs (1=serial)
    timeout_s: float = 0.0             # per-item timeout; 0=unlimited/default per item
    purge_mode: str = "both"           # bytes|rows|both
    auto_provision: str = "auto"        # off|ask|auto at use seams
    house_binding: str = "binding"     # binding|tier
    ace_weights: str = "install"       # install|defer
    health_interval_hours: float = 24.0  # 0 disables the housekeeping beat
    pins: str = ""                     # name=spec,name=spec pip pin overrides
    floors: str = ""                   # name:disk_gb:ram_gb,... floor overrides


@dataclass
class MemorySettings:
    recall_limit: int = 12  # 0 = unlimited (recall ranks everything)
    context_budget_tokens: int = 6000
    decay_half_life_hours: float = 72.0
    forget_threshold: float = 0.02
    consolidation_interval_seconds: float = 3600.0
    consolidate_on_pressure: int = 5000
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "recency": 0.25,
            "importance": 0.30,
            "semantic": 0.30,
            "lexical": 0.15,
        }
    )
    #: automatic mining of durable facts from every turn (never the reply path)
    extract_enabled: bool = True
    #: opt-in LLM pass on top of the heuristics — one cheap completion,
    #: fails closed to the heuristic result on garbage
    extract_llm: bool = False
    #: fuzzy similarity above which a candidate counts as a duplicate
    extract_dedupe_ratio: float = 0.8
    #: two-tier memory (Khoj pattern, build-map #36): parallel opt-in layer
    #: alongside MemoryManager — events + distilled facts. OFF by default:
    #: the existing recall is trusted and stays exactly as it is.
    two_tier_enabled: bool = False
    # ── memory governance (H-32/H-33): every valid design is an option ──
    #: scheduled health()+auto-repair cadence (<=0 disables). The cadence
    #: module read this via getattr long before the field existed.
    maintenance_interval_seconds: float = 86400.0
    #: weight tuning bounds: floor-ceiling (default) | floor-only |
    #: ceiling-only | unbounded (legacy) | frozen (reflector cannot tune)
    weight_mode: str = "floor-ceiling"
    weight_floor: float = 0.02
    weight_ceiling: float = 0.70
    #: max change per tune_weights call, per weight; 0 = unlimited step
    weight_max_step: float = 0.10
    #: weight audit trail: db (default) | memory | off
    weight_audit_mode: str = "db"
    #: audit rows kept; 0 = unlimited (default)
    weight_audit_limit: int = 0
    #: tuned weights survive restart (memory_meta) when True
    weight_persist: bool = True
    #: trust inference: strict (default, exact allowlist, unknown =
    #: untrusted) | legacy (prefix + unknown trusted) | explicit (only an
    #: explicit attestation counts) | permissive (trusted unless explicit
    #: untrusted)
    trust_mode: str = "strict"
    #: how an explicit trust= attestation is treated:
    #: honor (default) | ignore | downgrade-only
    trust_explicit_mode: str = "honor"
    #: extra exact/prefix sources trusted under strict mode
    trusted_sources: list[str] = field(default_factory=list)
    #: recall adjustments (were hardcoded 0.15 / x0.5 / x0.5)
    session_boost: float = 0.15
    untrusted_downrank: float = 0.5
    cross_session_downrank: float = 0.5
    #: recall lane over-fetch multipliers (merge re-ranks)
    semantic_overfetch: int = 6
    lexical_overfetch: int = 4
    #: forgetting disposition: archive (default: full tombstone + archive
    #: copy, restorable) | metadata-only (tombstone without content) |
    #: quarantine (keep row, excluded from recall, restorable in place) |
    #: none (legacy hard delete, explicit opt-in only)
    tombstone_mode: str = "archive"
    #: tombstone retention days; 0 = forever (default, unlimited)
    tombstone_retention_days: float = 0.0
    #: destructive consolidation: tombstoned (default: proceed, every
    #: deletion restorable) | dry-run (report only unless confirmed) |
    #: confirm-required (distil only unless confirmed) | additive-only
    #: (never forget in consolidate) | legacy (proceed; tombstone_mode
    #: still governs the disposition)
    consolidate_forget_mode: str = "tombstoned"
    #: kinds forget_below never touches (configurable; [] = none spared)
    forget_protected_kinds: list[str] = field(
        default_factory=lambda: ["fact", "preference"])
    #: correction style: supersede (default, audit trail) | in-place
    correction_mode: str = "supersede"
    #: rehearsal: spaced (default; maintenance boosts fading durable
    #: records) | access-only (legacy touch-on-recall) | off
    rehearsal_mode: str = "spaced"
    #: records rehearsed per pass; 0 = unlimited (default)
    rehearsal_limit: int = 0
    #: maintenance curation: off (default) | dedup-only | full
    maintenance_curation_mode: str = "off"
    #: consolidation summarizer: auto (default: small-model hook, then
    #: extractive) | llm | extractive
    consolidation_summarizer_mode: str = "auto"
    #: router task_kind / tier for the consolidation summarizer — the
    #: small-model hook (provisioning itself is a later area)
    consolidation_task_kind: str = "judge"
    consolidation_model_tier: str = ""
    #: export cap; 0 = unlimited (default)
    export_limit: int = 0
    #: core-block char limit; 0 = unlimited
    core_block_chars: int = 2000
    #: tags per record; 0 = unlimited (default)
    max_tags: int = 0
    # ── total recall: remember literally everything, every surface ──
    #: ingest every message from every surface (bot DM, userbot on the
    #: owner's own account, WhatsApp, groups, channels) into the
    #: conversation log + search index at the gateway choke point
    total_recall_enabled: bool = True
    #: everything (default) | owner-only | no-channels | no-groups |
    #: addressed-only (legacy brain-persist behaviour) | off
    total_recall_ingest_mode: str = "everything"
    #: unified (default: draw on all chats seamlessly) | per-chat-only
    total_recall_cross_chat_mode: str = "unified"
    #: silent (default: use cross-chat memory naturally, provenance on
    #: demand) | always (narrate where it came from) | never
    total_recall_provenance_mode: str = "silent"
    #: chat keys never ingested at all (privacy exclude)
    total_recall_excluded_chats: list = field(default_factory=list)
    #: chat keys remembered for their own context but never drawn on
    #: from other chats
    total_recall_unshared_chats: list = field(default_factory=list)
    #: conversation retention days; 0 = unlimited (default)
    total_recall_retention_days: float = 0
    #: cross-chat memories injected per reply; 0 = unlimited
    total_recall_context_limit: int = 5
    #: backfill-index the existing conversation log at boot/maintenance
    total_recall_backfill: bool = True


@dataclass
class TrainingSettings:
    base_model: str = ""
    backend: str = "native"  # native | unsloth | llama_factory
    data_dir: str = "data/training"
    output_dir: str = "artifacts"
    epochs: int = 3
    batch_size: int = 4
    learning_rate: float = 2e-5
    max_seq_len: int = 2048
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    gradient_accumulation: int = 4
    eval_split: float = 0.05
    dedup: bool = True
    promote_on_pass: bool = True
    regression_tolerance: float = 0.02


@dataclass
class ToolSettings:
    sandbox: bool = True
    sandbox_backend: str = "auto"  # auto | bwrap | unshare | rlimit | none
    # H-5 degraded-sandbox modes (all options, safe default):
    #   "refuse" (default) — EXEC_SHELL/EXEC_CODE on the rlimit floor is
    #     refused. "opt-in" — refused unless allow_degraded=True or
    #     NM_SANDBOX_ALLOW_DEGRADED=1. "warn" — runs, warning logged on
    #     every degraded run.
    sandbox_degraded_mode: str = "refuse"
    # H-6 sandbox env modes: "allowlist" (default — caller env is
    #   filtered to a small allowlist, PATH/HOME/TMPDIR/LD_*/DYLD_*/
    #   PYTHON* never overridable) | "deny-only" (legacy — caller env
    #   passes except the scrubbed/denied keys).
    sandbox_env_mode: str = "allowlist"
    # CR-7/M-14 registry modes (see ToolRegistry docstring for the
    # option lists; safe defaults): default grant, capability
    # strictness, confirm enforcement, health, leases.
    # Default grant when a call passes capabilities=None:
    #   "context" (default) — the registry context's own capabilities
    #     (Devon herself: the owner context carries the full grant, a
    #     narrowed child context carries its narrowed grant; a bare
    #     registry with no context / no capabilities stays deny-closed
    #     at CapabilitySet.none()).
    #   "none" — deny-closed always. "all" — legacy full grant.
    #   "explicit" — the constructor's default_capabilities.
    # Env: NM_TOOLS_REGISTRY_DEFAULT_GRANT.
    registry_default_grant: str = "context"
    registry_capability_mode: str = "strict"
    registry_confirm_mode: str = "enforce"
    registry_health_mode: str = "refuse"
    registry_lease_mode: str = "fail_closed"
    registry_lease_require_mode: str = "warn"
    # Routine/system-actor confirmation modes (all options built in):
    # "scoped" (default: per-job scoped RoutineGrant) | "allowlist" |
    # "token" (policy-issued job token per firing) | "confirm" (no
    # exemption) | "unlimited". Allowlist: comma-separated tool-name
    # patterns for allowlist mode (empty = the two internal ticks that
    # were un-runnable unattended). Nested grant: "inherit" (default)
    # | "none" | "all".
    registry_routine_confirm_mode: str = "scoped"
    registry_routine_allowlist: str = ""
    registry_nested_grant_mode: str = "inherit"
    shell_timeout: float = 120.0
    shell_max_output: int = 1_000_000
    allow_network: bool = True
    workspace: str = "workspace"
    max_upload_mb: int = 100
    user_agent: str = "NoMoralsCore/0.1 (+https://github.com/Oluwacutyp/No-morals-ai)"
    robots_txt: bool = True
    http_timeout: float = 30.0
    #: Fetch response bounds (MCP reference-servers v2.8.0, Dec 11
    #: 2026: GHSA-hv7x-73r7-c6pf — the old fetch server counted its
    #: 5 MiB limit only after decompression, so a gzip bomb sailed
    #: through). Encoded (wire) bytes are bounded separately from
    #: decoded bytes; 0 = unlimited for that bound. These are
    #: security bounds, not product caps: set them to 0 only if you
    #: accept unbounded responses from arbitrary URLs.
    fetch_max_body_bytes: int = 5_308_416  # 5 MiB + 64 KiB (encoded)
    fetch_max_decompressed_bytes: int = 5_242_880  # 5 MiB (decoded)
    #: One deadline (seconds) for a whole page fetch + simplification,
    #: so a slow fetch plus a slow extraction cannot add up past it.
    #: 0 = no deadline (the HTTP timeout still applies per request).
    fetch_page_deadline_s: float = 60.0
    #: Max concurrent page extractions in one research job; 0 = no cap
    #: (the profile's research_workers value applies instead).
    fetch_max_concurrent_extractions: int = 4
    #: Pump desk: hard per-source time budget (seconds) for one
    #: watch/study cycle.  Every feed source (each RPC route, the
    #: frontend poll, the DexScreener reads) spends at most this
    #: long per cycle; a source that exhausts it degrades alone
    #: while the desk keeps serving from the rest.  Sized against
    #: the observed failure (2026-10-23): public RPC reads stalling
    #: ~16.5s apiece, repeated across routes and dossiers, blew
    #: the 300s watch-job budget — 45s caps one source's total
    #: damage per cycle at a fraction of the job budget while
    #: leaving room for several honest slow reads.
    pumpdesk_source_budget_s: float = 45.0
    max_concurrent_downloads: int = 4


@dataclass
class MCPServerEntry:
    """One MCP server entry in the ``mcp.servers`` TOML table.

    A server is a spawn command (stdio) or an endpoint URL (http).
    ``enabled`` is per-server and defaults to False: nothing connects
    unless the operator enables it in config. ``transport`` empty means
    not set: an override of a shipped default inherits that server's
    transport, and a brand-new server defaults to stdio at the client.
    ``env`` names
    environment variables passed to the spawned server (values come
    from the process environment / vault at spawn time — never from
    the config file itself, so no token ever lands in a TOML).
    """

    command: str = ""
    args: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    #: Empty = not set: an override of a shipped default inherits that
    #: server's transport, and a brand-new server defaults to stdio at
    #: the client (see MCPServerConfig.merge). Never "stdio" by default
    #: here: a defaulted "stdio" would overwrite a shipped HTTP
    #: server's transport on merge (graphify/sato-hub/ceki could not be
    #: enabled from config at all — it raised "stdio needs a command").
    transport: str = ""
    url: str = ""
    enabled: bool = False
    timeout_s: float = 0.0  # 0 = the mcp.default_timeout_s
    #: Human note shown by /mcp status (overrides the shipped note).
    notes: str = ""
    #: HTTP headers whose VALUES come from named environment variables
    #: at connect time: {"X-Agent-Key": "CEKI_AGENT_KEY"}. The config
    #: names the variable, never the secret — same rule as ``env``.
    headers_env: dict[str, str] = field(default_factory=dict)
    #: stdio environment inheritance: "" = inherit the mcp.env_inherit
    #: setting / shipped default; "all" = full process environment;
    #: "minimal" = PATH/HOME/system basics + the named ``env`` vars.
    env_inherit: str = ""
    #: OAuth for HTTP servers: "" = inherit mcp.oauth, "auto" = run
    #: the MCP authorization flow on 401, "off" = never.
    oauth: str = ""


@dataclass
class MCPSettings:
    """MCP both ways: the CLIENT (Devon calling external MCP servers)
    and the SERVER (Devon exposed to external MCP clients).

    Client master switch ``enabled`` is False by default and every
    known server is disabled by default: the client connects to
    nothing until the operator opts in, per server, in config.
    ``servers`` is a TOML table keyed by server name; an entry with a
    known name overrides that server's shipped default, and a new
    name adds a server. See ``nomorals/tools/mcp_client.py``
    (DEFAULT_MCP_SERVERS) for the shipped defaults.

    No hard caps: every limit below is user-configurable with
    unlimited (0) as the default. Timeouts are not caps on work —
    they bound how long one call waits, and 0 waits forever.
    """

    enabled: bool = False
    default_timeout_s: float = 30.0
    #: 0 = unlimited (default). A positive value refuses frames past it.
    max_payload_bytes: int = 0
    #: 0 = unlimited concurrent server connections (default).
    max_servers: int = 0
    servers: dict[str, MCPServerEntry] = field(default_factory=dict)
    # ── client behaviour ──────────────────────────────────────────
    #: Reconnect a dead/broken connection on next use (default on).
    auto_reconnect: bool = True
    #: stdio child environment: "all" (default, full process env) or
    #: "minimal" (system basics + each server's named env vars).
    env_inherit: str = "all"
    #: Roots offered to servers that ask (roots/list). Empty = the
    #: NM_HOME directory. Paths are offered as file:// URIs.
    roots: list[str] = field(default_factory=list)
    #: sampling/createMessage from a server: "off" (default, honest
    #: -32601) or "devon" (answer with Devon's own model router).
    sampling: str = "off"
    #: elicitation/create from a server: "off" (default) or "decline"
    #: (answer action=decline so the server never hangs on us).
    elicitation: str = "off"
    #: Open the Streamable-HTTP GET stream for server notifications.
    http_get_stream: bool = True
    #: OAuth default for HTTP servers: "off" (default) or "auto".
    oauth: str = "off"
    #: Seconds to wait for the browser sign-in callback.
    oauth_timeout_s: float = 300.0
    #: /mcp call chat reply truncation; 0 = unlimited (default).
    chat_text_cap: int = 0
    # ── server behaviour (Devon as an MCP server) ─────────────────
    #: Mount POST/GET/DELETE /mcp on the API server (default on, as
    #: before). The stdio server is spawned by the MCP client.
    server_enabled: bool = True
    #: How registry tools are exposed: "both" (default: native MCP
    #: tools + the tool_call proxy), "native", or "proxy" (only the
    #: four built-in tools, the pre-2026-12 behaviour).
    server_tools: str = "both"
    #: Which registry tools appear in tools/list: "granted" (default:
    #: only what the caller's principal may call) or "all".
    server_expose: str = "granted"
    #: Prefix for native registry tool names ("" = bare names;
    #: built-in names always win collisions).
    server_tool_prefix: str = ""
    #: tools/list page size; 0 = one page with everything (default).
    server_page_size: int = 0
    #: stdio dispatch: "concurrent" (default, thread per request) or
    #: "sequential" (one at a time, in arrival order).
    server_concurrency: str = "concurrent"
    #: Concurrent stdio workers; 0 = unlimited (default).
    server_max_workers: int = 0
    #: stdio server boot depth: "standard" (default: memory + full
    #: tool registry), "full" (+ model router/executor), "memory"
    #: (memory only — tool_call/research_run refuse honestly).
    server_stdio_mode: str = "standard"
    #: stdio principal: "local" (default bounded grant), "owner"
    #: (full grant — the spawning client is the operator), or "token"
    #: (owner only when NM_MCP_TOKEN matches api.token).
    server_stdio_principal: str = "local"
    #: HTTP session idle TTL seconds; 0 = never expire (default).
    server_session_ttl_s: float = 0.0
    #: Extra Origin values allowed on /mcp beyond localhost. Empty =
    #: localhost origins only (DNS-rebinding guard); ["*"] = any.
    server_allowed_origins: list[str] = field(default_factory=list)
    #: memory_query result limit ceiling; 0 = unlimited (default).
    server_memory_limit_max: int = 0
    #: research_run max_results ceiling; 0 = unlimited (default).
    server_research_max_results: int = 0
    #: Confirm-required tools over MCP: "confirm" (default: ask the
    #: client via elicitation/create when it declares the capability,
    #: then mint the registry confirmation token) or "off" (refuse).
    server_elicitation: str = "confirm"
    #: Expose internal __tick__ scheduler tools natively (default off).
    server_expose_internal: bool = False
    #: Protocol era: "auto" (default: dispatch by request shape —
    #: requests carrying 2026-07-28 _meta or the modern headers are
    #: served statelessly, initialize/sessions are served legacy),
    #: "modern" (stateless only; legacy initialize/ping/sessions are
    #: refused with the supported versions in the error), or "legacy"
    #: (2025-11-25 behaviour only; server/discover is not served).
    server_legacy_mode: str = "auto"
    #: Freshness hint (ms) on cacheable results (server/discover,
    #: tools/list, prompts/list, resources/list, resources/read,
    #: resources/templates/list). 0 = fresh for 0 ms.
    server_list_ttl_ms: int = 60000
    #: HMAC key for MRTR requestState (elicitation round-trips).
    #: Empty = a random per-process key (single-instance only; set
    #: this — or NM_MCP_REQUEST_STATE_KEY — for multi-instance
    #: deployments so a retry can land on any instance).
    server_request_state_key: str = ""
    #: MRTR requestState lifetime (seconds). A retry presenting
    #: expired state is asked again instead of trusted.
    server_mrtr_ttl_s: float = 300.0

    def __post_init__(self) -> None:
        # _build passes the TOML table through as plain dicts; coerce
        # each entry to MCPServerEntry here (unknown keys are a config
        # error, never silently dropped — a mistyped server entry must
        # not vanish into a default).
        coerced: dict[str, MCPServerEntry] = {}
        for name, entry in dict(self.servers).items():
            if isinstance(entry, MCPServerEntry):
                coerced[name] = entry
                continue
            if not isinstance(entry, dict):
                from nomorals.core.errors import ConfigError
                raise ConfigError(
                    f"mcp.servers.{name} must be a table, got "
                    f"{type(entry).__name__}")
            unknown = set(entry) - {
                "command", "args", "env", "transport", "url",
                "enabled", "timeout_s", "notes", "headers_env",
                "env_inherit", "oauth"}
            if unknown:
                from nomorals.core.errors import ConfigError
                raise ConfigError(
                    f"mcp.servers.{name}: unknown key(s) "
                    f"{sorted(unknown)}")
            headers_env_raw = entry.get("headers_env") or {}
            if not isinstance(headers_env_raw, dict):
                from nomorals.core.errors import ConfigError
                raise ConfigError(
                    f"mcp.servers.{name}.headers_env must be a table "
                    f"of header = \"ENV_VAR_NAME\"")
            coerced[name] = MCPServerEntry(
                command=str(entry.get("command") or ""),
                args=[str(a) for a in (entry.get("args") or [])],
                env=[str(e) for e in (entry.get("env") or [])],
                transport=str(entry.get("transport") or ""),
                url=str(entry.get("url") or ""),
                enabled=bool(entry.get("enabled", False)),
                timeout_s=float(entry.get("timeout_s") or 0.0),
                notes=str(entry.get("notes") or ""),
                headers_env={str(k): str(v) for k, v in
                             headers_env_raw.items()},
                env_inherit=str(entry.get("env_inherit") or ""),
                oauth=str(entry.get("oauth") or ""),
            )
        self.servers = coerced


@dataclass
class A2AAgentEntry:
    """One A2A agent entry in the ``a2a.agents`` TOML table.

    An agent is a base URL (the Agent Card lives at
    ``<url>/.well-known/agent-card.json``). ``enabled`` is per-agent
    and defaults to False: nothing connects unless the operator
    enables it in config. ``api_key_env`` names ONE environment
    variable holding a bearer/API-key token for a card that demands
    one (the value comes from the process environment / vault at
    call time — never from the config file itself, so no token ever
    lands in a TOML). An agent whose card demands OAuth2, OpenID
    Connect, or mutual TLS is refused in words: Devon cannot
    complete those flows unattended.
    """

    url: str = ""
    enabled: bool = False
    timeout_s: float = 0.0  # 0 = the a2a.default_timeout_s
    api_key_env: str = ""
    notes: str = ""


@dataclass
class A2ASettings:
    """The A2A CLIENT (Devon talking to other agents over A2A).

    Master switch ``enabled`` is False by default and every known
    agent is disabled by default: the client connects to nothing
    until the operator opts in, per agent, in config. ``agents``
    is a TOML table keyed by agent name; a new name adds an agent.
    There are NO shipped default agents — no public A2A endpoint
    is stable enough to ship as a default. See
    ``nomorals/tools/a2a_client.py`` (DEFAULT_A2A_AGENTS).
    """

    enabled: bool = False
    default_timeout_s: float = 30.0
    max_payload_bytes: int = 1_000_000
    max_agents: int = 8
    agents: dict[str, A2AAgentEntry] = field(default_factory=dict)
    # The A2A SERVER (peers discovering/calling Devon). Off by
    # default; enabling needs the public endpoint URL peers will
    # POST to (advertised on the Agent Card). Capabilities listed
    # here are exactly the card skills. Slice 2 provisioning:
    # ``server_grants`` is a list of grant tables
    # ([[a2a.server_grants]]: grant_id/issuer/holder/authority/
    # capabilities/scope/budget/expires_s/parent_id/depth) deep-
    # validated at mount by a2a_server.grants_from_config (owner
    # authority refused, chain verified); ``server_executor`` is
    # "" (none, tasks rejected by name) or "brain" (one agentic
    # turn under a capped peer principal). Both default off/empty.
    server_enabled: bool = False
    server_endpoint_url: str = ""
    server_name: str = "Devon"
    server_description: str = "Devon, a peer agent (Nomorals)."
    server_capabilities: list[str] = field(default_factory=list)
    server_executor: str = ""
    server_grants: list = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.server_enabled, bool):
            from nomorals.core.errors import ConfigError
            raise ConfigError("a2a.server_enabled must be a bool")
        for field_name in ("server_endpoint_url", "server_name",
                           "server_description"):
            if not isinstance(getattr(self, field_name), str):
                from nomorals.core.errors import ConfigError
                raise ConfigError(f"a2a.{field_name} must be a string")
        if not isinstance(self.server_capabilities, list) or not all(
                isinstance(c, str) and c.strip()
                for c in self.server_capabilities):
            from nomorals.core.errors import ConfigError
            raise ConfigError(
                "a2a.server_capabilities must be a list of "
                "non-empty strings")
        if self.server_executor not in ("", "brain"):
            from nomorals.core.errors import ConfigError
            raise ConfigError(
                "a2a.server_executor must be '' or 'brain', got "
                f"{self.server_executor!r}")
        if not isinstance(self.server_grants, list) or not all(
                isinstance(g, dict) for g in self.server_grants):
            from nomorals.core.errors import ConfigError
            raise ConfigError(
                "a2a.server_grants must be a list of tables "
                "([[a2a.server_grants]])")
        # _build passes the TOML table through as plain dicts; coerce
        # each entry to A2AAgentEntry here (unknown keys are a config
        # error, never silently dropped — a mistyped agent entry must
        # not vanish into a default).
        coerced: dict[str, A2AAgentEntry] = {}
        for name, entry in dict(self.agents).items():
            if isinstance(entry, A2AAgentEntry):
                coerced[name] = entry
                continue
            if not isinstance(entry, dict):
                from nomorals.core.errors import ConfigError
                raise ConfigError(
                    f"a2a.agents.{name} must be a table, got "
                    f"{type(entry).__name__}")
            unknown = set(entry) - {
                "url", "enabled", "timeout_s", "api_key_env", "notes"}
            if unknown:
                from nomorals.core.errors import ConfigError
                raise ConfigError(
                    f"a2a.agents.{name}: unknown key(s) "
                    f"{sorted(unknown)}")
            coerced[name] = A2AAgentEntry(
                url=str(entry.get("url") or ""),
                enabled=bool(entry.get("enabled", False)),
                timeout_s=float(entry.get("timeout_s") or 0.0),
                api_key_env=str(entry.get("api_key_env") or ""),
                notes=str(entry.get("notes") or ""),
            )
        self.agents = coerced


@dataclass
class WolframSettings:
    """The WolframAlpha AppID for the computational-answer organ.

    Empty by default: without an AppID the Wolfram rung refuses in
    words and the local ladder (stdlib exact + sympy CAS) answers
    what it can. The AppID is a key — it lives in the environment
    (``NM_WOLFRAM_APPID``) or the vault, never in a committed file.
    See ``nomorals/codews/wolfram.py``.
    """

    appid: str = ""


@dataclass
class TMDBSettings:
    """The TMDB API key for the streaming-availability organ.

    Empty by default: without a key the TMDB rung is unavailable
    and says so, and the keyless archive.org rung answers what it
    can. The key is free (themoviedb.org) — it lives in the
    environment (``NM_TMDB_API_KEY``) or the vault, never in a
    committed file. See ``nomorals/media/film_sources.py``.
    """

    api_key: str = ""


@dataclass
class GuardrailSettings:
    """LLM I/O guardrails (input / output / dialogue rails on the
    brain's call path — see ``nomorals/llm/guardrails.py``).

    Master switch ``enabled`` plus one boolean per rail; all default
    ON. These rails are I/O hygiene (credential-shaped literals,
    prompt-injection phrases in untrusted input, malformed tool
    calls, runaway reply length, repeated outputs) — NOT a content
    filter: they never judge what the owner may ask or what Devon may
    say. A blocked call answers in plain words naming the rail.
    """

    enabled: bool = True
    input_injection: bool = True
    input_credentials: bool = True
    input_size: bool = True
    output_credentials: bool = True
    output_tool_call: bool = True
    output_length: bool = True
    dialogue_loop: bool = True
    max_output_chars: int = 20_000
    loop_repeats: int = 3


@dataclass
class PromptCompilerSettings:
    """The DSPy-style prompt compiler (see
    ``nomorals/llm/prompt_compiler.py``): self-improving prompt
    pipelines over the journal -> grade -> retrain loop.

    Global defaults for every task; a task declares its own floors in
    its signature and those win. ``enabled`` is the master switch —
    off means compiling refuses plainly. Compiles never invent a
    grade and never pad with made-up examples: too few graded rows
    is a refusal, not a guess. ``use_unvalidated`` is the RUNTIME
    gate — off by default: only VALIDATED compiles replace the base
    instruction at runtime; an unvalidated compile is used only when
    this is on. Compiling itself is unaffected.
    """

    enabled: bool = True
    default_min_examples: int = 8
    default_max_demos: int = 4
    default_max_counter_examples: int = 2
    use_unvalidated: bool = False


@dataclass
class SocialSettings:
    # NOTE (dead-things revival): the per-network credential fields
    # that used to live here (X keys, Bluesky handle/app password,
    # Mastodon domain/token, Reddit client id/secret, Telegram token,
    # Discord webhook) were removed — nothing ever read them.  The
    # social adapters take credentials from Account objects
    # (social/adapters/*, social/manager.py), never from settings.
    # Setting NM_SOCIAL_* in .env is now an unknown variable (and
    # .env.example no longer documents them) instead of a silently
    # ignored one.
    enabled: bool = True
    dry_run: bool = False
    rate_limit_per_hour: int = 20
    min_interval_seconds: float = 30.0
    audit: bool = True
    reddit_user_agent: str = "nomorals-core/0.1"


@dataclass
class ChatSettings:
    local_enabled: bool = False
    max_history: int = 100
    media_in_groups: bool = False
    media_max_mb: float = 20.0
    telegram_enabled: bool = True
    telegram_session: str = ""
    telegram_api_id: str = ""
    telegram_api_hash: str = ""
    telegram_chats: str = ""
    threads_enabled: bool = True
    telegram_bot_enabled: bool = True
    telegram_bot_token: str = ""
    telegram_bot_chats: str = ""
    #: Partner (romantic) context on the gated bot. Default False:
    #: groups on the gated bot never carry partner context; an owner DM
    #: on it still does (brain rule — see brain._generate_and_persist).
    telegram_bot_partner_context: bool = False
    #: ── second BotFather bot: the personal bot ──────────────────────
    #: Owner-only, ungated (every chat on it is an owner chat), always
    #: carries partner context. NOT public: non-owners get one honest
    #: denial and the message never reaches the brain (no credit spend).
    #: Token per-adapter; empty/disabled = the bot simply doesn't run.
    telegram_personal_bot_enabled: bool = True
    telegram_personal_bot_token: str = ""
    #: Allowlist for the personal bot. The owner_only gate (owner sender
    #: IDs / owner_chats) governs regardless — this is an extra filter.
    telegram_personal_bot_chats: str = ""
    telegram_personal_bot_partner_context: bool = True
    #: ── bot-first sender arbitration (duplicate-sends fix) ──────
    #: Where the Telegram bots and the userbot both exist in a
    #: chat, ONLY the bots reply; the userbot stands down and
    #: covers only when the bots are PROVEN really down
    #: (bot_down.py — sustained multi-signal down-detection,
    #: never a single timeout). Bot-first is the default the
    #: user asked for; all four knobs are owner-flippable.
    #: Env: NM_CHAT_TELEGRAM_BOT_FIRST (+ the NM_TELEGRAM_*
    #: names bot_down.py reads when no settings are passed).
    telegram_bot_first: bool = True
    #: The userbot may cover a chat when the bots are really down.
    #: Off = a dead bot's chats simply get no reply (no fallback).
    telegram_userbot_fallback: bool = True
    #: Consecutive failed probe rounds before a bot is declared
    #: really down (1 = a single failed round would count — the
    #: user explicitly does not want that; 2 is the floor).
    telegram_bot_down_probes: int = 2
    #: Minimum seconds between two probe rounds for the same bot.
    #: Probes are lazy (a verdict is never older than one
    #: interval) and a successful round recovers instantly.
    telegram_bot_down_probe_interval_s: float = 30.0
    discord_enabled: bool = True
    discord_token: str = ""
    discord_channels: str = ""
    discord_greet_new: bool = True
    whatsapp_enabled: bool = True
    whatsapp_host: str = "127.0.0.1"
    whatsapp_port: int = 8787
    # Persistent outbox for bridge outages — sends queued here flush on
    # reconnect instead of dying (whatsapp.py Outbox).
    whatsapp_outbox_dir: str = "data/chat/outbox"
    webhook_enabled: bool = True
    webhook_host: str = "127.0.0.1"
    webhook_port: int = 0
    webhook_token: str = ""
    # HMAC signing secret for inbound webhooks: when set, POSTs must
    # carry X-Webhook-Signature t=<unix>,v1=<hmac-sha256(secret,
    # "<t>.<raw-body>")> inside a 300s replay window — the payload
    # sender is only trustworthy in this mode. Empty = legacy token
    # (or open) mode, named as such in message meta/health.
    webhook_signing_secret: str = ""
    webhook_reply_url: str = ""
    # Web console surface (gapfix R3-50): the browser console as a view of
    # the same partner. The adapter serves its own HTTP in the bot process
    # (the API server is a separate process with no runtime handle) —
    # POST /console/message in, GET /console/parts out. ON by default like
    # every other surface; NM_CHAT_WEB_CONSOLE_ENABLED=0 turns it off.
    web_console_enabled: bool = True
    web_console_host: str = "127.0.0.1"
    web_console_port: int = 8791
    web_console_token: str = ""
    # SMS fallback surface (build-map #19): text a number, get Devon.
    # COST: Twilio numbers cost real money (~$1/mo + per-segment each way).
    # ON by default — but a missing Twilio number means the adapter fails
    # honestly ("needs sms_from_number") instead of silently not running;
    # NM_CHAT_SMS_ENABLED=0 turns it off entirely.
    sms_enabled: bool = True
    sms_from_number: str = ""
    sms_host: str = "127.0.0.1"
    sms_port: int = 0
    # Twilio auth token — enables X-Twilio-Signature verification on the
    # inbound webhook (forged/unsigned POSTs get 403). Empty = accepted
    # with a warning; don't expose the webhook without it.
    sms_auth_token: str = ""
    # The public URL Twilio is configured to POST to (needed for signature
    # verification behind a tunnel/reverse proxy).
    sms_public_url: str = ""
    max_per_hour: int = 60


@dataclass
class AutonomySettings:
    enabled: bool = True
    interval_hours: float = 6.0
    adaptive_cadence: bool = True
    daily_model_calls: int = 0  # 0 = unlimited; the loop meters regardless
    max_project_heals: int = 3
    tick_goals: bool = True
    replan_after_heals: int = 2
    tick_improvement: bool = True
    tick_projects: bool = True
    tick_train: bool = True
    reasoning_mode: str = "always"
    reflect_on_completion: bool = True
    # ── cognition tick caps (agents/cognition.py) ─────────────────
    # Every cap here is user-configurable with 0 = unlimited (the
    # default). Env: NM_AUTONOMY_<FIELD> (generic section mapping).
    #: Active goals advanced per cognition tick (was a hardcoded 25
    #: in tick()'s signature). 0 = unlimited (default).
    max_goals_per_tick: int = 0
    #: Project steps driven per cognition tick. This field was
    #: missing while cognition.py read it via getattr(..., 3) — the
    #: knob existed in code but could never be set. 0 = unlimited
    #: (default).
    max_project_steps_per_tick: int = 0
    # ── presence / idle cadence (autonomy/presence.py, idle.py) ──
    # Cooldowns are cadence, not work caps: defaults keep the
    # shipped behaviour; 0 disables the cooldown / idle wait.
    #: Seconds before the same presence nudge may fire again
    #: (was NUDGE_COOLDOWN = 24h). 0 = no cooldown.
    presence_nudge_cooldown_s: float = 24 * 3600.0
    #: Seconds before a serendipity surface may repeat
    #: (was SERENDIPITY_COOLDOWN = 6h). 0 = no cooldown.
    presence_serendipity_cooldown_s: float = 6 * 3600.0
    #: Quiet seconds before the system counts as idle and the idle
    #: organs wake (was DEFAULT_IDLE_SECONDS = 900). 0 = idle at once.
    idle_threshold_s: float = 900.0
    #: Seconds one idle maintenance cycle may run before yielding
    #: (autonomy/coordinator.py IDLE_CYCLE_BUDGET). 0 = unlimited.
    idle_cycle_budget_s: float = 600.0
    # ── autonomy-cluster knobs (autonomy/knobs.py resolver names) ─
    # Field names match the resolver's knob names so settings drive
    # them directly; defaults keep shipped behaviour unless noted.
    #: Coordinator idle-cycle budget (alias of idle_cycle_budget_s
    #: under the coordinator's knob name). 0 = unlimited.
    coordinator_cycle_budget_s: float = 600.0
    #: Minimum budget slice per organ in an idle cycle, seconds.
    coordinator_min_organ_slice_s: float = 20.0
    #: Max share of an idle cycle one organ may take (0..1).
    coordinator_max_organ_share: float = 0.4
    #: Learned idle-threshold clamp floor/ceiling, seconds
    #: (ceiling 0 = no upper clamp).
    idle_threshold_min_s: float = 300.0
    idle_threshold_max_s: float = 3600.0
    #: Presence delivery: max pending surfaces delivered per pass
    #: (0 = unlimited) and per-surface delivery cooldown seconds
    #: (0 = none, the default).
    presence_delivery_limit: int = 20
    presence_delivery_cooldown_s: float = 0.0
    #: Interruptibility floor for presence surfaces (0 = never hold).
    presence_interruptibility_floor: float = 0.35
    #: Minimum minutes between proactive DMs to one chat (0 = none).
    autonomy_min_interval_minutes: float = 45.0
    #: Daily autonomy budget ceilings; 0 = unlimited (default).
    budget_daily_token_ceiling: float = 0.0
    budget_daily_cost_ceiling: float = 0.0
    budget_daily_seconds_ceiling: float = 0.0
    #: Presence rhythm quiet window + intensity (low|normal|high).
    rhythm_quiet_start: int = 22
    rhythm_quiet_end: int = 7
    rhythm_intensity: str = "normal"

    def __post_init__(self):
        """Validate the autonomy dial before anything consumes it."""
        from nomorals.core.errors import ConfigError

        if self.interval_hours < 1.0:
            raise ConfigError(
                f"autonomy.interval_hours must be >= 1.0, got {self.interval_hours}")
        if self.max_project_heals < 0:
            raise ConfigError(
                f"autonomy.max_project_heals must be >= 0, got {self.max_project_heals}")
        if self.replan_after_heals < 0:
            raise ConfigError(
                f"autonomy.replan_after_heals must be >= 0, got {self.replan_after_heals}")
        if self.daily_model_calls < 0:
            raise ConfigError(
                "autonomy.daily_model_calls must be >= 0 "
                f"(0 = unlimited), got {self.daily_model_calls}")


@dataclass
class EvolutionSettings:
    benchmark: str = ""
    enabled: bool = True


@dataclass
class VisionSettings:
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    ocr_binary: str = ""
    ocr_language: str = "eng"
    enabled: bool = True
    # Prompt 09: vision tool knobs. Screenshots stay a privileged, explicit,
    # per-call-confirmed action — never scheduled, never background.
    allow_screenshot: bool = False
    max_dimension: int = 1568  # downscale images over this (px) before sending
    max_image_bytes: int = 25 * 1024 * 1024  # reject inputs over this
    log_calls: bool = True  # per-call audit log (timestamp/source/bytes, never pixels)


@dataclass
class ArenaSettings:
    enabled: bool = True
    build: bool = True
    research_pages: int = 3
    interval_hours: int = 24
    #: Topic anti-repeat window: no topic repeats within the last N
    #: served. Env: NM_ARENA_ANTI_REPEAT_WINDOW. A per-DB kv override
    #: (arena.anti_repeat_window) wins when set.
    anti_repeat_window: int = 10


@dataclass
class PartnerSettings:
    enabled: bool = True
    autonomy_mode: str = "auto"
    typing_cap_seconds: float = 0.0
    #: Which chat adapters to attempt at boot (comma-separated). ON by
    #: default for every surface: adapters with missing credentials fail
    #: honestly into the "chat adapters skipped" list instead of silently
    #: not running. NM_PARTNER_PLATFORMS=... overrides (explicit list wins).
    platforms: str = "local,telegram,telegram-bot,telegram-personal,discord,whatsapp,webhook,sms,web"
    #: Power mode default.  When True (the default), power mode auto-activates
    #: on first use without requiring the owner key — the owner's standing
    #: choice is unlimited/unrestricted operation.  An explicit `nm power
    #: lock` persists a locked state that survives reboots until unlocked
    #: again.  Env: NM_PARTNER_POWER_DEFAULT_ON=0 to require manual unlock.
    power_default_on: bool = True
    owner_chats: str = ""
    us_chats: str = ""
    personality: str = "helpful"
    proactive: bool = True
    #: Master switch for proactive *push* sends (morning briefing delivery
    #: + watcher alerts).  Default ON.  Env: NM_PARTNER_PROACTIVE_ENABLED=0
    #: to make her speak only when spoken to.
    proactive_enabled: bool = True
    #: Per-kind toggles, all default ON.  Envs: NM_PARTNER_PROACTIVE_BRIEFING,
    #: NM_PARTNER_PROACTIVE_WATCHERS (0/1).
    proactive_briefing: bool = True
    proactive_watchers: bool = True
    persona_name: str = ""
    disclosure: str = ""
    background_gate: str = "us_or_romantic"
    #: Sender IDs (WhatsApp JIDs, Telegram numeric IDs) that belong to the
    #: owner. Used for message-level owner recognition in groups — the
    #: master gets recognized even when the chat itself isn't an owner
    #: chat. Comma-separated. Env: NM_PARTNER_OWNER_SENDER_IDS.
    owner_sender_ids: str = ""
    #: Owner key for `/power on <key>` (power-mode unlock). Read from
    #: NM_PARTNER_OWNER_KEY. Empty = no env-key unlock configured (the
    #: owner seal is the other unlock path).
    owner_key: str = ""
    #: Every owner conversation is a fine-tune pair waiting to happen; the
    #: runtime appends them to data/training/conversations.jsonl by default
    #: (NM_PARTNER_TRAIN_COLLECT=0 turns the recorder off).
    train_collect: bool = True
    gate_restricted_chats: bool = True
    history_window: int = 50
    reasoning: str = "auto"
    max_parallel_chats: int = 5
    max_proactive_dm_per_day: int = 10
    max_group_posts_per_day: int = 5
    #: comma-separated group chat keys the autonomy agent may post in
    group_chats: str = ""
    #: quiet hours for proactive sends (hour of day, 24h clock)
    quiet_start: int = 22
    quiet_end: int = 8
    typing_while_thinking: bool = True
    #: typing indicators are on for every chat kind — in groups they make
    #: the reply feel human-paced instead of telegraphed; the per-part
    #: typing run scales with chunk length
    typing_in_groups: bool = True
    typing_seconds: float = 1.0
    #: "typing…" refresh cadence — platforms expire the indicator (~5s on
    #: Telegram), so the keepalive tick must stay under that
    typing_keepalive_seconds: float = 4.0
    #: how long to keep holding "typing…" before giving up on the reply
    typing_keepalive_budget: float = 120.0
    #: after this much silence mid-reply, send one "still thinking" line
    slow_reply_notice_seconds: float = 45.0
    part_delay_seconds: float = 0.5
    #: Receipt acknowledgment (presentation Phase 1): when she WILL
    #: answer an inbound message, she first lands a light reaction
    #: on it (expression.pick_reaction — mood/context aware, never a
    #: fixed emoji) so the message visibly lands before the reply,
    #: on every surface whose adapter carries the verb. Gated on
    #: will-answer, exactly once per message, and on personal
    #: surfaces by the §15 live gate (owner stop + degraded-brain
    #: observe-only + vault journal).
    receipt_reactions: bool = True
    #: The read-receipt rung of the same acknowledgment ladder:
    #: where no reaction landed and the adapter carries mark_read
    #: (WhatsApp, Telegram MTProto), mark the chat read at intake.
    #: The account's own platform privacy setting stays sovereign —
    #: WhatsApp downgrades receipts itself when the owner turned
    #: them off there; this rung never forces one past it.
    receipt_read_rung: bool = True
    #: Browser runs (the model-driven navigator): by the owner's
    #: standing order (2026-11-11) she ACTS on consequential steps
    #: herself — submit/post included — each one recorded in the
    #: run's receipt (browser.approvals.ActingApprover). Set True to
    #: park consequential steps for the owner's word instead, via
    #: the ApprovalBroker channel (/browser approve|deny).
    browser_require_approval: bool = False
    #: Dynamic lexicon voice feed (nomorals/partner/lexicon_feed.py): blend
    #: scored lexicon terms into her phrasing — catchphrases, pet names,
    #: openers, transitions, acknowledgments, mood expressions, fallback
    #: lines — on top of the owner's own persona/style settings, which
    #: always win. Env: NM_PARTNER_LEXICON_VOICE=0 disables all dynamic
    #: lexical influence (pure static banks).
    lexicon_voice: bool = True
    #: Seed starter vocab for the partner lexicon on first boot, through
    #: the normal acquire -> score -> version pipeline (idempotent; never
    #: re-adds owner-retired terms). Env: NM_PARTNER_LEXICON_SEED=0 to skip.
    lexicon_seed: bool = True
    # ── brain tool-calling loop (agents/partner/tool_loop.py) ─────
    # Caps are user-configurable with 0 = unlimited (the default for
    # iterations/calls); timeouts keep sane defaults and 0 waits
    # forever. Env: NM_PARTNER_<FIELD> (generic section mapping).
    #: Loop iterations per turn (was hardcoded 8). 0 = unlimited
    #: (default; the total timeout below still bounds a turn).
    tool_loop_max_iterations: int = 0
    #: Tool calls executed per model turn (was hardcoded 5).
    #: 0 = unlimited (default).
    tool_loop_max_calls_per_turn: int = 0
    #: Per-tool timeout for process-isolated tools / parallel-turn
    #: deadline, seconds (was hardcoded 90). 0 = unlimited.
    tool_loop_tool_timeout_s: float = 90.0
    #: Whole-turn wall budget, seconds (was hardcoded 300).
    #: 0 = unlimited.
    tool_loop_total_timeout_s: float = 300.0
    #: Per-iteration model-call timeout cap, seconds (was a
    #: hardcoded min(120, remaining)). 0 = no cap beyond the total.
    tool_loop_model_timeout_s: float = 120.0
    #: Grace before a slow tool call parks as a background job,
    #: seconds (was hardcoded 5). 0 = park immediately.
    tool_loop_park_after_s: float = 5.0
    #: Tools shown in the ranked prompt listing (was hardcoded
    #: top-40). 0 = unlimited (every ranked tool listed).
    tool_loop_listing_limit: int = 40
    #: Chars of one tool observation shown to the model (was
    #: hardcoded 4000; the remainder stays retrievable).
    #: 0 = no truncation.
    tool_loop_observation_chars: int = 4000
    #: Identical back-to-back calls before the loop calls it a
    #: stall (was hardcoded 3). 0 = never stall-stop.
    tool_loop_stall_repeats: int = 3
    #: Run one turn's tool calls concurrently instead of in order.
    #: Default ON: independent lookups run in parallel instead of
    #: serializing behind each other (agent-experience bar,
    #: 2026-12-19 — Devon must never sit blocked on one slow tool
    #: call while other work waits). The loop keeps observations in
    #: call order with one absolute deadline for the whole parallel
    #: turn; dependent calls still resolve next turn. Env
    #: NM_PARTNER_TOOL_LOOP_PARALLEL_PER_TURN=0 restores serial.
    tool_loop_parallel_per_turn: bool = True
    #: Owner NL DM work is done by the general agent under the
    #: brain's direction (owner shape 2026-12-02: brain directs,
    #: never is the agent). Default ON; env
    #: NM_PARTNER_GENERAL_AGENT_NL=0 restores the brain running
    #: the tool loop itself.
    general_agent_nl: bool = True


@dataclass
class MissionSettings:
    checkpoint_dir: str = "data/missions"
    auto_reflect: bool = True
    max_iterations: int = 64
    tick_seconds: float = 5.0
    persist_checkpoints: bool = True


@dataclass
class APISettings:
    github_token: str = ""
    weather_latitude: float = 6.5244  # Enugu, the owner's coordinates
    weather_longitude: float = 7.5186
    request_timeout: float = 10.0
    host: str = "127.0.0.1"
    port: int = 8731
    token: str = ""
    cors_origins: str = ""
    # CR-3/M-16 bind modes (all options, safe default):
    #   "loopback" (default) — non-loopback host is a startup error.
    #   "token" — non-loopback allowed only with a non-empty api.token.
    #   "open" — non-loopback allowed without a token, but ONLY with the
    #     explicit env opt-in NM_API_ALLOW_OPEN=1 (a bare config value
    #     can never open the API by itself).
    bind_mode: str = "loopback"
    max_body_mb: int = 64
    workers: int = 8
    #: Public prefix for live-tick page links (the working
    #: message's self-ticking clock) — a tunnel URL or
    #: ``http://host:PORT`` for this API server, same pattern as
    #: the takeover's base URL. Empty = the working message
    #: carries no link (the text tick is the fallback, never a
    #: dead loopback link). Env: NM_API_PUBLIC_BASE_URL.
    public_base_url: str = ""



@dataclass
class ImprovementSettings:
    enabled: bool = True
    # "approval" by default: the loop benchmarks, proposes, and WAITS for the
    # owner — it never auto-applies code changes. "autonomous" applies
    # through the test + benchmark-regression gate; "off" disables the loop.
    mode: str = "approval"
    target: float = 0.8
    benchmark: str = ""
    auto_tick: bool = True
    # |delta| above this counts as a real improvement/regression
    # (run_cycle autonomous path + apply_approval). Matches the training
    # regression_tolerance convention.
    tolerance: float = 0.02
    # Max cycles per tick() call (stops early on meets_target).
    max_cycles: int = 1

@dataclass
class TradingSettings:
    """FinancialExpert / trading gates. Live trading is inert by default."""
    # NM_TRADING_ENABLED master switch: tools/trading refuses every
    # trading action (except doctor/kill) when this is false.
    enabled: bool = True
    # NM_TRADING_MODE: default desk mode for exness actions when the
    # caller does not pass one ("paper" unless the owner says "live").
    mode: str = "paper"
    # NM_TRADING_MODE_SOURCE: where the chat-visible trading mode lives.
    # "file" (default) — trading_mode.json in the finance home, flipped
    # from chat with `/trade mode live|demo`. "config" — the mode is
    # read from settings.trading.mode above and is ops-managed: chat
    # flips are refused with the config step instead of writing.
    mode_source: str = "file"
    live_enabled: bool = False
    max_daily_loss_pct: float = 3.0
    min_sharpe: float = 1.0
    max_drawdown_pct: float = 20.0
    min_profit_factor: float = 1.3
    # Focus 5 — the pipeline execution stage, and the manual-only
    # mode (both built; the stage is on by default in paper/demo,
    # and live mode stays manual-only without the autonomous-live
    # opt-in — see agents/trade_pipeline). These live HERE, on the
    # trading section, because pipeline_config reads
    # settings.trading.pipeline_* — the older pipeline_* fields
    # sit (unread) on DataSciSettings below, a pre-existing
    # placement quirk this focus does not move.
    pipeline_execute: bool = True
    pipeline_autonomous_live: bool = False
    pipeline_max_new_per_tick: int | None = None
    pipeline_daily_autonomous_budget: int = 0


@dataclass
class DataSciSettings:
    """Data-science workspace limits. Every limit is 0 = unlimited
    by default; a limit only exists when the owner sets one.

    ``query_rows`` (NM_DATASCI_QUERY_ROWS): max rows a bare
    query/sql/aggregate returns to a surface — ``as_name`` saves
    the full result either way. ``top_n`` (NM_DATASCI_TOP_N):
    max categories in a chart / value-count listing. ``chat_rows``
    (NM_DATASCI_CHAT_ROWS): max rows previewed in a chat reply
    (a render preview, not a data cap — the full result is always
    one ``as <name>`` away).
    """
    query_rows: int = 0
    top_n: int = 0
    chat_rows: int = 20
    unlock_ttl_hours: float = 24.0
    followed_symbols: list = field(default_factory=list)
    # Trading system Pass 6 (agents/trade_pipeline): the standing
    # pipeline's cadence + scope. The tick is the shadow chain plus
    # the execution stage (Pass 4's execution pass over the setups
    # judgment marked ACT — the same gates as a manual execute)
    # and the execution-desk management poll on the configured
    # rung. Judgment stays shadow-first: only ACT setups execute.
    pipeline_symbols: list = field(default_factory=lambda: ["XAUUSD"])
    pipeline_market: str = "forex"
    pipeline_mode: str = "paper"
    pipeline_tick_spec: str = "every 15m"
    pipeline_audit_spec: str = "every 6h"
    # Optional GoldenSwing journal-export seed for the empirical
    # forecast sample (owner decision 8: data, not code).
    forecast_seed_path: str = ""

@dataclass
class OsintSettings:
    enabled: bool = True
    sources: list = field(default_factory=list)
    hibp_key: str = ""
    abuseipdb_key: str = ""
    shodan_key: str = ""
    request_timeout: float = 10.0
    crtsh_days: int = 90


@dataclass
class MindSettings:
    #: Max background jobs the Core Mind may have in flight at once
    #: (``_send_async``). 0 = unset: admission derives the limit from
    #: the shipped profile table (``core.profiles`` ``max_parallel``,
    #: doc 18 P4); a positive value (config or env
    #: NM_MIND_MAX_INFLIGHT) always wins. A new send that cannot
    #: acquire a slot within ``inflight_acquire_timeout_s`` QUEUES
    #: with a record (doc 18 P4) — never shed, never marked failed
    #: for arriving during load, and the chat thread never blocks
    #: past the timeout.
    max_inflight: int = 0
    #: Seconds a new send waits for an in-flight slot before it
    #: joins the admission queue. Env: NM_MIND_INFLIGHT_TIMEOUT.
    inflight_acquire_timeout_s: float = 30.0
    #: Seconds a queued send may wait for a slot before its record
    #: reads overdue (0 = the mind's QUEUE_OVERDUE_DEFAULT_S).
    #: Overdue is surfaced on the record, never fatal.
    #: Env: NM_MIND_QUEUE_OVERDUE_S.
    queue_overdue_s: float = 0.0

@dataclass
class AudioSettings:
    enabled: bool = True
    model: str = ""
    tts_engine: str = "auto"
    tts_voice: str = ""
    stt_provider: str = "auto"
    stt_base_url: str = ""
    stt_model: str = ""
    stt_api_key: str = ""
    audio_dir: str = "audio"
    # live voice session (Prompt 10): silence that ends an utterance,
    # per-device data dir, raw-audio retention (off by default), and the
    # spoken-summary length cap. Env: NM_AUDIO_VOICE_SILENCE_MS etc.
    voice_silence_ms: int = 800
    voice_keep_audio: bool = False
    voice_speech_cap_secs: int = 60
    voice_data_dir: str = "voice_data"

@dataclass
class SchedulerSettings:
    """Canonical agent-scheduler knobs (runtime boot). Env overrides:
    NM_SCHEDULER_TICK_S / NM_SCHEDULER_MAX_CONCURRENT /
    NM_SCHEDULER_WALL_S win over these at boot; finer floors/caps are
    NM_SCHEDULER_* env on the Scheduler ctor (docs/SCHEDULER.md)."""
    enabled: bool = True
    #: Improvement-tick cadence in hours (formerly a dead knob, now
    #: wired in PartnerRuntime.start; autonomy.interval_hours drives
    #: the cognitive loop).
    interval_hours: float = 6.0
    tick_seconds: float = 60.0
    max_concurrent: int = 2
    wall_seconds: float = 300.0
    #: minimal (default, deny-closed named grant) | all (legacy full
    #: grant, explicit unsafe opt-in). Env NM_SCHEDULER_TOOL_GRANT_MODE
    #: wins. Was constructor-only — no config could reach it.
    tool_grant_mode: str = "minimal"

@dataclass
class NewsSettings:
    """News agent settings.

    Translation (docs 19+21, N1): the digest's translate-before-
    summarize posture.  ``translation_enabled`` defaults OFF — news is
    never silently translated; the owner turns it on (here, via env,
    or at runtime with ``/news target <code>``, whose stored pref wins
    over this seed).  ``translation_target`` empty means the
    translation organ's owner language.  Env:
    NM_NEWS_TRANSLATION_ENABLED, NM_NEWS_TRANSLATION_TARGET.
    """

    enabled: bool = True
    sources: list = field(default_factory=list)
    translation_enabled: bool = False
    translation_target: str = ""
    # Streaming delivery (owner order 2026-11-18 — the scheduled
    # digest is gone; stories arrive as they clear the interest bar):
    # the bound on one delivered list — a slot's catch-up and the
    # on-demand /news brief.  The live pushes are bounded separately
    # by the per-day push cap (PUSH_CAP_DEFAULT in agents/news.py).
    # Env: NM_NEWS_CATCHUP_MAX.
    catchup_max: int = 10

@dataclass
class NetSettings:
    enabled: bool = True
    proxy: str = ""
    probe_timeout: float = 10.0
    allowed_targets: str = ""
    default_ports: str = ""
    max_probe_ports: int = 100
    banner: bool = False

@dataclass
class ProxySettings:
    active: str = ""
    known: str = ""
    url: str = ""

@dataclass
class RuntimeSettings:
    """Profile sizing envelope + capability knobs (core.runtune).

    Every field here is an owner override slot for
    ``nomorals.core.runtune.build_tune`` — the one sizing answer
    every organ consumes.  Sentinels mean *auto*: ``0`` / ``0.0`` /
    ``""`` / ``None`` = derive from the environment profile + live
    signals (scheduling widths) or hold the capability invariant
    (context/model/autonomy/download ceilings).  Any other value is
    a deliberate owner pin and wins over auto-tuning, profile and
    live pressure alike — so defaults must stay at the sentinel, or
    auto-tuning silently dies for every deployment that never sets
    the knob.  Provenance: ``load_settings`` records each layer
    (``NM_RUNTIME_<KNOB>`` env, TOML ``[runtime]``, overrides) in
    ``Settings.provenance["runtime.<knob>"]``, and ``build_tune``
    notes state the winning source per knob.

    Capability invariants (fast never means design down): the
    capability fields are identical on every profile unless the
    owner pins them here; sizing fields adapt scheduling only.
    """
    enabled: bool = True
    profile: str = ""
    # 0 = auto: build_tune() derives threads from CPU/RAM. Any nonzero value
    # is treated as an explicit override and wins over auto-tuning, so the
    # default must stay 0 — a nonzero default would silently disable
    # auto-tuning for every deployment that never sets this knob.
    threads: int = 0
    # ── sizing envelope widths (0 = auto; runtune.SIZING_KNOBS) ──
    lane_workers: int = 0
    lane_interactive_reserve: int = 0
    group_actor_parallelism: int = 0
    command_fast_lane_width: int = 0
    scheduler_concurrency: int = 0
    browser_session_lanes: int = 0
    tool_batch_width: int = 0
    provider_gate_width: int = 0
    background_width: int = 0
    # envelope companion widths (0 = auto)
    download_width: int = 0
    mission_width: int = 0
    chat_width: int = 0
    aging_s: float = 0.0
    # command-lane department widths (agents.partner.command_lanes
    # already reads these; 0 = auto)
    command_fast_workers: int = 0
    command_brain_workers: int = 0
    command_owner_reserve: int = 0
    # ── runtime knobs build_tune resolves (0/""/None = auto) ──
    use_processes: bool | None = None
    vcpu_min: int = 0
    vcpu_target: int = 0
    vcpu_max: int = 0
    max_parallel_chats: int = 0
    max_concurrent_downloads: int = 0
    mission_max_concurrent: int = 0
    http_timeout: float = 0.0
    memory_pressure: str = ""
    # ── capability invariants (owner pin only; never profile-shed) ──
    context_budget_tokens: int = 0
    model_pref: str = ""
    mission_autonomy: float | None = None
    max_download_mb: float = 0.0
    max_upload_mb: float = 0.0

@dataclass
class DelegationSettings:
    """Async delegation manager (see agents/delegation_manager.py).

    ``worker_timeout_s`` bounds one worker attempt: a roster worker
    still running past it is reaped (run failed, contract failed,
    timeout reported to the origin chat) — a stuck worker can never
    hang a delegation forever. 0 or negative disables the timeout.
    Env: NM_DELEGATION_WORKER_TIMEOUT_S.

    ``max_workers`` bounds concurrent delegation workers (was a
    hardcoded pool of 2). 0 = unlimited (default: one thread per
    submitted run, no queueing cap). Env: NM_DELEGATION_MAX_WORKERS.
    """
    worker_timeout_s: float = 1800.0
    max_workers: int = 0


@dataclass
class TakeoverSettings:
    """Human-in-the-loop browser takeover (see browser/takeover.py).

    ``base_url`` is the PUBLIC prefix for takeover links — a tunnel URL
    or ``http://host:PORT``. Empty = fall back to the bind address
    (host-network-only). No hostnames/IPs/ports are hardcoded: every
    value here is operator-configured.
    ``no_public_base`` is the policy when no base URL is configured:
    "fail" (default) refuses to issue a loopback link that cannot open
    from the owner's phone; "warn" issues the host-network-only link
    and says so loudly. The warn option is the local-dev / same-LAN
    escape hatch — a takeover grant is useless without one of the two.
    Env: NM_TAKEOVER_ENABLED, NM_TAKEOVER_BASE_URL,
    NM_TAKEOVER_BIND_HOST, NM_TAKEOVER_PORT, NM_TAKEOVER_LINK_TTL_S,
    NM_TAKEOVER_WAIT_TIMEOUT_S, NM_TAKEOVER_POLL_S,
    NM_TAKEOVER_NO_PUBLIC_BASE.
    """
    enabled: bool = True
    base_url: str = ""
    bind_host: str = "127.0.0.1"
    port: int = 0
    link_ttl_s: int = 900
    wait_timeout_s: int = 900
    poll_s: float = 2.0
    no_public_base: str = "fail"


@dataclass
class HubSettings:
    """Remote device hub (mesh + sync over HTTP).

    ``url`` points a device at its hub, e.g. ``http://192.168.1.5:8861``
    (empty = no hub; mesh/sync stay local). ``token`` is the shared bearer
    secret the hub was started with. ``bind_host``/``port`` are the hub
    server's own listen address when THIS machine runs the hub
    (``nm mesh serve``); a non-loopback bind without a token is refused.
    Env: NM_HUB_URL, NM_HUB_TOKEN, NM_HUB_HOST, NM_HUB_PORT, NM_HUB_TIMEOUT.
    """
    url: str = ""
    token: str = ""
    bind_host: str = "127.0.0.1"
    port: int = 8861
    request_timeout: float = 15.0

@dataclass
class LocationSettings:
    """Where the owner is — weather places + locale.

    Consumed by ``agency.adapters.places_from_settings`` (which reads
    ``settings.location.places`` / ``home_place`` / ``work_place``).
    Env: NM_PLACES (comma-separated), NM_HOME_PLACE, NM_WORK_PLACE,
    NM_LOCALE. These keys were documented in ``.env.example`` and the
    EC2 env template for a long time but mapped to nothing — a user's
    setting was silently ignored and the weather places derivation
    always came up empty on a real Settings tree.
    """
    places: list = field(default_factory=list)
    home_place: str = ""
    work_place: str = ""
    locale: str = ""


@dataclass
class TranslateSettings:
    """The translation organ (llm/translate.py).

    ``owner_language`` is the language owner-addressed deliveries
    arrive in (default English); /translate lang <code> overrides it
    at runtime and the stored preference wins over this seed.
    ``local_model`` names the local NMT weights (a path or an HF repo
    id) for the ladder's local rung — empty = the default drop-in
    location.  ``providers`` adds Lingva-compatible instance base
    URLs (comma-separated) to the provider seed list — the seed list
    is a seed (open-sources law), never a closed set.
    Env: NM_TRANSLATE_OWNER_LANGUAGE, NM_TRANSLATE_MODEL,
    NM_TRANSLATE_PROVIDERS.
    """

    owner_language: str = "en"
    local_model: str = ""
    providers: str = ""


@dataclass
class WebSettings:
    """Devon's public web presence (social/site.py): her page,
    the per-group rules pages, and the two WordPress sites.

    ``base_url`` is the PUBLIC prefix of this machine's API —
    the address members' browsers can reach (a domain/tunnel in
    front of the API port).  The in-group rules card links to
    ``<base_url>/rules/<slug>`` only when this is set; empty =
    no link is published (the local pages still serve on the
    API itself).  ``bot_username`` fills the "add her" link on
    her page.

    The WordPress rung: two independent sites — ``wp_page_*``
    carries her own page, ``wp_rules_*`` carries the group
    rules — each authenticated with a WordPress application
    password.  A site whose three fields are not all set is
    simply not configured: publishing reports that honestly
    and the local bundle still serves.
    Env: NM_WEB_BASE_URL, NM_WEB_BOT_USERNAME,
    NM_WP_PAGE_URL, NM_WP_PAGE_USER, NM_WP_PAGE_PASSWORD,
    NM_WP_RULES_URL, NM_WP_RULES_USER, NM_WP_RULES_PASSWORD.
    """

    base_url: str = ""
    bot_username: str = ""
    wp_page_url: str = ""
    wp_page_user: str = ""
    wp_page_password: str = ""
    wp_rules_url: str = ""
    wp_rules_user: str = ""
    wp_rules_password: str = ""


@dataclass
class PluginsSettings:
    """The plugin system (nomorals/plugins/, docs/PLUGINS_SKILLS.md).

    ``live`` loads/enables plugins in the running system (off = the
    surfaces still list and inspect, nothing plugin-contributed
    executes). ``conflict`` is the policy when two plugins claim the
    same command kind or tool name: "refuse" (the later claimant is
    refused and named; the rest of that plugin still lives),
    "namespace" (register as ``<plugin>-<kind>``), "plugin_wins"
    (the later claimant displaces the incumbent). ``consent`` gates
    first activation: "manifest" (installing is the consent),
    "prompt" (pending request; activation refuses until approved),
    "deny_new" (refusal, no pending request recorded).
    Caps are user-configurable with 0 = unlimited (the house rule:
    no hard cap the owner cannot lift; defaults mirror the organs'): ``max_bytes`` (one plugin
    package), ``max_download_bytes`` (one marketplace download),
    ``fetch_bytes``/``fetch_calls`` (what a plugin may fetch per
    run), ``chat_calls`` (chat sends per plugin run).
    ``entry_timeout_s`` bounds one plugin entry/command call and
    ``test_timeout_s`` one plugin self-test; 0 disables the bound.
    Env: NM_PLUGINS_LIVE, NM_PLUGIN_CONFLICT, NM_PLUGIN_MAX_BYTES,
    NM_PLUGIN_MAX_DOWNLOAD_BYTES, NM_PLUGIN_ENTRY_TIMEOUT_S,
    NM_PLUGIN_FETCH_BYTES, NM_PLUGIN_FETCH_CALLS,
    NM_PLUGIN_CHAT_CALLS, NM_PLUGIN_TEST_TIMEOUT_S,
    NM_PLUGIN_CONSENT.
    """

    live: bool = True
    conflict: str = "refuse"
    max_bytes: int = 100 * 1024 * 1024
    max_download_bytes: int = 100 * 1024 * 1024
    entry_timeout_s: float = 60.0
    fetch_bytes: int = 10 * 1024 * 1024
    fetch_calls: int = 100
    chat_calls: int = 50
    test_timeout_s: float = 120.0
    consent: str = "manifest"


@dataclass
class SkillsSettings:
    """Executable skill packages (nomorals/skills/,
    docs/PLUGINS_SKILLS.md). The flat-file skillbook keeps its own
    behaviour; these knobs govern packages.

    ``allow_env`` lets a package read environment variables at run
    time via ``$env.VAR`` wiring (on by default for the owner's own
    skills on the owner's box; the service still refuses it for
    non-owner actors unless the env explicitly allows). ``max_retries`` bounds automatic
    re-runs of a failed package step. ``max_description`` caps a
    package description's length (0 = unlimited). ``bench_window``
    is how many recent bench/run outcomes the bench verdict reads.
    ``promote_after`` is the successful-run count that promotes a
    draft package (mirrors the skillbook's two-mission rule).
    ``route_limit`` caps how many packages routing offers for one
    task (0 = unlimited).
    Env: NM_SKILL_ALLOW_ENV, NM_SKILL_MAX_RETRIES,
    NM_SKILL_MAX_DESCRIPTION, NM_SKILL_BENCH_WINDOW,
    NM_SKILL_PROMOTE_AFTER, NM_SKILL_ROUTE_LIMIT.
    """

    allow_env: bool = True
    max_retries: int = 2
    max_description: int = 0
    bench_window: int = 20
    promote_after: int = 2
    route_limit: int = 5


@dataclass
class AgentsSettings:
    """Agent-cluster caps and per-role model routing.

    Every cap is user-configurable with 0 = unlimited, and unlimited
    is the default (owner rule: no hard caps; balance with stronger
    work, not player limits). Timeouts keep sane defaults; 0 waits
    forever. Env: NM_AGENTS_<FIELD> (generic section mapping), plus
    NM_SUBAGENT_MODELS / NM_SUBAGENT_TIERS for the routing maps.
    """

    # ── roster subagents (agents/subagents.py) ────────────────────
    #: Planner plan size bound (was MAX_PLAN_FILES = 12).
    #: 0 = unlimited (default). A PlanInput.max_files > 0 still
    #: bounds that one plan when set below this.
    subagent_max_plan_files: int = 0
    #: Files the tester role inspects per run (was Tester.MAX_FILES
    #: = 6). 0 = unlimited (default).
    subagent_tester_max_files: int = 0
    #: Chars of file/diff text fed to a subagent model call (was a
    #: hardcoded [:12000] truncation). 0 = no truncation (default).
    subagent_model_input_chars: int = 0
    #: Per-role model override map, "role=model,role=model"
    #: (roster roles: planner/implementer/reviewer/tester/
    #: refactorer/dep_hunter/api_designer; RoleSpec names work too).
    #: Empty = broker/task-kind routing decides. Env NM_SUBAGENT_MODELS.
    subagent_models: str = ""
    #: Per-role model-tier map, "role=tier,role=tier" (e.g.
    #: "reviewer=small,tester=small"). Unset roles use their
    #: RoleSpec tier default (reviewer/tester small). Env
    #: NM_SUBAGENT_TIERS.
    subagent_tiers: str = ""
    #: Project root roster subagents work in when a tool/delegation
    #: call does not name one. Empty = the settings workspace dir.
    subagent_project_root: str = ""
    #: Per-agent timeout in run_parallel / subagent_team, seconds
    #: (was hardcoded 60). 0 = unlimited.
    subagent_parallel_timeout_s: float = 60.0
    # ── swarms / fan-out / workflow ───────────────────────────────
    #: Investigation-swarm worker cap (was min(workers, 5)).
    #: 0 = unlimited (default); the run's requested worker count
    #: still decides how many legs actually spawn.
    swarm_max_workers: int = 0
    #: Build-swarm worker cap (was MAX_WORKERS = 5). 0 = unlimited.
    build_swarm_max_workers: int = 0
    #: Fan-out parallel role-agent cap (was DEFAULT_MAX_WORKERS =
    #: 5). 0 = unlimited (default: every angle runs at once).
    fanout_max_workers: int = 0
    #: Research-swarm worker cap (was min(6, ...)). 0 = unlimited;
    #: the profile-derived default count still applies when the
    #: caller does not request a count.
    research_swarm_max_workers: int = 0
    #: Workflow-script parallel() worker cap (was min(len, 8)).
    #: 0 = unlimited (default: one worker per item).
    workflow_parallel_max_workers: int = 0
    # ── orchestrator ──────────────────────────────────────────────
    #: Plan steps per orchestration (was max_steps = 12).
    #: 0 = unlimited (default).
    orchestrator_max_steps: int = 0
    # ── role model routing (agents/role_specs.py) ─────────────────
    #: Per-RoleSpec model override map, "role=model,..." — same
    #: shape as subagent_models, keyed by RoleSpec name
    #: (researcher/coder/critic/architect/tester/verifier/writer).
    role_models: str = ""
    #: Per-RoleSpec tier map, "role=tier,..." (critic/tester
    #: default to the small tier when unset).
    role_tiers: str = ""


@dataclass
class AgencySettings:
    """Agency shift allowances (agency/systems.py, expansion.py).

    Turn allowances are work caps: 0 = unlimited, and unlimited is
    the default (was 2x-systems per cycle, shared across core +
    expansion). The shift budget is a timeout: sane default kept,
    0 = unlimited. Env: NM_AGENCY_<FIELD>.
    """

    #: Core-system turns per shift cycle (agency/systems.py knob
    #: name). 0 = unlimited (default; was 2x-systems).
    agency_core_shift_turns: int = 0
    #: Expansion-system turns per shift cycle. 0 = unlimited.
    agency_expansion_shift_turns: int = 0
    #: Source-health thresholds: consecutive failures before a
    #: source stands down / is disabled, and sources verified per
    #: pass (0 = unlimited verify).
    sourcehealth_stand_down_after: int = 3
    sourcehealth_disable_after: int = 10
    sourcehealth_verify_limit: int = 10
    #: Shared turn allowance across core + expansion in one shift
    #: (the __agency_shift__ tool). 0 = unlimited (default).
    shift_turn_allowance: int = 0
    #: Wall budget for one shift cycle, seconds (was budget_s=600).
    #: 0 = unlimited.
    shift_budget_s: float = 600.0


@dataclass
class CognitionSettings:
    """Cognition inspection limits (agents/inspection.py).

    Display/inspection bounds, not work caps: defaults keep the
    shipped behaviour; 0 = unlimited. Env: NM_COGNITION_<FIELD>.
    """

    #: Decision-journal entries one inspection returns (was 25).
    inspection_decision_limit: int = 25
    #: Candidate-journal entries scanned per inspection (was 500).
    inspection_candidate_limit: int = 500
    #: Trajectory rows replayed per calibration pass (0 = all).
    calibration_replay_limit: int = 0


@dataclass
class Settings:
    """Root configuration object."""

    home: str = "~/.nomorals"
    profile: str = "workstation"
    debug: bool = False
    offline: bool = False
    config_file: str = ""

    log: LogSettings = field(default_factory=LogSettings)
    storage: StorageSettings = field(default_factory=StorageSettings)
    backup: BackupSettings = field(default_factory=BackupSettings)
    concurrency: ConcurrencySettings = field(default_factory=ConcurrencySettings)
    budget: BudgetSettings = field(default_factory=BudgetSettings)
    adaptive_budget: AdaptiveBudgetSettings = field(
        default_factory=AdaptiveBudgetSettings)
    llm: LLMSettings = field(default_factory=LLMSettings)
    embedding: EmbeddingSettings = field(default_factory=EmbeddingSettings)
    provisioning: ProvisioningSettings = field(default_factory=ProvisioningSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    training: TrainingSettings = field(default_factory=TrainingSettings)
    tools: ToolSettings = field(default_factory=ToolSettings)
    mcp: MCPSettings = field(default_factory=MCPSettings)
    a2a: A2ASettings = field(default_factory=A2ASettings)
    wolfram: WolframSettings = field(default_factory=WolframSettings)
    tmdb: TMDBSettings = field(default_factory=TMDBSettings)
    guardrails: GuardrailSettings = field(default_factory=GuardrailSettings)
    prompt_compiler: PromptCompilerSettings = field(
        default_factory=PromptCompilerSettings)
    social: SocialSettings = field(default_factory=SocialSettings)
    mission: MissionSettings = field(default_factory=MissionSettings)
    api: APISettings = field(default_factory=APISettings)
    partner: PartnerSettings = field(default_factory=PartnerSettings)
    chat: ChatSettings = field(default_factory=ChatSettings)
    arena: ArenaSettings = field(default_factory=ArenaSettings)
    reasoning_mode: str = "always"  # pre-flight permanently on (wave 85);
    # every hook is budget-capped, and "auto"|"off" still opt down/out
    reasoning_knowledge: str = "on"
    autonomy: AutonomySettings = field(default_factory=AutonomySettings)
    evolution: EvolutionSettings = field(default_factory=EvolutionSettings)
    vision: VisionSettings = field(default_factory=VisionSettings)
    router_intelligent: str = "on"

    def __post_init__(self):
        """Validate router_intelligent and reasoning_knowledge values."""
        if self.router_intelligent not in ("on", "off"):
            from nomorals.core.errors import ConfigError
            raise ConfigError(f"router_intelligent must be 'on' or 'off', got '{self.router_intelligent}'")
        if self.reasoning_knowledge not in ("on", "off"):
            from nomorals.core.errors import ConfigError
            raise ConfigError(f"reasoning_knowledge must be 'on' or 'off', got '{self.reasoning_knowledge}'")
    runtime: "RuntimeSettings" = field(default_factory=lambda: RuntimeSettings())
    net: "NetSettings" = field(default_factory=lambda: NetSettings())
    proxy: "ProxySettings" = field(default_factory=lambda: ProxySettings())
    news: "NewsSettings" = field(default_factory=lambda: NewsSettings())
    scheduler: "SchedulerSettings" = field(default_factory=lambda: SchedulerSettings())
    audio: "AudioSettings" = field(default_factory=lambda: AudioSettings())
    osint: "OsintSettings" = field(default_factory=lambda: OsintSettings())
    improvement: "ImprovementSettings" = field(default_factory=lambda: ImprovementSettings())
    trading: "TradingSettings" = field(default_factory=lambda: TradingSettings())
    datasci: "DataSciSettings" = field(default_factory=lambda: DataSciSettings())
    mind: "MindSettings" = field(default_factory=lambda: MindSettings())
    hub: "HubSettings" = field(default_factory=lambda: HubSettings())
    takeover: "TakeoverSettings" = field(
        default_factory=lambda: TakeoverSettings())
    delegation: DelegationSettings = field(
        default_factory=DelegationSettings)
    location: LocationSettings = field(
        default_factory=lambda: LocationSettings())
    translate: TranslateSettings = field(
        default_factory=lambda: TranslateSettings())
    web: "WebSettings" = field(default_factory=lambda: WebSettings())
    plugins: PluginsSettings = field(default_factory=PluginsSettings)
    skills: SkillsSettings = field(default_factory=SkillsSettings)
    agents: AgentsSettings = field(default_factory=AgentsSettings)
    agency: AgencySettings = field(default_factory=AgencySettings)
    cognition: CognitionSettings = field(
        default_factory=CognitionSettings)

    #: Per-key provenance history: dotted path -> [{"source", "value"}]
    #: in layer-apply order (last entry wins). Recorded by
    #: load_settings and by stored-override appliers; never serialised
    #: into to_dict/redacted_dict (it is metadata about config, and its
    #: values are already secret-masked at record time).
    provenance: dict[str, list[dict[str, Any]]] = field(
        default_factory=dict, repr=False, compare=False)

    # -- path helpers --------------------------------------------------------
    @property
    def home_path(self) -> Path:
        return Path(os.path.expanduser(self.home)).resolve()

    def resolve(self, relative: str) -> Path:
        """Resolve a config path against the data home."""
        p = Path(os.path.expanduser(relative))
        return p if p.is_absolute() else (self.home_path / p).resolve()

    @property
    def db_path(self) -> Path:
        return self.resolve(self.storage.path)

    @property
    def blob_dir(self) -> Path:
        return self.resolve(self.storage.blob_dir)

    @property
    def backup_dir(self) -> Path:
        return self.resolve(self.backup.dir)

    @property
    def log_path(self) -> Path:
        return self.resolve(self.log.file)

    @property
    def model_cache_dir(self) -> Path:
        return self.resolve(self.llm.cache_dir)

    @property
    def workspace_dir(self) -> Path:
        return self.resolve(self.tools.workspace)

    def ensure_dirs(self) -> list[Path]:
        """Create every directory the system expects to exist."""
        created: list[Path] = []
        for path in (
            self.home_path,
            self.db_path.parent,
            self.blob_dir,
            self.backup_dir,
            self.log_path.parent,
            self.model_cache_dir,
            self.workspace_dir,
            self.resolve(self.training.data_dir),
            self.resolve(self.training.output_dir),
            self.resolve(self.mission.checkpoint_dir),
        ):
            path.mkdir(parents=True, exist_ok=True)
            created.append(path)
        return created

    # -- serialisation -------------------------------------------------------
    def to_dict(self, *, redact: bool = True) -> dict[str, Any]:
        return _asdict(self, redact=redact)

    def replace(self, **changes: Any) -> Settings:
        return replace(self, **changes)

    def get(self, dotted: str, default: Any = None) -> Any:
        """Read a nested value by dotted path, e.g. ``llm.provider``."""
        node: Any = self
        for part in dotted.split("."):
            if not is_dataclass(node):
                return default
            if not hasattr(node, part):
                return default
            node = getattr(node, part)
        return node

    def set(self, dotted: str, value: Any) -> Settings:
        """Return a NEW Settings with ``dotted`` path set to ``value``.

        The value is coerced to the declared field type (strings from the
        outside world are parsed like env vars), then the whole tree is
        rebuilt and validated — a bad value raises :class:`ConfigError` and
        the original Settings is untouched. Unknown paths also raise.
        """
        data = _settings_to_dict(self)
        ftype = _find_field_type(Settings, dotted)
        if ftype is None:
            # let _build raise the canonical "unknown config key" error
            _apply_dotted(data, dotted, value)
            return _build(Settings, data)
        if isinstance(value, str):
            target = ftype if isinstance(ftype, type) else str
            try:
                value = _coerce(value, target)
            except (ValueError, TypeError) as exc:
                raise ConfigError(
                    f"invalid value for {dotted!r}: {value!r} ({exc})") from exc
            if value is _EMPTY:
                raise ConfigError(f"empty value for {dotted!r}: not set")
        _apply_dotted(data, dotted, value)
        new = _build(Settings, data)
        _heal_retired_urls(new)
        _validate(new)
        return new

    def with_overrides(self, **overrides: Any) -> Settings:
        """Return a NEW Settings with several dotted-path overrides applied.

        Keys are dotted paths (``llm.timeout=30``); values go through the
        same coerce-and-validate path as :meth:`set`. Applied in sorted key
        order so the result is deterministic.
        """
        result = self
        for dotted in sorted(overrides):
            result = result.set(dotted, overrides[dotted])
        return result


# ── Profiles ───────────────────────────────────────────────────────────────────

#: Presets layered over the defaults. Kept as plain dicts so they can be merged
#: with the same code path as TOML/env overrides.
PROFILES: dict[str, dict[str, Any]] = {
    "workstation": {
        "concurrency": {"threads": 16, "processes": 0, "use_processes": True},
        "memory": {"context_budget_tokens": 12000},
        "training": {"max_seq_len": 4096, "batch_size": 8},
    },
    "laptop": {
        "concurrency": {"threads": 8, "processes": 2, "use_processes": True},
        "memory": {"context_budget_tokens": 8000},
        "training": {"max_seq_len": 2048, "batch_size": 2},
    },
    "termux": {
        # fork() on Android is unreliable; stay on threads.
        "concurrency": {"threads": 4, "processes": 0, "use_processes": False},
        "memory": {"context_budget_tokens": 4000, "recall_limit": 8},
        "training": {"backend": "native", "max_seq_len": 1024, "batch_size": 1},
        "tools": {"max_concurrent_downloads": 1, "http_timeout": 45.0},
        "backup": {"keep": 5, "include_blobs": False},
    },
}


# ── Loading ────────────────────────────────────────────────────────────────────

_ENV_PREFIX = "NM_"

#: Map of env var -> dotted config path, for the non-obvious ones.
_ENV_MAP: dict[str, str] = {
    "NM_AGENTS_ALERT_POLICY_RELEASE_RECORDS_MAX": "direct:nomorals/agents/alert_policy.py",
    "NM_AGENTS_CHECKPOINTS_KEEP": "direct:nomorals/agents/checkpoints.py",
    "NM_AGENTS_CHECKPOINTS_MAX_UNTRACKED_BYTES": "direct:nomorals/agents/checkpoints.py",
    "NM_AGENTS_OSINT_GRAPH_MAX_ENTITIES": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_OSINT_GRAPH_MAX_EVENTS": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_OSINT_TELEGRAMDB_NEED_BYTES": "direct:nomorals/agents/osint_telegramdb.py",
    "NM_AGENTS_PUMPDESK_DEX_DISCOVERY_MAX_NEW": "direct:nomorals/agents/pumpdesk/firehose.py",
    "NM_AGENTS_PHONE_PRESENCE_LIMIT": "direct:nomorals/agents/phone_osint.py",
    "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILE_BYTES": "direct:nomorals/agents/reverse/android_graph.py",
    "NM_AGENTS_REVERSE_ENGINE_MAX_INSPECT_BYTES": "direct:nomorals/agents/reverse/engine.py",
    "NM_AGENTS_REVERSE_FIRMWARE_MAX_GZIP_PEEK": "direct:nomorals/agents/reverse/firmware.py",
    "NM_AGENTS_REVERSE_FIRMWARE_MAX_TEXT_SCAN_BYTES": "direct:nomorals/agents/reverse/firmware.py",
    "NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT": "direct:nomorals/agents/reverse/frida_driver.py",
    "NM_ARENA_RESEARCHER_MAX": "direct:nomorals/agents/arena_researcher/rank.py",
    "NM_ARENA_RESEARCHER_SOTA_ORGANS": "direct:nomorals/agents/arena_researcher/loop.py",
    "NM_ASYNC_GAMES_DIR": "direct:nomorals/games/tournaments_seasons.py",
    "NM_CHARACTERS_MAX_JOURNAL_ENTRIES": "direct:nomorals/characters/learn.py",
    "NM_CHAT_COALESCE": "direct:nomorals/workspace/spawn.py",
    "NM_CHAT_FARM_MAX_VCPUS": "direct:nomorals/workspace/spawn.py",
    "NM_CHAT_INTAKE_QUEUE_MAX": "direct:nomorals/workspace/spawn.py",
    "NM_CHAT_JOB_MAX_ELAPSED_S": "direct:nomorals/agents/partner/chat_jobs.py",
    "NM_CHAT_OVERTAKE": "direct:nomorals/workspace/spawn.py",
    "NM_CHAT_SENDER_LANES": "direct:nomorals/workspace/spawn.py",
    "NM_COMMUNITY_DIGEST_LIMIT": "direct:nomorals/community/digest.py",
    "NM_COMMUNITY_GROUP_REAL_ESTATE_BASE_CAP_DAYS": "direct:nomorals/community/group_real_estate.py",
    "NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MAX": "direct:nomorals/community/group_real_estate.py",
    "NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MIN": "direct:nomorals/community/group_real_estate.py",
    "NM_COMMUNITY_GROWTH_CLUSTER_LIMIT": "direct:nomorals/community/growth.py",
    "NM_COMMUNITY_PARTIES_STREAK_BONUS_CAP": "direct:nomorals/community/parties.py",
    "NM_CORE_HTTP_MAX_BODY_BYTES": "direct:nomorals/core/http.py",
    "NM_CORE_HTTP_MAX_DECOMPRESSED_BYTES": "direct:nomorals/core/http.py",
    "NM_CORE_INFERENCE_JOBS_MAX_ATTEMPTS": "direct:nomorals/core/inference_jobs.py",
    "NM_CORE_PROCESS_ISOLATION_MAX_PIPE_BYTES": "direct:nomorals/core/process_isolation.py",
    "NM_DAILY_QUIZ_DIR": "direct:nomorals/games/daily_quiz.py",
    "NM_DOCUMENTS_JSON_MAX_DEPTH": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_GROUP_DEPTH": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_ITEM_DEPTH": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_PACKAGE_BYTES": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_PART_BYTES": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_SHEET_CELLS": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_XML_DEPTH": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_MAX_XML_ELEMENTS": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_OCR_MAX_PAGES": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_READ_MAX_CHARS": "direct:nomorals/documents/limits.py",
    "NM_DOCUMENTS_XML_MAX_DEPTH": "direct:nomorals/documents/limits.py",
    "NM_FAILURE_STATUS_LIMIT": "direct:nomorals/core/failure_registry.py",
    "NM_FILM_LEAGUE_WEEKS": "direct:nomorals/games/leagues.py",
    "NM_FONT_PREVIEW_MAX_CONCURRENT": "direct:nomorals/media/typography/preview.py",
    "NM_FS_MAX_RANGE_LINES": "direct:nomorals/tools/filesystem.py",
    "NM_FS_MAX_SEARCH_MATCHES": "direct:nomorals/tools/filesystem.py",
    "NM_GAMES_ANALYSIS_FORM_LIMIT": "direct:nomorals/games/analysis.py",
    "NM_GAMES_ANALYSIS_PATTERN_LIMIT": "direct:nomorals/games/analysis.py",
    "NM_GAMES_ANALYSIS_SCAN_LIMIT": "direct:nomorals/games/analysis.py",
    "NM_GAMES_BOUNTY_BONUS": "direct:nomorals/games/tournaments_seasons.py",
    "NM_GAMES_CASE_BANK_SEEN_CAP": "direct:nomorals/games/games/case_bank/constants.py",
    "NM_GAMES_CLICKER_OFFLINE_HOURS": "direct:nomorals/games/games/arcade.py",
    "NM_GAMES_CLICKER_PRESTIGE_COST": "direct:nomorals/games/games/arcade.py",
    "NM_GAMES_FILM_MAX_MOMENTS": "direct:nomorals/games/film.py",
    "NM_GAMES_LASER_MAX_BULLETS": "direct:nomorals/games/laser/constants.py",
    "NM_GAMES_LASER_MAX_ENEMIES": "direct:nomorals/games/laser/constants.py",
    "NM_GAMES_MASTERY_DEFAULT_SCORE_CAP": "direct:nomorals/games/mastery.py",
    "NM_GAMES_MATCHMAKING_RD_CAP": "direct:nomorals/games/matchmaking.py",
    "NM_GAMES_RELAY_ACCEPT_FAIL_LIMIT": "direct:nomorals/games/relay.py",
    "NM_GAMES_REPLAY_MAX_EVENTS": "direct:nomorals/games/replay.py",
    "NM_GAMES_UNO_POINTS_TARGET": "direct:nomorals/games/games/cards.py",
    "NM_GAME_JAMS_DIR": "direct:nomorals/games/game_jam.py",
    "NM_GHOSTS_DIR": "direct:nomorals/games/ghosts.py",
    "NM_HOME": "home",
    "NM_INVENTED_DIR": "direct:nomorals/games/invent.py",
    "NM_LEAGUES_DIR": "direct:nomorals/games/leagues.py",
    "NM_LLM_GUARDRAILS_MAX_OUTPUT_CHARS": "direct:nomorals/llm/guardrails.py",
    "NM_LLM_GUARDRAILS_MAX_RECENT": "direct:nomorals/llm/guardrails.py",
    "NM_MAPS_COORDS_MAX_ZOOM": "direct:nomorals/maps/coords.py",
    "NM_MAPS_GAZETTEER_MAX_ZOOM": "direct:nomorals/maps/gazetteer.py",
    "NM_MAPS_GEOJSON_MAX_FEATURES": "direct:nomorals/maps/geojson.py",
    "NM_MAPS_GEOJSON_MAX_POSITIONS": "direct:nomorals/maps/geojson.py",
    "NM_MAPS_OVERLAYS_MAX_OVERLAY_FEATURES": "direct:nomorals/maps/overlays.py",
    "NM_MAPS_OVERLAYS_MAX_OVERLAY_POINTS": "direct:nomorals/maps/overlays.py",
    "NM_MAPS_RENDER_MAX_OUTPUT_PX": "direct:nomorals/maps/render.py",
    "NM_MAPS_RENDER_MAX_RENDER_TILES": "direct:nomorals/maps/render.py",
    "NM_MAPS_ROUTING_MAX_CORRIDOR_TILES": "direct:nomorals/maps/routing.py",
    "NM_MAPS_ROUTING_SNAP_MAX_M": "direct:nomorals/maps/routing.py",
    "NM_MATH_LEAGUE_BANK_SIZE": "direct:nomorals/games/leagues.py",
    "NM_MATH_LEAGUE_SET_SIZE": "direct:nomorals/games/leagues.py",
    "NM_MEDIA_CONTENTOPS_BEATS_MAX_BPM": "direct:nomorals/media/contentops/beats.py",
    "NM_MEDIA_CONTENTOPS_PUBLISH_X_MAX_TWEET_VIDEO_SECONDS": "direct:nomorals/media/contentops/publish/x.py",
    "NM_MEDIA_DIRECTED_RENDER_CRITIQUE_MAX_CRITIQUES": "direct:nomorals/media/directed/render_critique.py",
    "NM_MEDIA_DJ_ENGINE_TASTE_W_MAX": "direct:nomorals/media/dj_engine.py",
    "NM_MEDIA_DOWNLOAD_FAILURES_MAX_ENTRIES": "direct:nomorals/media/download_failures.py",
    "NM_MEDIA_DOWNLOAD_PLATFORM_CAP_BYTES": "direct:nomorals/media/download_service.py",
    "NM_MEDIA_EFFECTS_COMPOSITION_HTML_MAX_BYTES": "direct:nomorals/media/effects/composition.py",
    "NM_MEDIA_FILM_SOURCES_MAX_CHANGES": "direct:nomorals/media/film_sources.py",
    "NM_MEDIA_G2P_LEARNED_MAX_DECODE_STEPS": "direct:nomorals/media/g2p_learned/model.py",
    "NM_MEDIA_PICKLIST_LIMIT": "direct:nomorals/media/picklist.py",
    "NM_MEDIA_SOURCE_REGISTRY_MAX_CANDIDATES": "direct:nomorals/media/source_registry.py",
    "NM_MEDIA_SOURCE_REGISTRY_MAX_SHED": "direct:nomorals/media/source_registry.py",
    "NM_MEMORY_EPHEMERAL_NOTES_BURN_LOG_MAX": "direct:nomorals/memory/ephemeral_notes.py",
    "NM_MEMORY_EPHEMERAL_NOTES_MAX_NOTE_CHARS": "direct:nomorals/memory/ephemeral_notes.py",
    "NM_MEMORY_MANAGER_CORE_BLOCK_LIMIT": "direct:nomorals/memory/manager.py",
    "NM_MEMORY_PROACTIVE_LIMIT": "direct:nomorals/memory/proactive.py",
    "NM_MUSIC_RADIO_SEARCH_LIMIT": "direct:nomorals/music/radio.py",
    "NM_MUSIC_RECENT_LIMIT": "direct:nomorals/music/ambiguous.py",
    # Dynamic readers the AST scan cannot see (wave 44 suite):
    # per-capability f-string key, env-prefix settings, and the
    # env:NAME credential reference shape.
    "NM_BACKENDS_VIDEO_GEN_MODE": "direct:nomorals/core/endpoint_backends.py",
    "NM_MASTODON_TOKEN": "direct:nomorals/social/__init__.py",
    "NM_MUSIC_DOWNLOAD_DIR": "direct:nomorals/music/settings.py",
    "NM_MUSIC_SUNO_API_BASE": "direct:nomorals/music/maker.py",
    "NM_MUSIC_SUNO_API_KEY": "direct:nomorals/music/maker.py",
    "NM_PROPERTY_AUDIT_MAX": "direct:nomorals/property/department.py",
    "NM_PROFILE": "profile",
    "NM_DEBUG": "debug",
    "NM_DISK_RESILIENCE": "direct:nomorals/core/disk_resilience.py",
    "NM_DISK_PROFILE": "direct:nomorals/core/disk_resilience.py",
    "NM_UPDATE_DISK_FORCE": "direct:nomorals/os/update.py",
    "NM_OFFLINE": "offline",
    "NM_LOG_LEVEL": "log.level",
    "NM_LOG_FILE": "log.file",
    "NM_DB_PATH": "storage.path",
    "NM_DB_WAL": "storage.wal",
    "NM_DB_BACKEND": "storage.backend",
    "NM_MONGO_URI": "storage.mongo_uri",
    "NM_MONGO_DB": "storage.mongo_db",
    "NM_PROMPT_MAX_CHARS": "direct:nomorals/llm/prompt_compiler.py",
    "NM_PROMPT_MAX_COUNTER_EXAMPLES": "direct:nomorals/llm/prompt_compiler.py",
    "NM_PROMPT_MAX_DEMOS": "direct:nomorals/llm/prompt_compiler.py",
    "NM_PROMPT_MAX_EXAMPLE_CHARS": "direct:nomorals/llm/prompt_compiler.py",
    "NM_QUESTS_DIR": "direct:nomorals/games/gamemaster.py",
    "NM_SEASONS_DIR": "direct:nomorals/games/tournaments_seasons.py",
    "NM_SHADOW_PARITY_INTERVAL_SECONDS": "storage.shadow_parity_interval_seconds",
    "NM_MONGO_SHADOW": "storage.mongo_shadow",
    "NM_BACKUP_DIR": "backup.dir",
    "NM_BACKUP_KEEP": "backup.keep",
    "NM_BACKUP_GIT_REPO": "backup.git_repo",
    "NM_BACKUP_GIT_BRANCH": "backup.git_branch",
    "NM_BACKUP_GIT_AUTHOR": "backup.git_author",
    "NM_BACKUP_INTERVAL_SECONDS": "backup.interval_seconds",
    "NM_BACKUP_COMPRESS": "backup.compress",
    "NM_BACKUP_INCLUDE_BLOBS": "backup.include_blobs",
    "NM_BACKUP_COORDINATOR_CRON": "backup.coordinator_cron",
    "NM_BACKUP_COORDINATOR_DRILL_CRON": "backup.coordinator_drill_cron",
    "NM_BACKUP_COORDINATOR_KEEP_LAST": "backup.coordinator_keep_last",
    "NM_BACKUP_COORDINATOR_KEEP_DAILY": "backup.coordinator_keep_daily",
    "NM_BACKUP_COORDINATOR_KEEP_MONTHLY": "backup.coordinator_keep_monthly",
    "NM_SHOWS_MAX_CATCHUP_EPISODES": "direct:nomorals/shows/scheduling.py",
    "NM_SHOWS_MAX_INTERVAL_SECONDS": "direct:nomorals/shows/scheduling.py",
    "NM_SHOWS_MAX_PULSE_SEGMENTS": "direct:nomorals/shows/scheduling.py",
    "NM_SHOWS_MAX_RESEARCH_SEGMENTS": "direct:nomorals/shows/scheduling.py",
    "NM_SHOWS_MAX_SEGMENT_CHARS": "direct:nomorals/shows/scheduling.py",
    "NM_SOCIAL_CHANNELTEXTS_DEFAULT_LIMIT": "direct:nomorals/social/chat/channeltexts.py",
    "NM_SOCIAL_CHAT_CONTROL_PREV_PLACEHOLDER_MAX_CHARS": "direct:nomorals/social/chat/control.py",
    "NM_SOCIAL_CHAT_EXPRESSION_WEAVE_MAX_CUSTOM_EMOJI": "direct:nomorals/social/chat/expression.py",
    "NM_SOCIAL_CHAT_LIVE_EDIT_MAX_CONSECUTIVE_FAILURES": "direct:nomorals/social/chat/live_edit.py",
    "NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_FRAMES": "direct:nomorals/social/chat/media_convert.py",
    "NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_TOTAL_MS": "direct:nomorals/social/chat/media_convert.py",
    "NM_SOCIAL_CHAT_PROGRESS_THROTTLE_MAX_CHUNKS": "direct:nomorals/social/chat/progress_throttle.py",
    "NM_SOCIAL_CHAT_WEBNAV_REC_MAX_LONG_S": "direct:nomorals/social/chat/webnav.py",
    "NM_SOCIAL_CHAT_WEBNAV_REC_MAX_S": "direct:nomorals/social/chat/webnav.py",
    "NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_LONG_S": "direct:nomorals/social/chat/webshot.py",
    "NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_S": "direct:nomorals/social/chat/webshot.py",
    "NM_SOCIAL_CHAT_WEB_MAX_BODY_BYTES": "direct:nomorals/social/chat/web.py",
    "NM_SOCIAL_CHAT_WHATSAPP_MAX_GROUPS_PER_POST": "direct:nomorals/social/chat/whatsapp_communities.py",
    "NM_SOCIAL_ENGAGEMENT_DEFAULT_LIMIT": "direct:nomorals/social/engagement.py",
    "NM_SOCIAL_METRICS_DEFAULT_LIMIT": "direct:nomorals/social/metrics.py",
    "NM_SOCIAL_WA_PROVISIONER_MAX_ATTEMPTS": "direct:nomorals/social/wa_provisioner.py",
    "NM_SPECIALIST_MAX_FEATURES": "direct:nomorals/llm/specialists.py",
    "NM_STORAGE_FTS": "storage.fts",
    "NM_BLOB_DIR": "storage.blob_dir",
    "NM_STORAGE_HOUSEKEEPING_INTERVAL_SECONDS": "storage.housekeeping_interval_seconds",
    "NM_STORAGE_HOUSEKEEPING_KV_EXPIRED": "storage.housekeeping_kv_expired",
    "NM_STORAGE_HOUSEKEEPING_DOCSTORE_EXPIRED": "storage.housekeeping_docstore_expired",
    "NM_STORAGE_HOUSEKEEPING_QUEUE_FINISHED": "storage.housekeeping_queue_finished",
    "NM_STORAGE_HOUSEKEEPING_QUEUE_RETENTION_SECONDS": "storage.housekeeping_queue_retention_seconds",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TRASH": "storage.housekeeping_blob_trash",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TRASH_RETENTION_SECONDS": "storage.housekeeping_blob_trash_retention_seconds",
    "NM_STORAGE_HOUSEKEEPING_BLOB_ORPHANS": "storage.housekeeping_blob_orphans",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TMP": "storage.housekeeping_blob_tmp",
    "NM_STORAGE_HOUSEKEEPING_BLOB_TMP_OLDER_THAN_SECONDS": "storage.housekeeping_blob_tmp_older_than_seconds",
    "NM_STORAGE_HOUSEKEEPING_FTS": "storage.housekeeping_fts",
    "NM_STORAGE_HOUSEKEEPING_ANALYTICS_EXPORTS": "storage.housekeeping_analytics_exports",
    "NM_STORAGE_HOUSEKEEPING_ANALYTICS_EXPORTS_RETENTION_SECONDS": "storage.housekeeping_analytics_exports_retention_seconds",
    "NM_STORAGE_HOUSEKEEPING_DB_OPTIMIZE": "storage.housekeeping_db_optimize",
    "NM_THREADS": "concurrency.threads",
    "NM_TOURNAMENT_PREDICTIONS_DIR": "direct:nomorals/games/tournament_predictions.py",
    "NM_TOURNAMENTS_DIR": "direct:nomorals/games/tournaments.py",
    "NM_PROCESSES": "concurrency.processes",
    "NM_MAX_SUBAGENTS": "concurrency.max_subagents",
    "NM_BUDGET_WALL_SECONDS": "budget.wall_seconds",
    "NM_BUDGET_TOKENS": "budget.tokens",
    "NM_BUDGET_CHILDREN": "budget.children",
    "NM_ADAPTIVE_BUDGET_TOKENS": "adaptive_budget.daily_token_budget",
    "NM_ADAPTIVE_BUDGET_COST_USD": "adaptive_budget.daily_cost_usd",
    "NM_ADAPTIVE_BUDGET_DOWNGRADE_AT": "adaptive_budget.downgrade_threshold",
    "NM_ADAPTIVE_BUDGET_TRUNCATE_AT": "adaptive_budget.truncate_threshold",
    "NM_ADAPTIVE_BUDGET_DEFER_AT": "adaptive_budget.defer_threshold",
    "NM_ADAPTIVE_BUDGET_MIN_CONTEXT_TOKENS": "adaptive_budget.min_context_tokens",
    "NM_LLM_PROVIDER": "llm.provider",
    "NM_LLM_FALLBACK_CHAIN": "llm.fallback_chain",
    "NM_LLM_AUTO_INCLUDE_KEYED": "llm.auto_include_keyed",
    "NM_GROQ_API_KEY": "llm.groq_api_key",
    "NM_GROQ_MODEL": "llm.groq_model",
    "NM_GROQ_MODELS": "llm.groq_models",
    "NM_GROQ_BASE_URL": "llm.groq_base_url",
    "NM_OPENROUTER_API_KEY": "llm.openrouter_api_key",
    "NM_OPENROUTER_MODEL": "llm.openrouter_model",
    "NM_OPENROUTER_MODELS": "llm.openrouter_models",
    "NM_OPENROUTER_BASE_URL": "llm.openrouter_base_url",
    "NM_TOOLS_CONTEXT_PACK_ASSERT_MAX_CHARS": "direct:nomorals/tools/context_pack.py",
    "NM_TOOLS_CONTEXT_PACK_NEIGHBOR_DEF_MAX_CHARS": "direct:nomorals/tools/context_pack.py",
    "NM_TOOLS_CONTEXT_PACK_SIG_LINE_MAX_CHARS": "direct:nomorals/tools/context_pack.py",
    "NM_TOOLS_FILESYSTEM_MAX_READ_BYTES": "direct:nomorals/tools/filesystem.py",
    "NM_TOOLS_FILESYSTEM_MAX_WRITE_BYTES": "direct:nomorals/tools/filesystem.py",
    "NM_TOOLS_GIFTCARD_MAX_SCANLINE": "direct:nomorals/tools/giftcard.py",
    "NM_TOOLS_MUSIC_MAX_SEND_BACKS": "direct:nomorals/tools/music.py",
    "NM_TOOLS_TRADING_ERROR_BUDGET": "direct:nomorals/tools/trading.py",
    "NM_TOOLS_VOICE_LIVE_MAX_HISTORY_TURNS": "direct:nomorals/tools/voice_live.py",
    "NM_VENICE_API_KEY": "llm.venice_api_key",
    "NM_VENICE_MODEL": "llm.venice_model",
    "NM_VENICE_MODELS": "llm.venice_models",
    "NM_VENICE_BASE_URL": "llm.venice_base_url",
    "NM_ANTHROPIC_API_KEY": "llm.anthropic_api_key",
    "NM_ANTHROPIC_MODEL": "llm.anthropic_model",
    "NM_DEEPSEEK_API_KEY": "llm.deepseek_api_key",
    "NM_DEEPSEEK_MODEL": "llm.deepseek_model",
    "NM_GEMINI_API_KEY": "llm.gemini_api_key",
    "NM_GEMINI_MODEL": "llm.gemini_model",
    "NM_OLLAMA_BASE_URL": "llm.ollama_base_url",
    "NM_OLLAMA_MODEL": "llm.ollama_model",
    "NM_HOUSE_BINDING": "provisioning.house_binding",
    "NM_PROVISION_PROFILE_GATE": "provisioning.profile_gate",
    "NM_PROVISION_VERIFY_DEPTH": "provisioning.verify_depth",
    "NM_PROVISION_CONCURRENCY": "provisioning.concurrency",
    "NM_PROVISION_TIMEOUT_S": "provisioning.timeout_s",
    "NM_PROVISION_PURGE_MODE": "provisioning.purge_mode",
    "NM_PROVISION_AUTO": "provisioning.auto_provision",
    "NM_PROVISION_ACE_WEIGHTS": "provisioning.ace_weights",
    "NM_PROVISION_HEALTH_INTERVAL_HOURS": "provisioning.health_interval_hours",
    "NM_PROVISION_PINS": "provisioning.pins",
    "NM_PROVISION_FLOORS": "provisioning.floors",
    "NM_LLM_ACTIVE_MODEL": "llm.active_model",
    "NM_DAILY_BUDGET_USD": "llm.daily_budget_usd",
    "NM_LLM_BUDGET_MODE": "llm.budget_mode",
    "NM_LLM_TIMEOUT": "llm.timeout",
    "NM_LLM_CACHE_DIR": "llm.cache_dir",
    "NM_LLM_SYSTEM_PROMPT": "llm.system_prompt",
    "NM_LLM_LOCAL_MODEL": "llm.local_model",
    "NM_LLM_LOCAL_AUTO_START": "llm.local_auto_start",
    "NM_LLM_LOCAL_HOST": "llm.local_host",
    "NM_LLM_LOCAL_PORT": "llm.local_port",
    "NM_LLM_LOCAL_DRAFT_MODEL": "llm.local_draft_model",
    "NM_LLM_LOCAL_DRAFT_MAX": "llm.local_draft_max",
    "NM_LLM_LOCAL_DRAFT_MIN": "llm.local_draft_min",
    "NM_LLM_LOCAL_DRAFT_P_MIN": "llm.local_draft_p_min",
    "NM_LLM_VERIFY_AT_STARTUP": "llm.verify_at_startup",
    "NM_LLAMA_CPP_URL": "llm.llama_cpp_url",
    # Legacy alias: the setup wizard wrote this key for GGUF installs
    # for a long time while nothing read it — those installs sat on
    # the mock. It names the same thing NM_LLM_LOCAL_MODEL names.
    "NM_LLAMA_CPP_MODEL": "llm.local_model",
    # Audio STT/TTS: documented in the env template as "Config key read by
    # Devon code" but previously unmapped, so a user's .env setting
    # (e.g. NM_VOICE_STT_PROVIDER=api) was silently ignored.
    "NM_AUDIO_STT_API_KEY": "audio.stt_api_key",
    "NM_AUDIO_STT_BASE_URL": "audio.stt_base_url",
    "NM_AUDIO_TTS_VOICE": "audio.tts_voice",
    "NM_AUDIO_VOICE_SILENCE_MS": "audio.voice_silence_ms",
    "NM_VOICE_STT_MODEL": "audio.stt_model",
    "NM_VOICE_STT_PROVIDER": "audio.stt_provider",
    "NM_VOICE_TTS_ENGINE": "audio.tts_engine",
    # Documented alias for the TTS engine (env template + the Windows
    # installer's sample .env): previously unmapped, so an owner's
    # NM_VOICE_TTS_PROVIDER=api was silently ignored.
    "NM_VOICE_TTS_PROVIDER": "audio.tts_engine",
    # Trading: documented in the env template (NM_TRADING_ENABLED /
    # NM_TRADING_ALLOW_LIVE / NM_TRADING_MODE) and cited in the trading
    # tool's own refusal messages, but previously unmapped — the env
    # values were silently ignored (the master switch did nothing and
    # ALLOW_LIVE never reached live_enabled).
    "NM_TRADING_ENABLED": "trading.enabled",
    "NM_TRADING_MAX_DRAWDOWN_PCT": "trading.max_drawdown_pct",
    "NM_TRADING_ALLOW_LIVE": "trading.live_enabled",
    "NM_TRADING_MODE": "trading.mode",
    "NM_TRADING_MODE_SOURCE": "trading.mode_source",
     # Focus 5 — the pipeline execution stage (agents/trade_pipeline):
     # the master switch (default on in paper/demo), the
     # autonomous-live opt-in (default off; a separate opt-in from
     # the live unlock), the per-tick cap on new positions (unset =
     # unlimited, 0 = the stage opens nothing that tick), and the
     # daily autonomous-open budget (0 = unlimited).
     "NM_TRADING_PIPELINE_EXECUTE": "trading.pipeline_execute",
     "NM_TRADING_PIPELINE_AUTONOMOUS_LIVE":
         "trading.pipeline_autonomous_live",
     "NM_TRADING_PIPELINE_MAX_NEW_PER_TICK":
         "trading.pipeline_max_new_per_tick",
     "NM_TRADING_PIPELINE_DAILY_AUTONOMOUS_BUDGET":
         "trading.pipeline_daily_autonomous_budget",
    # Data-science workspace limits (0 = unlimited, the default):
    # NM_DATASCI_QUERY_ROWS bounds bare query/sql/aggregate rows
    # returned to a surface; NM_DATASCI_TOP_N bounds chart /
    # value-count categories.
    "NM_DATASCI_QUERY_ROWS": "datasci.query_rows",
    "NM_DATASCI_TOP_N": "datasci.top_n",
    # Chat preview rows (a render preview, not a data cap).
    "NM_DATASCI_CHAT_ROWS": "datasci.chat_rows",
    "HF_TOKEN": "llm.hf_token",
    "NM_HF_TOKEN": "llm.hf_token",
    "NM_HF_BASE_URL": "llm.hf_base_url",
    "NM_HF_ENDPOINT_URL": "llm.hf_endpoint_url",
    "NM_HF_MODEL": "llm.hf_model",
    "NM_OPENAI_BASE_URL": "llm.openai_base_url",
    "NM_OPENAI_API_KEY": "llm.openai_api_key",
    "NM_OPENAI_MODEL": "llm.openai_model",
    "NM_EMBED_PROVIDER": "embedding.provider",
    "NM_EMBED_MODEL": "embedding.model",
    "NM_MEMORY_TWO_TIER": "memory.two_tier_enabled",
    "NM_MEMORY_WEIGHT_MODE": "memory.weight_mode",
    "NM_MEMORY_WEIGHT_FLOOR": "memory.weight_floor",
    "NM_MEMORY_WEIGHT_CEILING": "memory.weight_ceiling",
    "NM_MEMORY_WEIGHT_MAX_STEP": "memory.weight_max_step",
    "NM_MEMORY_WEIGHT_AUDIT_MODE": "memory.weight_audit_mode",
    "NM_MEMORY_TRUST_MODE": "memory.trust_mode",
    "NM_MEMORY_TRUST_EXPLICIT_MODE": "memory.trust_explicit_mode",
    "NM_MEMORY_TOMBSTONE_MODE": "memory.tombstone_mode",
    "NM_MEMORY_TOMBSTONE_RETENTION_DAYS": "memory.tombstone_retention_days",
    "NM_MEMORY_CONSOLIDATE_FORGET_MODE": "memory.consolidate_forget_mode",
    "NM_MEMORY_CORRECTION_MODE": "memory.correction_mode",
    "NM_MEMORY_REHEARSAL_MODE": "memory.rehearsal_mode",
    "NM_MEMORY_MAINTENANCE_INTERVAL": "memory.maintenance_interval_seconds",
    "NM_MEMORY_MAINTENANCE_CURATION_MODE": "memory.maintenance_curation_mode",
    "NM_MEMORY_CONSOLIDATION_TASK_KIND": "memory.consolidation_task_kind",
    "NM_MEMORY_CONSOLIDATION_MODEL_TIER": "memory.consolidation_model_tier",
    "NM_MEMORY_TOTAL_RECALL_ENABLED": "memory.total_recall_enabled",
    "NM_MEMORY_TOTAL_RECALL_INGEST_MODE": "memory.total_recall_ingest_mode",
    "NM_MEMORY_TOTAL_RECALL_CROSS_CHAT_MODE": "memory.total_recall_cross_chat_mode",
    "NM_MEMORY_TOTAL_RECALL_PROVENANCE_MODE": "memory.total_recall_provenance_mode",
    "NM_MEMORY_TOTAL_RECALL_RETENTION_DAYS": "memory.total_recall_retention_days",
    "NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT": "memory.total_recall_context_limit",
    "NM_API_HOST": "api.host",
    "NM_API_BIND_MODE": "api.bind_mode",
    "NM_API_PORT": "api.port",
    "NM_API_TOKEN": "api.token",
    "NM_API_CORS_ORIGINS": "api.cors_origins",
    "NM_API_PUBLIC_BASE_URL": "api.public_base_url",
    "NM_NEWS_TRANSLATION_ENABLED": "news.translation_enabled",
    "NM_NEWS_TRANSLATION_TARGET": "news.translation_target",
    "NM_NEWS_CATCHUP_MAX": "news.catchup_max",
    "NM_TRANSLATE_OWNER_LANGUAGE": "translate.owner_language",
    "NM_TRANSLATE_MODEL": "translate.local_model",
    "NM_TRANSLATE_PROVIDERS": "translate.providers",
    "NM_WEB_BASE_URL": "web.base_url",
    "NM_WEB_BOT_USERNAME": "web.bot_username",
    "NM_WP_PAGE_URL": "web.wp_page_url",
    "NM_WP_PAGE_USER": "web.wp_page_user",
    "NM_WP_PAGE_PASSWORD": "web.wp_page_password",
    "NM_WP_RULES_URL": "web.wp_rules_url",
    "NM_WP_RULES_USER": "web.wp_rules_user",
    "NM_WP_RULES_PASSWORD": "web.wp_rules_password",
    "NM_HUB_URL": "hub.url",
    "NM_HUB_TOKEN": "hub.token",
    "NM_HUB_HOST": "hub.bind_host",
    "NM_HUB_PORT": "hub.port",
    "NM_HUB_TIMEOUT": "hub.request_timeout",
    "NM_TAKEOVER_ENABLED": "takeover.enabled",
    "NM_TAKEOVER_BASE_URL": "takeover.base_url",
    "NM_TAKEOVER_BIND_HOST": "takeover.bind_host",
    "NM_TAKEOVER_PORT": "takeover.port",
    "NM_TAKEOVER_LINK_TTL_S": "takeover.link_ttl_s",
    "NM_TAKEOVER_WAIT_TIMEOUT_S": "takeover.wait_timeout_s",
    "NM_TAKEOVER_POLL_S": "takeover.poll_s",
    "NM_TAKEOVER_NO_PUBLIC_BASE": "takeover.no_public_base",
    "NM_DELEGATION_WORKER_TIMEOUT_S": "delegation.worker_timeout_s",
    "NM_PLUGINS_LIVE": "plugins.live",
    "NM_PLUGIN_CONFLICT": "plugins.conflict",
    "NM_PLUGIN_MAX_BYTES": "plugins.max_bytes",
    "NM_PLUGIN_MAX_DOWNLOAD_BYTES": "plugins.max_download_bytes",
    "NM_PLUGIN_ENTRY_TIMEOUT_S": "plugins.entry_timeout_s",
    "NM_PLUGIN_FETCH_BYTES": "plugins.fetch_bytes",
    "NM_PLUGIN_FETCH_CALLS": "plugins.fetch_calls",
    "NM_PLUGIN_CHAT_CALLS": "plugins.chat_calls",
    "NM_PLUGIN_TEST_TIMEOUT_S": "plugins.test_timeout_s",
    "NM_PLUGIN_CONSENT": "plugins.consent",
    "NM_SKILL_ALLOW_ENV": "skills.allow_env",
    "NM_SKILL_MAX_RETRIES": "skills.max_retries",
    "NM_SKILL_MAX_DESCRIPTION": "skills.max_description",
    "NM_SKILL_BENCH_WINDOW": "skills.bench_window",
    "NM_SKILL_PROMOTE_AFTER": "skills.promote_after",
    "NM_SKILL_ROUTE_LIMIT": "skills.route_limit",
    "NM_SKILL_BUNDLE_FILES": "direct:nomorals/skills/filebook.py",
    "NM_SKILL_MAX_LICENSE": "direct:nomorals/skills/manifest.py",
    "NM_SKILL_MAX_OWNER": "direct:nomorals/skills/manifest.py",
    "NM_SKILL_MAX_TAGS": "direct:nomorals/skills/manifest.py",
    "NM_DELEGATION_MAX_WORKERS": "delegation.max_workers",
    # Agents/cognition round: grant mode, per-role model routing.
    # (The remaining agents/agency/cognition/partner tool-loop knobs
    # resolve through the generic NM_<SECTION>_<FIELD> search.)
    "NM_TOOLS_REGISTRY_DEFAULT_GRANT": "tools.registry_default_grant",
    "NM_SUBAGENT_MODELS": "agents.subagent_models",
    "NM_SUBAGENT_TIERS": "agents.subagent_tiers",
    "NM_ROLE_MODELS": "agents.role_models",
    "NM_ROLE_TIERS": "agents.role_tiers",
    "NM_CHAT_MEDIA_IN_GROUPS": "chat.media_in_groups",
    "NM_CHAT_MEDIA_MAX_MB": "chat.media_max_mb",
    "NM_CHAT_TELEGRAM_ENABLED": "chat.telegram_enabled",
    "NM_CHAT_TELEGRAM_SESSION": "chat.telegram_session",
    "NM_CHAT_TELEGRAM_API_ID": "chat.telegram_api_id",
    "NM_CHAT_TELEGRAM_API_HASH": "chat.telegram_api_hash",
    "NM_CHAT_TELEGRAM_CHATS": "chat.telegram_chats",
    "NM_CHAT_TELEGRAM_BOT_ENABLED": "chat.telegram_bot_enabled",
    "NM_CHAT_TELEGRAM_BOT_TOKEN": "chat.telegram_bot_token",
    "NM_CHAT_TELEGRAM_BOT_CHATS": "chat.telegram_bot_chats",
    "NM_CHAT_TELEGRAM_BOT_PARTNER_CONTEXT": "chat.telegram_bot_partner_context",
    "NM_CHAT_TELEGRAM_PERSONAL_BOT_ENABLED": "chat.telegram_personal_bot_enabled",
    "NM_CHAT_TELEGRAM_PERSONAL_BOT_TOKEN": "chat.telegram_personal_bot_token",
    "NM_CHAT_TELEGRAM_PERSONAL_BOT_CHATS": "chat.telegram_personal_bot_chats",
    "NM_CHAT_TELEGRAM_PERSONAL_BOT_PARTNER_CONTEXT": "chat.telegram_personal_bot_partner_context",
    "NM_CHAT_TELEGRAM_BOT_FIRST": "chat.telegram_bot_first",
    "NM_CHAT_TELEGRAM_USERBOT_FALLBACK": "chat.telegram_userbot_fallback",
    "NM_CHAT_TELEGRAM_BOT_DOWN_PROBES": "chat.telegram_bot_down_probes",
    "NM_CHAT_TELEGRAM_BOT_DOWN_PROBE_INTERVAL_S": "chat.telegram_bot_down_probe_interval_s",
    "NM_CHAT_DISCORD_ENABLED": "chat.discord_enabled",
    "NM_CHAT_DISCORD_TOKEN": "chat.discord_token",
    "NM_CHAT_DISCORD_CHANNELS": "chat.discord_channels",
    "NM_CHAT_WEBHOOK_ENABLED": "chat.webhook_enabled",
    "NM_CHAT_WEBHOOK_HOST": "chat.webhook_host",
    "NM_CHAT_WEBHOOK_PORT": "chat.webhook_port",
    "NM_CHAT_WEBHOOK_TOKEN": "chat.webhook_token",
    "NM_CHAT_WEBHOOK_SIGNING_SECRET": "chat.webhook_signing_secret",
    "NM_CHAT_WEBHOOK_REPLY_URL": "chat.webhook_reply_url",
    "NM_CHAT_WEB_CONSOLE_ENABLED": "chat.web_console_enabled",
    "NM_CHAT_WEB_CONSOLE_HOST": "chat.web_console_host",
    "NM_CHAT_WEB_CONSOLE_PORT": "chat.web_console_port",
    "NM_CHAT_WEB_CONSOLE_TOKEN": "chat.web_console_token",
    "NM_CHAT_SMS_ENABLED": "chat.sms_enabled",
    "NM_CHAT_SMS_FROM_NUMBER": "chat.sms_from_number",
    "NM_CHAT_SMS_HOST": "chat.sms_host",
    "NM_CHAT_SMS_PORT": "chat.sms_port",
    "NM_CHAT_SMS_AUTH_TOKEN": "chat.sms_auth_token",
    "NM_CHAT_SMS_PUBLIC_URL": "chat.sms_public_url",
    "NM_CHAT_WHATSAPP_OUTBOX_DIR": "chat.whatsapp_outbox_dir",
    "NM_SCHEDULER_ENABLED": "scheduler.enabled",
    "NM_SCHEDULER_TOOL_GRANT_MODE": "scheduler.tool_grant_mode",
    # Slice 21: the seven registered NM_SCHEDULER_* caps/floors. The
    # read sites are agents/scheduler.py (canonical engine) and
    # scheduler/scheduler.py (unified scheduler, same keys); the map
    # names the canonical engine.
    "NM_SCHEDULER_MIN_INTERVAL_S": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_RESULT_LIMIT": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_MIN_TICK_S": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_MIN_WALL_S": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_RETRY_DELAY_FLOOR_S": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_MAX_INTERVAL_S": "direct:nomorals/agents/scheduler.py",
    "NM_SCHEDULER_RUN_HISTORY_LIMIT": "direct:nomorals/agents/scheduler.py",
    "NM_ARENA_ENABLED": "arena.enabled",
    "NM_ARENA_BUILD": "arena.build",
    "NM_ARENA_INTERVAL_HOURS": "arena.interval_hours",
    "NM_ARENA_RESEARCHER_DEDUPE_DAYS": "direct:nomorals/agents/arena_researcher/loop.py",
    "NM_ARENA_RESEARCH_PAGES": "arena.research_pages",
    "NM_ARENA_SURVEY_BUDGET_S": "direct:nomorals/agents/arena_researcher/loop.py",
    "NM_ARENA_TICK_BUDGET_S": "direct:nomorals/agents/arena_researcher/loop.py",
    "NM_ARENA_ANTI_REPEAT_WINDOW": "arena.anti_repeat_window",
    "NM_PARTNER_PLATFORMS": "partner.platforms",
    "NM_PARTNER_OWNER_CHATS": "partner.owner_chats",
    "NM_PARTNER_OWNER_KEY": "partner.owner_key",
    "NM_PARTNER_PERSONALITY": "partner.personality",
    "NM_PARTNER_PROACTIVE": "partner.proactive",
    "NM_PARTNER_PROACTIVE_ENABLED": "partner.proactive_enabled",
    "NM_PARTNER_PROACTIVE_BRIEFING": "partner.proactive_briefing",
    "NM_PARTNER_PROACTIVE_WATCHERS": "partner.proactive_watchers",
    "NM_PARTNER_QUIET_START": "partner.quiet_start",
    "NM_PARTNER_QUIET_END": "partner.quiet_end",
    "NM_PARTNER_LEXICON_VOICE": "partner.lexicon_voice",
    "NM_PARTNER_LEXICON_SEED": "partner.lexicon_seed",
    "NM_MIND_MAX_INFLIGHT": "mind.max_inflight",
    "NM_MIND_INFLIGHT_TIMEOUT": "mind.inflight_acquire_timeout_s",
    "NM_MIND_QUEUE_OVERDUE_S": "mind.queue_overdue_s",
    "NM_NET_ENABLED": "net.enabled",
    "NM_NET_PROXY": "net.proxy",
    "NM_NET_PROBE_TIMEOUT": "net.probe_timeout",
    "NM_NET_ALLOWED_TARGETS": "net.allowed_targets",
    "NM_NET_DEFAULT_PORTS": "net.default_ports",
    "NM_NET_MAX_PROBE_PORTS": "net.max_probe_ports",
    "NM_NET_BANNER": "net.banner",
    "NM_PROXY_ACTIVE": "proxy.active",
    "NM_PROXY_KNOWN": "proxy.known",
    "NM_PROXY_URL": "proxy.url",
    "NM_OSINT_ENABLED": "osint.enabled",
    "NM_OSINT_HIBP_KEY": "osint.hibp_key",
    "NM_OSINT_ABUSEIPDB_KEY": "osint.abuseipdb_key",
    "NM_OSINT_SHODAN_KEY": "osint.shodan_key",
    "NM_OSINT_REQUEST_TIMEOUT": "osint.request_timeout",
    "NM_OSINT_CRTSH_DAYS": "osint.crtsh_days",
    # Location: documented in .env.example + the EC2 template, consumed
    # via settings.location by the weather places derivation.
    "NM_PLACES": "location.places",
    "NM_HOME_PLACE": "location.home_place",
    "NM_WORK_PLACE": "location.work_place",
    "NM_LOCALE": "location.locale",
    # Direct-read keys: no Settings field — the named module reads the
    # variable itself at runtime. load_settings skips "direct:" entries;
    # they exist so the doctor's config audit can account for the key
    # instead of reporting it as ignored.
    "NM_CAPTCHA_SOLVER": "direct:nomorals/tools/captcha.py",
    "NM_BROWSER_CONCURRENCY_GLOBAL": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_CONCURRENCY_PER_DOMAIN": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_MAX_SESSIONS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_MAX_TABS_PER_SESSION": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DOWNLOADS_KEPT": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_HISTORY_PER_TAB": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SNAPSHOT_MAX_ASSETS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SNAPSHOT_MAX_ASSET_BYTES": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SNAPSHOT_MAX_TOTAL_BYTES": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SNAPSHOT_RETENTION_DAYS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_NAVIGATOR_MAX_NODES": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DOM_SCROLL_ROUNDS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_NAVIGATOR_MAX_CHARS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_FAILURES_KEPT": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DAEMON_BUFFERED_EVENTS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DAEMON_MAX_FRAME_BYTES": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_CLICK_GRID_ROUNDS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SLIDER_DRAGS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_MAX_TASK_STEPS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_RECIPE_MAX_WAIT_S": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_AGENT_MAX_STEPS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_GATE_ROUNDS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DECIDER_MAX_ELEMENTS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_DECIDER_MAX_HISTORY": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_LIVEVIEW_MAX_SHOTS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_RING_CONSOLE": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_RING_NETWORK": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_RING_DIALOGS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_SNAPSHOT_MAX_CHARS": "direct:nomorals/browser/limits.py",
    "NM_BROWSER_PROXY_STALE_AFTER_S": "direct:nomorals/browser/limits.py",
    "NM_AGENTS_DEFAULT_COST_USD": "direct:nomorals/agents/limits.py",
    "NM_AGENTS_DEFAULT_WALL_S": "direct:nomorals/agents/limits.py",
    "NM_AGENTS_DEFAULT_TOKENS": "direct:nomorals/agents/limits.py",
    "NM_AGENTS_DEFAULT_CHILDREN": "direct:nomorals/agents/limits.py",
    "NM_AGENTS_ALERT_POLICY_LINE_REASON_MAX": "direct:nomorals/agents/alert_policy.py",
    "NM_AGENTS_ALERT_PROSE_LINE_LIMIT": "direct:nomorals/agents/alert_templates.py",
    "NM_AGENTS_JOB_REPORT_LIST_LIMIT": "direct:nomorals/agents/job_reports.py",
    "NM_AGENTS_JOB_REPORT_PROSE_LINE_LIMIT": "direct:nomorals/agents/job_reports.py",
    "NM_AGENTS_JOB_REPORT_CHAT_FAILURE_LINE_MAX": "direct:nomorals/agents/job_reports.py",
    "NM_AGENTS_BRIEFING_MAX_PER_SOURCE": "direct:nomorals/agents/morning_briefing.py",
    "NM_AGENTS_BRIEFING_MAX_WORDS": "direct:nomorals/agents/morning_briefing.py",
    "NM_AGENTS_COGNITION_THINKING_TEXT_CAP": "direct:nomorals/agents/cognition.py",
    "NM_AGENTS_CODING_STEP_LINE_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_STEP_GIST_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_STEP_REASON_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_STEP_TEST_ID_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_RUN_LINE_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_STEP_ACCOUNT_FULL_LIMIT": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_CODING_DEEP_FILE_CAP": "direct:nomorals/agents/coding.py",
    "NM_AGENTS_TOOL_LOOP_OBSERVATION_LIMIT": "direct:nomorals/agents/partner/tool_loop.py",
    "NM_AGENTS_TOOL_LOOP_REMAINDER_LIMIT": "direct:nomorals/agents/partner/tool_loop.py",
    "NM_AGENTS_LOOKUP_MESSAGE_DIG_LIMIT": "direct:nomorals/agents/lookup_deepdig.py",
    "NM_AGENTS_LOOKUP_SWEEP_LIMIT": "direct:nomorals/agents/lookup_deepdig.py",
    "NM_AGENTS_LOOKUP_LOCAL_DETAIL_LIMIT": "direct:nomorals/agents/lookup_deepdig.py",
    "NM_AGENTS_LEXICON_MAX_TERM_LEN": "direct:nomorals/agents/research_lexicon.py",
    "NM_AGENTS_TEACHINGS_SERVED_ITEMS_LIMIT": "direct:nomorals/agents/teachings.py",
    "NM_AGENTS_TEACHINGS_PASSAGE_LIMIT": "direct:nomorals/agents/teachings.py",
    "NM_AGENTS_TOPIC_LEDGER_CAP": "direct:nomorals/agents/topic_engine.py",
    "NM_AGENTS_OUTCOME_MAX_EVIDENCE_PER_RUN": "direct:nomorals/agents/outcome_steward.py",
    "NM_AGENTS_NEWS_TIER_BACKLOG_MAX": "direct:nomorals/agents/news.py",
    "NM_AGENTS_OPPORTUNITY_SHORTLIST_MAX": "direct:nomorals/agents/opportunity_hunt.py",
    "NM_AGENTS_OPPORTUNITY_MAX_PAYOUT_DOCS": "direct:nomorals/agents/opportunity_hunt.py",
    "NM_AGENTS_OPPORTUNITY_MAX_RUNS_KEPT": "direct:nomorals/agents/opportunity_hunt.py",
    "NM_AGENTS_APKFORGE_CLASS_NAMES_CAP": "direct:nomorals/agents/apkforge/dissect.py",
    "NM_AGENTS_ARENA_RESEARCHER_MAX_RUNS": "direct:nomorals/agents/arena_researcher/store.py",
    "NM_AGENTS_BUTTON_PICKS_MAX_CHATS": "direct:nomorals/agents/partner/button_picks.py",
    "NM_AGENTS_BUTTON_PICKS_MAX_PICKS": "direct:nomorals/agents/partner/button_picks.py",
    "NM_AGENTS_COMMAND_CLAIMS_MAX_KEYS": "direct:nomorals/agents/partner/command_claims.py",
    "NM_AGENTS_OWNER_REPLIES_MAX_CHATS": "direct:nomorals/agents/partner/owner_replies.py",
    "NM_AGENTS_OWNER_REPLIES_MAX_TARGETS": "direct:nomorals/agents/partner/owner_replies.py",
    "NM_AGENTS_REPLY_CLAIMS_MAX_KEYS": "direct:nomorals/agents/partner/reply_claims.py",
    "NM_AGENTS_RUNTIME_ENV_LIST_CAP": "direct:nomorals/agents/partner/runtime_env.py",
    "NM_AGENTS_RUNTIME_EXPRESSION_ADMIN_CAPTION_MAX": "direct:nomorals/agents/partner/runtime_expression.py",
    "NM_AGENTS_RUNTIME_FONTS_LIST_CAP": "direct:nomorals/agents/partner/runtime_fonts.py",
    "NM_AGENTS_RUNTIME_MAKERS_BIBLE_VERSE_CAP": "direct:nomorals/agents/partner/runtime_makers.py",
    "NM_AGENTS_PUMPDESK_BOARD_DEFAULT_LIMIT": "direct:nomorals/agents/pumpdesk/board.py",
    "NM_AGENTS_PUMPDESK_BOARD_MAX_LIMIT": "direct:nomorals/agents/pumpdesk/board.py",
    "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILES": "direct:nomorals/agents/reverse/android_graph.py",
    "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_SAMPLE": "direct:nomorals/agents/reverse/android_graph.py",
    "NM_AGENTS_REVERSE_EVIDENCE_RAW_CAP": "direct:nomorals/agents/reverse/evidence.py",
    "NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_BYTES": "direct:nomorals/agents/reverse/firmware.py",
    "NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_FILES": "direct:nomorals/agents/reverse/firmware.py",
    "NM_AGENTS_REVERSE_FIRMWARE_MAX_INVENTORY_LISTED": "direct:nomorals/agents/reverse/firmware.py",
    "NM_AGENTS_SKILL_DISTILLATION_MAX_DRAFT_CHARS": "direct:nomorals/agents/skill_distillation.py",
    "NM_AGENTS_SKILL_EVOLUTION_MAX_DIFF_LINES": "direct:nomorals/agents/skill_evolution.py",
    "NM_AGENTS_SKILL_PROVING_MAX_TEST_CHARS": "direct:nomorals/agents/skill_proving.py",
    "NM_AGENTS_WATCHER_DEFAULT_HISTORY_LIMIT": "direct:nomorals/agents/watcher.py",
    "NM_AGENTS_WATCHERS_HISTORY_CAP": "direct:nomorals/agents/watchers.py",
    "NM_SOCIAL_CHATOPS_TAG_CAP": "direct:nomorals/social/chat/chatops.py",
    "NM_SOCIAL_GROUP_BOARDS_LIMIT": "direct:nomorals/social/chat/group_boards.py",
    "NM_SOCIAL_GROUP_HEALTH_SILENT_LIST_CAP": "direct:nomorals/social/chat/group_health.py",
    "NM_SOCIAL_GROUP_HEALTH_TOPIC_READ_LIMIT": "direct:nomorals/social/chat/group_health.py",
    "NM_SOCIAL_GROUP_TAG_MAX": "direct:nomorals/social/chat/group_p5.py",
    "NM_SOCIAL_DIGEST_READ_LIMIT": "direct:nomorals/social/chat/whatsapp_digest.py",
    "NM_SOCIAL_RELAY_MAX_TARGETS_PER_RUN": "direct:nomorals/social/cross_relay.py",
    "NM_SOCIAL_MASS_ACTIONS_MAX_ACCOUNTS_PER_RUN": "direct:nomorals/social/mass_actions.py",
    # Slice 25: social (32) + tools (13) hardcoded constants.
    "NM_SOCIAL_BSKY_GRAPHEME_LIMIT": "direct:nomorals/social/adapters/bluesky.py",
    "NM_SOCIAL_BSKY_BYTE_LIMIT": "direct:nomorals/social/adapters/bluesky.py",
    "NM_SOCIAL_BSKY_MAX_THREAD_POSTS": "direct:nomorals/social/adapters/bluesky.py",
    "NM_SOCIAL_BSKY_MAX_IMAGES": "direct:nomorals/social/adapters/bluesky.py",
    "NM_SOCIAL_MASTODON_MAX_ATTACHMENTS": "direct:nomorals/social/adapters/mastodon.py",
    "NM_SOCIAL_BAILEYS_BURST_MAX": "direct:nomorals/social/chat/baileys_guard.py",
    "NM_SOCIAL_BRANDMARK_WIDTH_MAX_PX": "direct:nomorals/social/chat/brandmark.py",
    "NM_SOCIAL_BRANDMARK_MAX_HEIGHT_FRACTION": "direct:nomorals/social/chat/brandmark.py",
    "NM_SOCIAL_BRANDMARK_MAX_HEIGHT_WIDTH_FRACTION": "direct:nomorals/social/chat/brandmark.py",
    "NM_SOCIAL_BUTTON_LIST_PAGE_MAX": "direct:nomorals/social/chat/button_pagination.py",
    "NM_SOCIAL_BUTTON_NATIVE_PAGE_MAX": "direct:nomorals/social/chat/button_pagination.py",
    "NM_SOCIAL_CHANNELTEXTS_MAX_PULL": "direct:nomorals/social/chat/channeltexts.py",
    "NM_SOCIAL_CONTROL_MAX_STACK_DEPTH": "direct:nomorals/social/chat/control.py",
    "NM_SOCIAL_CONTROL_MENU_SESSION_PAGE_MAX": "direct:nomorals/social/chat/control.py",
    "NM_SOCIAL_CREATION_MAX_ATTEMPTS": "direct:nomorals/social/chat/creation.py",
    "NM_SOCIAL_EXPRESSION_AUTO_COLLECT_ROOM_CAP": "direct:nomorals/social/chat/expression.py",
    "NM_SOCIAL_GROUP_BACKUP_MAX_KEEP": "direct:nomorals/social/chat/group_backup.py",
    "NM_SOCIAL_GROUP_ROSTER_MAX_PROBE_LEDGER": "direct:nomorals/social/chat/group_roster_diff.py",
    "NM_SOCIAL_GROUP_SURFACE_IDENTITY_HISTORY_CAP": "direct:nomorals/social/chat/group_surface.py",
    "NM_SOCIAL_LIVING_CARDS_PENDING_CAP": "direct:nomorals/social/chat/living_cards.py",
    "NM_SOCIAL_MOCK_SCREENS_MAX_DATA_TEXT": "direct:nomorals/social/chat/mock_screens/authoring.py",
    "NM_SOCIAL_MOCK_SCREENS_MAX_BULK_DATA": "direct:nomorals/social/chat/mock_screens/demo_data.py",
    "NM_SOCIAL_MOCK_SCREENS_MAX_BULK_SCREEN_ROWS": "direct:nomorals/social/chat/mock_screens/demo_data.py",
    "NM_SOCIAL_PROGRESS_MAX_TRACE_STEPS": "direct:nomorals/social/chat/progress.py",
    "NM_SOCIAL_STICKER_PACKS_MAX_PACK_ITEMS": "direct:nomorals/social/chat/sticker_packs.py",
    "NM_SOCIAL_WEBSHOT_FETCH_CAP": "direct:nomorals/social/chat/webshot.py",
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_ACTIONS": "direct:nomorals/social/chat/content_buttons.py",
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_MENTIONED": "direct:nomorals/social/chat/content_buttons.py",
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_VERBS": "direct:nomorals/social/chat/content_buttons.py",
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_RELATED": "direct:nomorals/social/chat/content_buttons.py",
    "NM_SOCIAL_GROUP_SCAMLINK_CACHE_MAX_ENTRIES": "direct:nomorals/social/chat/group_scamlink.py",
    "NM_SOCIAL_WHATSAPP_OUTBOX_MAX_ENTRIES": "direct:nomorals/social/chat/whatsapp.py",
    "NM_TOOLS_A2A_CHAT_TEXT_CAP": "direct:nomorals/tools/a2a_client.py",
    "NM_TOOLS_CONTEXT_PACK_TEST_FILES_MAX": "direct:nomorals/tools/context_pack.py",
    "NM_TOOLS_DATABASE_MAX_LIMIT": "direct:nomorals/tools/database.py",
    "NM_TOOLS_DATABASE_ROW_LIMIT_DEFAULT": "direct:nomorals/tools/database.py",
    "NM_TOOLS_GIT_DIFF_CAP": "direct:nomorals/tools/git.py",
    "NM_TOOLS_IMPORT_GRAPH_CACHE_LIMIT": "direct:nomorals/tools/import_graph.py",
    "NM_TOOLS_IMPORT_GRAPH_MAX_PARSE_BYTES": "direct:nomorals/tools/import_graph.py",
    "NM_TOOLS_LANDABILITY_SILENT_FAILURE_CAP": "direct:nomorals/tools/landability.py",
    "NM_TOOLS_REPO_INDEX_MAX_TREE_DEPTH": "direct:nomorals/tools/repo_index.py",
    "NM_TOOLS_REPO_INDEX_MAX_TREE_WIDTH": "direct:nomorals/tools/repo_index.py",
    "NM_TOOLS_SANDBOX_MAX_OUTPUT": "direct:nomorals/tools/sandbox_code.py",
    "NM_TOOLS_SECRET_SCAN_MAX_FILE_BYTES": "direct:nomorals/tools/secret_scan.py",
    "NM_TOOLS_TRACE_VIEW_DEFAULT_LIST_LIMIT": "direct:nomorals/tools/trace_view.py",
    "NM_TOOLS_DELIVER_MAX_TOPIC_CHARS": "direct:nomorals/tools/deliver_report.py",
    "NM_TOOLS_DELIVER_MAX_TITLE_CHARS": "direct:nomorals/tools/deliver_report.py",
    "NM_TOOLS_DELIVER_MAX_SECTION_TITLE_CHARS": "direct:nomorals/tools/deliver_report.py",
    "NM_TOOLS_DELIVER_MAX_SECTION_BODY_CHARS": "direct:nomorals/tools/deliver_report.py",
    "NM_CONNECTOR_MAX_PAGES": "direct:nomorals/connectors/limits.py",
    "NM_AUDD_MAX_FILE_BYTES": "direct:nomorals/connectors/limits.py",
    "NM_AUDD_MIN_FILE_BYTES": "direct:nomorals/connectors/limits.py",
    "NM_LEONARDO_MAX_DIMENSION": "direct:nomorals/connectors/limits.py",
    "NM_LEONARDO_MIN_DIMENSION": "direct:nomorals/connectors/limits.py",
    "NM_YOUTUBE_MULTIPART_MAX_MB": "direct:nomorals/connectors/limits.py",
    "NM_YOUTUBE_UPLOAD_CHUNK_MB": "direct:nomorals/connectors/limits.py",
    "NM_AWS_MULTIPART_THRESHOLD_MB": "direct:nomorals/connectors/limits.py",
    "NM_AWS_MULTIPART_PART_MB": "direct:nomorals/connectors/limits.py",
    "NM_DROPBOX_SESSION_THRESHOLD_MB": "direct:nomorals/connectors/limits.py",
    "NM_DROPBOX_SESSION_CHUNK_MB": "direct:nomorals/connectors/limits.py",
    "NM_MQTT_BACKOFF_CAP_S": "direct:nomorals/connectors/limits.py",
    "NM_SLACK_MAX_MESSAGE_CHARS": "direct:nomorals/connectors/limits.py",
    "NM_TWILIO_MAX_SMS_CHARS": "direct:nomorals/connectors/limits.py",
    "NM_X_MAX_TWEET_CHARS": "direct:nomorals/connectors/limits.py",
    "NM_WEBHOOKS_REPLAY_WINDOW_S": "direct:nomorals/connectors/limits.py",
    "NM_TAKEOVER_NODE_BIN": "direct:nomorals/browser/takeover.py",
    "OCTO_LOCAL_PORT": "direct:nomorals/browser/engines.py",
    "OCTO_API_BASE": "direct:nomorals/browser/engines.py",
    "OCTO_API_TOKEN": "direct:nomorals/browser/engines.py",
    "MULTILOGIN_LAUNCHER_URL": "direct:nomorals/browser/engines.py",
    "MULTILOGIN_API_TOKEN": "direct:nomorals/browser/engines.py",
    "MULTILOGIN_FOLDER_ID": "direct:nomorals/browser/engines.py",
    "ADSPOWER_LOCAL_BASE": "direct:nomorals/browser/engines.py",
    "ADSPOWER_API_KEY": "direct:nomorals/browser/engines.py",
    "DOLPHIN_LOCAL_BASE": "direct:nomorals/browser/engines.py",
    "DOLPHIN_API_TOKEN": "direct:nomorals/browser/engines.py",
    "KAMELEO_LOCAL_BASE": "direct:nomorals/browser/engines.py",
    "GOLOGIN_API_TOKEN": "direct:nomorals/browser/engines.py",
    "CAPTCHA_API_KEY": "direct:nomorals/browser/slider_solver.py",
    "PLAYWRIGHT_BROWSERS_PATH": "direct:nomorals/browser/provision.py",
    "NOMORALS_BROWSER_PACING": "direct:nomorals/browser/pacing.py",
    "NM_HEALTH_MAX_PINGS_PER_DAY": "direct:nomorals/health/limits.py",
    "NM_HEALTH_FORM_MAX_FRAMES": "direct:nomorals/health/limits.py",
    "NM_HEALTH_MAX_FREEZES": "direct:nomorals/health/limits.py",
    "NM_HEALTH_FAILURE_LEDGER_MAX": "direct:nomorals/health/limits.py",
    "NM_HEALTH_SQUAD_MAX": "direct:nomorals/health/limits.py",
    "NM_HEALTH_SQUAD_MIN": "direct:nomorals/health/limits.py",
    "NM_HEALTH_MEAL_MAX_QUESTIONS": "direct:nomorals/health/limits.py",
    "NM_HEALTH_FORM_VISION": "direct:nomorals/health/limits.py",
    "NM_HEALTH_DB": "direct:nomorals/health/limits.py",
    "NM_HEALTH_DRIFT_MIN_DAYS": "direct:nomorals/health/limits.py",
    "NM_HEALTH_PATTERNS_MIN_EVIDENCE": "direct:nomorals/health/limits.py",
    "NM_HOUSEHOLD_MAX_LIST": "direct:nomorals/household/service.py",
    "NM_HOUSEHOLD_MAX_AUDIT": "direct:nomorals/household/service.py",
    "NM_HOUSEHOLD_ROOT": "direct:nomorals/household/service.py",
    "NM_FAMILY_MAX_LIST": "direct:nomorals/cmdline/commands/family.py",
    "NM_FAMILY_MAX_AUDIT": "direct:nomorals/cmdline/commands/family.py",
    "NM_FAMILY_ROOT": "direct:nomorals/cmdline/commands/family.py",
    "NM_IDENTITY_MAX_RESULTS": "direct:nomorals/identity/service.py",
    "NM_IDENTITY_REMINDER_ENABLED": "direct:nomorals/identity/service.py",
    "NM_IDENTITY_REMINDER_LEAD_DAYS": "direct:nomorals/identity/service.py",
    "NM_IDENTITY_REMINDER_REPEAT_DAYS": "direct:nomorals/identity/service.py",
    "NM_IDENTITY_REMINDER_SPEC": "direct:nomorals/identity/service.py",
    "NM_LIFE_MAX_RESULTS": "direct:nomorals/life/service.py",
    "NM_LIFE_DEFAULT_KIND": "direct:nomorals/life/service.py",
    "NM_LIFE_DEFAULT_SOURCE": "direct:nomorals/life/service.py",
    "NM_PEOPLE_MAX_RESULTS": "direct:nomorals/people/service.py",
    "NM_PEOPLE_MAX_NOTES": "direct:nomorals/people/service.py",
    "NM_PEOPLE_RECONNECT_DAYS": "direct:nomorals/people/service.py",
    "NM_PEOPLE_RECONNECT_MIN_CLOSENESS": "direct:nomorals/people/service.py",
    "NM_PREFS_APPROVE_WEIGHT": "direct:nomorals/preferences/config.py",
    "NM_PREFS_DISAPPROVE_WEIGHT": "direct:nomorals/preferences/config.py",
    "NM_PREFS_FILTER_THRESHOLD": "direct:nomorals/preferences/config.py",
    "NM_PREFS_RANK_LIMIT": "direct:nomorals/preferences/config.py",
    "NM_PREFS_READER_MAX_ADJ": "direct:nomorals/preferences/config.py",
    "NM_PREFS_READER_MODE": "direct:nomorals/preferences/config.py",
    "NM_PREFS_READER_WEIGHT": "direct:nomorals/preferences/config.py",
    "NM_PREFS_SIGNALS_LIMIT": "direct:nomorals/preferences/config.py",
    "NM_PREFS_STORE": "direct:nomorals/preferences/config.py",
    "NM_LEGAL_MAX_RESEARCH_VARIANTS": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_MAX_FAILURES": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_MAX_DOC_CHARS": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_PORTFOLIO_ALERT_DAYS": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_PORTFOLIO_JOB": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_REGWATCH_JOB": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_PORTFOLIO_SPEC": "direct:nomorals/legal/limits.py",
    "NM_LEGAL_REGWATCH_SPEC": "direct:nomorals/legal/limits.py",
    # Census #14 finance/commerce/property/marketing knobs.
    "NM_COMMERCE_CART_EXPIRE_GRACE_DAYS": "direct:nomorals/commerce/cart_recovery.py",
    "NM_COMMERCE_CART_EXTRA_STEP_INTERVAL_S": "direct:nomorals/commerce/cart_recovery.py",
    "NM_COMMERCE_CART_MAX_MESSAGES": "direct:nomorals/commerce/cart_recovery.py",
    "NM_COMMERCE_CART_MAX_RETRIES": "direct:nomorals/commerce/cart_recovery.py",
    "NM_COMMERCE_CART_RETRY_BACKOFF_S": "direct:nomorals/commerce/cart_recovery.py",
    "NM_COMMERCE_DUNNING_JOURNAL_LIMIT": "direct:nomorals/commerce/commands.py",
    "NM_COMMERCE_DUNNING_MAX_RETRIES": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_DUNNING_SCHEDULE_DAYS": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_ERROR_PAYLOAD_CHARS": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_MEDUSA_HTTP_TIMEOUT_S": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_PRICE_HISTORY_DAYS": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_STOREFRONT_TAGS": "direct:nomorals/commerce/limits.py",
    "NM_COMMERCE_TICKET_PREVIEW_CHARS": "direct:nomorals/commerce/limits.py",
    "NM_FINANCE_ALERT_BILL_DUE_MAX_DAYS": "direct:nomorals/finance/alerts.py",
    "NM_FINANCE_ALERT_BUDGET_PCT_MAX": "direct:nomorals/finance/alerts.py",
    "NM_FINANCE_BALANCE_CACHE_TTL_SECONDS": "direct:nomorals/finance/overview.py",
    "NM_FINANCE_DETAIL_MAX_CHARS": "direct:nomorals/finance/limits.py",
    "NM_FINANCE_ERRORS_SHOWN": "direct:nomorals/finance/commands.py",
    "NM_FINANCE_FEED_MAX_WORKERS": "direct:nomorals/finance/feed_validation.py",
    "NM_FINANCE_FX_CACHE_TTL_S": "direct:nomorals/finance/limits.py",
    "NM_FINANCE_GUARD_MIN_HISTORY": "direct:nomorals/finance/limits.py",
    "NM_FINANCE_GUARD_WINDOW_DAYS": "direct:nomorals/finance/guard.py",
    "NM_FINANCE_JOURNAL_CHUNK_BYTES": "direct:nomorals/finance/trading_journal.py",
    "NM_FINANCE_JOURNAL_MAX": "direct:nomorals/finance/limits.py",
    "NM_FINANCE_JOURNAL_WARN_SUPPRESS_S": "direct:nomorals/finance/trading_journal.py",
    "NM_FINANCE_KNOWN_RECIPIENTS_WINDOW_DAYS": "direct:nomorals/finance/guard.py",
    "NM_FINANCE_MERCHANT_MAX_CHARS": "direct:nomorals/finance/ledger.py",
    "NM_FINANCE_RECURRING_WINDOW_DAYS": "direct:nomorals/finance/alerts.py",
    "NM_FINANCE_SEARCH_MAX": "direct:nomorals/finance/ledger.py",
    "NM_FINANCE_STAGED_TTL_SECONDS": "direct:nomorals/finance/send.py",
    "NM_FINANCE_SUBSCRIPTIONS_WINDOW_DAYS": "direct:nomorals/finance/commands.py",
    "NM_FINANCE_TOP_N": "direct:nomorals/finance/budgets.py",
    "NM_FINANCE_WINDOW_MAX_DAYS": "direct:nomorals/finance/limits.py",
    "NM_MARKETING_AEO_BRAND": "direct:nomorals/marketing/jobs.py",
    "NM_MARKETING_AEO_PROMPTS": "direct:nomorals/marketing/jobs.py",
    "NM_MARKETING_AEO_SPEC": "direct:nomorals/marketing/jobs.py",
    "NM_MARKETING_FAILURE_LEDGER": "direct:nomorals/marketing/failures.py",
    "NM_MARKETING_GUARDRAILS_SPEC": "direct:nomorals/marketing/jobs.py",
    "NM_MARKETING_GUARDRAIL_COOLDOWN_S": "direct:nomorals/marketing/guardrails.py",
    "NM_MARKETING_METRIC_HISTORY_DAYS": "direct:nomorals/marketing/guardrails.py",
    "NM_MARKETING_SEND_BACKOFF_BASE_S": "direct:nomorals/marketing/limits.py",
    "NM_MARKETING_SEND_BATCH": "direct:nomorals/marketing/limits.py",
    "NM_MARKETING_SEND_DRAIN_SPEC": "direct:nomorals/marketing/jobs.py",
    "NM_MARKETING_SEND_MAX_ATTEMPTS": "direct:nomorals/marketing/limits.py",
    "NM_MARKETING_SEND_RATE_PER_MINUTE": "direct:nomorals/marketing/limits.py",
    "NM_MARKETING_SMS_MAX_CHARS": "direct:nomorals/marketing/limits.py",
    "NM_MARKETING_WARMUP_DAYS": "direct:nomorals/marketing/limits.py",
    "NM_PROPERTY_ADDRESS_WINDOW_CHARS": "direct:nomorals/property/limits.py",
    "NM_PROPERTY_FAILURE_LEDGER_MAX": "direct:nomorals/property/failures.py",
    "NM_PROPERTY_HISTORY_LIMIT": "direct:nomorals/property/limits.py",
    "NM_PROPERTY_MAX_COMPS_SHOWN": "direct:nomorals/property/limits.py",
    "NM_PROPERTY_MAX_FIELD_CHARS": "direct:nomorals/property/limits.py",
    "NM_PROPERTY_MAX_HISTORY_IMPORT": "direct:nomorals/property/limits.py",
    "NM_PROPERTY_MAX_SIGNAL_REASONS": "direct:nomorals/property/limits.py",
    "NM_DECODER_MATERIALIZE_BYTES": "direct:nomorals/core/decoder.py",
    # template-documented keys read outside Settings (config truth:
    # classified direct, never silently ignored)
    "NM_TOR_CONTROL_PASSWORD": "direct:nomorals/security/onion.py",
    "NM_TOR_COOKIE": "direct:nomorals/security/onion.py",
    "NM_TOR_SOCKS": "direct:nomorals/security/onion.py",
    # core/context standalone round: cap knobs read directly by
    # their modules (0 = unlimited); registered so /core env
    # classifies them instead of calling them ignored.
    "NM_CONTEXT_ALLOCATION_FLOOR": "direct:nomorals/context/budget.py",
    "NM_CONTEXT_ARTIFACT_SUMMARY_CHARS": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_BRAIN_BUDGET": "direct:nomorals/agents/partner/brain.py",
    "NM_CONTEXT_BUDGET_TOKENS": "direct:nomorals/context/department.py",
    "NM_CONTEXT_CACHE_BREAKPOINTS": "direct:nomorals/context/cache.py",
    "NM_CONTEXT_COMPACT_KEEP_LAST_N": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_COMPACT_SUMMARY_TOKENS": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_ECHO_MAX_TOKENS": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_GOALS_MAX": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_OUTPUTS_KEPT": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_OUTPUT_CHARS": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_PROJECT_ENTRIES_MAX": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_PROJECT_VALUE_CHARS": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_SKILLS_ROUTE_LIMIT": "direct:nomorals/context/engine.py",
    "NM_CONTEXT_SNAPSHOT_KEEP": "direct:nomorals/context/snapshots.py",
    "NM_CONTEXT_WORKERS": "direct:nomorals/context/department.py",
    "NM_CORE_ANTIVIRUS_MAX_FILES": "direct:nomorals/core/antivirus.py",
    "NM_CORE_BARCODE_MAX_C": "direct:nomorals/core/barcode.py",
    "NM_CORE_BARCODE_MAX_CANDIDATES": "direct:nomorals/core/barcode.py",
    "NM_CORE_BARCODE_MAX_C128_ENUM": "direct:nomorals/core/barcode.py",
    "NM_CORE_BARCODE_MAX_EAN_ENUM": "direct:nomorals/core/barcode.py",
    "NM_CORE_BARCODE_MAX_HOLES": "direct:nomorals/core/barcode.py",
    "NM_CORE_CAPS_SHOW": "direct:nomorals/tools/core_surfaces.py",
    "NM_CORE_DEGRADATION_TRANSITIONS_KEPT": "direct:nomorals/core/degradation.py",
    "NM_CORE_DISPLAY_MAX_CHARS": "direct:nomorals/core/limits.py",
    "NM_CORE_EGRESS_MAX_BYTES": "direct:nomorals/core/egress.py",
    "NM_CORE_EGRESS_MAX_REDIRECTS": "direct:nomorals/core/egress.py",
    "NM_CORE_EGRESS_MAX_REQUESTS": "direct:nomorals/core/egress.py",
    "NM_CORE_ERROR_INTELLIGENCE_BREADCRUMBS_KEPT": "direct:nomorals/core/error_intelligence.py",
    "NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS": "direct:nomorals/core/error_intelligence.py",
    "NM_CORE_EVENTS_DEAD_LETTER": "direct:nomorals/core/events.py",
    "NM_CORE_EVENTS_HISTORY": "direct:nomorals/core/events.py",
    "NM_CORE_EVENTS_JOURNAL_BYTES": "direct:nomorals/core/events.py",
    "NM_CORE_EVENTS_MAX_QUEUE": "direct:nomorals/core/events.py",
    "NM_CORE_FAILURES_MAX_ENTRIES": "direct:nomorals/core/failure_store.py",
    "NM_CORE_GRANTS_MAX_EVENTS": "direct:nomorals/core/grant_registry.py",
    "NM_CORE_GRANTS_MAX_LIVE": "direct:nomorals/core/grant_registry.py",
    "NM_CORE_INFERENCE_BILLS_KEPT": "direct:nomorals/core/inference_jobs.py",
    "NM_CORE_INFLIGHT_EVENTS_KEPT": "direct:nomorals/core/inflight.py",
    "NM_CORE_INTAKE_MAX_BYTES": "direct:nomorals/core/intake.py",
    "NM_CORE_INTAKE_MAX_DEPTH": "direct:nomorals/core/intake.py",
    "NM_CORE_JOBS_MAX_MISSED_HEARTBEATS": "direct:nomorals/core/jobs.py",
    "NM_CORE_JOBS_TERMINAL_TTL_S": "direct:nomorals/core/jobs.py",
    "NM_CORE_OBSERVABILITY_HISTOGRAM_WINDOW": "direct:nomorals/core/observability.py",
    "NM_CORE_OBSERVABILITY_MAX_TRACES": "direct:nomorals/core/observability.py",
    "NM_CORE_OPERATIONS_MAX_SLOTS": "direct:nomorals/core/operations.py",
    "NM_CORE_OPERATIONS_TTL_S": "direct:nomorals/core/operations.py",
    "NM_CORE_OWN_PROCESSES_MAX_ENDED_ROWS": "direct:nomorals/core/own_processes.py",
    "NM_CORE_OWN_PROCESSES_MAX_EVENTS": "direct:nomorals/core/own_processes.py",
    "NM_CORE_PDF_MAX_PAGES": "direct:nomorals/core/pdf.py",
    "NM_CORE_POLICY_AUDIT_LIMIT": "direct:nomorals/core/policy.py",
    "NM_CORE_PROGRESS_EVENTS_KEPT": "direct:nomorals/core/progress_events.py",
    "NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE": "direct:nomorals/core/progress_events.py",
    "NM_CORE_SHUTDOWN_HOOK_TIMEOUT_S": "direct:nomorals/core/shutdown.py",
    "NM_CORE_TOOL_RENDER_MAX_DEPTH": "direct:nomorals/core/tool_render.py",
    "NM_CORE_TOOL_RENDER_MAX_FALLBACK_CHARS": "direct:nomorals/core/tool_render.py",
    "NM_CORE_TOOL_RENDER_MAX_ITEMS": "direct:nomorals/core/tool_render.py",
    "NM_CORE_TOOL_RENDER_MAX_LINES": "direct:nomorals/core/tool_render.py",
    "NM_CORE_TOOL_RENDER_MAX_LINE_CHARS": "direct:nomorals/core/tool_render.py",
    "NM_CORE_TRUST_MAX_HOSTS": "direct:nomorals/core/trust.py",
    # ── Explicit entries for keys that previously resolved only
    # via the generic field search (same target load_settings
    # already applied — registering them makes the mapping
    # auditable in one place; behavior is unchanged).
    "NM_API_GITHUB_TOKEN": "api.github_token",
    "NM_AUTONOMY_DAILY_MODEL_CALLS": "autonomy.daily_model_calls",
    "NM_AUTONOMY_ENABLED": "autonomy.enabled",
    "NM_CHAT_WHATSAPP_ENABLED": "chat.whatsapp_enabled",
    "NM_GITHUB_TOKEN": "api.github_token",
    "NM_WOLFRAM_APPID": "wolfram.appid",
    "NM_TMDB_API_KEY": "tmdb.api_key",
    "NM_LLM_ALLOW_MOCK_FALLBACK": "llm.allow_mock_fallback",
    "NM_LLM_REQUIRE_PROVIDER": "llm.require_provider",
    "NM_LLM_LOCAL_LORA": "llm.local_lora",
    "NM_MEDIA_MAX_MB": "direct:nomorals/tools/media_pipeline.py",
    "NM_OCR_BINARY": "vision.ocr_binary",
    "NM_PARTNER_OWNER_SENDER_IDS": "partner.owner_sender_ids",
    "NM_PARTNER_POWER_DEFAULT_ON": "partner.power_default_on",
    "NM_PARTNER_TOOL_LOOP_PARALLEL_PER_TURN": "partner.tool_loop_parallel_per_turn",
    "NM_PARTNER_TRAIN_COLLECT": "partner.train_collect",
    "NM_PARTNER_TYPING_CAP_SECONDS": "partner.typing_cap_seconds",
    "NM_REASONING_MODE": "reasoning_mode",
    "NM_TELEGRAM_API_HASH": "chat.telegram_api_hash",
    "NM_TELEGRAM_API_ID": "chat.telegram_api_id",
    "NM_TELEGRAM_BOT_TOKEN": "chat.telegram_bot_token",
    "NM_TEMPMAIL_BIND": "direct:nomorals/accounts/temp_mail.py",
    "NM_TEMPMAIL_DB": "direct:nomorals/accounts/temp_mail.py",
    "NM_TEMPMAIL_DOMAIN": "direct:nomorals/accounts/temp_mail.py",
    "NM_TEMPMAIL_SMTP_PORT": "direct:nomorals/accounts/temp_mail.py",
    "NM_TEMPMAIL_TTL_S": "direct:nomorals/accounts/temp_mail.py",
    "NM_TRAINING_BASE_MODEL": "training.base_model",
    "NM_VISION_OCR_BINARY": "vision.ocr_binary",
    "NM_WORKERS": "api.workers",
    # ── Direct-read registry (generated from a verified AST scan of
    # the package: each key is read by the named module itself, so
    # load_settings skips it and the doctor accounts for it as
    # direct-read instead of ignored. Guarded by
    # test_config_mapping.py::test_direct_entries_have_real_consumers.
    "NM_ACCOUNT_PASSWORD": "direct:nomorals/cmdline/commands/account.py",
    "NM_AGENTIC_MODE": "direct:nomorals/agents/orchestration/bridge.py",
    "NM_AGENT_MODES_STORE": "direct:nomorals/agents/modes.py",
    "NM_API_MAX_BODY_BYTES": "direct:nomorals/api/server.py",
    "NM_API_MAX_JSON_DEPTH": "direct:nomorals/api/server.py",
    "NM_API_MAX_JSON_ELEMENTS": "direct:nomorals/api/server.py",
    "NM_API_MAX_JSON_STRING_LEN": "direct:nomorals/api/server.py",
    "NM_API_MAX_JSON_TOTAL_STRING_BYTES": "direct:nomorals/api/server.py",
    "NM_ARCHIVE_MAX_EXTRACT_FILES": "direct:nomorals/tools/archive.py",
    "NM_ARCHIVE_MAX_EXTRACT_MB": "direct:nomorals/tools/archive.py",
    "NM_AV": "direct:nomorals/core/antivirus.py",
    "NM_AV_QUARANTINE": "direct:nomorals/core/antivirus.py",
    "NM_AV_TIMEOUT_CLAMAV_S": "direct:nomorals/core/antivirus.py",
    "NM_AV_TIMEOUT_DEFENDER_S": "direct:nomorals/core/antivirus.py",
    "NM_BACKUP_KEY_B64": "direct:nomorals/backup/__main__.py",
    "NM_BLENDER_BIN": "direct:nomorals/media/edit_engine/render3d_blender.py",
    "NM_BLENDER_NO_PROVISION": "direct:nomorals/media/edit_engine/render3d_blender.py",
    "NM_BLENDER_REPROVISION": "direct:nomorals/media/edit_engine/render3d_blender.py",
    "NM_BLENDER_TIMEOUT": "direct:nomorals/media/edit_engine/render3d_blender.py",
    "NM_BRAVE_SEARCH_API_KEY": "direct:nomorals/search/web.py",
    "NM_SEARCH_TITLE_CHARS": "direct:nomorals/search/web.py",
    "NM_SEARCH_SNIPPET_CHARS": "direct:nomorals/search/web.py",
    "NM_SEARCH_PROBE_TIMEOUT_S": "direct:nomorals/search/federated.py",
    "NM_SEARCH_PROBE_BUDGET_S": "direct:nomorals/search/federated.py",
    "NM_SEARCH_PER_SOURCE_MULT": "direct:nomorals/search/federated.py",
    "NM_SEARCH_PARALLEL_WORKERS": "direct:nomorals/search/federated.py",
    "NM_SEARCH_FUSION": "direct:nomorals/search/federated.py",
    "NM_SEARCH_FANOUT": "direct:nomorals/search/federated.py",
    "NM_SEARCH_BACKEND_MAX_RESULTS": "direct:nomorals/search/web.py",
    "NM_RETRIEVAL_RRF_K": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_OVERFETCH": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_MMR_LAMBDA": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_MIN_SCORE": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_HASH_DIM": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_EMBED_CACHE": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_BM25_K1": "direct:nomorals/retrieval/spine.py",
    "NM_RETRIEVAL_BM25_B": "direct:nomorals/retrieval/spine.py",
    "NM_CAPTCHA_API_MODE": "direct:nomorals/tools/captcha.py",
    "NM_CAPTCHA_DAILY_CAP_USD": "direct:nomorals/tools/captcha.py",
    "NM_CAPTCHA_ERROR_COOLDOWN": "direct:nomorals/tools/captcha.py",
    "NM_CAPTCHA_MONTHLY_CAP_USD": "direct:nomorals/tools/captcha.py",
    "NM_CAPTCHA_PER_DAY": "direct:nomorals/tools/captcha.py",
    "NM_CAPTCHA_PER_MINUTE": "direct:nomorals/tools/captcha.py",
    "NM_CLOUD": "direct:nomorals/core/profile.py",
    "NM_CMUDICT_PATH": "direct:nomorals/media/g2p_en.py",
    "NM_CODEBEAST_MODEL": "direct:nomorals/llm/defaults.py",
    "NM_CODEWS_MAN_DESCRIPTION_MAX_CHARS": "direct:nomorals/codews/man_corpus.py",
    "NM_CODEWS_MAN_SYNOPSIS_MAX_CHARS": "direct:nomorals/codews/man_corpus.py",
    "NM_CODEWS_MAX_COMMAND_CHARS": "direct:nomorals/codews/explain.py",
    "NM_CODEWS_MAX_EXCERPT_CHARS": "direct:nomorals/codews/man_corpus.py",
    "NM_CODEWS_MAX_FRAGMENTS": "direct:nomorals/codews/explain.py",
    "NM_CODEWS_MAX_MAN_TEXT_CHARS": "direct:nomorals/codews/man_corpus.py",
    "NM_CODEWS_MAX_POW": "direct:nomorals/codews/compute.py",
    "NM_CODEWS_MAX_QUERY_CHARS": "direct:nomorals/codews/compute.py",
    "NM_CODEWS_MAX_SUBST_DEPTH": "direct:nomorals/codews/explain.py",
    "NM_CODEWS_OUTPUT_CAP": "direct:nomorals/codews/run.py",
    "NM_COMPUTER_BRIDGE": "direct:nomorals/computer/provision.py",
    "NM_COMPUTER_DISPLAY": "direct:nomorals/computer/service.py",
    "NM_CONSOLE_THEME": "direct:nomorals/agents/partner/runtime.py",
    "NM_CORPUS_FONT": "direct:nomorals/documents/corpus.py",
    "NM_COST_LOG": "direct:nomorals/llm/router.py",
    "NM_DDGS_BACKEND": "direct:nomorals/search/web.py",
    "NM_DDGS_KIND": "direct:nomorals/search/web.py",
    "NM_DDGS_REGION": "direct:nomorals/search/web.py",
    "NM_DECODER_AUTO_CRACK": "direct:nomorals/tools/decoder.py",
    "NM_DECODER_MAX_DECOMPRESSED_BYTES": "direct:nomorals/core/decoder.py",
    "NM_DECODER_MIN_FREE_DISK_BYTES": "direct:nomorals/core/decoder.py",
    "NM_DECODER_QUARANTINE_BUDGET_BYTES": "direct:nomorals/core/decoder.py",
    "NM_DECODER_STAGING_DIR": "direct:nomorals/core/decoder.py",
    "NM_DEEPSEEK_API_KEY": "direct:nomorals/llm/providers/deepseek.py",
    "NM_DEVON_LUT_CACHE": "direct:nomorals/media/studio_color.py",
    "NM_DISTILL": "direct:nomorals/agents/skill_distillation.py",
    "NM_DJ_DESK_PATH": "direct:nomorals/media/dj_desk.py",
    "NM_DJ_FEEDBACK_PATH": "direct:nomorals/media/dj_engine.py",
    "NM_EXA_API_KEY": "direct:nomorals/search/web.py",
    "NM_FAILURE_GRADES": "direct:nomorals/agents/failure_models.py",
    "NM_FONT_DIRS": "direct:nomorals/media/typography/catalogue.py",
    "NM_FORMAT_DIRS": "direct:nomorals/media/edit_engine/formats.py",
    "NM_GEMINI_API_KEY": "direct:nomorals/llm/providers/gemini.py",
    "NM_GH_ASKPASS_TOKEN": "direct:nomorals/connectors/github.py",
    "NM_GIPHY_API_KEY": "direct:nomorals/agents/partner/runtime_anime.py",
    "NM_GPU": "direct:nomorals/core/gpu.py",
    "NM_GPU_URL": "direct:nomorals/core/gpu.py",
    "NM_HEAL_PROBE_MAX_OUTSTANDING": "direct:nomorals/core/self_heal.py",
    "NM_HF_ACCOUNT": "direct:nomorals/accounts/provisioning.py",
    "NM_HF_BASE": "direct:nomorals/training/free_datasets.py",
    "NM_HF_SERVER": "direct:nomorals/training/free_datasets.py",
    "NM_HOME_CONTROL_GATE": "direct:nomorals/integrations/smarthome_integration.py",
    "NM_HUB_CERT": "direct:nomorals/hub/server.py",
    "NM_HUB_CORS_ORIGINS": "direct:nomorals/hub/server.py",
    "NM_HUB_KEY": "direct:nomorals/hub/server.py",
    "NM_HUB_RATE_LIMIT": "direct:nomorals/hub/server.py",
    "NM_I18N_CATALOG_DIRS": "direct:nomorals/i18n/catalog.py",
    "NM_IMMUNE_ANTIBODIES_STORE": "direct:nomorals/immune/wiring.py",
    "NM_IMMUNE_BASELINE_STORE": "direct:nomorals/immune/wiring.py",
    "NM_IMMUNE_CHAT_MAX_LEARN_PER_SCAN": "direct:nomorals/immune/chat.py",
    "NM_IMMUNE_CORPUS_STORE": "direct:nomorals/immune/wiring.py",
    "NM_IMMUNE_FEED_MAX_DETAIL_CITATIONS": "direct:nomorals/immune/feeds.py",
    "NM_IMMUNE_FEED_MIN_FAILURES": "direct:nomorals/immune/feeds.py",
    "NM_IMMUNE_FEED_WINDOW_S": "direct:nomorals/immune/feeds.py",
    "NM_IMMUNE_OBSERVATIONS_LOG": "direct:nomorals/immune/wiring.py",
    "NM_IMMUNE_POLICE_CANCER_MAX_PROCESSES": "direct:nomorals/immune/police.py",
    "NM_IMMUNE_PROMOTION_MIN_MATCHES": "direct:nomorals/immune/antibodies.py",
    "NM_IMMUNE_PROMOTION_WINDOW_S": "direct:nomorals/immune/antibodies.py",
    "NM_IMMUNE_WIRING_MAX_ANNOUNCEMENTS": "direct:nomorals/immune/wiring.py",
    "NM_IMMUNE_WIRING_MAX_RECEIPTS": "direct:nomorals/immune/wiring.py",
    "NM_JAMENDO_CLIENT_ID": "direct:nomorals/media/sources.py",
    "NM_LLM_CASSETTE": "direct:nomorals/llm/cassette.py",
    "NM_LLM_CASSETTE_DIR": "direct:nomorals/llm/cassette.py",
    "NM_LLM_JUDGE_MAX_TOKENS": "direct:nomorals/llm/adjudicate.py",
    "NM_LLM_REPLAY": "direct:nomorals/llm/cassette.py",
    "NM_LLM_MAX_TOKENS_CAP": "direct:nomorals/llm/base.py",
    "NM_POWER_DEFERRAL_BACKOFF_CAP": "direct:nomorals/power/config.py",
    "NM_POWER_BUDGET_BACKOFF_CAP": "direct:nomorals/power/config.py",
    "NM_POWER_MAX_DEFERRALS": "direct:nomorals/power/config.py",
    "NM_TRAIN_MAX_STEPS": "direct:nomorals/training/caps.py",
    "NM_TRAIN_MAX_ROW_CHARS": "direct:nomorals/training/caps.py",
    "NM_TRAIN_MAX_ROWS": "direct:nomorals/training/caps.py",
    "NM_TRAIN_BUFFER_CAPACITY": "direct:nomorals/training/caps.py",
    "NM_TRAIN_MAX_RUNS": "direct:nomorals/training/caps.py",
    "NM_TRAIN_MAX_PENDING": "direct:nomorals/training/caps.py",
    "NM_MADMOM_VENV": "direct:nomorals/media/dj_desk.py",
    "NM_MAPS_ENABLED": "direct:nomorals/maps/settings.py",
    "NM_MAPS_GEOCODE_FEDERATION": "direct:nomorals/maps/settings.py",
    "NM_MAPS_JAVA": "direct:nomorals/maps/pipeline.py",
    "NM_MAPS_LIVE_SHARE": "direct:nomorals/maps/settings.py",
    "NM_MAPS_MAX_LABEL_CHARS": "direct:nomorals/maps/limits.py",
    "NM_MAPS_PACKS_DIR": "direct:nomorals/maps/settings.py",
    "NM_MAPS_PLANETILER_JAR": "direct:nomorals/maps/pipeline.py",
    "NM_MAPS_ROUTING_FEDERATION": "direct:nomorals/maps/settings.py",
    "NM_MAPS_TOOLS_DIR": "direct:nomorals/maps/pipeline.py",
    "NM_LYRIC_VIDEO_MAX_BYTES": "direct:nomorals/music/lyric_video/common.py",
    "NM_LYRIC_VIDEO_MAX_REWORK": "direct:nomorals/music/lyric_video/config.py",
    "NM_LYRIC_VIDEO_RENDERER": "direct:nomorals/music/lyric_video/config.py",
    "NM_MEDIA_AUDIO_BITRATE": "direct:nomorals/tools/media_pipeline.py",
    "NM_MEDIA_MAX_AUDIO_WRITE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MAX_IMAGE_WRITE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MAX_VIDEO_WRITE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MAX_WRITE_BYTES": "direct:nomorals/media/caps.py",
    "NM_AEP_MAX_FILE_BYTES": "direct:nomorals/media/effects/aep.py",
    "NM_ANIMATION_UNDO_CAP": "direct:nomorals/media/animation/edit.py",
    "NM_ARTIST_MAX_SHOT_S": "direct:nomorals/media/artist/scene.py",
    "NM_CAMWALL_MAX_ROWS": "direct:nomorals/media/camwall/wall.py",
    "NM_DIRECTOR_MAX_ACTION_S": "direct:nomorals/media/director/breakdown.py",
    "NM_DIRECTOR_MAX_DIALOGUE_S": "direct:nomorals/media/director/breakdown.py",
    "NM_DIRECTOR_READ_BUDGET": "direct:nomorals/media/director/coverage.py",
    "NM_DIRECTOR_SCRIPT_CHARS": "direct:nomorals/media/director/breakdown.py",
    "NM_DJ_MIXDROP_MAX_MINUTES": "direct:nomorals/media/dj_mixdrop.py",
    "NM_DJ_MIXDROP_MAX_TRACKS": "direct:nomorals/media/dj_mixdrop.py",
    "NM_DOWNLOAD_SWARM_MAX_WORKERS": "direct:nomorals/media/caps.py",
    "NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_MAX_BEATS": "direct:nomorals/media/explore/engine.py",
    "NM_EXPLORE_MAX_CANDIDATES": "direct:nomorals/media/explore/engine.py",
    "NM_EXPLORE_MAX_RESULTS_PER_BEAT": "direct:nomorals/media/explore/engine.py",
    "NM_EXPLORE_MAX_SWEEPS_PER_DAY": "direct:nomorals/media/explore/jobs.py",
    "NM_MEDIA_EXPLORE_FEED_DEFAULT_LIMIT": "direct:nomorals/media/explore/feed.py",
    "NM_MEDIA_EXPLORE_FEED_MAX_EXEMPLARS": "direct:nomorals/media/explore/feed.py",
    "NM_MEDIA_LYRICS_CACHE_MAX": "direct:nomorals/media/lyrics.py",
    "NM_MEDIA_MUSIC_CARD_TITLE_MAX": "direct:nomorals/media/music_card.py",
    "NM_MEDIA_PLAY_ALBUM_SEARCH_LIMIT": "direct:nomorals/media/play_album.py",
    "NM_MEDIA_PLAY_ALBUM_TRACK_LOOKUP_LIMIT": "direct:nomorals/media/play_album.py",
    "NM_EXPLORE_MIN_MEMBERS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_MIN_SIGHTINGS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_MIN_SWEEPS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_CANDIDATES": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_CLAIM_OUTCOMES": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_CLAIMS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_DELIVERY_LOG": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_ELIMINATED_BRANCHES":
        "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_EVIDENCE_PER_CANDIDATE":
        "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_NICHE_PROPOSALS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_OBSERVATIONS": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_SHED": "direct:nomorals/media/caps.py",
    "NM_EXPLORE_STORE_MAX_SWEEPS": "direct:nomorals/media/caps.py",
    "NM_MATERIAL_MAX_SIZE": "direct:nomorals/media/material/eval.py",
    "NM_MATERIAL_PREVIEW_CAP": "direct:nomorals/media/material/eval.py",
    "NM_PICK_LIMIT": "direct:nomorals/media/picklist.py",
    "NM_TEXTURES_UNDO_CAP": "direct:nomorals/media/textures/edit.py",
    "NM_MEDIA_IMAGE_MAX_WIDTH": "direct:nomorals/tools/media_pipeline.py",
    "NM_MEDIA_IMAGE_QUALITY": "direct:nomorals/tools/media_pipeline.py",
    "NM_MEDIA_VIDEO_CRF": "direct:nomorals/tools/media_pipeline.py",
    "NM_MEDIA_VIDEO_PRESET": "direct:nomorals/tools/media_pipeline.py",
    "NM_MISSION_STALE_HEARTBEAT_S": "direct:nomorals/missions/mission.py",
    "NM_MODELS_DIR": "direct:nomorals/media_edit/_model_cache.py",
    "NM_MODEL_CACHE": "direct:nomorals/llm/ladder.py",
    "NM_MOTION_PORT": "direct:nomorals/media/motion_rungs.py",
    "NM_NARRATION_LEARN_DIR": "direct:nomorals/games/narration_learn.py",
    "NM_NASA_API_KEY": "direct:nomorals/agents/partner/runtime_fun.py",
    "NM_NICHE_DRAFTS_DIR": "direct:nomorals/media/explore/niches.py",
    "NM_NO_COLOR": "direct:nomorals/cmdline/style.py",
    "NM_NPC_LEARN_DIR": "direct:nomorals/games/npc_learn.py",
    "NM_OWNER_TZ": "direct:nomorals/pulses/timezone.py",
    "NM_PHP_BINARY": "direct:nomorals/social/pairing_web.py",
    "NM_PLAN_STORE": "direct:nomorals/agents/plan_mode.py",
    "NM_PLAY_UNLICENSED": "direct:nomorals/media/play_service.py",
    "NM_PROCESS_WORKERS": "direct:nomorals/agents/runtime.py",
    "NM_PROMPTS_DIR": "direct:nomorals/llm/prompt_compiler.py",
    "NM_PROVISION_LIVE_VIEW": "direct:nomorals/agents/partner/runtime_provision.py",
    "NM_PULSE_TIMEZONE": "direct:nomorals/pulses/timezone.py",
    "NM_RENDER3D_BIN": "direct:nomorals/media/edit_engine/render3d_rust.py",
    "NM_RENDER3D_NO_PROVISION": "direct:nomorals/media/edit_engine/render3d_rust.py",
    "NM_RENDER3D_SOURCE_DIR": "direct:nomorals/media/edit_engine/render3d_rust.py",
    "NM_RENDER3D_TOOLS_DIR": "direct:nomorals/media/edit_engine/render3d_rust.py",
    "NM_REPO_DIR": "direct:nomorals/cmdline/commands/update.py",
    "NM_RESEARCH_LOOP_DEDUPE_DAYS": "direct:nomorals/agents/research_loop.py",
    "NM_RESEARCH_LOOP_HOURS": "direct:nomorals/agents/research_loop.py",
    "NM_RESEARCH_LOOP_IGNORE_DAYS": "direct:nomorals/agents/research_loop.py",
    "NM_RESEARCH_LOOP_MAX_PROPOSALS": "direct:nomorals/agents/research_loop.py",
    "NM_RESEARCH_DEV_ANSWER_DEFAULT_LIMIT": "direct:nomorals/research/dev_answer.py",
    "NM_RESEARCH_DEV_ANSWER_MAX_CODE_BLOCKS": "direct:nomorals/research/dev_answer.py",
    "NM_RESEARCH_DEV_ANSWER_MAX_SENTENCES": "direct:nomorals/research/dev_answer.py",
    "NM_RESEARCH_EXTRACTION_DEFAULT_LIMIT": "direct:nomorals/research/extraction.py",
    "NM_RESEARCH_EXTRACTION_MAX_PER_SOURCE": "direct:nomorals/research/extraction.py",
    "NM_RESEARCH_PAPER_GRAPH_QUICK_REF_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_DEEP_REF_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_QUICK_CITING_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_DEEP_CITING_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_QUICK_NODE_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_DEEP_NODE_LIMIT": "direct:nomorals/research/paper_graph.py",
    "NM_RESEARCH_PAPER_GRAPH_MAX_EDGES": "direct:nomorals/research/paper_graph.py",
    "NM_RESOURCE_BATTERY_MIN": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_BATTERY_THROTTLE": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_CALM_SECONDS": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_CPU_CRITICAL": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_CPU_THROTTLE": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_DISK_CRITICAL": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_DISK_THROTTLE": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_HISTORY": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_MAX_PRESSURE": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_MEM_CRITICAL": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_MEM_THROTTLE": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_METERED": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_PSI_MEM_FULL_CRIT": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_PSI_MEM_WARN": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_RESERVE_MIN_MB": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_RESERVE_PCT": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_STEAL_CRITICAL": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_STEAL_WARN": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_THERMAL_HOT_C": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_THERMAL_WARM_C": "direct:nomorals/os/resources.py",
    "NM_RESOURCE_UP_TICKS": "direct:nomorals/os/resources.py",
    "NM_RE_TOOLS_DIR": "direct:nomorals/agents/reverse/provision.py",
    "NM_SANDBOX_PROOF_SECRET": "direct:nomorals/tools/sandbox_proof.py",
    "NM_SANDBOX_ROOT": "direct:nomorals/tools/sandbox_code.py",
    "NM_SCAM_LINK_MODE": "direct:nomorals/scam/signals.py",
    "NM_SCAM_MAX_REASONS": "direct:nomorals/scam/signals.py",
    "NM_SCAM_MAX_TEXT_CHARS": "direct:nomorals/scam/signals.py",
    "NM_SCAM_MAX_URLS": "direct:nomorals/scam/signals.py",
    "NM_SCAM_OVERLAP_AT": "direct:nomorals/scam/signals.py",
    "NM_SCAM_REVIEW_AT": "direct:nomorals/scam/signals.py",
    "NM_SCAM_SUSPICIOUS_AT": "direct:nomorals/scam/signals.py",
    "NM_SCAM_THRESHOLD_MODE": "direct:nomorals/scam/signals.py",
    "NM_SEARXNG_CATEGORY": "direct:nomorals/search/web.py",
    "NM_SEARXNG_ENGINES": "direct:nomorals/search/web.py",
    "NM_SEARXNG_LANGUAGE": "direct:nomorals/search/web.py",
    "NM_SEARXNG_TIME_RANGE": "direct:nomorals/search/web.py",
    "NM_SEARXNG_URL": "direct:nomorals/search/web.py",
    "NM_SECURITY_EVIDENCE_ITEMS_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_EVIDENCE_TEXT_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_SCAN_TEXT_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_SAMPLE_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_OWN_SAMPLE_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_MAX_FILES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_MAX_FILE_BYTES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_HISTORY_COMMITS": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_HISTORY_BYTES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_DEPS_MAX": "direct:nomorals/security/limits.py",
    "NM_SECURITY_AUDIT_WEB_MAX_REQUESTS": "direct:nomorals/security/limits.py",
    "NM_SECURITY_VERDICT_MAX_CONTENT_BYTES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_VERDICT_TEXT_SCAN_BYTES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_HACKERONE_MAX_LIMIT": "direct:nomorals/security/limits.py",
    "NM_SECURITY_HACKERONE_MAX_PAGES": "direct:nomorals/security/limits.py",
    "NM_SECURITY_BUGHUNTER_MEMORY_MAX_BYTES": "direct:nomorals/security/limits.py",
    # Trigger caps (caps sweep slice 20): every numeric NM_TRIGGER_*
    # knob in nomorals/triggers/config.py. The two string knobs
    # (WATCH_CADENCE, WATCH_CHECK_CRON) and the page-size knob
    # (WATCH_SEARCH_LIMIT) are deliberately not registered; see
    # git history.
    "NM_TRIGGER_URL_MAX_BYTES": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_FILE_HASH_MAX_BYTES": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_HISTORY_RETENTION_DAYS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_DIGEST_RETENTION_DAYS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_WEBHOOK_EVENT_RETENTION_DAYS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_EVIDENCE_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_DIGEST_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_COMMAND_TAIL_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_RESULT_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_SNIPPET_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_MATCHED_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_BUS_DATA_MAX_KEYS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_HISTORY_DETAIL_MAX_CHARS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_FAILURE_LEDGER_MAX": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_BUS_MAX_DEPTH": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_DIGEST_MIN_EVERY_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_DIGEST_DEFAULT_EVERY_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_DIGEST_DEFAULT_MAX": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_URL_TIMEOUT_MIN_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_URL_TIMEOUT_MAX_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_STALE_AFTER_MIN_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_POLL_MIN_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_WEBHOOK_EVENT_TTL_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_WATCH_TTL_DAYS": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_WATCH_MIN_CADENCE_S": "direct:nomorals/triggers/config.py",
    "NM_TRIGGER_WATCH_DIGEST_MAX_LINES": "direct:nomorals/triggers/config.py",
    "NM_SERPER_API_KEY": "direct:nomorals/search/web.py",
    "NM_SHARED_CLAIMS": "direct:nomorals/agents/partner/command_claims.py",
    "NM_SOUNDFONT": "direct:nomorals/media/synth_backend.py",
    "NM_SPEC_STORE": "direct:nomorals/agents/plan_spec.py",
    "NM_SVS_DIR": "direct:nomorals/voice/singing.py",
    "NM_SYNTH_BACKEND": "direct:nomorals/media/synth_backend.py",
    "NM_TACTICS_DIR": "direct:nomorals/games/npc_learn.py",
    "NM_TAVILY_API_KEY": "direct:nomorals/search/web.py",
    "NM_TENOR_API_KEY": "direct:nomorals/agents/partner/runtime_anime.py",
    "NM_TERMUX_NOTIFY": "direct:nomorals/agents/notifier.py",
    "NM_TIMEZONE": "direct:nomorals/agents/coremind.py",
    "NM_TRELLIS_DIR": "direct:nomorals/media/trellis.py",
    "NM_TRELLIS_PYTHON": "direct:nomorals/media/trellis.py",
    "NM_TRELLIS_WEIGHTS": "direct:nomorals/media/trellis.py",
    "NM_TYPOGRAPHY_CACHE_MB": "direct:nomorals/media/typography/service.py",
    "NM_UNIRIG_DIR": "direct:nomorals/media/unirig.py",
    "NM_UNIRIG_PYTHON": "direct:nomorals/media/unirig.py",
    "NM_VAULT_KEY": "direct:nomorals/agents/cipher.py",
    "NM_VAULT_PASSPHRASE": "direct:nomorals/accounts/vault.py",
    "NM_VOICE_PRIVATE": "direct:nomorals/voice/tts.py",
    "NM_VOICE_PUBLIC": "direct:nomorals/voice/tts.py",
    # Census #11 media_edit/audio/voice/visuals caps (0=unlimited).
    "NM_VTUBER_SAY_TTS": "direct:nomorals/media/vtuber/player.py",
    # Census #11 media_edit/audio/voice/visuals caps (0=unlimited).
    "NM_AUDIO_ANALYSIS_WINDOW_S": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_CONSTELLATION_MAX_PEAKS": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_ECHO_MAX_TAPS": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_EDIT_MAX_SECONDS": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_FAILURE_LEDGER_MAX": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_FINGERPRINT_MAX_HASHES": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_FINGERPRINT_WINDOW_S": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_LINEAGE_MAX_HASHES": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_PHASER_MAX_STAGES": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB": "direct:nomorals/audio/caps.py",
    "NM_AUDIO_SUBPROCESS_TIMEOUT_S": "direct:nomorals/audio/caps.py",
    "NM_MEDIA_CONVERT_MAX_INPUT_BYTES": "direct:nomorals/social/chat/media_convert.py",
    "NM_MEDIA_CONVERT_TIMEOUT_S": "direct:nomorals/social/chat/media_convert.py",
    "NM_MEDIA_EDIT_AVATAR_LOCAL_FPS": "direct:nomorals/media_edit/avatar.py",
    "NM_MEDIA_EDIT_AVATAR_LOCAL_SIZE": "direct:nomorals/media_edit/avatar.py",
    "NM_MEDIA_EDIT_AVATAR_LOCAL_ZOOM": "direct:nomorals/media_edit/avatar.py",
    "NM_MEDIA_EDIT_AVATAR_TIMEOUT_S": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_CAPTION_MAX_WORDS": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_MAX_AUDIO_BYTES": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_MAX_IMAGE_BYTES": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_MAX_VIDEO_BYTES": "direct:nomorals/media_edit/limits.py",
    "NM_MEDIA_EDIT_PRUNA_API_KEY": "direct:nomorals/media_edit/avatar.py",
    "NM_MEDIA_EDIT_SMART_CROP_MODE": "direct:nomorals/media_edit/limits.py",
    "NM_VISUALS_3D_CHROMIUM_BUDGET_MS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_3D_CHROMIUM_TIMEOUT_S": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_3D_MAX_PIXELS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_3D_SEGMENTS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_ANNOTATION_TIMEOUT_MS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_BRIDGE_MAX_BODY_BYTES": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_BRIDGE_PORT": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_BRIDGE_RATE_REQUESTS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_BRIDGE_RATE_WINDOW_S": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_CODEGRAPH_DEPTH": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_CODEGRAPH_LIMIT": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_FLIGHT_ARC_FRACTION": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_FLIGHT_MAX_ARC_PX": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_FLIGHT_MAX_DURATION_S": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_FLIGHT_MIN_DURATION_S": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_FLIGHT_SPEED_PX_PER_S": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_IDLE_SECONDS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_LABEL_MAX_CHARS": "direct:nomorals/visuals/limits.py",
    "NM_VISUALS_SLUG_MAX_CHARS": "direct:nomorals/visuals/limits.py",
    "NM_VOICE_CACHE_DIR": "direct:nomorals/voice/cache.py",
    "NM_VOICE_CACHE_MAX_BYTES": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_CACHE_MAX_ENTRIES": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_FAILURE_LEDGER_MAX": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_LONGFORM_MAX_CHARS": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_LONGFORM_TARGET_CHARS": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_MAX_AUDIO_BYTES": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_MAX_MODEL_BYTES": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_NOTE_MAX_CHARS": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_PIPER_MAX_LOADED": "direct:nomorals/voice/standalone.py",
    "NM_VOICE_SEGMENT_CACHE_MAX_ENTRIES": "direct:nomorals/voice/standalone.py",
    "NM_WEBNAV_MAX_SESSIONS": "direct:nomorals/social/chat/webnav.py",
    "NM_WEB_RERANK": "direct:nomorals/search/web.py",
    "NM_WEB_TIMEOUT": "direct:nomorals/search/web.py",
    "NM_WEMO_ENABLED": "direct:nomorals/integrations/smarthome_integration.py",
    "NM_WEMO_HOSTS": "direct:nomorals/integrations/smarthome_integration.py",
    "NM_WHATSAPP_BRIDGE_ENGINE": "direct:nomorals/social/pairing.py",
    "NM_WHATSAPP_BRIDGE_HOST": "direct:nomorals/core/verify.py",
    "NM_WHATSAPP_BRIDGE_PORT": "direct:nomorals/core/verify.py",
    "NM_WHISPER_CPP_BIN": "direct:nomorals/tools/audio.py",
    "NM_WHISPER_CPP_MODEL": "direct:nomorals/tools/audio.py",
    "NM_WORLDMODEL_BOARD": "direct:nomorals/agents/worldmodel.py",
    "NM_ZWAVE_PASSWORD": "direct:nomorals/integrations/smarthome_integration.py",
    "NM_ZWAVE_URL": "direct:nomorals/integrations/smarthome_integration.py",
    "NM_ZWAVE_USER": "direct:nomorals/integrations/smarthome_integration.py",
    # Books limits (books standalone round): every cap is an
    # NM_BOOKS_* owner setting read by nomorals/books/limits.py,
    # unlimited (0) by default except the protective passage bound.
    "NM_BOOKS_ORGANIC_CHAPTERS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_ORGANIC_WORDS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_NOTES_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_INGEST_MAX_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_FEED_MAX_ITEMS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_FEED_SEEN": "direct:nomorals/books/limits.py",
    # Boolean opt-in to the legacy reader profile cap table.
    "NM_BOOKS_READER_PROFILE_CAPS": "direct:nomorals/books/reader.py",
    "NM_BOOKS_READER_LIST_LIMIT": "direct:nomorals/books/limits.py",
    "NM_BOOKS_READER_SYNC_CHAPTERS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_CHAPTER_PREVIEW_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_LIBRARY_READ_LIMIT": "direct:nomorals/books/limits.py",
    "NM_BOOKS_CHAPTER_FETCH_BYTES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_COVER_FETCH_BYTES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_SEARCH_PER_SOURCE": "direct:nomorals/books/limits.py",
    "NM_BOOKS_GUTENDEX_PAGE_SIZE": "direct:nomorals/books/limits.py",
    "NM_BOOKS_GEN_MAX_TOKENS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_CHARACTERS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_THREADS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_WORLD_RULES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_TRAITS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_RELATIONSHIPS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_TONE": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BIBLE_LOCATIONS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_PANEL_WORKERS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_ARC_SUMMARY_PARTS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_BEATS_PER_CHAPTER": "direct:nomorals/books/limits.py",
    "NM_BOOKS_PERSIST_TEXT_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_COMMENT_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_AUTHOR_NOTE_CHARS": "direct:nomorals/books/limits.py",
    "NM_BOOKS_FEEDBACK_HISTORY": "direct:nomorals/books/limits.py",
    "NM_BOOKS_PASSAGE_BYTES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_FETCH_MAX_BYTES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_PDF_MAX_PAGES": "direct:nomorals/books/limits.py",
    "NM_BOOKS_READ_ALOUD_CHARS": "direct:nomorals/books/limits.py",
    # Novel engine settings read directly by novel_engine.py.
    "NM_NOVEL_WORDS": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_ARC_CHAPTERS": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_QA_ATTEMPTS": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_SEARCH_FETCH": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_SEARCH_ENRICH": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_SEARCH_WORKERS": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_STYLE_SAMPLE": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_TENSION_MIN": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_VOICE_DRIFT_MAX": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_REPEAT_MAX": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_REPEAT_WINDOW": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_CLEAR_SCORE": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_CLEAR_MARGIN": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_HUMAN_LIKENESS_MIN": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_AI_TELLS_MAX_PER_1K": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_EXTENDED_FACTOR": "direct:nomorals/books/novel_engine.py",
    "NM_NOVEL_SOURCES": "direct:nomorals/books/sources.py",
    "NM_NOVEL_CONTINUE_MAX": "direct:nomorals/agents/partner/runtime_search.py",

    # ── hard-cap sweep (slice 6) ───────────────────────────────
    # Every cap knob: env-configurable, 0 = unlimited unless a
    # protective finite default is documented at the resolver.
    "NM_DOWNLOAD_MAX_MB": "direct:nomorals/media/caps.py",
    "NM_DOWNLOAD_PLATFORM_MAX_MB": "direct:nomorals/media/caps.py",
    "NM_DOWNLOAD_PLAYLIST_CAP": "direct:nomorals/media/caps.py",
    "NM_FONT_PREVIEW_MAX_CHARS": "direct:nomorals/media/caps.py",
    "NM_FONT_PREVIEW_MAX_DIMENSION": "direct:nomorals/media/caps.py",
    "NM_FONT_PREVIEW_MAX_SIZE": "direct:nomorals/media/caps.py",
    "NM_MEDIA_AEP_MAX_CHUNKS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_ANIMATION_MAX_LAYER_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_ANIMATION_MAX_SYMBOL_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_AUTOPOST_MAX_JOURNAL_RUNS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_BLENDER_MAX_ITERATIONS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_CONSTRAINTS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_EVAL_WORK": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_ITER": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_NULL_COLS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_PARAMS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_RANK_WORK": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAD_MAX_ROWS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAMWALL_MAX_FRAME_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CAMWALL_MAX_MJPEG_READ_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CLOUDCAM_MAX_POINTS_PER_FRAME": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CLOUDCAM_MAX_POINTS_PER_PACKET": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CODECARD_MAX_CODE_LINES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_CODECARD_MAX_WRAP_COLUMNS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DESIGN_MAX_JSON_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DESIGN_MAX_KEY_LEN": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DESIGN_MAX_NODES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DESIGN_MAX_PACKAGE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DESIGN_MAX_PART_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_DIRECTOR_SAMPLE_FPS_CAP": "direct:nomorals/media/caps.py",
    "NM_MEDIA_EASE_MAX_POINTS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_EASE_MAX_Y": "direct:nomorals/media/caps.py",
    "NM_MEDIA_EDIT_MAX_PER_FRAME_FRAMES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_EDIT_MAX_TRACK_FRAMES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_FACEMESH_MAX_DETECT_WIDTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_FONT_CACHE_CAP_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_LUT_MAX_1D": "direct:nomorals/media/caps.py",
    "NM_MEDIA_LUT_MAX_LATTICE": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MATERIAL_CACHE_MAX_ENTRIES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MATERIAL_MAX_JSON_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MATERIAL_MAX_NODES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MATERIAL_MAX_PACKAGE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MATERIAL_MAX_PART_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MOCAP_MAX_DELTAS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_MOCAP_MAX_FRAMES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PHOTO_MAX_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PHOTO_MAX_ITEMS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PHOTO_MAX_REACH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PSD_MAX_CHANNELS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PSD_MAX_DECODED_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_PSD_MAX_DIMENSION": "direct:nomorals/media/caps.py",
    "NM_MEDIA_REMOTE_MAX_IMAGE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_RESOLVER_SWEEP_PER_SOURCE_CAP": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SHOW_MAX_EVENTS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SHOW_MAX_EXPORT_FRAMES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SHOW_MAX_EXPORT_SIZE": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SHOW_MAX_POSED": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SHOW_MIN_EXPORT_SIZE": "direct:nomorals/media/caps.py",
    "NM_MEDIA_LAYOUT_MAX_COLUMNS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TASTE_MIN_EXAMPLES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SOUND_MAX_PACKAGE_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SOUND_MAX_PART_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SPAWN_MAX_ACTORS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_STOCK_MAX_CLIP_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_STUDIO_COLOR_MAX_LUT_SIZE": "direct:nomorals/media/studio_color.py",
    "NM_MEDIA_SVG_MAX_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SVG_MAX_DEPTH": "direct:nomorals/media/caps.py",
    "NM_MEDIA_SVG_MAX_ELEMENTS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TELEGRAM_VIDEO_CAP_BYTES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TEMPLATES_MAX_TOPICS_PER_APPLY": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TEXTURES_MAX_DIMENSION": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TEXTURES_MAX_LAYERS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TEXTURES_MAX_SETS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TIMING_MAX_SAMPLES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TRELLIS_SIMPLIFY_LIMIT": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TRENDCLIP_MAX_PICKS": "direct:nomorals/media/caps.py",
    "NM_MEDIA_TYPOGRAPHY_PREVIEW_MAX_SIZE": "direct:nomorals/media/typography/service.py",
    "NM_MEDIA_VIDEOGEN_CODEGEN_MAX_HTML_BYTES": "direct:nomorals/media/videogen/codegen.py",
    "NM_MEDIA_VIDEOGEN_NARRATION_MAX_LAYOUT_PASSES": "direct:nomorals/media/videogen/narration.py",
    "NM_MEDIA_WATCH_MAX_FRAMES": "direct:nomorals/media/caps.py",
    "NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET": "direct:nomorals/media/caps.py",
    "NM_RESOLVER_MAX_CANDIDATES": "direct:nomorals/media/caps.py",
    "NM_CRAFTLIBS_MAX_CATALOG_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_CUSTOM_TOOLS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_DEFAULT_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_DIRS_PER_KIND": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_ENDPOINT_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_ENDPOINT_LEN": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_FOLDERS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_ID_LEN": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_INLINE_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_INPUT_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_JSON_DEPTH": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_JSON_ELEMENTS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_KEY_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_LABEL_CHARS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_LINE_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_MODELS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_NAME_CHARS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_PACKAGE_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_PARAMS_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_PART_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_PATH_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_POINTER_DEPTH": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_POINTS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_POLLS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_PROMPT_CHARS": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_RENDERED_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_SPEC_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_STATES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_STORE_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_TEMPLATE_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_TEXT_BYTES": "direct:nomorals/craftlibs/limits.py",
    "NM_CRAFTLIBS_MAX_URI_LEN": "direct:nomorals/craftlibs/limits.py",
    "NM_GAMES_ALT_FLAG_THRESHOLD": "direct:nomorals/games/limits.py",
    "NM_GAMES_ARENA_HOUSE_POWER_CAP": "direct:nomorals/games/limits.py",
    "NM_GAMES_ARENA_STYLE_BONUS_CAP": "direct:nomorals/games/limits.py",
    "NM_GAMES_IDLE_ROOM_TTL_S": "direct:nomorals/games/limits.py",
    "NM_GAMES_MATH_JOIN_FAIL_LIMIT": "direct:nomorals/games/limits.py",
    "NM_GAMES_MATH_QUEUE_TTL_S": "direct:nomorals/games/limits.py",
    "NM_GAMES_MATH_QUEUE_WIDEN_S": "direct:nomorals/games/limits.py",
    "NM_GAMES_MIN_FIGHTS_FOR_TUNING": "direct:nomorals/games/limits.py",
    "NM_GAMES_NPC_MAX_MEMORIES": "direct:nomorals/games/limits.py",
    "NM_GAMES_OPEN_DUEL_TTL_S": "direct:nomorals/games/limits.py",
    "NM_GAMES_RAISE_MAX_AVG_DURATION_S": "direct:nomorals/games/limits.py",
    "NM_GAMES_STALE_RECLAIM_SECONDS": "direct:nomorals/games/limits.py",
    "NM_GAMES_TEACH_UPVOTE_CAP": "direct:nomorals/games/limits.py",
    "NM_GAMES_TRIVIA_BANK_CAP": "direct:nomorals/games/limits.py",
    "NM_GAMES_UPGRADE_MAX": "direct:nomorals/games/limits.py",
    "NM_GAMES_WA_CHUNK_LIMIT": "direct:nomorals/games/limits.py",
    "NM_STORAGE_ARTIFACT_MAX_INDEX_BODY_BYTES": "direct:nomorals/storage/artifacts.py",
    "NM_STORAGE_ARTIFACT_MAX_INDEX_TEXT_CHARS": "direct:nomorals/storage/artifacts.py",
    "NM_STORAGE_DB_INLINE_RESTART_MAX": "direct:nomorals/storage/db.py",
    "NM_STORAGE_KV_MAX_SCAN": "direct:nomorals/storage/kv.py",
    "NM_STORAGE_PARITY_MAX_REPORTED": "direct:nomorals/storage/parity.py",
    "NM_STORAGE_ROUTER_TELEMETRY_MAX_ERROR_LEN": "direct:nomorals/storage/router_telemetry.py",
    "NM_STORAGE_SHARE_LOG_MAX": "direct:nomorals/storage/share.py",
    "NM_STUDIO_MAX_APPS": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_APP_ID": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_DEPTH": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_EXTENSION_ID": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_MANIFEST_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_OVERRIDE_APPS": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_PANEL_BLOCKS": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_PANEL_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_PANEL_LABEL_CHARS": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_PANEL_TEXT_CHARS": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_PATH_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_SEGMENT_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_STATE_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_THEME_BYTES": "direct:nomorals/studio/limits.py",
    "NM_STUDIO_MAX_TOKENS_PER_APP": "direct:nomorals/studio/limits.py",
    "NM_SYNC_AUTOSYNC_BACKOFF_BASE_S": "direct:nomorals/sync/config.py",
    "NM_SYNC_AUTOSYNC_BACKOFF_MAX_S": "direct:nomorals/sync/config.py",
    "NM_SYNC_AUTOSYNC_DEBOUNCE_S": "direct:nomorals/sync/config.py",
    "NM_SYNC_CHUNK_SIZE": "direct:nomorals/sync/config.py",
    "NM_SYNC_HISTORY_LIMIT": "direct:nomorals/sync/config.py",
    "NM_SYNC_KEYS_DISPLAY": "direct:nomorals/sync/config.py",
    "NM_SYNC_PREVIEW_KEY_CAP": "direct:nomorals/sync/config.py",
    "NM_SYNC_PULL_LIMIT": "direct:nomorals/sync/config.py",
    "NM_SYNC_PUSH_MAX_BYTES": "direct:nomorals/sync/config.py",
    "NM_SYNC_RETRIES": "direct:nomorals/sync/config.py",
    "NM_SYNC_RETRY_BASE_S": "direct:nomorals/sync/config.py",
    "NM_SYNC_RETRY_MAX_S": "direct:nomorals/sync/config.py",
    "NM_SYNC_TOMBSTONE_GRACE_DAYS": "direct:nomorals/sync/config.py",
    "NM_SYNC_VALUE_DISPLAY": "direct:nomorals/sync/config.py",
    "NM_HUB_MAX_BODY_BYTES": "direct:nomorals/hub/server.py",
    "NM_HUB_PULL_MAX_LIMIT": "direct:nomorals/hub/server.py",
    "NM_HUB_MAX_WAIT_SECONDS": "direct:nomorals/hub/server.py",
    # Slice 27: tools (15) + social (3) + agents (60) hardcoded
    # constants. NM_DECODER_MAX_DECOMPRESSED_BYTES and
    # NM_RESEARCH_LOOP_MAX_PROPOSALS were already mapped above.
    "NM_TOOLS_BROWSER_MAX_BODY_BYTES": "direct:nomorals/tools/browser.py",
    "NM_TOOLS_CAPTCHA_MAX_POLLS": "direct:nomorals/tools/captcha.py",
    "NM_TOOLS_CODE_GRAPH_MAX_PARSE_BYTES": "direct:nomorals/tools/code_graph.py",
    "NM_TOOLS_WEB_DISCOVERY_MAX_CANDIDATES": "direct:nomorals/tools/web.py",
    "NM_TOOLS_A2A_MAX_PAYLOAD_BYTES": "direct:nomorals/tools/a2a_client.py",
    "NM_TOOLS_A2A_MAX_AGENTS": "direct:nomorals/tools/a2a_client.py",
    "NM_TOOLS_ARCHIVE_MAX_SEND_FILES": "direct:nomorals/tools/archive.py",
    "NM_TOOLS_MCP_MAX_PAYLOAD_BYTES": "direct:nomorals/tools/mcp_client.py",
    "NM_TOOLS_TRACE_VIEW_MAX_SPANS": "direct:nomorals/tools/trace_view.py",
    "NM_TOOLS_VISION_MAX_DIMENSION": "direct:nomorals/tools/vision.py",
    "NM_TOOLS_VISION_MAX_IMAGE_BYTES": "direct:nomorals/tools/vision.py",
    "NM_TOOLS_SPEEDTEST_DESKTOP_MAX_BYTES": "direct:nomorals/tools/speedtest.py",
    "NM_TOOLS_SPEEDTEST_PHONE_MAX_BYTES": "direct:nomorals/tools/speedtest.py",
    "NM_TOOLS_SPEEDTEST_HISTORY_MAX_DAYS": "direct:nomorals/tools/speedtest.py",
    "NM_TOOLS_SPEEDTEST_HISTORY_MAX_ROWS": "direct:nomorals/tools/speedtest.py",
    "NM_SOCIAL_PERSONAL_SAVED_MAX_BYTES": "direct:nomorals/social/personal.py",
    "NM_SOCIAL_PERSONAL_ORIGINALS_MAX_BYTES": "direct:nomorals/social/personal.py",
    "NM_SOCIAL_PERSONAL_MEDIA_CACHE_MAX_BYTES": "direct:nomorals/social/personal.py",
    "NM_AGENTS_ALERT_POLICY_JOURNAL_MAX_ROWS": "direct:nomorals/agents/alert_policy.py",
    "NM_AGENTS_ALERT_POLICY_CANDIDATE_JOURNAL_MAX_ROWS": "direct:nomorals/agents/alert_policy.py",
    "NM_AGENTS_APKFORGE_BISECT_MAX_PROBES": "direct:nomorals/agents/apkforge/bisect.py",
    "NM_AGENTS_AUTONOMY_MAX_DM_PER_DAY": "direct:nomorals/agents/autonomy.py",
    "NM_AGENTS_AUTONOMY_MAX_GROUP_PER_DAY": "direct:nomorals/agents/autonomy.py",
    "NM_AGENTS_BENCHMARK_MAX_TASKS_PER_DIMENSION": "direct:nomorals/agents/benchmark.py",
    "NM_AGENTS_BISECT_MAX_STEPS": "direct:nomorals/agents/bisect.py",
    "NM_AGENTS_BUILD_SWARM_MAX_WORKERS": "direct:nomorals/agents/build_swarm.py",
    "NM_AGENTS_COREMIND_DISPATCH_MAX_ATTEMPTS": "direct:nomorals/agents/coremind.py",
    "NM_AGENTS_CRAFTANYTHING_MAX_STEPS": "direct:nomorals/agents/craftanything/agent.py",
    "NM_AGENTS_DB_AGENT_MAX_DEAD_LETTERS": "direct:nomorals/agents/db_agent.py",
    "NM_AGENTS_DB_AGENT_MAX_INBOX_RECEIPTS": "direct:nomorals/agents/db_agent.py",
    "NM_AGENTS_DB_AGENT_MAX_RESTART_EVENTS": "direct:nomorals/agents/db_agent.py",
    "NM_AGENTS_DEVON_DEFAULT_MAX_STEPS": "direct:nomorals/agents/devon.py",
    "NM_AGENTS_EXECUTION_FRICTION_LIMIT": "direct:nomorals/agents/execution.py",
    "NM_AGENTS_EXECUTION_MAX_CONSECUTIVE_LOSSES": "direct:nomorals/agents/execution.py",
    "NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT": "direct:nomorals/agents/execution.py",
    "NM_AGENTS_EXECUTION_MAX_OPEN_POSITIONS": "direct:nomorals/agents/execution.py",
    "NM_AGENTS_JUDGMENT_MAX_TARGET_R": "direct:nomorals/agents/judgment.py",
    "NM_AGENTS_JUDGMENT_MIN_TARGET_R": "direct:nomorals/agents/judgment.py",
    "NM_AGENTS_MONITOR_MAX_FETCH_BYTES": "direct:nomorals/agents/monitor.py",
    "NM_AGENTS_MONITOR_MAX_STORED_CONTENT": "direct:nomorals/agents/monitor.py",
    "NM_AGENTS_MORNING_PULSE_STORY_MAX_INLINE_SEGMENTS": "direct:nomorals/agents/morning_pulse.py",
    "NM_AGENTS_NEWS_CATCHUP_MAX_DEFAULT": "direct:nomorals/agents/news.py",
    "NM_AGENTS_NEWS_PUSH_CAP_DEFAULT": "direct:nomorals/agents/news.py",
    "NM_AGENTS_NEWS_SCORE_MAX_PER_POLL": "direct:nomorals/agents/news.py",
    "NM_AGENTS_NOTIFIER_DELIVERY_MAX_ATTEMPTS": "direct:nomorals/agents/notifier.py",
    "NM_AGENTS_ORCHESTRATION_MAX_PARALLEL_CALLS": "direct:nomorals/agents/orchestration/tools.py",
    "NM_AGENTS_OSINT_GRAPH_MAX_EDGES": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_OSINT_GRAPH_MAX_NODES": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_OSINT_GRAPH_MAX_STEPS": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_OSINT_GRAPH_TIME_BUDGET_MAX_S": "direct:nomorals/agents/osint_graph.py",
    "NM_AGENTS_PARTNER_CHAT_LINKS_MAX_PER_MESSAGE": "direct:nomorals/agents/partner/chat_links.py",
    "NM_AGENTS_PARTNER_RUNTIME_REACH_MAX_BODY_CHARS": "direct:nomorals/agents/partner/runtime_reach.py",
    "NM_AGENTS_PLAN_RENDER_MAX_DISPLAY_STEPS": "direct:nomorals/agents/plan/render.py",
    "NM_AGENTS_PLAN_SURVEY_MAX_FILES": "direct:nomorals/agents/plan/survey.py",
    "NM_AGENTS_PLAN_SURVEY_MAX_KEYWORDS": "direct:nomorals/agents/plan/survey.py",
    "NM_AGENTS_PLAN_SURVEY_MAX_SYMBOLS": "direct:nomorals/agents/plan/survey.py",
    "NM_AGENTS_PLAN_MODE_MAX_AUTO_FILES": "direct:nomorals/agents/plan_mode.py",
    "NM_AGENTS_PLAN_MODE_MAX_AUTO_MODULES": "direct:nomorals/agents/plan_mode.py",
    "NM_AGENTS_PLAN_MODE_MAX_AUTO_NEW_FILES": "direct:nomorals/agents/plan_mode.py",
    "NM_AGENTS_PUMPDESK_DOSSIER_HOLDER_DERIVE_MAX_WALLETS": "direct:nomorals/agents/pumpdesk/dossier.py",
    "NM_AGENTS_REASONING_MAX_BRANCHES": "direct:nomorals/agents/reasoning.py",
    "NM_AGENTS_REASONING_MAX_CRITIQUE_ROUNDS": "direct:nomorals/agents/reasoning.py",
    "NM_AGENTS_REASONING_MAX_HYPOTHESES": "direct:nomorals/agents/reasoning.py",
    "NM_AGENTS_REPO_MAP_DEFAULT_MAX_CHARS": "direct:nomorals/agents/repo_map.py",
    "NM_AGENTS_REPO_MAP_MAX_FILES": "direct:nomorals/agents/repo_map.py",
    "NM_AGENTS_REPO_MAP_MAX_FILE_BYTES": "direct:nomorals/agents/repo_map.py",
    "NM_AGENTS_REPO_MAP_MAX_PURPOSE_CHARS": "direct:nomorals/agents/repo_map.py",
    "NM_AGENTS_RESEARCH_LOOP_MAX_TOPICS_PER_TICK": "direct:nomorals/agents/research_loop.py",
    "NM_AGENTS_REVERSE_DYNAMIC_MAX_FOLD_EVENTS": "direct:nomorals/agents/reverse/dynamic.py",
    "NM_AGENTS_REVERSE_DYNAMIC_MAX_FOLD_STOPS": "direct:nomorals/agents/reverse/dynamic.py",
    "NM_AGENTS_REVERSE_DYNAMIC_MAX_BYTES": "direct:nomorals/agents/reverse/dynamic.py",
    "NM_AGENTS_REVERSE_FRIDA_MAX_EVENTS": "direct:nomorals/agents/reverse/frida_driver.py",
    "NM_AGENTS_REVERSE_MISSIONS_MAX_REPLAN_ROUNDS": "direct:nomorals/agents/reverse/missions.py",
    "NM_AGENTS_REVERSE_TRAFFIC_MAX_PACKETS": "direct:nomorals/agents/reverse/traffic.py",
    "NM_AGENTS_REVERSE_TRAFFIC_STREAM_CAP": "direct:nomorals/agents/reverse/traffic.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_CALL_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_CARVED_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_CONVERSATION_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_HTTP_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_STRING_REF_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_REVERSE_VERIFY_MAX_TLS_CLAIMS": "direct:nomorals/agents/reverse/verify.py",
    "NM_AGENTS_ROLES_MISSION_CODING_MAX_ITERATIONS": "direct:nomorals/agents/roles/__init__.py",
    "NM_AGENTS_SUBAGENTS_MAX_PLAN_FILES": "direct:nomorals/agents/subagents.py",
    "NM_AGENTS_SWARM_BOARD_MAX_VERIFIER_WORKERS": "direct:nomorals/agents/swarm_board.py",
    "NM_WORKSPACE_MAX_RESTARTS": "direct:nomorals/workspace/vcpu.py",
    "NM_WORKSPACE_ROOM_MAX_DECISIONS": "direct:nomorals/workspace/rooms.py",
    "NM_WORKSPACE_ROOM_MAX_SLUG": "direct:nomorals/workspace/rooms.py",
    "NM_WORKSPACE_SCALE_DOWN_STEP": "direct:nomorals/workspace/workspace.py",
    "NM_WORKSPACE_SCALE_UP_STEP": "direct:nomorals/workspace/workspace.py",
    # Slice 31: second-tier areas + inline literals (30 keys).
    "NM_ANIME_JOURNAL_CAP": "direct:nomorals/anime/registered_sources.py",
    "NM_ANIME_LIST_CAP": "direct:nomorals/anime/service.py",
    "NM_ARCHIVE_MAX_LIST": "direct:nomorals/archives/safety.py",
    "NM_ARCHIVE_MAX_NEST_DEPTH": "direct:nomorals/archives/safety.py",
    "NM_HUB_RATE_LIMIT": "direct:nomorals/hub/server.py",
    "NM_PARTNER_MAX_PARTICIPANTS": "direct:nomorals/partner/chat_profile.py",
    "NM_PARTNER_MAX_TOPICS": "direct:nomorals/partner/chat_profile.py",
    "NM_PARTNER_TITLE_OVERLAY_CAP": "direct:nomorals/partner/chat_targets.py",
    "NM_STREAM_PAGE_LIMIT": "direct:nomorals/stream/_poll.py",
    "NM_STREAM_MAX_DRAIN_DEPTH": "direct:nomorals/stream/_poll.py",
    "NM_VISION_MAX_DIMENSION": "direct:nomorals/vision/seer.py",
    "NM_CHARACTERS_PENDING_CAP": "direct:nomorals/characters/learn.py",
    "NM_CHARACTERS_JOURNAL_CONTEXT_MAX_CHARS": "direct:nomorals/characters/learn.py",
    "NM_MEMORY_MAX_PER_TURN": "direct:nomorals/memory/extract.py",
    "NM_MEMORY_GUIDE_MAX_LINES": "direct:nomorals/memory/persona.py",
    "NM_MEMORY_CHUNK_MAX_CHARS": "direct:nomorals/memory/tiers.py",
    "NM_MISSIONS_RESULT_DIGEST_CAP": "direct:nomorals/missions/progress.py",
    "NM_MISSIONS_RESULT_STEP_CAP": "direct:nomorals/missions/progress.py",
    "NM_MUSEUM_UNPACKED_CAP": "direct:nomorals/museum/core.py",
    "NM_MUSEUM_ZIP_MAX_FILES": "direct:nomorals/museum/core.py",
    "NM_MUSEUM_ZIP_MAX_BYTES": "direct:nomorals/museum/core.py",
    "NM_WIKI_MAX_REVISIONS": "direct:nomorals/wiki/store.py",
    "NM_GOALS_SNAPSHOT_LIMIT": "direct:nomorals/goals/surface.py",
    "NM_COGNITION_MAX_SIGNATURE_LEN": "direct:nomorals/cognition/trajectories.py",
    "NM_COMPUTER_MAX_FRAMES_PER_SESSION": "direct:nomorals/computer/sessions.py",
    "NM_EXECBOX_MAX_OUTPUT": "direct:nomorals/execbox/__init__.py",
    "NM_STORAGE_ROUTER_TELEMETRY_MAX_GOAL_CHARS": "direct:nomorals/storage/router_telemetry.py",
    "NM_WORKSPACE_ROOM_MAX_TITLE_CHARS": "direct:nomorals/workspace/rooms.py",
    "NM_TUI_MAX_HISTORY": "direct:nomorals/tui/model.py",
    "NM_TUI_MAX_LINES": "direct:nomorals/tui/model.py",
    "NM_GOALS_BUNDLE_SCAN_LIMIT": "direct:nomorals/goals/providers.py",
    "NM_COGNITION_REPLAY_LIMIT": "direct:nomorals/cognition/calibration_loop.py",
    "NM_MISSIONS_MAX_STAGE_FAILURES": "direct:nomorals/missions/render_driver.py",
    # Slice 32: media (1) + accounts (2) + agents/trial (1) +
    # music_sources (2) + native (1) + research (1) + scheduler (1) +
    # triage (1) + training (2) + wisdom (1) + cmdline (2) + console
    # (1) + travel (6) + relay (1) + voice (5) + skills (1) + sync
    # (1) + arena (1) + impossible (2) + learn (2) = 35 keys.
    "NM_MEDIA_T5_MAX_TOKENS": "direct:nomorals/media/caps.py",
    "NM_ACCOUNTS_TEMPMAIL_MAX_BODY_CHARS": "direct:nomorals/accounts/temp_mail.py",
    "NM_ACCOUNTS_TEMPMAIL_MAX_MESSAGE_BYTES": "direct:nomorals/accounts/temp_mail.py",
    "NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT": "direct:nomorals/agents/trial/flow.py",
    "NM_MUSIC_RADIO_SAMPLE_MAX_BYTES": "direct:nomorals/music_sources/radio.py",
    "NM_MUSIC_RADIO_SAMPLE_MAX_SECONDS": "direct:nomorals/music_sources/radio.py",
    "NM_NATIVE_BIOMETRIC_MAX_DENIALS": "direct:nomorals/native/biometric.py",
    "NM_RESEARCH_MAX_REFINEMENTS": "direct:nomorals/research/pipeline.py",
    "NM_SCHEDULER_MAX_BACKFILL": "direct:nomorals/scheduler/unified_scheduler.py",
    "NM_TRIAGE_MAX_CANDIDATES_PER_ITEM": "direct:nomorals/triage/similarity.py",
    "NM_TRAINING_EVAL_MAX_SAMPLES": "direct:nomorals/training/backends/unsloth.py",
    "NM_TRAINING_EVAL_MAX_TOKENS": "direct:nomorals/training/backends/unsloth.py",
    "NM_WISDOM_MAX_INSTRUCTION_CHARS": "direct:nomorals/wisdom/practice.py",
    "NM_CMDLINE_ENV_LIST_CAP": "direct:nomorals/cmdline/commands/env.py",
    "NM_ANALYTICS_MAX_LIMIT": "direct:nomorals/cmdline/commands/analytics.py",
    "NM_CONSOLE_TERMUX_MAX_COLS": "direct:nomorals/console/termux.py",
    "NM_TRAVEL_NEAREST_AIRPORT_MAX_KM": "direct:nomorals/travel/tracking.py",
    "NM_TRAVEL_LANDED_NEAR_KM": "direct:nomorals/travel/tracking.py",
    "NM_TRAVEL_LOST_AFTER_MISSES": "direct:nomorals/travel/tracking.py",
    "NM_TRAVEL_LIVE_MAX_AGE_S": "direct:nomorals/travel/tracking.py",
    "NM_TRAVEL_TRACK_MAX_AGE_S": "direct:nomorals/travel/tracking.py",
    "NM_TRAVEL_TRACK_MAX_POINTS": "direct:nomorals/travel/tracking.py",
    "NM_RELAY_GITHUB_TITLE_MAX": "direct:nomorals/relay/content.py",
    "NM_VOICE_MODEL_BUNDLE_MAX_FORMAT_VERSION_LEN": "direct:nomorals/voice/model_bundle.py",
    "NM_VOICE_MODEL_BUNDLE_MAX_TOKEN_LEN": "direct:nomorals/voice/model_bundle.py",
    "NM_VOICE_MODEL_BUNDLE_MAX_NAME_LEN": "direct:nomorals/voice/model_bundle.py",
    "NM_VOICE_MODEL_BUNDLE_MAX_AUTHOR_LEN": "direct:nomorals/voice/model_bundle.py",
    "NM_VOICE_MODEL_BUNDLE_MAX_PASSWORD_LEN": "direct:nomorals/voice/model_bundle.py",
    "NM_SKILLS_DASHBOARD_MAX_FINDINGS": "direct:nomorals/skills/caps.py",
    "NM_ARENA_RESEARCHER_HOURS": "direct:nomorals/agents/arena_researcher/loop.py",
    "NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL": "direct:nomorals/impossible/library.py",
    "NM_IMPOSSIBLE_ABSTRACT_CAP": "direct:nomorals/impossible/library.py",
    "NM_LEARN_MAX_INTERVAL_DAYS": "direct:nomorals/learn/flashcards.py",
    "NM_LEARN_MAX_GAMETES": "direct:nomorals/learn/genetics.py",
    # Slice 33: tools (1) + mesh (1) + workspace (2) + ta (2) +
    # travel (1) + webgames (1) + relay (3) + games (2) + accounts
    # (1) + autonomy (1) + characters (2) + community (1) +
    # commitments (1) + decisions (1) + focus (1) + planning (4)
    # = 25 keys.
    "NM_TOOL_MAX_RESULT_CHARS": "direct:nomorals/tools/registry.py",
    "NM_MESH_MAX_PAYLOAD_BYTES": "direct:nomorals/mesh/tasks.py",
    "NM_WORKSPACE_INBOX_MAX_BYTES": "direct:nomorals/workspace/inbox.py",
    "NM_WORKSPACE_INBOX_MAX_FILE_BYTES": "direct:nomorals/workspace/inbox.py",
    "NM_TA_EVIDENCE_MAX_CHARS": "direct:nomorals/ta/caps.py",
    "NM_TA_MAX_BARS": "direct:nomorals/ta/caps.py",
    "NM_TRAVEL_REFRESH_MAX_ROWS": "direct:nomorals/travel/refresh.py",
    "NM_WEBGAMES_MAX_SLOTS": "direct:nomorals/webgames/runner.py",
    "NM_RELAY_BOARD_LIMIT": "direct:nomorals/relay/config.py",
    "NM_RELAY_REASON_CAP": "direct:nomorals/relay/config.py",
    "NM_RELAY_COMMENT_PREVIEW": "direct:nomorals/relay/config.py",
    "NM_GAMES_ONBOARDING_BOOST_CAP_XP": "direct:nomorals/games/onboarding.py",
    "NM_GAMES_ONBOARDING_BOOST_CAP_COINS": "direct:nomorals/games/onboarding.py",
    "NM_ACCOUNTS_MAX_LIST": "direct:nomorals/tools/accounts.py",
    "NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK": "autonomy.max_project_steps_per_tick",
    "NM_CHARACTERS_MAX_MEMORIES": "direct:nomorals/characters/character.py",
    "NM_CHARACTERS_MAX_REFLECTIONS": "direct:nomorals/characters/character.py",
    "NM_PARTY_TRACK_REQUEST_LIMIT": "direct:nomorals/community/parties.py",
    "NM_COMMITMENTS_MAX_LIST": "direct:nomorals/commitments/service.py",
    "NM_DECISIONS_MAX_LIST": "direct:nomorals/decisions/service.py",
    "NM_FOCUS_MAX_LIST": "direct:nomorals/focus/service.py",
    "NM_PLANNING_MAX_LIST": "direct:nomorals/planning/caps.py",
    "NM_PLANNING_MAX_MC_ITERATIONS": "direct:nomorals/planning/caps.py",
    "NM_PLANNING_MAX_MC_STEPS": "direct:nomorals/planning/caps.py",
    "NM_PLANNING_MAX_FAILURES": "direct:nomorals/planning/caps.py",
}


# Sentinel for "env var was set but empty" — callers treat this as "not set"
# and fall back to defaults instead of crashing on template placeholders.
_EMPTY: Any = object()


# Field name fragments that indicate a path value — empty strings for these
# mean "not set" (template placeholder), not a valid empty path.
_PATH_HINTS = ("path", "dir", "file", "home")


def _is_path_field(dotted: str) -> bool:
    """Does this config field hold a filesystem path?"""
    leaf = dotted.rsplit(".", 1)[-1].lower()
    return any(h in leaf for h in _PATH_HINTS)


def _coerce(value: str, target: type) -> Any:
    """Convert a string from env/TOML into the declared field type.

    Empty/whitespace-only strings mean "not set" for non-string types —
    returns the _EMPTY sentinel so callers can fall back to defaults
    instead of crashing on template placeholders like ``NM_FLOAT=``.
    String fields keep empty strings as-is (valid value, no crash).
    ``Optional[T]`` (``T | None``) coerces as ``T`` — without the
    unwrap an env ``NM_RUNTIME_USE_PROCESSES=false`` would land as
    the truthy string ``"false"``.
    """
    import types
    import typing

    if isinstance(target, types.UnionType) or (
            typing.get_origin(target) is typing.Union):
        non_none = [a for a in typing.get_args(target)
                    if a is not type(None)]
        if len(non_none) == 1:
            target = non_none[0]
    if target is not str and not value.strip():
        return _EMPTY
    if target is bool:
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on", "y"}:
            return True
        if lowered in {"0", "false", "no", "off", "n"}:
            return False
        raise ValueError(f"not a boolean: {value!r} "
                         "(expected 1/0, true/false, yes/no, on/off)")
    if target is int:
        return int(value)
    if target is float:
        return float(value)
    if target is list or getattr(target, "__origin__", None) is list:
        return [v.strip() for v in value.split(",") if v.strip()]
    if target is dict or getattr(target, "__origin__", None) is dict:
        import json

        return json.loads(value)
    return value


@cache
def _resolved_types(cls: type) -> dict[str, Any]:
    """Resolve a dataclass's annotations to real objects.

    ``from __future__ import annotations`` turns every annotation into a string, so
    ``fields(cls)[i].type`` is ``"LogSettings"`` rather than the class. Without this
    resolution, nested sections silently stay plain dicts.
    """
    import typing

    try:
        return typing.get_type_hints(cls)
    except Exception:  # pragma: no cover - unresolvable forward ref  # noqa: E104 - expected fallback
        return {f.name: f.type for f in fields(cls)}  # type: ignore[arg-type]


def _apply_dotted(root: dict[str, Any], dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node = root
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ConfigError(f"cannot set {dotted!r}: {part!r} is not a section")
    node[parts[-1]] = value


def _deep_merge(base: dict[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = dict(value) if isinstance(value, Mapping) else value
    return out


def _asdict(obj: Any, *, redact: bool = True) -> Any:
    """dataclasses.asdict with secret redaction."""
    if is_dataclass(obj):
        out: dict[str, Any] = {}
        for f in fields(obj):
            if f.name == "provenance":
                continue
            value = getattr(obj, f.name)
            if redact and _looks_secret(f.name) and isinstance(value, str) and value:
                out[f.name] = _mask(value)
            else:
                out[f.name] = _asdict(value, redact=redact)
        return out
    if isinstance(obj, dict):
        return {
            k: (_mask(v) if redact and _looks_secret(k) and isinstance(v, str) and v else _asdict(v, redact=redact))
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [_asdict(v, redact=redact) for v in obj]
    return obj


# The secret-name check ``_asdict`` uses — the same function as
# ``_is_secret_key`` below, under its older name. Both live in
# ``core.easyenv`` now (the easyenv.rs port's secret hygiene);
# config keeps the local names as aliases so call sites don't move.
_looks_secret = _is_secret_key


def _env_file_candidates(environ: Mapping[str, str],
                         default_home: str) -> list[Path]:
    """The .env files load_settings consults, in order. First existing wins.

    Home first: running inside a cloned/untrusted directory must not
    load that directory's .env. The CWD .env is loaded only with the
    explicit opt-in NM_LOAD_CWD_ENV=1.
    """
    env_home = environ.get("NM_HOME") or default_home
    home_env = Path(os.path.expanduser(env_home)) / ".env"
    if environ.get("NM_LOAD_CWD_ENV", "") in {"1", "true", "yes"}:
        return [home_env, Path.cwd() / ".env"]
    return [home_env]


def _read_env_file(environ: Mapping[str, str], default_home: str) -> dict[str, str]:
    """Parse the first existing .env candidate; {} when none exists."""
    for env_path in _env_file_candidates(environ, default_home):
        if env_path.is_file():
            return _parse_env_file(env_path)
    return {}


def _load_toml(path: Path) -> dict[str, Any]:
    import tomllib

    with path.open("rb") as fh:
        return tomllib.load(fh)


def _build(cls: type[T], data: Mapping[str, Any], path: str = "") -> T:
    """Construct a dataclass tree from a dict, coercing scalars and rejecting typos."""
    hints = _resolved_types(cls)
    kwargs: dict[str, Any] = {}
    valid = {f.name: f for f in fields(cls)}  # type: ignore[arg-type]
    for key, value in data.items():
        if key not in valid:
            raise ConfigError(f"unknown config key: {path}{key!r} (section {cls.__name__})")
        declared = hints.get(key, str)
        origin = getattr(declared, "__origin__", None)
        if isinstance(value, Mapping) and isinstance(declared, type) and is_dataclass(declared):
            kwargs[key] = _build(declared, value, path=f"{path}{key}.")
        elif isinstance(value, str) and origin not in (dict, list):
            # Optional[T] fields coerce as T (see _coerce unwrap).
            target = declared  # type: ignore[assignment]
            try:
                coerced = _coerce(value, target)
            except (ValueError, TypeError) as exc:
                raise ConfigError(f"invalid value for {path}{key!r}: {value!r} ({exc})") from exc
            if coerced is _EMPTY:
                # Empty string for a non-string field = not set; the
                # dataclass default applies. Never store the sentinel.
                continue
            kwargs[key] = coerced
        else:
            kwargs[key] = value
    return cls(**kwargs)  # type: ignore[call-arg]


def _settings_to_dict(settings: Settings) -> dict[str, Any]:
    from dataclasses import asdict

    data = asdict(settings)
    data.pop("provenance", None)
    return data


# ── LLM provider fallback warning ──────────────────────────────────────────

_NO_PROVIDER_MOCK_WARNING = (
    "WARNING: no llm.provider configured (NM_LLM_PROVIDER is unset and no "
    "provider is set in config) — Devon is running on the SCRIPTED MOCK "
    "provider, which serves canned replies, not a real model. Set a real "
    "provider, e.g. NM_LLM_PROVIDER=groq (with NM_GROQ_API_KEY), ollama, "
    "openai, openrouter, venice, or hf, in .env or the environment. To make "
    "startup fail instead when no provider is configured, set "
    "NM_LLM_REQUIRE_PROVIDER=1."
)


_NO_PROVIDER_MOCK_WARNED = False


def _warn_no_provider_mock() -> None:
    """Loud warning for the empty-provider → scripted-mock fallback.

    Once per process, on stderr only (a single channel): load_settings()
    is re-entered in a long-lived process — run_chat_bot loads settings
    directly while get_settings() reloads them on first use, and the
    learning/broker builders call get_settings() again — so without the
    guard the same warning printed on every re-load (four lines per
    boot in the 2026-12-10 log). Stderr is the channel because the
    warning must be visible before logging is configured; the logger
    call was the duplicate line.
    """
    global _NO_PROVIDER_MOCK_WARNED
    if _NO_PROVIDER_MOCK_WARNED:
        return
    _NO_PROVIDER_MOCK_WARNED = True
    print(_NO_PROVIDER_MOCK_WARNING, file=sys.stderr, flush=True)


_PROVIDER_KEY_WARNED: set[str] = set()


def _warn_provider_key_missing(provider: str, key_attr: str) -> None:
    """Loud warning for a configured provider with no credential.

    Once per provider per process, on stderr (same channel/reason as
    :func:`_warn_no_provider_mock`): Devon boots model-less — the
    chain builder skips this provider — instead of bricking on a
    missing key or silently serving the scripted mock.
    """
    if provider in _PROVIDER_KEY_WARNED:
        return
    _PROVIDER_KEY_WARNED.add(provider)
    print(
        f"WARNING: llm.provider {provider!r} is configured but "
        f"llm.{key_attr} is empty — that provider is skipped and Devon "
        "boots model-less (no silent mock; set the key, or "
        "llm.allow_mock_fallback=1 for the scripted mock, or "
        "NM_LLM_REQUIRE_PROVIDER=1 to make startup fail instead).",
        file=sys.stderr, flush=True)


def _flatten_leaves(node: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in node.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, Mapping):
            out.update(_flatten_leaves(value, prefix=f"{dotted}."))
        else:
            out[dotted] = value
    return out


def _masked_value(dotted: str, value: Any) -> Any:
    leaf = dotted.rsplit(".", 1)[-1]
    if isinstance(value, str) and value and _is_secret_key(leaf):
        return _mask(value)
    return value


def record_provenance(settings: "Settings", dotted: str, source: str,
                      value: Any) -> None:
    """Append one provenance entry (winner = last). Secrets masked."""
    settings.provenance.setdefault(dotted, []).append(
        {"source": source, "value": _masked_value(dotted, value)})


def explain_config(settings: "Settings", dotted: str) -> dict[str, Any]:
    """What is in effect for ``dotted`` and why: value, winning source,
    and every shadowed layer underneath it."""
    history = list(settings.provenance.get(dotted, []))
    value = settings.get(dotted, None)
    return {
        "key": dotted,
        "value": _masked_value(dotted, value),
        "source": history[-1]["source"] if history else "default (unrecorded)",
        "shadowed": history[:-1],
        "history": history,
    }


def config_truth(settings: "Settings | None" = None, *,
                 only_non_default: bool = True) -> dict[str, Any]:
    """The config-truth report: every key whose effective value came
    from somewhere other than the built-in default (or all keys),
    with provenance. Secrets masked."""
    root = settings or get_settings()
    keys: dict[str, Any] = {}
    for dotted in sorted(root.provenance):
        info = explain_config(root, dotted)
        if only_non_default and info["source"].startswith("default"):
            continue
        keys[dotted] = info
    return {
        "profile": root.profile,
        "home": root.home,
        "config_file": root.config_file or None,
        "keys": keys,
        "count": len(keys),
    }


def load_settings(
    config_file: str | os.PathLike[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    overrides: Mapping[str, Any] | None = None,
    use_env_file: bool = True,
) -> Settings:
    """Build a :class:`Settings` following the documented precedence.

    Every layer that sets a key is recorded in ``Settings.provenance``
    so status surfaces can tell the truth about what is in effect.
    """
    environ = dict(os.environ if env is None else env)
    provenance: dict[str, list[dict[str, Any]]] = {}

    def _record(dotted: str, source: str, value: Any) -> None:
        provenance.setdefault(dotted, []).append(
            {"source": source, "value": _masked_value(dotted, value)})

    def _record_layer(layer: Mapping[str, Any], source: str) -> None:
        for dotted, value in _flatten_leaves(layer).items():
            _record(dotted, source, value)

    # 1. defaults
    merged: dict[str, Any] = _settings_to_dict(Settings())
    _record_layer(merged, "default")

    # 2. .env file — parsed FIRST so NM_PROFILE from an env file can select
    # the profile preset. Values merge at step 5 with setdefault semantics:
    # real environment wins over the file. Track which keys came from the
    # file so provenance can say ".env:KEY" vs "env:KEY" truthfully.
    env_file_keys: set[str] = set()
    env_file_shadowed: dict[str, str] = {}
    env_file_path: Path | None = None
    if use_env_file:
        for candidate in _env_file_candidates(environ, merged["home"]):
            if candidate.is_file():
                env_file_path = candidate
                for key, value in _parse_env_file(candidate).items():
                    if key not in environ:
                        environ[key] = value
                        env_file_keys.add(key)
                    elif environ[key] != value:
                        # Real env wins, but provenance must still show
                        # the .env value it shadowed.
                        env_file_shadowed[key] = value
                break

    # 3. profile preset — layered over the defaults and UNDER the TOML file.
    profile = environ.get("NM_PROFILE") or merged.get("profile", "workstation")
    if profile not in PROFILES:
        raise ConfigError(
            f"unknown profile {profile!r}; expected one of {sorted(PROFILES)}"
        )
    merged = _deep_merge(merged, PROFILES[profile])
    _record_layer(PROFILES[profile], f"profile:{profile}")
    merged["profile"] = profile
    _record("profile",
            ".env:NM_PROFILE" if "NM_PROFILE" in env_file_keys
            else "env:NM_PROFILE" if environ.get("NM_PROFILE")
            else "default", profile)

    # 4. TOML config file. An explicitly named file that does not exist
    # is an error, not a silent ignore — the operator asked for it.
    candidates: list[Path] = []
    if config_file:
        explicit = Path(os.path.expanduser(str(config_file)))
        if not explicit.is_file():
            raise ConfigError(f"config file not found: {explicit}")
        candidates.append(explicit)
    else:
        home = Path(os.path.expanduser(environ.get("NM_HOME", merged["home"])))
        candidates += [home / "config.toml", Path.cwd() / "nomorals.toml"]
    for candidate in candidates:
        if candidate.is_file():
            toml_data = _load_toml(candidate)
            merged = _deep_merge(merged, toml_data)
            _record_layer(toml_data, f"toml:{candidate}")
            merged["config_file"] = str(candidate)
            _record("config_file", f"toml:{candidate}", str(candidate))
            break

    # 5. environment variables (NM_PROFILE already resolved; skip it here).
    # An empty value means "not set" for EVERY field type — a template
    # placeholder like NM_LLM_PROVIDER= must not erase a TOML value.
    for key, value in environ.items():
        if key == "NM_PROFILE":
            continue
        if key in _ENV_MAP:
            dotted = _ENV_MAP[key]
            if dotted.startswith("direct:"):
                continue
        elif key.startswith(_ENV_PREFIX):
            dotted = key[len(_ENV_PREFIX):].lower()
            if "." not in dotted:
                target = _find_field_path(Settings, dotted)
                if target is None:
                    continue
                dotted = target
        else:
            continue
        if not str(value).strip():
            continue  # empty env var = not set, keep lower layers
        field_type = _find_field_type(Settings, dotted)
        coerced: Any = value
        if field_type is not None:
            try:
                coerced = _coerce(value, field_type)
            except (ValueError, TypeError) as exc:
                raise ConfigError(
                    f"invalid value for {key} ({dotted}): {value!r} ({exc})"
                ) from exc
            if coerced is _EMPTY:
                continue
        _apply_dotted(merged, dotted, coerced)
        if key in env_file_shadowed:
            _record(dotted, f".env:{key} (shadowed by env)",
                    env_file_shadowed[key])
        source = (f".env:{key}" if key in env_file_keys else f"env:{key}")
        _record(dotted, source, coerced)

    # 6. explicit overrides
    if overrides:
        for key, value in overrides.items():
            _apply_dotted(merged, key, value)
            _record(key, "override", value)

    # 6b. Belt-and-suspenders: home must never be empty (would resolve to cwd).
    if not merged.get("home", "").strip():
        merged["home"] = "~/.nomorals"
        _record("home", "runtime:home-fixup", merged["home"])

    settings = _build(Settings, merged)
    settings.provenance = provenance
    before_url = settings.llm.hf_base_url
    _heal_retired_urls(settings)
    if settings.llm.hf_base_url != before_url:
        record_provenance(settings, "llm.hf_base_url",
                          "runtime:retired-url-heal", settings.llm.hf_base_url)
    if not (settings.llm.provider or "").strip():
        if not settings.llm.require_provider:
            settings = replace(
                settings,
                llm=replace(
                    settings.llm, provider="mock", mock_fallback_active=True),
            )
            record_provenance(settings, "llm.provider",
                              "runtime:mock-fallback", "mock")
            _warn_no_provider_mock()
    elif (settings.llm.provider or "").strip().lower() in {"mock", "offline", "test"}:
        settings = replace(
            settings,
            llm=replace(settings.llm, allow_mock_fallback=True),
        )
    _validate(settings)
    return settings


# Retired endpoints map onto their live successors so an old .env keeps
# working instead of failing at runtime with 410s.
_RETIRED_URLS = {
    "https://api-inference.huggingface.co": "https://router.huggingface.co/hf-inference",
    "http://api-inference.huggingface.co": "https://router.huggingface.co/hf-inference",
    "https://api-inference.huggingface.co/": "https://router.huggingface.co/hf-inference",
}


def _heal_retired_urls(settings: Settings) -> None:
    """Rewrite decommissioned endpoints in place (config-hygiene pass)."""
    llm = settings.llm
    raw = (llm.hf_base_url or "").strip().rstrip("/")
    if not raw:
        llm.hf_base_url = _RETIRED_URLS["https://api-inference.huggingface.co"]
        return
    try:
        from urllib.parse import urlparse

        host = (urlparse(raw).hostname or "").lower()
    except Exception:  # noqa: BLE001
        host = ""
    if host == "api-inference.huggingface.co":
        llm.hf_base_url = _RETIRED_URLS["https://api-inference.huggingface.co"]


def _find_field_path(root: type, name: str) -> str | None:
    """Locate a bare field name inside the settings tree; returns a dotted path.

    Accepts both the bare name (``daily_model_calls``) and a section-prefixed
    spelling (``autonomy_daily_model_calls`` — how flattened env vars arrive,
    e.g. ``NM_AUTONOMY_DAILY_MODEL_CALLS``), since section and field names use
    underscores too.
    """
    for f in fields(root):  # type: ignore[arg-type]
        if f.name == name:
            return name
    hints = _resolved_types(root)
    for f in fields(root):  # type: ignore[arg-type]
        ftype = hints.get(f.name)
        if isinstance(ftype, type) and is_dataclass(ftype):
            sub = _find_field_path(ftype, name)
            if sub:
                return f"{f.name}.{sub}"
            # section-prefix form: "<section>_<rest>"
            if name.startswith(f.name + "_"):
                rest = _find_field_path(ftype, name[len(f.name) + 1:])
                if rest:
                    return f"{f.name}.{rest}"
    return None


def _find_field_type(root: type, dotted: str) -> type | None:
    """Find the type of a field given its dotted path."""
    parts = dotted.split(".")
    current = root
    hints = _resolved_types(current)

    for i, part in enumerate(parts):
        # Find the field in current dataclass
        found = False
        for f in fields(current):  # type: ignore[arg-type]
            if f.name == part:
                ftype = hints.get(part)
                if ftype is None:
                    return None

                # If this is the last part, return the type
                if i == len(parts) - 1:
                    return ftype

                # Otherwise, descend into the nested dataclass
                if isinstance(ftype, type) and is_dataclass(ftype):
                    current = ftype
                    hints = _resolved_types(current)
                    found = True
                    break
                else:
                    return None  # Not a dataclass, can't descend

        if not found:
            return None

    return None


def _validate(settings: Settings) -> None:
    # 0 = auto (template: "Thread pool size (0 = cpu_count)"). Resolve to a
    # real positive count BEFORE the >= 1 check below, so 0 genuinely means
    # auto exactly like concurrency.processes == 0 does — it must never
    # survive as 0, and negatives are still rejected by the check.
    if settings.concurrency.threads == 0:
        settings.concurrency.threads = max(1, os.cpu_count() or 1)
    problems: list[str] = []
    if settings.storage.synchronous not in {"OFF", "NORMAL", "FULL", "EXTRA"}:
        problems.append("storage.synchronous must be OFF|NORMAL|FULL|EXTRA")
    # keep <= 0 is unlimited (BackupManager.rotate no-ops), never delete-all.
    if settings.concurrency.threads < 1:
        problems.append("concurrency.threads must be >= 1")
    if settings.concurrency.max_subagents < 0:
        problems.append("concurrency.max_subagents must be >= 0 (0 = unlimited)")
    if settings.concurrency.network_permits < 1:
        problems.append("concurrency.network_permits must be >= 1")
    if settings.concurrency.disk_permits < 1:
        problems.append("concurrency.disk_permits must be >= 1")
    if settings.budget.wall_seconds < 0:
        problems.append("budget.wall_seconds must be >= 0 (0 = unlimited)")
    if settings.budget.tokens < 0:
        problems.append("budget.tokens must be >= 0")
    if settings.budget.retries < 0:
        problems.append("budget.retries must be >= 0")
    if settings.storage.busy_timeout_ms < 0:
        problems.append("storage.busy_timeout_ms must be >= 0")
    if settings.storage.backend not in {"sqlite", "mongo"}:
        problems.append("storage.backend must be sqlite|mongo")
    if settings.backup.interval_seconds != 0 and settings.backup.interval_seconds < 60:
        problems.append("backup.interval_seconds must be 0 (off) or >= 60")
    if settings.storage.housekeeping_interval_seconds < 0:
        problems.append("storage.housekeeping_interval_seconds must be >= 0 (0 = off)")
    for _field in ("housekeeping_queue_retention_seconds",
                   "housekeeping_blob_trash_retention_seconds",
                   "housekeeping_blob_tmp_older_than_seconds",
                   "housekeeping_analytics_exports_retention_seconds"):
        if getattr(settings.storage, _field) < 0:
            problems.append(f"storage.{_field} must be >= 0 (0 = keep forever)")
    if settings.backup.interval_seconds < 0:
        problems.append("backup.interval_seconds must be >= 0 (0 = no scheduled backup)")
    if settings.memory.recall_limit < 0:
        problems.append("memory.recall_limit must be >= 0 (0 = unlimited)")
    if settings.embedding.dimensions < 16:
        problems.append("embedding.dimensions must be >= 16")
    if settings.memory.context_budget_tokens < 0:
        problems.append("memory.context_budget_tokens must be >= 0 (0 = unlimited)")
    if settings.api.port < 1 or settings.api.port > 65535:
        problems.append("api.port out of range")
    # CR-3: a non-loopback bind with no auth token is a startup failure,
    # not a warning — unauthenticated LAN exposure.
    _api_host = (settings.api.host or "").strip().lower()
    _loopback = _api_host in {"127.0.0.1", "::1", "localhost", ""} or _api_host.startswith("127.")
    _bind_mode = (getattr(settings.api, "bind_mode", "loopback") or "loopback").strip().lower()
    if _bind_mode not in {"loopback", "token", "open"}:
        problems.append(f"api.bind_mode must be loopback|token|open; got {_bind_mode!r}")
    elif not _loopback and _bind_mode == "loopback":
        problems.append(
            f"api.host is non-loopback ({settings.api.host!r}) but "
            "api.bind_mode is 'loopback'; bind 127.0.0.1 or set "
            "bind_mode='token' (with api.token) / 'open' (with "
            "NM_API_ALLOW_OPEN=1)")
    elif not _loopback and _bind_mode == "token" and not (settings.api.token or "").strip():
        problems.append(
            "api.host is non-loopback "
            f"({settings.api.host!r}) with no api.token configured; "
            "refusing to start unauthenticated on a non-loopback "
            "interface (bind 127.0.0.1 or set NM_API_TOKEN)")
    elif not _loopback and _bind_mode == "open" and os.environ.get("NM_API_ALLOW_OPEN", "") not in {"1", "true", "yes"}:
        problems.append(
            "api.bind_mode='open' with a non-loopback host requires the "
            "explicit env opt-in NM_API_ALLOW_OPEN=1")
    # LLM provider settings: catch typos and nonsense values at load time
    # instead of failing silently at runtime with "no model is answering".
    _KNOWN_PROVIDERS = {
        "mock", "offline", "test",
        "ollama", "ollama_native",
        "groq", "openrouter", "venice",
        "anthropic", "claude", "gemini", "deepseek",
        "openai", "openai_compat", "vllm", "lmstudio", "ollama_compat",
        "hf", "hf_serverless", "huggingface", "hf_endpoint",
        "llama_cpp", "llamacpp", "gguf",
        "ocr", "tesseract",
    }
    provider = (settings.llm.provider or "").strip().lower()
    if not provider:
        # Empty provider is only a hard error in strict mode
        # (NM_LLM_REQUIRE_PROVIDER=1). Otherwise load_settings() has
        # already fallen back to the scripted mock with a loud warning
        # (or the caller built the tree by hand, in which case the
        # router boots model-less / mock-fallback, not with a crash).
        if settings.llm.require_provider:
            problems.append(
                "llm.provider must not be empty "
                "(NM_LLM_REQUIRE_PROVIDER=1 is set; unset it to fall back "
                "to the scripted mock with a warning, or set "
                "NM_LLM_PROVIDER)")
    elif provider not in _KNOWN_PROVIDERS:
        problems.append(
            f"llm.provider {provider!r} is not a known provider "
            f"(known: {', '.join(sorted(_KNOWN_PROVIDERS))})"
        )
    for fb in settings.llm.fallback_chain or []:
        if (fb or "").strip().lower() not in _KNOWN_PROVIDERS:
            problems.append(f"llm.fallback_chain contains unknown provider {fb!r}")
    # Provider-key cross-check: a non-local, non-mock provider with no
    # credential is a hard error ONLY in strict mode
    # (llm.require_provider), mirroring the empty-provider rule above.
    # Otherwise Devon still boots model-less: the chain builder skips
    # the credential-less provider (it could only fail at call time),
    # and the scripted mock serves only on explicit opt-in
    # (llm.allow_mock_fallback) — never silently, and a missing key
    # never bricks the whole system (games/commands/group systems
    # need no model).
    _provider_key = {
        "groq": "groq_api_key",
        "openrouter": "openrouter_api_key",
        "venice": "venice_api_key",
        "openai": "openai_api_key",
        "hf": "hf_token",
        "hf_serverless": "hf_token",
        "huggingface": "hf_token",
        "hf_endpoint": "hf_token",
        "anthropic": "anthropic_api_key",
        "claude": "anthropic_api_key",
        "deepseek": "deepseek_api_key",
        "gemini": "gemini_api_key",
    }
    _key_attr = _provider_key.get(provider)
    if _key_attr and not (getattr(settings.llm, _key_attr, "") or "").strip():
        if settings.llm.require_provider:
            problems.append(
                f"llm.provider {provider!r} requires "
                f"llm.{_key_attr} to be set (non-empty) "
                "(NM_LLM_REQUIRE_PROVIDER=1 is set; unset it to boot "
                "model-less instead)")
        else:
            _warn_provider_key_missing(provider, _key_attr)
    if settings.llm.timeout <= 0:
        problems.append("llm.timeout must be > 0")
    if settings.chat.webhook_port < 0 or settings.chat.webhook_port > 65535:
        problems.append("chat.webhook_port out of range")
    if settings.chat.telegram_bot_token and not settings.chat.telegram_bot_token.strip():
        problems.append("chat.telegram_bot_token is blank (set a real token or leave it unset)")
    if settings.chat.telegram_personal_bot_token and not settings.chat.telegram_personal_bot_token.strip():
        problems.append("chat.telegram_personal_bot_token is blank (set a real token or leave it unset)")
    weight_sum = sum(settings.memory.weights.values())
    if weight_sum <= 0:
        problems.append("memory.weights must sum to a positive value")
    if any(w < 0 for w in settings.memory.weights.values()):
        problems.append("memory.weights must not contain negative values")
    import math as _math
    if any(not _math.isfinite(w) for w in settings.memory.weights.values()):
        problems.append("memory.weights must be finite (no nan/inf)")
    _mem_modes = {
        "weight_mode": {"floor-ceiling", "floor-only", "ceiling-only",
                        "unbounded", "frozen"},
        "weight_audit_mode": {"db", "memory", "off"},
        "trust_mode": {"strict", "legacy", "explicit", "permissive"},
        "trust_explicit_mode": {"honor", "ignore", "downgrade-only"},
        "tombstone_mode": {"archive", "metadata-only", "quarantine", "none"},
        "consolidate_forget_mode": {"tombstoned", "dry-run",
                                    "confirm-required", "additive-only",
                                    "legacy"},
        "correction_mode": {"supersede", "in-place"},
        "rehearsal_mode": {"spaced", "access-only", "off"},
        "maintenance_curation_mode": {"off", "dedup-only", "full"},
        "consolidation_summarizer_mode": {"auto", "llm", "extractive"},
        "total_recall_ingest_mode": {"everything", "owner-only",
                                     "no-channels", "no-groups",
                                     "addressed-only", "off"},
        "total_recall_cross_chat_mode": {"unified", "per-chat-only"},
        "total_recall_provenance_mode": {"silent", "always", "never"},
    }
    for _field, _allowed in _mem_modes.items():
        _val = str(getattr(settings.memory, _field, "") or "").strip().lower()
        if _val not in _allowed:
            problems.append(
                f"memory.{_field} must be one of "
                f"{'|'.join(sorted(_allowed))}; got {_val!r}")
    if settings.memory.weight_floor < 0 or settings.memory.weight_ceiling <= 0:
        problems.append("memory.weight_floor/ceiling out of range")
    if settings.memory.weight_floor > settings.memory.weight_ceiling:
        problems.append("memory.weight_floor must be <= weight_ceiling")
    _prov = getattr(settings, "provisioning", None)
    if _prov is not None:
        for _f, _allowed in {
            "profile_gate": {"respect", "force"},
            "verify_depth": {"quick", "smoke", "full"},
            "purge_mode": {"bytes", "rows", "both"},
            "auto_provision": {"off", "ask", "auto"},
            "house_binding": {"binding", "tier"},
            "ace_weights": {"install", "defer"},
        }.items():
            _v = str(getattr(_prov, _f, "") or "").strip().lower()
            if _v not in _allowed:
                problems.append(f"provisioning.{_f} must be one of {'|'.join(sorted(_allowed))}; got {_v!r}")
        # 0 = unlimited (no cap): the env path in tools/models_provision
        # already permits it, and the docs promise it — the validator
        # must not reject the value the docs bless.
        if int(getattr(_prov, "concurrency", 1) or 0) < 0:
            problems.append("provisioning.concurrency must be >= 0")
    if problems:
        raise ConfigError("invalid configuration: " + "; ".join(problems))


# ── Diff & schema ──────────────────────────────────────────────────────────────

def diff_settings(old: Settings, new: Settings,
                  *, redact: bool = True) -> list[dict[str, Any]]:
    """Dotted-path diff between two Settings trees.

    Returns ``[{"path": "llm.timeout", "old": 120.0, "new": 30.0}, …]``,
    sorted by path. Lists and scalars compare wholesale; nested sections
    recurse. Secret-looking values are masked when ``redact`` (the default),
    so the diff is safe to log and show to operators.
    """
    old_d = _asdict(old, redact=False)
    new_d = _asdict(new, redact=False)
    out: list[dict[str, Any]] = []

    def _show(path: str, value: Any) -> Any:
        if redact and _looks_secret(path.rsplit(".", 1)[-1]) and isinstance(value, str) and value:
            return _mask(value)
        return value

    def _walk(o: Any, n: Any, prefix: str) -> None:
        if isinstance(o, dict) and isinstance(n, dict):
            for key in sorted(set(o) | set(n)):
                _walk(o.get(key), n.get(key),
                      f"{prefix}.{key}" if prefix else key)
            return
        if o != n:
            out.append({"path": prefix, "old": _show(prefix, o),
                        "new": _show(prefix, n)})

    _walk(old_d, new_d, "")
    return out


def _type_label(tp: Any) -> str:
    """Human-readable label for a resolved field type."""
    if tp is None:
        return "any"
    origin = getattr(tp, "__origin__", None)
    if origin in (list,):
        args = getattr(tp, "__args__", ())
        inner = _type_label(args[0]) if args else "any"
        return f"list[{inner}]"
    if origin in (dict,):
        return "dict"
    if isinstance(tp, type):
        if is_dataclass(tp):
            return tp.__name__
        return tp.__name__
    return str(tp)


def config_schema() -> dict[str, Any]:
    """JSON-serializable schema of every settings section and field.

    Powers ``nm config schema`` / generated docs: each section maps to its
    fields, each field carrying its type label, default, and whether it
    looks like a secret. No values from a live Settings are included.
    """
    blank = _settings_to_dict(Settings())
    hints = _resolved_types(Settings)
    sections: dict[str, Any] = {}
    for f in fields(Settings):
        ftype = hints.get(f.name)
        if isinstance(ftype, type) and is_dataclass(ftype):
            sub_hints = _resolved_types(ftype)
            fd: dict[str, Any] = {}
            for sf in fields(ftype):
                if sf.default is not MISSING:
                    default = sf.default
                elif sf.default_factory is not MISSING:  # type: ignore[misc]
                    try:
                        default = sf.default_factory()  # type: ignore[misc]
                    except Exception:  # noqa: BLE001
                        default = None
                else:
                    default = None
                try:
                    import json as _json
                    _json.dumps(default)
                except (TypeError, ValueError):
                    default = str(default)
                fd[sf.name] = {
                    "type": _type_label(sub_hints.get(sf.name)),
                    "default": default,
                    "secret": _looks_secret(sf.name),
                }
            sections[f.name] = {"fields": fd}
        else:
            default = blank.get(f.name)
            sections[f.name] = {
                "type": _type_label(ftype),
                "default": default,
                "secret": _looks_secret(f.name),
            }
    return {"sections": sections,
            "profiles": sorted(PROFILES),
            "env_prefix": _ENV_PREFIX}


# ── Hot reload ─────────────────────────────────────────────────────────────────

class ConfigWatcher:
    """Hot-reload Settings when config sources change on disk.

    Uses ``watchfiles`` when installed (efficient, Rust-backed); otherwise
    falls back to an mtime-polling daemon thread — the same degrade path
    uvicorn uses. Change bursts are debounced; the loader runs, and the new
    Settings only replaces the old one when it builds AND validates cleanly
    (validate-before-swap: a broken edit is logged and the running config
    stays live). Reloads are atomic-write safe: a half-written TOML is
    retried once before being treated as an error.

    ``loader`` is a zero-arg callable returning Settings (usually a
    ``functools.partial(load_settings, ...)``). ``on_change(old, new,
    changed)`` receives the diff list from :func:`diff_settings`.
    """

    def __init__(
        self,
        loader: Any,
        paths: Iterable[str | os.PathLike[str]],
        *,
        on_change: Any = None,
        on_error: Any = None,
        debounce_s: float = 0.75,
        poll_interval_s: float = 2.0,
        use_watchfiles: bool = True,
        logger: Any = None,
    ) -> None:
        from pathlib import Path as _Path
        self._loader = loader
        self._paths = [_Path(p).expanduser() for p in paths]
        self._on_change = on_change
        self._on_error = on_error
        self._debounce_s = max(0.05, debounce_s)
        self._poll_interval_s = max(0.25, poll_interval_s)
        self._use_watchfiles = use_watchfiles
        self._log = logger
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._current: Settings | None = None
        self._reloads = 0
        self._failures = 0
        self._last_changed: list[dict[str, Any]] = []

    # -- state -----------------------------------------------------------------
    @property
    def current(self) -> Settings | None:
        with self._lock:
            return self._current

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def watched_paths(self) -> list[str]:
        return [str(p) for p in self._paths]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "paths": self.watched_paths,
                "reloads": self._reloads,
                "failures": self._failures,
                "last_changed": list(self._last_changed),
            }

    # -- lifecycle ---------------------------------------------------------------
    def start(self) -> ConfigWatcher:
        """Start the watcher thread. Idempotent; primes the baseline first."""
        if self.running:
            return self
        self._prime()
        # Generation-scoped stop: a previous watcher still alive after
        # a stop() join timeout must not be revived by clearing its
        # event, nor twinned by a second watcher.
        import threading as _threading
        self._stop = _threading.Event()
        self._thread = _threading.Thread(
            target=self._run, args=(self._stop,),
            name="config-watcher", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the watcher thread. Never raises."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=timeout)
            except Exception:  # noqa: BLE001
                pass
        if thread is not None and not thread.is_alive():
            self._thread = None

    def _prime(self) -> None:
        try:
            with self._lock:
                self._current = self._loader()
        except Exception:  # noqa: BLE001 - loader errors surface on reload
            pass

    # -- watching ------------------------------------------------------------------
    def _run(self, stop: Any = None) -> None:
        stop = stop if stop is not None else self._stop
        if self._use_watchfiles:
            try:
                from watchfiles import watch as _watch
            except Exception:  # noqa: BLE001 - degrade to polling
                _watch = None
            if _watch is not None:
                try:
                    self._run_watchfiles(_watch, stop)
                    return
                except Exception:  # noqa: BLE001 - degrade to polling
                    logging.getLogger(__name__).warning("config watchfiles loop failed; "
                                 "falling back to polling", exc_info=True)
        self._run_poll(stop)

    def _run_watchfiles(self, _watch: Any, stop: Any = None) -> None:
        stop = stop if stop is not None else self._stop
        existing = [str(p) for p in self._paths if p.exists()]
        if not existing:
            self._run_poll(stop)
            return
        for _changes in _watch(*existing, stop_event=stop,
                               debounce=int(self._debounce_s * 1000),
                               raise_interrupt=False):
            if stop.is_set():
                break
            try:
                self._maybe_reload()
            except Exception:  # noqa: BLE001 - watcher must not die
                logging.getLogger(__name__).exception("config reload failed")

    def _run_poll(self, stop: Any = None) -> None:
        stop = stop if stop is not None else self._stop
        import time as _time
        mtimes = self._mtimes()
        while not stop.wait(self._poll_interval_s):
            try:
                now = self._mtimes()
                if now != mtimes:
                    mtimes = now
                    _time.sleep(self._debounce_s)  # coalesce save bursts
                    if stop.is_set():
                        break
                    mtimes = self._mtimes()  # re-read after debounce
                    self._maybe_reload()
            except Exception:  # noqa: BLE001 - watcher must not die
                logging.getLogger(__name__).exception("config poll/reload failed")

    def _mtimes(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for p in self._paths:
            try:
                out[str(p)] = p.stat().st_mtime_ns if p.exists() else -1
            except OSError:
                out[str(p)] = -1
        return out

    # -- reload --------------------------------------------------------------------
    def _maybe_reload(self) -> bool:
        """Reload, validate, and swap. True when the live config changed."""
        import time as _time
        new: Settings | None = None
        last_exc: Exception | None = None
        for _ in range(2):  # retry once: tolerate a half-written TOML
            try:
                new = self._loader()
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001 - validate-before-swap
                last_exc = exc
                _time.sleep(0.2)
        with self._lock:
            old = self._current
        if new is None:
            with self._lock:
                self._failures += 1
            self._emit_error(last_exc)
            return False
        if old is not None and not diff_settings(old, new, redact=False):
            return False  # mtime moved, content identical
        changed = diff_settings(old, new) if old is not None else []
        with self._lock:
            self._current = new
            self._reloads += 1
            self._last_changed = changed
        self._emit_change(old, new, changed)
        return True

    def reload_now(self) -> list[dict[str, Any]]:
        """Force a reload check immediately; returns the diff (maybe empty)."""
        self._maybe_reload()
        with self._lock:
            return list(self._last_changed)

    def _emit_change(self, old: Settings | None, new: Settings,
                     changed: list[dict[str, Any]]) -> None:
        if self._on_change is not None:
            try:
                self._on_change(old, new, changed)
            except Exception:  # noqa: BLE001 - callbacks never break reloads
                if self._log:
                    self._log.exception("config on_change callback failed")
        elif self._log:
            paths = ", ".join(c["path"] for c in changed) or "(no changes)"
            self._log.info("config reloaded: %s", paths)

    def _emit_error(self, exc: Exception | None) -> None:
        if self._on_error is not None:
            try:
                self._on_error(exc)
            except Exception:  # noqa: BLE001
                pass
        elif self._log and exc is not None:
            self._log.warning("config reload failed (keeping old config): %s", exc)


def watch_settings(*, config_file: str | os.PathLike[str] | None = None,
                   env: Mapping[str, str] | None = None,
                   overrides: Mapping[str, Any] | None = None,
                   on_change: Any = None, on_error: Any = None,
                   logger: Any = None, **watch_kw: Any) -> tuple[Settings, ConfigWatcher]:
    """Load settings once and return ``(settings, watcher)``.

    The watcher tracks the TOML file that was actually loaded plus the .env
    candidates, and hot-reloads on change. Call ``watcher.start()`` to arm
    it; ``watcher.current`` always holds the latest validated Settings.
    """
    from functools import partial
    settings = load_settings(config_file=config_file, env=env,
                             overrides=overrides)
    paths: list[str] = []
    if settings.config_file:
        paths.append(settings.config_file)
    else:
        base_env = dict(os.environ if env is None else env)
        paths.extend(str(p) for p in _env_file_candidates(
            base_env, settings.home))
    paths.extend(str(p) for p in _env_file_candidates(
        dict(os.environ if env is None else env), settings.home))
    # de-dupe, keep order
    seen: set[str] = set()
    paths = [p for p in paths if not (p in seen or seen.add(p))]
    loader = partial(load_settings, config_file=config_file, env=env,
                     overrides=overrides)
    watcher = ConfigWatcher(loader, paths, on_change=on_change,
                            on_error=on_error, logger=logger, **watch_kw)
    return settings, watcher


def start_global_watcher(*, on_change: Any = None, on_error: Any = None,
                         logger: Any = None, **kwargs: Any) -> ConfigWatcher:
    """Load, publish process-wide, and hot-reload the global settings.

    ``kwargs`` pass through to :func:`load_settings` (``config_file``,
    ``env``, ``overrides``). The default ``on_change`` swaps the global via
    :func:`set_settings` so :func:`get_settings` always returns the latest
    validated config.
    """
    def _default_on_change(_old: Settings, new: Settings,
                           changed: list[dict[str, Any]]) -> None:
        set_settings(new)

    settings, watcher = watch_settings(
        on_change=on_change or _default_on_change,
        on_error=on_error, logger=logger, **kwargs)
    set_settings(settings)
    watcher.start()
    return watcher


# ── Process-wide accessor ──────────────────────────────────────────────────────

_settings: Settings | None = None


def get_settings() -> Settings:
    """Return the process-wide settings, loading them on first use."""
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def set_settings(settings: Settings) -> None:
    global _settings
    _settings = settings


def reset_settings() -> None:
    """Forget the cached settings (used by tests)."""
    global _settings, _NO_PROVIDER_MOCK_WARNED
    _settings = None
    # A test that reloads settings with an empty provider must see the
    # mock-fallback warning again; in production the flag stays set for
    # the life of the process. The per-provider missing-key warning
    # registry resets with it — same once-per-process law, same seam,
    # or chunk order decides whether the warning is observable.
    _NO_PROVIDER_MOCK_WARNED = False
    _PROVIDER_KEY_WARNED.clear()


def env_var_path(env_var: str) -> str | None:
    """Convert an environment variable name to its dotted config path.

    Returns None when the variable maps to no real config field.
    
    Examples:
        env_var_path("NM_HOME") -> "home"
        env_var_path("NM_CHAT_MEDIA_IN_GROUPS") -> "chat.media_in_groups"
        env_var_path("HF_TOKEN") -> "llm.hf_token"
    """
    # Check explicit map first. A ``direct:`` entry names a module
    # that reads the variable itself — there is no Settings field,
    # so the config path is None (direct_env_consumer answers the
    # other question). Returning the direct: marker here made
    # dead-knob pins (NM_MASTODON_TOKEN) read as mapped settings.
    if env_var in _ENV_MAP:
        target = _ENV_MAP[env_var]
        return None if target.startswith(_DIRECT_PREFIX) else target

    # Strip NM_ prefix if present
    if env_var.startswith("NM_"):
        remainder = env_var[3:]  # Strip "NM_"
    else:
        remainder = env_var

    # Validate against the real settings tree: an NM_FOO_BAR that matches no
    # field must resolve to None (silently-ignored env vars were the bug
    # this guard exists to catch).
    return _find_field_path(Settings, remainder.lower())


# ── Env-key audit (doctor) ─────────────────────────────────────────────────
#
# The doctor's config audit (infra spec §8.1) answers one question for
# every NM_* key the operator has set: does it DO anything? Three honest
# outcomes exist:
#
# - mapped:  the key lands on a Settings field (via _ENV_MAP or the
#            generic field search) and load_settings applies it.
# - direct:  no Settings field — a module reads the variable itself at
#            runtime. Either registered explicitly in _ENV_MAP as
#            "direct:<module>", or discovered by scanning the package
#            for the literal key in a consumption position.
# - ignored: set, but nothing reads it. Always a bug (owner typo, a
#            renamed key, or a documented key that was never wired).

_DIRECT_PREFIX = "direct:"


def dotted_path_exists(dotted: str) -> bool:
    """True when ``dotted`` resolves to a real field on the Settings tree."""
    node: type = Settings
    parts = dotted.split(".")
    for i, part in enumerate(parts):
        names = {f.name for f in fields(node)}  # type: ignore[arg-type]
        if part not in names:
            return False
        if i == len(parts) - 1:
            return True
        ftype = _resolved_types(node).get(part)
        if not (isinstance(ftype, type) and is_dataclass(ftype)):
            return False
        node = ftype
    return False


@lru_cache(maxsize=1)
def _direct_env_readers() -> dict[str, str]:
    """Map env key -> first module (repo-relative path) that reads it.

    AST scan of the ``nomorals`` package for key-shaped string constants
    in consumption positions: call arguments, Load subscripts, dict
    keys/values, tuple/list/set literals, assignments, and comparisons.
    Comments and docstrings never appear in those positions, so a key
    that is only *mentioned* in prose does not count as read. This
    module itself is excluded — it is the registry, not a consumer.
    """
    import ast
    import re

    key_re = re.compile(r"^(?:NM|HF)_[A-Z0-9_]+$")
    # Text prefilter: a key-shaped constant must appear in the source
    # text, so files without one never need parsing.  The package is
    # ~4,000 files / 94 MB of Python; parsing all of it (and, in the
    # old implementation, re-walking every consumption node's whole
    # subtree — quadratic per file) made this audit alone exceed a
    # 300 s wall clock under load and timed out whole suite chunks
    # (wave 67).  Semantics are unchanged: same consumption
    # positions, same first-module-wins order.
    # A constant whose whole value is a key is quoted in the source
    # ('NM_X' / "NM_X" / f'NM_X'), or is a whole f-string segment
    # (f"NM_X{...}" / f"{...}NM_X").  Anything else mentioning a
    # key is prose, a comment, or a longer string — never a reader.
    key_text_re = re.compile(
        rb"""["'](?:NM|HF)_[A-Z0-9_]+["']"""
        rb"""|[}"'](?:NM|HF)_[A-Z0-9_]+[{]"""
        rb"""|[}](?:NM|HF)_[A-Z0-9_]+["']""")
    package = Path(__file__).resolve().parent.parent
    repo_root = package.parent
    self_path = Path(__file__).resolve()
    readers: dict[str, str] = {}

    def scan(tree: ast.AST) -> set[str]:
        """Key constants under a consumption position, one pass.

        A constant counts iff some ancestor puts it in a consumption
        slot (call arg/kwarg, Load subscript slice, dict key/value,
        tuple/list/set element, assignment value, comparison side);
        the flag propagates down from that slot, which is exactly
        the old collect()-walks-the-subtree rule without re-walking.
        """
        found: set[str] = set()
        stack: list[tuple[ast.AST, bool]] = [(tree, False)]
        while stack:
            node, consuming = stack.pop()
            if consuming and isinstance(node, ast.Constant) \
                    and isinstance(node.value, str) \
                    and key_re.match(node.value):
                found.add(node.value)
            if isinstance(node, ast.Call):
                stack.append((node.func, consuming))
                for arg in node.args:
                    stack.append((arg, True))
                for kw in node.keywords:
                    stack.append((kw.value, True))
            elif isinstance(node, ast.Subscript):
                stack.append((node.value, consuming))
                stack.append((node.slice,
                              consuming
                              or isinstance(node.ctx, ast.Load)))
            elif isinstance(node, ast.Dict):
                for item in list(node.keys) + list(node.values):
                    if item is not None:
                        stack.append((item, True))
            elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                for item in node.elts:
                    stack.append((item, True))
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    stack.append((target, consuming))
                stack.append((node.value, True))
            elif isinstance(node, ast.AnnAssign):
                stack.append((node.target, consuming))
                stack.append((node.annotation, consuming))
                if node.value is not None:
                    stack.append((node.value, True))
            elif isinstance(node, ast.Compare):
                stack.append((node.left, True))
                for comparator in node.comparators:
                    stack.append((comparator, True))
            else:
                for child in ast.iter_child_nodes(node):
                    stack.append((child, consuming))
        return found

    # Cross-process cache (the .pyc bargain): per-file scan results
    # keyed by content hash, so repeat audits — doctor runs, suite
    # subprocesses sharing a shard cache — skip re-parsing ~47 MB of
    # candidate sources.  A changed file hashes differently and is
    # rescanned; a missing/corrupt cache is just a cold scan.  The
    # cache is an optimisation only: every entry is revalidated
    # against the file's current bytes before use.
    import hashlib
    import json

    cache_path: Path | None = None
    cache: dict[str, list] = {}
    try:
        cache_root = os.environ.get("XDG_CACHE_HOME") or os.path.join(
            os.path.expanduser("~"), ".cache")
        cache_path = Path(cache_root) / "nomorals" / \
            "direct-env-readers-v1.json"
        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            cache = loaded
    except (OSError, ValueError):
        cache = {}
    fresh: dict[str, list] = {}
    dirty = False

    for path in sorted(package.rglob("*.py")):
        if "__pycache__" in path.parts or path == self_path:
            continue
        module = path.relative_to(repo_root).as_posix()
        entry = cache.get(module)
        # Fast path (the .pyc bargain): size + mtime_ns unchanged
        # means the cached scan stands; no read, no parse.
        try:
            stat = path.stat()
        except OSError:
            continue
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[0] == stat.st_size \
                and entry[1] == stat.st_mtime_ns \
                and isinstance(entry[3], list):
            fresh[module] = entry
            for key in entry[3]:
                readers.setdefault(key, module)
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not key_text_re.search(raw):
            continue
        digest = hashlib.sha256(raw).hexdigest()
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[2] == digest and isinstance(entry[3], list):
            found = entry[3]
        else:
            try:
                found = sorted(scan(ast.parse(
                    raw.decode("utf-8", errors="replace"))))
            except SyntaxError:
                continue
        dirty = True
        fresh[module] = [stat.st_size, stat.st_mtime_ns, digest, found]
        for key in found:
            readers.setdefault(key, module)

    if set(fresh) != set(cache):
        dirty = True
    if dirty and cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_name(
                f"{cache_path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(fresh), encoding="utf-8")
            os.replace(tmp, cache_path)
        except OSError:
            pass
    return readers


def _registered_direct(key: str) -> str | None:
    """The module an explicit ``direct:`` _ENV_MAP entry names, or None."""
    target = _ENV_MAP.get(key)
    if target is not None and target.startswith(_DIRECT_PREFIX):
        return target[len(_DIRECT_PREFIX):]
    return None


def is_direct_env_key(key: str) -> bool:
    """True when ``key`` is consumed directly by a module (no Settings field)."""
    if key in _ENV_MAP:
        return _ENV_MAP[key].startswith(_DIRECT_PREFIX)
    return key in _direct_env_readers()


def direct_env_consumer(key: str) -> str | None:
    """The module that reads ``key`` directly, or None when nothing does."""
    registered = _registered_direct(key)
    if registered is not None:
        return registered
    if key in _ENV_MAP:
        return None
    return _direct_env_readers().get(key)


def config_env_status(
        env: Mapping[str, str] | None = None) -> dict[str, list[str]]:
    """Classify every set NM_* key: mapped / direct-read / ignored.

    With no argument, audits the EFFECTIVE environment the runtime
    boots with — ``os.environ`` merged over the boot ``.env`` file,
    exactly as :func:`load_settings` resolves it — so the doctor never
    audits a different configuration than the one that is running.

    Returns ``{"set_mapped": [...], "set_direct": [...],
    "unset_mapped": [...], "ignored": [...]}`` (all sorted lists).
    ``unset_mapped`` lists the explicitly-mapped keys that are not set
    (they fall back to defaults).
    """
    if env is None:
        effective: dict[str, str] = dict(os.environ)
        for key, value in _read_env_file(effective, Settings().home).items():
            effective.setdefault(key, value)
    else:
        effective = dict(env)
    readers = _direct_env_readers()
    set_mapped: list[str] = []
    set_direct: list[str] = []
    ignored: list[str] = []
    set_empty: list[str] = []
    for key in sorted(effective):
        if not str(effective[key]).strip():
            # Empty = not set at load time; never report it as mapped.
            if key in _ENV_MAP or key.startswith(_ENV_PREFIX):
                set_empty.append(key)
            continue
        if key not in _ENV_MAP and not key.startswith(_ENV_PREFIX):
            continue
        target = _ENV_MAP.get(key)
        if target is not None:
            (set_direct if target.startswith(_DIRECT_PREFIX)
             else set_mapped).append(key)
        elif env_var_path(key) is not None:
            set_mapped.append(key)
        elif key in readers:
            set_direct.append(key)
        else:
            ignored.append(key)
    unset_mapped = sorted(k for k in _ENV_MAP if k not in effective)
    return {"set_mapped": set_mapped, "set_direct": set_direct,
            "unset_mapped": unset_mapped, "ignored": ignored,
            "set_empty": set_empty}


# ── redaction + validation ───────────────────────────────────────────────────
# (secret-name detection and masking live in core.easyenv now —
# ``_is_secret_key`` / ``_mask`` are imported at the top of this file.)


def redacted_dict(settings: Settings | None = None,
                  *, placeholder: str = "***") -> dict[str, Any]:
    """Dump settings to a plain dict with secret values redacted.

    Any field whose name smells like a credential (token/secret/password/
    api_key/…) is replaced by ``placeholder`` when set, ``""`` when empty —
    so the dump shows *which* secrets are configured without leaking them.
    Safe to log, paste into bug reports, or show in ``/config`` output.
    """
    data = _settings_to_dict(settings or get_settings())

    def scrub(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: (placeholder if v else "")
                    if _is_secret_key(k) else scrub(v)
                    for k, v in node.items()}
        if isinstance(node, list):
            return [scrub(v) for v in node]
        return node

    return scrub(data)


def validate_settings(settings: Settings | None = None) -> list[str]:
    """Structural validation of a Settings tree.

    Returns a list of human-readable problems (empty = valid). Checks:
    every leaf value matches its declared dataclass type, numeric budgets
    are non-negative, and string enums hold allowed values where the
    codebase constrains them.
    """
    from dataclasses import fields, is_dataclass

    problems: list[str] = []
    root = settings or get_settings()

    def check(node: Any, path: str) -> None:
        if not is_dataclass(node):
            return
        for f in fields(node):
            if f.name == "provenance":
                continue
            val = getattr(node, f.name)
            p = f"{path}.{f.name}" if path else f.name
            ftype = _resolved_types(type(node)).get(f.name, f.type)
            # unwrap Optional[X] / X | None
            optional = False
            origin = getattr(ftype, "__origin__", None)
            args = getattr(ftype, "__args__", ())
            if str(ftype).startswith("typing.Optional") or (
                    origin is not None and type(None) in args):
                optional = True
                non_none = [a for a in args if a is not type(None)]
                ftype = non_none[0] if non_none else Any
            if val is None and optional:
                continue
            if is_dataclass(val):
                check(val, p)
                continue
            want = ftype if isinstance(ftype, type) else None
            if want is float and isinstance(val, int) and not isinstance(val, bool):
                pass  # int is a valid float value
            elif want is not None and not isinstance(val, want):
                problems.append(
                    f"{p}: expected {want.__name__}, "
                    f"got {type(val).__name__}")
            elif want is int and isinstance(val, bool):
                problems.append(f"{p}: expected int, got bool")
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if "budget" in f.name or f.name in (
                        "tokens", "max_tokens", "context_budget_tokens",
                        "max_parallel", "workers"):
                    if val < 0:
                        problems.append(f"{p}: negative value {val}")
        # enum-ish string fields the codebase constrains
        mode = getattr(node, "reasoning_mode", None)
        if isinstance(node, Settings):
            if mode not in ("always", "auto", "off"):
                problems.append(f"reasoning_mode: invalid {mode!r}")

    check(root, "")
    return problems
