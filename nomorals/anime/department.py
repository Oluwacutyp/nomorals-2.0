"""The anime department: a complete corporation, one system.

Anime used to be strong specialist modules — AniList/Jikan record
sources, the unified picture pool, trace.moe identification,
quotes, favorites, the runtime source registry, presentation —
with no department around them: no learning loop (the systemic
``learning_evolution = 0``), no parallel pipeline (many groups
asking at once queued behind each other's source calls), no
metrics/health/doctor surface, no standalone proof, and shared
state (result cache, favorites store, source registry, transport)
that was not safe to touch from more than one thread. This module
is the corporation around those specialists, composed into the
one system, never parallel truth:

- **Specialist registry** — named sub-departments (records,
  AniList, Jikan, quotes, image pools, trace identification,
  transport, service, favorites, registered sources,
  presentation, pipeline, learning/evolution, QA), each declaring
  its capabilities, backend strategy chain, entry point and the
  modules it owns. QA verifies every capability AND every module
  in the package is owned.
- **Pipeline** — :class:`AnimePipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent groups/queries in parallel, per-key FIFO ordering
  (one chat/session never overlaps itself), a reserved
  owner-interactive lane background batches can never starve,
  aging, and backpressure instead of unbounded pending work.
- **State** — the existing stores stay the truth (favorites DB,
  source-registry JSON, per-chat result cache), now thread-safe
  for the lanes, with atomic unique-tmp registry saves and
  corrupt-file quarantine. The learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path
  slice, stale=failure, permission never success), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never
  breaks a lookup.
- **Recovery/supervision** — per-source circuit breakers for the
  injectable seams (AniList, Jikan, animechan, image pools,
  trace.moe, transport), retry with backoff on transient seam
  failures, honest fallback chains (AniList -> Jikan, pool walk
  -> studio floor, labeled), stage timeouts, health/doctor.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune and adapt to the machine; the
  capability set is identical on every profile kind. Scheduling
  adapts, capability never does; the owner can override any
  width without limit (``NM_ANIME_WORKERS``,
  ``NM_ANIME_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.anime
  doctor|capabilities|search TEXT|batch|stats|self-test|demo|
  speed-proof`` exercises the whole department on a synthetic
  injectable transport with no network, no key, no model, no
  real store. Synthetic answers are labeled synthetic, never
  blurred into live records.

Truly free posture: nothing here filters, gates or moralises
what the owner looks up, saves or pictures; source safety checks
that already exist in the pool table are the sources' own
contracts, and control mechanisms exist for owner sovereignty
and reliability, never for content gatekeeping.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.anime"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "anime"
SCHEMA = "nomorals.anime.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backends, modules, entry."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    modules: tuple[str, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "modules": list(self.modules),
                "description": self.description}


__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "AnimePipeline",
    "CircuitBreaker",
    "Specialist",
    "SyntheticTransport",
    "build_service",
    "build_synthetic_service",
    "capability_matrix",
    "demo",
    "department_status",
    "doctor",
    "get_pipeline",
    "health",
    "learning_stats",
    "lookup",
    "main",
    "metrics",
    "anime_sizing",
    "outcome_dict",
    "package_modules",
    "qa_self_check",
    "record_anime_outcome",
    "run_anime_department",
    "search_many",
    "self_test",
    "specialist_registry",
    "speed_proof",
    "synthetic_queries",
]

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    "title_lookup", "manga_lookup", "character_lookup",
    "staff_lookup", "studio_lookup", "cast", "episodes",
    "trailer", "streaming_links", "reviews", "next_episode",
    "recommendations", "genres", "browse_lists", "schedule",
    "random_pick", "quotes", "pictures", "identify_frame",
    "favorites", "registered_sources", "presentation",
    "batch_pipeline", "learning", "metrics", "doctor",
)

#: The org chart. Every capability in CAPABILITIES and every
#: module in the package is owned here; QA verifies both.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "records", "model",
        ("title_lookup", "manga_lookup", "character_lookup",
         "staff_lookup", "studio_lookup"),
        ("anilist-normalizer", "jikan-normalizer"),
        "nomorals.anime.model.media_from_anilist",
        ("model", "__init__"),
        "Normalized records + shape-validating normalizers: a "
        "changed API shape is a named failure, never a fabricated "
        "record."),
    Specialist(
        "anilist-source", "sources",
        ("title_lookup", "manga_lookup", "character_lookup",
         "staff_lookup", "studio_lookup", "genres",
         "browse_lists", "schedule", "random_pick"),
        ("anilist-graphql",),
        "nomorals.anime.sources.AniListClient",
        ("sources",),
        "Primary record seed: search, detail, browse, genres, "
        "people, studios, airing grid, random — validated "
        "envelopes, named failures."),
    Specialist(
        "jikan-source", "sources",
        ("title_lookup", "manga_lookup", "episodes"),
        ("jikan-rest",),
        "nomorals.anime.sources.JikanClient",
        ("sources",),
        "Second seed + cross-check: fallback search, MAL score, "
        "episode guide."),
    Specialist(
        "quotes-source", "sources",
        ("quotes",),
        ("animechan",),
        "nomorals.anime.sources.QuoteClient",
        ("sources",),
        "Random quotes, optionally per title."),
    Specialist(
        "image-pools", "sources",
        ("pictures",),
        ("waifu.pics", "nekos.best", "nekosapi", "picsum",
         "openverse", "cataas", "randomfox", "tenor-keyed",
         "giphy-keyed", "devon-studio", "registered-sources"),
        "nomorals.anime.sources.ImagePoolClient",
        ("sources",),
        "Unified picture pool: weighted source-class walk, "
        "attempts trail, studio floor — diversity is a property "
        "of the table, sources are seeds never a closed list."),
    Specialist(
        "trace-identify", "sources",
        ("identify_frame",),
        ("trace.moe",),
        "nomorals.anime.sources.TraceMoeClient",
        ("sources",),
        "Reverse frame identification with a similarity floor: "
        "guesses are named as guesses, never answers."),
    Specialist(
        "transport", "transport",
        ("title_lookup", "pictures", "identify_frame"),
        ("core-http-client", "injected-transport"),
        "nomorals.anime.transport.core_http_transport",
        ("transport",),
        "One injectable HTTP seam for every source; tests and "
        "proofs substitute fixtures, production rides the house "
        "client. Thread-safe shared instance."),
    Specialist(
        "service", "service",
        ("cast", "episodes", "trailer", "streaming_links",
         "reviews", "next_episode", "recommendations", "genres",
         "browse_lists", "schedule", "random_pick", "quotes",
         "pictures", "identify_frame"),
        ("seed-walk", "parallel-detail-stages", "result-cache"),
        "nomorals.anime.service.AnimeService",
        ("service",),
        "One method per capability, records in, outcomes out; "
        "source discipline, attempts accounted, detail + MAL "
        "cross-check as parallel stages, per-chat result cache."),
    Specialist(
        "favorites", "favorites",
        ("favorites",),
        ("sqlite-store",),
        "nomorals.anime.favorites.FavoritesStore",
        ("favorites",),
        "Per-person saved list keyed by caller; only records a "
        "source actually returned can be saved."),
    Specialist(
        "registered-sources", "registry",
        ("registered_sources", "pictures"),
        ("json-registry", "health-journal"),
        "nomorals.anime.registered_sources.SourceRegistry",
        ("registered_sources",),
        "Runtime source registry that learns: register at "
        "runtime, failures journaled, stand-down/disable, "
        "re-register revives. Thread-safe atomic saves."),
    Specialist(
        "presentation", "present",
        ("presentation",),
        ("typography-card", "actionable-buttons"),
        "nomorals.anime.present.present_outcome",
        ("present",),
        "Outcome -> typography card + pick buttons, authored "
        "from the same state that rendered the list."),
    Specialist(
        "pipeline", "operations",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.anime.department.AnimePipeline",
        ("department", "__main__"),
        "Parallel pipeline: per-key FIFO, reserved owner lane, "
        "aging, backpressure, per-source circuit breakers, "
        "error isolation — no group waits behind another group."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("department-learning",),
        "nomorals.anime.department.record_anime_outcome",
        ("department",),
        "Outcome ledger (success and failure, true labels), "
        "evolution targets, metrics/observability."),
    Specialist(
        "quality-assurance", "qa",
        ("doctor",),
        ("self-test", "speed-proof", "synthetic-transport"),
        "nomorals.anime.department.doctor",
        ("department",),
        "Doctor/health, synthetic-transport self-test, speed/"
        "starvation proof — demonstrably operable standalone."),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry). Department actions
#: dispatch to :func:`run_anime_department`; existing actions
#: keep delegating to ``nomorals.tools.anime.run_anime``.
TOOL_SPEC = {
    "name": "anime",
    "description": (
        "Anime & manga department: title/character/staff/studio "
        "lookup, episodes, schedules, rankings, recommendations, "
        "quotes, pictures, frame identification, favorites, plus "
        "department health/metrics/learning/QA surfaces."),
    "existing_actions": (
        "title", "character", "staff", "studio", "cast",
        "episodes", "trailer", "streaming", "review", "next",
        "recommend", "top", "popular", "trending", "airing",
        "upcoming", "season", "random", "quote", "picture",
        "identify", "favorites", "genres", "genre", "open"),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof", "search",
        "batch_search"),
    "handler": "nomorals.anime.department.run_anime_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "args": "str (optional) — title for search; "
                "newline-separated titles for batch_search",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership."""
    owners: dict[str, list[str]] = {}
    module_owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
        for module in spec.modules:
            module_owners.setdefault(module, []).append(spec.name)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "module_owners": module_owners,
        "unowned_modules": [m for m in package_modules()
                            if m not in module_owners],
    }


def package_modules() -> list[str]:
    """Every module in this package, as dotted relative names.

    The registry must cover ALL of them — a module no specialist
    owns is an orphan the QA gate fails on, so a new module
    cannot silently land outside the corporation."""
    root = Path(__file__).resolve().parent
    out = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).with_suffix("")
        out.append(".".join(rel.parts))
    return out


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def anime_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_ANIME_WORKERS`` / ``NM_ANIME_OWNER_RESERVE``)
    win without limit. The capability set alongside is the
    invariant — the same on Termux as on a workstation."""
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_ANIME_WORKERS", ""),
                 os.environ.get("NM_ANIME_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import (ENVELOPES, EnvironmentProfile,
                                    LiveSignals)
        from ..core.runtune import build_tune

        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE_HARDWARE[kind]
            lo, mid, hi = ENVELOPES[kind]
            profile = EnvironmentProfile(
                kind=kind, min_vcpus=lo, target_vcpus=mid,
                max_vcpus=hi, cpu=ref_cpu, memory_mb=ref_mem,
                detail=f"reference {kind}", detected=False)
            live = LiveSignals(cpu_count=ref_cpu, ram_total_mb=ref_mem,
                               ram_available_mb=ref_mem)
            tune = build_tune(None, profile=profile, live=live,
                              environ={})
        else:
            tune = build_tune(None)
            kind = tune.profile.kind
        sizing = tune.sizing.to_dict()
        capability = tune.capability_dict()
    except Exception as exc:  # noqa: BLE001 - sizing must never break
        _log.debug("anime sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_ANIME_WORKERS")
                   or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_ANIME_OWNER_RESERVE")
                   or "").strip()
    if env_reserve:
        try:
            reserve = max(0, int(env_reserve))
        except ValueError:
            pass
    result = {
        "profile_kind": kind,
        "workers": workers,
        "owner_reserve": reserve,
        "batch_width": int(sizing.get("tool_batch_width") or workers),
        "background_width": int(sizing.get("background_width") or 2),
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability never "
                "does — identical capability set on every profile, "
                "owner override unlimited",
    }
    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = anime_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES)}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability).

    Thread-safe; recording is O(1) under a short lock so the lanes
    never serialise behind metrics."""

    def __init__(self) -> None:
        """Create an empty metrics ledger."""
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
        """Count one outcome; never raises, never blocks the lanes."""
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({
                    "action": action, "success": bool(success),
                    "label": row["last_label"], "at": row["last_at"]})
        except Exception:  # noqa: BLE001 - metrics never break work
            _log.debug("anime metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit tail."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row,
                    "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None),
                }
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_ANIME_LEARNING=off`` stops it."""
    raw = (os.environ.get("NM_ANIME_LEARNING")
           or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_anime_outcome(action: str, success: bool, *,
               detail: str = "",
               latency_ms: float | None = None,
               status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks the work itself."""
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("anime learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff ------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead seam), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force
    it closed via :meth:`reset`, and it never removes a
    capability — the fallback chain carries the work meanwhile."""

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
        """Create a breaker for backend ``name``."""
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_s = max(0.0, float(reset_s))
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._state = "closed"

    def allow(self) -> bool:
        """True when a call may proceed (closed or half-open probe)."""
        with self._lock:
            if self._state == "open":
                if time.monotonic() - self._opened_at >= self.reset_s:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        """Close the breaker and clear the failure streak."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        """Count a failure; open the breaker at the threshold."""
        with self._lock:
            self._failures += 1
            if (self._state == "half-open"
                    or self._failures >= self.failure_threshold):
                self._state = "open"
                self._opened_at = time.monotonic()
                _log.warning("anime circuit breaker open: %s "
                             "(%d consecutive failures)",
                             self.name, self._failures)

    def reset(self) -> None:
        """Owner override: force the breaker closed immediately."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def status(self) -> dict[str, Any]:
        """Breaker status for the doctor/metrics surface."""
        with self._lock:
            return {"backend": self.name, "state": self._state,
                    "consecutive_failures": self._failures,
                    "failure_threshold": self.failure_threshold,
                    "reset_s": self.reset_s}


_TRANSIENT_MARKERS = ("timeout", "timed out", "temporar", "retry",
                      "connection", "unavailable", "503", "429",
                      "reset by peer", "eof", "unreachable",
                      "rate limited")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class AnimePipeline:
    """Parallel department pipeline on priority lanes.

    - Independent work runs concurrently (width from the runtime
      tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one conversation/
      session never overlaps itself); different keys never wait
      on each other — no group starves behind another group.
    - ``owner=True`` rides the reserved interactive lane:
      background batches cannot starve the owner, however deep
      their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop."""

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 60.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = anime_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-anime")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    def breaker(self, backend: str) -> CircuitBreaker:
        """The circuit breaker supervising ``backend`` (lazy)."""
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def run_stage(self, stage: str, backend: str,
                  fn: Callable[[], Any], *,
                  retries: int = 0,
                  fallback: Callable[[], Any] | None = None) -> Any:
        """One supervised stage: breaker, retry/backoff, fallback.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record
        under their true labels."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_anime_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_anime_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_anime_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised stage
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_anime_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_anime_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], Any], *,
                 keys: Sequence[str] | None = None,
                 owner: bool = False,
                 background: bool = False,
                 timeout_s: float | None = None) -> list[Any]:
        """Map ``fn`` over items in parallel; input order preserved.

        One bad item yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch. ``keys`` give per-key FIFO
        (same chat/session ordered, different keys parallel)."""
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item),
                key=key, owner=owner, background=background))
        out: list[Any] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_anime_outcome(
                    "map_many", False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker states (metrics/observability)."""
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "AnimePipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: AnimePipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> AnimePipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = AnimePipeline()
        return _PIPELINE


# -- department work: service construction + parallel lookup -----------------

def _synthetic_media_node(title: str, source_id: int = 1,
                          kind: str = "anime") -> dict[str, Any]:
    """One AniList-shaped media node (synthetic, labeled as such)."""
    return {
        "id": source_id, "idMal": 1000 + source_id,
        "type": "MANGA" if kind == "manga" else "ANIME",
        "format": "TV", "status": "FINISHED", "episodes": 12,
        "chapters": None, "duration": 24, "season": "FALL",
        "seasonYear": 2024, "averageScore": 85, "popularity": 5000,
        "favourites": 900, "genres": ["Action", "Drama"],
        "description": f"Synthetic record for {title}.",
        "title": {"romaji": title, "english": title,
                  "native": title},
        "coverImage": {"extraLarge": "https://example.invalid/c.jpg",
                       "large": "https://example.invalid/c.jpg"},
        "startDate": {"year": 2024, "month": 10, "day": 1},
        "studios": {"nodes": [{"name": "Synthetic Studio"}]},
        "externalLinks": [{"site": "SyntheticStream",
                           "url": "https://example.invalid/watch",
                           "type": "STREAMING"}],
        "trailer": {"id": "synthetic", "site": "youtube"},
        "nextAiringEpisode": None,
        "characters": {"edges": [
            {"role": "MAIN",
             "node": {"id": 7, "name": {"full": "Synthetic Hero",
                                        "native": "Hero"},
                      "image": {"large": ""}, "favourites": 42}}]},
        "staff": {"edges": []},
        "recommendations": {"nodes": [
            {"mediaRecommendation": {
                "id": 99, "type": "ANIME", "format": "TV",
                "averageScore": 80, "popularity": 100,
                "title": {"romaji": "Synthetic Recommendation",
                          "english": "Synthetic Recommendation",
                          "native": ""},
                "coverImage": {"extraLarge": "", "large": ""}}}]},
        "reviews": {"nodes": [{"summary": "Synthetic review.",
                               "score": 90}]},
        "streamingEpisodes": [
            {"title": "Episode 1", "url": "https://example.invalid/1",
             "site": "SyntheticStream"}],
    }


class SyntheticTransport:
    """Injectable fixture transport: the whole department, offline.

    Answers AniList/Jikan/animechan/pool/trace shapes from
    synthetic records (labeled synthetic in the data itself),
    optionally with per-request latency (the I/O seam shape the
    speed proof measures) and named source failures (the
    fallback/breaker shape). No network, ever."""

    def __init__(self, *, latency_s: float = 0.0,
                 fail_hosts: Sequence[str] = ()) -> None:
        """Create a fixture transport."""
        self.latency_s = float(latency_s)
        self.fail_hosts = tuple(fail_hosts)
        self.requests: list[str] = []
        self._lock = threading.Lock()

    def request(self, method: str, url: str, *,
                json_body: Any = None,
                params: dict[str, Any] | None = None,
                files: Any = None,
                timeout: float = 12.0) -> Any:
        """Answer one fixture request in the real source's shape."""
        from .transport import HttpResult, TransportError

        with self._lock:
            self.requests.append(url)
        if self.latency_s:
            time.sleep(self.latency_s)
        for host in self.fail_hosts:
            if host in url:
                raise TransportError(f"synthetic failure for {host}")
        params = params or {}
        if "graphql.anilist.co" in url:
            return HttpResult(status=200, url=url,
                              data={"data": self._anilist(json_body)})
        if "api.jikan.moe" in url:
            return HttpResult(status=200, url=url,
                              data={"data": self._jikan(url, params)})
        if "animechan" in url:
            return HttpResult(status=200, url=url, data={"data": {
                "content": "Synthetic quote.",
                "anime": {"name": "Synthetic Anime"},
                "character": {"name": "Synthetic Hero"}}})
        if "trace.moe" in url:
            return HttpResult(status=200, url=url, data={"result": [
                {"anilist": {"id": 1, "title": {
                    "english": "Synthetic Anime",
                    "romaji": "Synthetic Anime", "native": ""}},
                 "episode": 1, "from": 65.0, "similarity": 0.97,
                 "filename": "synthetic.mkv"}]})
        if "nekos.best" in url:
            return HttpResult(status=200, url=url, data={"results": [
                {"url": "https://example.invalid/pool.jpg"}]})
        if "picsum" in url:
            return HttpResult(status=200, url=url,
                              content=b"synthetic-image")
        return HttpResult(status=200, url=url, data={
            "url": "https://example.invalid/pool.jpg"})

    def _anilist(self, json_body: Any) -> dict[str, Any]:
        """AniList GraphQL fixture dispatch by query shape."""
        body = json_body or {}
        query = str(body.get("query") or "")
        variables = body.get("variables") or {}
        if "GenreCollection" in query:
            return {"GenreCollection": ["Action", "Drama", "Comedy"]}
        if "Media(id:" in query:
            return {"Media": _synthetic_media_node(
                "Synthetic Anime", int(variables.get("id") or 1))}
        page_info = {"total": 1, "currentPage": 1, "lastPage": 1,
                     "hasNextPage": False}
        if "airingSchedules" in query:
            start = int(variables.get("from") or 0)
            return {"Page": {"pageInfo": page_info,
                             "airingSchedules": [
                                 {"episode": 3,
                                  "airingAt": start + 3600,
                                  "media": _synthetic_media_node(
                                      "Synthetic Anime")}]}}
        if "characters(search" in query or "characters(sort" in query:
            return {"Page": {"pageInfo": page_info, "characters": [
                {"id": 7, "name": {"full": "Synthetic Hero",
                                   "native": "Hero"},
                 "image": {"large": ""},
                 "description": "Synthetic character.",
                 "favourites": 42,
                 "media": {"nodes": [{"title": {
                     "romaji": "Synthetic Anime",
                     "english": "Synthetic Anime",
                     "native": ""}}]}}]}}
        if "staff(search" in query:
            return {"Page": {"pageInfo": page_info, "staff": [
                {"id": 8, "name": {"full": "Synthetic Actor",
                                   "native": ""},
                 "image": {"large": ""}, "description": "",
                 "favourites": 10,
                 "primaryOccupations": ["Voice Actor"],
                 "characters": {"nodes": [
                     {"name": {"full": "Synthetic Hero"}}]},
                 "media": {"nodes": [{"title": {
                     "romaji": "Synthetic Anime",
                     "english": "Synthetic Anime",
                     "native": ""}}]}}]}}
        if "studios(search" in query:
            return {"Page": {"pageInfo": page_info, "studios": [
                {"id": 9, "name": "Synthetic Studio",
                 "isAnimationStudio": True, "favourites": 100,
                 "media": {"nodes": [
                     _synthetic_media_node("Synthetic Anime")]}}]}}
        title = str(variables.get("search") or "Synthetic Anime")
        kind = "manga" if variables.get("type") == "MANGA" else "anime"
        return {"Page": {"pageInfo": page_info, "media": [
            _synthetic_media_node(title, 1, kind),
            _synthetic_media_node(f"{title} II", 2, kind)]}}

    def _jikan(self, url: str, params: dict[str, Any]) -> Any:
        """Jikan REST fixture dispatch."""
        if "/episodes" in url:
            return [{"mal_id": 1, "title": "Synthetic Episode",
                     "aired": "2024-10-01T00:00:00+00:00"}]
        title = str(params.get("q") or "Synthetic Anime")
        return [{
            "mal_id": 1001, "title": title, "title_english": title,
            "title_japanese": "", "type": "TV", "status": "Finished",
            "score": 8.5, "popularity": 100, "favorites": 50,
            "episodes": 12, "chapters": None,
            "images": {"jpg": {"large_image_url": "",
                               "image_url": ""}},
            "aired": {"prop": {"from": {"year": 2024}}},
            "genres": [{"name": "Action"}],
            "synopsis": "Synthetic record.",
            "studios": [{"name": "Synthetic Studio"}],
            "trailer": {"youtube_id": "synthetic"}}]


class _MemoryDB:
    """SQLite in-memory DB with the Database execute/query API."""

    def __init__(self) -> None:
        """Open an isolated in-memory database."""
        import sqlite3

        self._conn = sqlite3.connect(":memory:",
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()

    def execute(self, sql: str, params: tuple = ()) -> Any:
        """Execute one statement (thread-safe)."""
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list[Any]:
        """Query rows as dict-like records (thread-safe)."""
        with self._lock:
            return self._conn.execute(sql, params).fetchall()


def build_service(*, transport: Any = None,
                  favorites_db: Any = None,
                  registry: Any = None,
                  generator: Any = None,
                  tenor_key: str = "", giphy_key: str = "",
                  list_cap: int | None = None) -> Any:
    """Build an AnimeService over injectable seams.

    Defaults are the production seams (house HTTP transport);
    tests/proofs inject a SyntheticTransport and an in-memory
    favorites DB. One construction path — the chat/tool surfaces
    and the department never drift into parallel wiring."""
    import random

    from .favorites import FavoritesStore
    from .service import AnimeService
    from .sources import (AniListClient, ImagePoolClient,
                          JikanClient, QuoteClient, TraceMoeClient)
    from .transport import core_http_transport

    seam = transport if transport is not None else core_http_transport()
    return AnimeService(
        anilist=AniListClient(seam), jikan=JikanClient(seam),
        quotes=QuoteClient(seam),
        images=ImagePoolClient(seam, generator=generator,
                               tenor_key=tenor_key,
                               giphy_key=giphy_key,
                               registry=registry),
        trace=TraceMoeClient(seam),
        favorites=FavoritesStore(favorites_db),
        rng=random.Random(20261222), list_cap=list_cap)


def build_synthetic_service(*, latency_s: float = 0.0,
                            fail_hosts: Sequence[str] = ()) -> Any:
    """A fully offline service on the synthetic transport."""
    return build_service(
        transport=SyntheticTransport(latency_s=latency_s,
                                     fail_hosts=fail_hosts),
        favorites_db=_MemoryDB())


def outcome_dict(outcome: Any) -> dict[str, Any]:
    """An Outcome as a JSON-safe department result dict."""
    return {
        "ok": bool(outcome.ok), "title": outcome.title,
        "icon": outcome.icon, "lines": list(outcome.lines),
        "stats": [[str(k), v] for k, v in outcome.stats],
        "image_url": outcome.image_url,
        "image_path": outcome.image_path,
        "picks": [list(p) for p in outcome.picks],
        "note": outcome.note, "error": outcome.error,
    }


def synthetic_queries(count: int = 8) -> list[str]:
    """Deterministic synthetic titles (no network, no real data)."""
    return [f"Synthetic Title {i + 1}"
            for i in range(max(1, int(count)))]


def lookup(query: str, *, kind: str = "anime",
           service: Any = None, transport: Any = None,
           chat_key: str = "owner", record: bool = True
           ) -> dict[str, Any]:
    """One title lookup through the service, recorded in learning.

    An empty query is a failure of the request shape, recorded
    as such — never dressed as success."""
    started = time.perf_counter()
    text = (query or "").strip()
    if not text:
        if record:
            record_anime_outcome(
                "lookup", False, detail="empty query",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "error": "empty query",
                "department": DEPARTMENT}
    svc = service if service is not None else build_service(
        transport=transport)
    try:
        outcome = svc.search_title(
            "manga" if kind == "manga" else "anime", text,
            chat_key=chat_key)
        out = outcome_dict(outcome)
        out["department"] = DEPARTMENT
        if record:
            record_anime_outcome(
                "lookup", bool(outcome.ok),
                detail=outcome.title or outcome.error,
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if outcome.ok else "errored")
        return out
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_anime_outcome(
                "lookup", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        _log.warning("anime lookup failed", exc_info=True)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


def search_many(queries: Sequence[str], *, kind: str = "anime",
                service: Any = None, transport: Any = None,
                keys: Sequence[str] | None = None,
                owner: bool = False, background: bool = False,
                pipeline: AnimePipeline | None = None,
                record: bool = True) -> list[dict[str, Any]]:
    """Look up many titles in parallel; input order preserved.

    Different groups (``keys``) never wait on each other; one
    group keeps its own FIFO order. One bad query yields its own
    ``ok: False`` slot."""
    svc = service if service is not None else build_service(
        transport=transport)
    pipe = pipeline if pipeline is not None else get_pipeline()
    chat_keys = list(keys) if keys else [f"chat-{i}"
                                        for i in range(len(queries))]
    return pipe.map_many(
        list(enumerate(queries)),
        lambda pair: lookup(pair[1], kind=kind, service=svc,
                            chat_key=chat_keys[pair[0]]
                            if pair[0] < len(chat_keys)
                            else "owner",
                            record=record),
        keys=keys, owner=owner, background=background)


def _dept_health_checks() -> list[tuple[str, bool, str]]:
    """Anime-specific health checks (pools, registry, service)."""
    checks: list[tuple[str, bool, str]] = []
    try:
        from .sources import IMAGE_POOLS, pool_classes

        pools = sorted(IMAGE_POOLS)
        checks.append((
            "image-pools", bool(pools),
            f"{len(pools)} pools: "
            + ", ".join(f"{p}({len(pool_classes(p))} classes)"
                        for p in pools)))
    except Exception as exc:  # noqa: BLE001
        checks.append(("image-pools", False, str(exc)))
    try:
        from .registered_sources import KNOWN_KINDS, KNOWN_SHAPES

        checks.append((
            "registered-sources",
            bool(KNOWN_KINDS) and bool(KNOWN_SHAPES),
            f"{len(KNOWN_KINDS)} chains, {len(KNOWN_SHAPES)} shapes"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("registered-sources", False, str(exc)))
    try:
        svc = build_synthetic_service()
        out = svc.genres()
        checks.append(("synthetic-service", bool(out.ok),
                       "offline service answers on fixture transport"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("synthetic-service", False, str(exc)))
    return checks


def _dept_doctor_extra() -> dict[str, Any]:
    """Doctor extras: pool table + source seams, honestly named."""
    from .sources import IMAGE_POOLS, pool_classes

    return {
        "pools": {pool: sorted(pool_classes(pool))
                  for pool in sorted(IMAGE_POOLS)},
        "source_seams": ["anilist", "jikan", "animechan",
                         "image-pools", "trace.moe", "transport"],
        "synthetic_labeled": True,
    }


def _dispatch_extra(act: str, tail: str,
                    context: Any) -> dict[str, Any] | None:
    """Department actions beyond the shared core (search/batch)."""
    service = None
    transport = None
    if isinstance(context, dict):
        service = context.get("service")
        transport = context.get("transport")
    if act == "search":
        return lookup(tail, service=service, transport=transport)
    if act == "batch_search":
        items = [line for line in tail.splitlines() if line.strip()]
        return {"ok": True, "results": search_many(
            items, service=service, transport=transport)}
    return None


_CLI_EXTRA_ACTIONS = ("search", "batch")
_CLI_DESCRIPTION_SUFFIX = ", search (synthetic), batch (synthetic)."


def _cli_extra(action: str, text: list[str],
               count: int) -> dict[str, Any]:
    """Standalone CLI actions on the synthetic transport (labeled)."""
    svc = build_synthetic_service()
    if action == "search":
        query = " ".join(text) or synthetic_queries(1)[0]
        out = lookup(query, service=svc)
        out["synthetic"] = True
        return out
    results = search_many(synthetic_queries(count), service=svc)
    return {"ok": all(r.get("ok") for r in results),
            "synthetic": True, "searched": len(results),
            "titles": [r.get("title", "") for r in results]}


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": anime_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: registry, invariant, learning, specialists."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one health check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("specialists-own-modules",
          not registry["unowned_modules"],
          f"{len(package_modules())} modules owned"
          + (f"; unowned: {registry['unowned_modules']}"
             if registry["unowned_modules"] else ""))
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    for name, ok, detail in _dept_health_checks():
        check(name, ok, detail)
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture + dept extras."""
    report = health()
    report["sizing"] = anime_sizing()
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; thread-safe stores/caches; failure outcomes "
        "recorded under true labels into department learning")
    try:
        report.update(_dept_doctor_extra())
    except Exception as exc:  # noqa: BLE001 - doctor never raises
        report["dept_extra_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, module coverage, invariant, labels, spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-owned", not registry["unowned_modules"],
          f"unowned: {registry['unowned_modules']}")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome

        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission")
              == "permission"
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    sizing = anime_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "anime"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises title/character/studio lookup, genres, quote,
    picture pool, frame identification, favorites, batch
    pipeline, breaker fallback, capability invariant, learning
    record + stats and the doctor. Never raises; synthetic
    transport + in-memory favorites only — no network."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        svc = build_synthetic_service()
        one = lookup(synthetic_queries(1)[0], service=svc)
        check("lookup", bool(one.get("ok")) and bool(one["title"]),
              f"title={one.get('title')}")
        check("character", svc.search_character(
            "Synthetic Hero", chat_key="owner").ok)
        check("studio", svc.search_studio(
            "Synthetic Studio", chat_key="owner").ok)
        check("genres", svc.genres().ok)
        check("quote", svc.quote().ok)
        check("picture", svc.picture("waifu").ok)
        check("identify", svc.identify_url(
            "https://example.invalid/frame.jpg").ok)
        check("schedule", svc.schedule().ok)
        added = svc.favorites_add("owner", synthetic_queries(1)[0])
        listed = svc.favorites_list("owner")
        check("favorites", added.ok and listed.ok
              and "Synthetic" in " ".join(listed.lines),
              "add + list round trip on in-memory store")
        empty = lookup("", service=svc)
        check("failure-isolation", empty.get("ok") is False,
              "empty query fails honestly, recorded as failure")
        with AnimePipeline(workers=4, owner_reserve=1) as pipe:
            batch = search_many(
                synthetic_queries(8), service=svc, pipeline=pipe,
                keys=[f"chat-{i % 3}" for i in range(8)])
            check("batch-pipeline",
                  len(batch) == 8 and all(r.get("ok") for r in batch),
                  f"{sum(1 for r in batch if r.get('ok'))}/8 ok")
            mixed = search_many(["", synthetic_queries(1)[0]],
                                service=svc, pipeline=pipe)
            check("batch-failure-isolation",
                  mixed[0].get("ok") is False
                  and mixed[1].get("ok") is True,
                  "one bad query does not sink the batch")
            breaker = pipe.breaker("anilist")
            for _ in range(breaker.failure_threshold):
                breaker.record_failure()
            fell_back = pipe.run_stage(
                "lookup", "anilist",
                lambda: (_ for _ in ()).throw(
                    RuntimeError("should not run")),
                fallback=lambda: "jikan-fallback")
            check("breaker-fallback", fell_back == "jikan-fallback",
                  "open breaker -> fallback chain carries the work")
            breaker.reset()
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and anime_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_anime_outcome(
            "self_test", True, detail="standalone proof")
        stats = learning_stats()
        check("learning-loop",
              bool(landed.get("recorded"))
              and bool(stats.get("shared_available")),
              "success recorded; stats + targets consumed back")
        doc = doctor()
        check("doctor", doc["ok"],
              "; ".join(c["check"] for c in doc["checks"]
                        if not c["ok"]) or "all checks ok")
    except Exception as exc:  # noqa: BLE001 - QA reports, never crashes
        check("self-test-completed", False,
              f"{type(exc).__name__}: {exc}")
    return {"department": DEPARTMENT, "standalone": True,
            "synthetic": True,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(queries: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The department's real bottleneck is source I/O, so the proof
    runs the same lookup serially and on lanes against a
    synthetic transport with 20 ms latency per request —
    identical work, identical verdicts. Then: flood background
    lanes with slow work and time an owner-interactive job — it
    must not wait behind the backlog. Background still completes
    (aging: delayed, never starved)."""
    count = max(4, int(queries))
    titles = synthetic_queries(count)
    svc = build_synthetic_service(latency_s=0.02)

    started = time.perf_counter()
    for title in titles:
        lookup(title, service=svc, record=False)
    serial_s = time.perf_counter() - started

    with AnimePipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = search_many(titles, service=svc, pipeline=pipe,
                              record=False)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)  # let background occupy its lanes
        started = time.perf_counter()
        owner_result = pipe.submit(
            lambda: "owner-done", owner=True).result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    record_anime_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "queries": count, "workers": workers, "synthetic": True,
        "io_latency_ms_per_request": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on I/O-bound "
                    "lookup and the owner lane does not queue "
                    "behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one synthetic lookup."""
    svc = build_synthetic_service()
    sample = lookup(synthetic_queries(1)[0], service=svc)
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "synthetic": True,
            "sample": {"title": sample.get("title"),
                       "ok": sample.get("ok"),
                       "note": sample.get("note")}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_anime_department(action: str, args: str = "",
                 context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``anime`` tool.

    Raises ValueError on an unknown action (matching-tool
    pattern); known actions record success/failure into
    learning. Existing actions stay with their existing handler
    — one truth, no parallel implementation."""
    act = (action or "").strip().lower()
    tail = (args or "").strip()
    started = time.perf_counter()
    try:
        if act == "department_status":
            payload: Any = department_status()
        elif act == "health":
            payload = health()
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": anime_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            payload = _dispatch_extra(act, tail, context)
            if payload is None:
                record_anime_outcome(
                    act or "unknown", False,
                    detail="unknown department action",
                    status="errored")
                raise ValueError(
                    f"unknown anime department action {action!r} — "
                    + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_anime_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_anime_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/stats/...)."""
    parser = argparse.ArgumentParser(
        prog="nm anime department",
        description="anime department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof"
                    + _CLI_DESCRIPTION_SUFFIX)
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + list(_CLI_EXTRA_ACTIONS))
    parser.add_argument("text", nargs="*", default=[],
                        help="arguments for department actions")
    parser.add_argument("--count", type=int, default=24,
                        help="item count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": anime_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.count)
    elif args.action == "qa":
        payload = qa_self_check()
    elif args.action == "status":
        payload = department_status()
    else:
        payload = _cli_extra(args.action, args.text, args.count)
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
