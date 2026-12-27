"""The music_sources department: a complete corporation, one system.

Music sources used to be strong specialists — legal registry, health prober, enrichment chain, downloader, registry play + live journey, radio directory, focus mixes, placements — with no department around them: no learning loop (the systemic learning_evolution = 0), serial sweeps everywhere (probe_all, enrichment hop/batch, radio check_all each queued behind the slowest backend and rewrote stores per item), and no standalone proof.

This module is the corporation around those specialists, composed
into the one system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package plus the pipeline, learning/evolution and
  QA. QA verifies every capability is owned and every module is
  covered.
- **Pipeline** — :class:`MusicSourcesPipeline` runs work on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): independent
  work in parallel, per-key FIFO ordering only where correctness
  needs it (one source/station/claim never overlaps itself), a
  reserved owner-interactive lane background work can never
  starve, aging, and backpressure. No serial queues: every sweep
  that used to queue behind the slowest backend now fans out.
- **Injectable seams** — every backend touch goes through a seam
  the caller can inject (ping/fetch/search/digestion callables).
  Proofs and self-tests use synthetic seams only and NEVER touch
  the network or real credentials; a missing backend is a named
  report (unverified), never a fabricated result.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path
  slice, stale=failure, permission/pending never success), on
  the real operation paths (see ``_learning.py``) and here;
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never
  breaks work.
- **Recovery/supervision** — per-backend circuit breakers, retry
  with backoff on transient seam failures, honest fallback
  chains, stage timeouts, health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability
  set is identical on every profile kind. Scheduling adapts,
  capability never does; the owner can override any width
  without limit (``NM_MUSIC_SOURCES_WORKERS``, ``NM_MUSIC_SOURCES_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.music_sources.department
  doctor|capabilities|census|stats|self-test|demo|speed-proof``
  (also runnable as a plain script path) exercises the whole
  department on synthetic seams: no network, no credentials.

Parity surface (wave 302): ``python -m nomorals.music_sources
actions`` counts the surface and scoped verbs compute
statelessly over caller source rows/tracks/stations; the same
composition answers through the brain
``music_sources_department`` tool parity verbs (catalog reads
create nothing; caller rows, filters and writes tenant+owner
fail-closed). Legacy department verbs are preserved. Search,
probe, download, registry play and live radio stay on their
service surfaces — the parity query opens no socket.

Truly free posture: nothing here filters or moralises the
owner's work; control mechanisms exist for owner sovereignty,
reliability and honest reporting — unverified is always labeled
unverified. The owner commits.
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
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.music_sources"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "MusicSourcesPipeline",
    "Specialist", "capability_matrix", "census", "demo",
    "department_status", "doctor", "health", "learning_stats",
    "main", "metrics", "qa_self_check", "record_music_sources_outcome",
    "run_music_sources_department", "self_test", "speed_proof",
    "specialist_registry", "music_sources_sizing",
]

DEPARTMENT = "music_sources"
SCHEMA = "nomorals.music_sources.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package — QA fails on an uncovered module.
MODULES = ('__init__', '_learning', 'chat', 'department', 'downloader', 'enrichment', 'focus_mixes', 'health', 'live', 'placements', 'play', 'radio', 'registry', 'registry_bridge', 'query', '__main__')

#: Canonical capability set — identical on every profile.
CAPABILITIES = ('registry_census', 'source_search', 'health_probe', 'enrichment', 'download_plans', 'registry_play', 'radio_directory', 'radio_health', 'radio_sample', 'focus_mixes', 'placements', 'live_journey', 'registry_bridge', 'chat_surface', 'pipeline_lanes', 'learning_evolution', 'qa_doctor', 'recovery', 'parity_query')


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entry: str
    summary: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready specialist row."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entry": self.entry, "summary": self.summary}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        'direction', 'department',
        ('pipeline_lanes', 'qa_doctor', 'recovery', 'learning_evolution'),
        ('priority-lanes', 'circuit-breakers'),
        'nomorals.music_sources.department.health',
        'Corporation direction: org chart, sizing, pipeline, health/doctor/QA, metrics, recovery.'),
    Specialist(
        'learning-seam', '_learning',
        ('learning_evolution',),
        ('department-learning',),
        'nomorals.music_sources._learning.record',
        'True-label outcome recording on every real operation path.'),
    Specialist(
        'package-surface', '__init__',
        ('chat_surface',),
        ('package-exports',),
        'nomorals.music_sources',
        'Package exports: one import surface for the department.'),
    Specialist(
        'registry', 'registry',
        ('registry_census', 'source_search'),
        ('legal-registry-rows',),
        'nomorals.music_sources.registry.all_sources',
        'Legal music-source registry: rows, packs, licence labels, integrity census, search.'),
    Specialist(
        'registry-bridge', 'registry_bridge',
        ('registry_bridge',),
        ('media-source-registry', 'named-absence'),
        'nomorals.music_sources.registry_bridge.ensure_music_sources',
        'Folds registry rows into the ONE media source registry with persisted health.'),
    Specialist(
        'health-prober', 'health',
        ('health_probe',),
        ('injected-pinger', 'unknown-unwired'),
        'nomorals.music_sources.health.HealthProber',
        'Volatility-cadence source probing, parallel sweep, honest unknown without a pinger.'),
    Specialist(
        'enrichment', 'enrichment',
        ('enrichment',),
        ('fingerprint', 'acoustid', 'musicbrainz', 'discogs', 'audiodb', 'cover-art', 'acousticbrainz'),
        'nomorals.music_sources.enrichment.EnrichmentChain',
        'Fingerprint to identity chain; independent hop steps and batches in parallel.'),
    Specialist(
        'downloader', 'downloader',
        ('download_plans',),
        ('checkout-plan', 'membership-plan', 'injected-fetcher', 'metadata-only'),
        'nomorals.music_sources.downloader.download',
        'Per-class download plans/results; attempted flag honest; parallel download_many.'),
    Specialist(
        'registry-play', 'play',
        ('registry_play',),
        ('search-seam', 'download-seam', 'enrichment-chain'),
        'nomorals.music_sources.play.play_via_registry',
        'Search-resolve-download-enrich spine with licence on every result; play_many parallel.'),
    Specialist(
        'live-journey', 'live',
        ('live_journey',),
        ('media-resolver', 'playback-engine', 'named-absence'),
        'nomorals.music_sources.live.live_collaborators',
        'Production collaborators: resolver candidates, fall-through retrieval, full-track verdict.'),
    Specialist(
        'radio', 'radio',
        ('radio_directory', 'radio_health', 'radio_sample'),
        ('radio-browser-directory', 'injected-probe', 'bounded-sample'),
        'nomorals.music_sources.radio.check_all',
        'Station directory by place, parallel health sweep, bounded live samples, globe dots.'),
    Specialist(
        'focus-mixes', 'focus_mixes',
        ('focus_mixes',),
        ('series-rss', 'library-taste', 'injected-planner'),
        'nomorals.music_sources.focus_mixes.assemble_mix',
        'Editorial focus mixes: series refresh, taste-ranked assembly, durable store.'),
    Specialist(
        'placements', 'placements',
        ('placements',),
        ('sqlite-catalogue', 'sidecar-seam', 'community-votes'),
        'nomorals.music_sources.placements.lookup',
        'Soundtrack placements with provenance/confidence trust model and batch seeding.'),
    Specialist(
        'parity-query', 'query',
        ('parity_query',),
        ('validated-composition',),
        'nomorals.music_sources.query.music_sources_query',
        'One validated parity surface: catalog counts create nothing, caller source rows/tracks/stations tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    Specialist(
        'chat-surface', 'chat',
        ('chat_surface',),
        ('chat-control', 'cli-control'),
        'nomorals.music_sources.chat.control_music_sources',
        '/music sources|enrich|health|registry-play|radio|department surface, never raises.'),
)

TOOL_SPEC = {
    "name": "music_sources_department",
    "description": "Music sources department: legal registry, health probe, enrichment, download plans, registry play, radio, focus mixes, placements, plus health/metrics/learning/QA.",
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "census", "demo", "speed_proof"),
    "handler": "nomorals.music_sources.department.run_music_sources_department",
    "parameters": {
        "action": "str — health|metrics|learning|qa|capabilities|"
                  "census|demo|speed_proof|department_status"},
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units
                              and m != "__main__"],
    }


# -- profile-aware sizing (capability invariant) -------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE = {"embedded": (1, 1024), "termux": (4, 4096),
              "mobile": (4, 4096), "vps": (4, 8192),
              "pc": (8, 16384), "workstation": (16, 65536)}


def music_sources_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals; owner env pins
    (``NM_MUSIC_SOURCES_WORKERS`` / ``NM_MUSIC_SOURCES_OWNER_RESERVE``) win without limit. The capability
    set alongside is the invariant — same on Termux as on a
    workstation; fast never means design down.
    """
    if profile_kind is not None \
            and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_MUSIC_SOURCES_WORKERS", ""),
                 os.environ.get("NM_MUSIC_SOURCES_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
        from ..core.runtune import build_tune

        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE[kind]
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
    except Exception as exc:  # noqa: BLE001 - sizing never breaks
        _log.debug("music_sources sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_MUSIC_SOURCES_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_MUSIC_SOURCES_OWNER_RESERVE") or "").strip()
    if env_reserve:
        try:
            reserve = max(0, int(env_reserve))
        except ValueError:
            pass
    result = {
        "profile_kind": kind, "workers": workers,
        "owner_reserve": reserve,
        "batch_width": int(sizing.get("tool_batch_width") or workers),
        "background_width": int(sizing.get("background_width") or 2),
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability "
                "never does — identical capability set on every "
                "profile, owner override unlimited",
    }
    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = music_sources_sizing(kind)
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


# -- metrics + learning ---------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability)."""

    def __init__(self) -> None:
        """Create an empty metrics ledger."""
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
        """Count one outcome; never raises, never blocks lanes."""
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "pending": 0, "latency_ms_total": 0.0,
                    "latency_ms_max": 0.0, "last_label": "",
                    "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif label == "pending":
                    row["pending"] += 1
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
            _log.debug("music_sources metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = (row["success"] + row["failure"]
                         + row["denied"] + row["pending"])
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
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
    """Owner override: ``NM_MUSIC_SOURCES_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_MUSIC_SOURCES_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_music_sources_outcome(action: str, success: bool, *,
                detail: str = "",
                latency_ms: float | None = None,
                status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence,
    never success), stale=failure, permission/pending never
    success. Fail-open: learning never breaks work.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms,
                    label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        if status:
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("music_sources learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff -----------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead seam), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force
    it closed via :meth:`reset`; it never removes a capability.
    """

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
        """True when a call may proceed (closed/half-open probe)."""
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
                _log.warning("music_sources circuit breaker open: %s "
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
                      "reset by peer", "eof")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline -----------------------------------------------------

class MusicSourcesPipeline:
    """Parallel music_sources pipeline on priority lanes.

    Independent work runs concurrently (width from the runtime
    tune); ``key`` gives per-key FIFO ordering only where
    correctness needs it; ``owner=True`` rides the reserved
    interactive lane background work cannot starve; aging +
    backpressure from the lane executor; breaker/retry/fallback
    supervised here. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        """Build the pipeline sized by the tune (or explicit)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = music_sources_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-music_sources",
            # Generic door; per-job work_kind= declares physics.
            work_kind="unknown")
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
        """Run one stage: breaker, retry/backoff, fallback, record.

        Transient failures retry; a dead backend trips its
        breaker and the fallback chain carries the work instead
        of queueing behind it. Success and failure both record
        under true labels (breaker-open without fallback is the
        denied access-path slice, never success).
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_music_sources_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_music_sources_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_music_sources_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_music_sources_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_music_sources_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *,
               key: str | None = None, owner: bool = False,
               background: bool = False,
               work_kind: str = "") -> Any:
        """Submit work to the lanes; returns a Future.

        ``work_kind=`` declares the job's physics (io/cpu/
        blocking_native/unknown): cpu/blocking submit ``fn``
        itself so a picklable entrypoint can really leave the
        lane; a blocking closure is refused, never lane-run.
        Undeclared = the pool's honest unknown, observed.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key,
                                  work_kind=work_kind)

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None,
                 work_kind: str = ""
                 ) -> list[dict[str, Any]]:
        """Run ``fn`` over items in parallel; order preserved.

        One bad item yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch, never a serial queue.
        """
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            # cpu/blocking must submit fn itself with the item as
            # arg: the lambda wrapper cannot cross a process
            # boundary and is refused for blocking.
            from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD, normalize_work_kind
            if work_kind and normalize_work_kind(work_kind) in (
                    "cpu", "blocking_native"):
                futures.append(self._lanes.submit(
                    fn, item,
                    priority=(INTERACTIVE if owner
                              else BACKGROUND if background
                              else STANDARD),
                    key=key, work_kind=work_kind))
            else:
                futures.append(self.submit(
                    lambda item=item: fn(item), key=key, owner=owner,
                    background=background, work_kind=work_kind))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_music_sources_outcome(
                    action, False,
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

    def __enter__(self) -> "MusicSourcesPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: MusicSourcesPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> MusicSourcesPipeline:
    """The process-wide music_sources pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = MusicSourcesPipeline()
        return _PIPELINE


# -- department operations (specialists, supervised + recorded) ------

def census() -> dict[str, Any]:
    """Registry/radio/placements census — honest counts, no network."""
    from .registry import registry_integrity

    integrity = registry_integrity()
    return {
        "ok": bool(integrity["ok"]),
        "department": DEPARTMENT,
        "registry": integrity,
        "summary": (f"{integrity['rows']} registry rows, "
                    f"{integrity['unique_ids']} unique ids, "
                    f"classes={integrity['classes']}"),
        "unverified": ("live source health is unverified until a "
                       "pinger/fetcher seam is wired and run"),
    }


def probe_sources(ping_fn: Callable[[Any], bool] | None = None, *,
                  sources: Sequence[Any] | None = None,
                  workers: int | None = None,
                  owner: bool = False) -> list[dict[str, Any]]:
    """Probe registry sources in parallel (health specialist)."""
    from .health import HealthProber

    prober = HealthProber(ping_fn=ping_fn)
    rows = prober.probe_all(
        list(sources) if sources is not None else None,
        force=True, workers=workers, owner=owner)
    return [{"source_id": r.source_id, "status": r.status,
             "detail": r.detail} for r in rows]


def enrich_many(chain: Any, items: Sequence[Any], *,
                workers: int | None = None,
                owner: bool = False) -> list[dict[str, Any]]:
    """Enrich many inputs in parallel (enrichment specialist)."""
    results = chain.resolve_batch(list(items), workers=workers,
                                  owner=owner)
    return [{"musicbrainz_id": r.musicbrainz_id,
             "acoustid_id": r.acoustid_id,
             "missing": list(r.missing)} for r in results]


def synthetic_ping(latency_s: float = 0.0,
                   up: bool = True) -> Callable[[Any], bool]:
    """Deterministic fake pinger (proof seam, no network)."""
    def ping_fn(source: Any) -> bool:
        if latency_s:
            time.sleep(latency_s)
        return up
    return ping_fn


def synthetic_enrichment_chain(latency_s: float = 0.0) -> Any:
    """Fake enrichment chain with injected latency (proof seam)."""
    from .enrichment import EnrichmentChain

    def step(value):
        def fn(key):
            if latency_s:
                time.sleep(latency_s)
            return value
        return fn

    return EnrichmentChain(
        fingerprint_fn=step("fp-synthetic"),
        acoustid_fn=step({"acoustid_id": "ac-synthetic",
                          "musicbrainz_id": "mb-synthetic"}),
        musicbrainz_fn=step({"musicbrainz_id": "mb-synthetic"}),
        discogs_fn=step({"discogs": "synthetic"}),
        audiodb_fn=step({"audiodb": "synthetic"}),
        coverart_fn=step({"cover": "synthetic"}),
        acousticbrainz_fn=step({"features": "synthetic"}))

# -- status / health / doctor / QA -----------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, census, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": music_sources_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "census": census(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, census, learning."""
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
    check("modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered by the org chart")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    try:
        import importlib

        for module in MODULES:
            importlib.import_module(f"nomorals.music_sources.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    census_row = census()
    check("census-honest", bool(census_row.get("ok", True)),
          str(census_row.get("summary", "")))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "census": census_row, "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery. No backend is touched."""
    report = health()
    report["sizing"] = music_sources_sizing()
    report["recovery"] = (
        "circuit breakers per backend seam + retry/backoff + "
        "honest fallback chains (named absence, unverified "
        "labeled); per-key FIFO only where correctness needs it; "
        "owner-interactive lane never queues behind background")
    report["probe_note"] = (
        "doctor touches no network/backend; explicit operations "
        "with injected seams do the real work")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered", not registry["uncovered_modules"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome

        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission")
              == "permission"
              and classify_outcome(False, "", "stale") == "stale"
              and classify_outcome(True, "", "pending") == "pending",
              "errored=failure, denied=access-path, stale=failure, "
              "permission/pending never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    sizing = music_sources_sizing("termux")
    check("capability-invariant-termux",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "music_sources_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof ---------------------------

def self_test() -> dict[str, Any]:
    """Whole-department proof on synthetic seams (no network)."""
    import tempfile

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    from .downloader import download
    from .health import HealthProber
    from .placements import PlacementStore
    from .play import play_via_registry
    from .radio import StationStore, check_all
    from .registry import all_sources, by_id, registry_integrity

    integrity = registry_integrity()
    check("registry-integrity", integrity["ok"],
          f"{integrity['rows']} rows")
    check("ghanamusic-row", by_id("ghanamusic") is not None
          and by_id("ghanamusic").bot_wall is True,
          "verified-wall row present, honestly not wired")
    prober = HealthProber(ping_fn=synthetic_ping())
    probed = prober.probe_all(all_sources()[:12], force=True)
    check("parallel-probe", len(probed) == 12
          and all(r.status == "up" for r in probed))
    chain = synthetic_enrichment_chain()
    enriched = chain.resolve_batch(["a", "b", "c"])
    check("parallel-enrich", len(enriched) == 3 and all(
        r.musicbrainz_id == "mb-synthetic" for r in enriched))
    open_row = next(s for s in all_sources()
                    if s.source_class == "open")
    failed = download(open_row, query="x",
                      fetch_fn=lambda s, q: (_ for _ in ()).throw(
                          RuntimeError("synthetic fetch failure")))
    check("download-attempted-flag",
          failed.attempted is True and not failed.downloaded,
          failed.detail)
    empty = download(open_row, query="x", fetch_fn=lambda s, q: "")
    check("download-empty-not-success",
          empty.attempted is True and not empty.downloaded)
    played = play_via_registry(
        "synthetic song",
        search_fn=lambda q: [{"source_id": open_row.id}],
        download_fn=lambda s, q: download(
            s, query=q, fetch_fn=lambda src, qq: {"path": "/tmp/x"}))
    check("registry-play-ready", played.status == "ready",
          played.detail)
    with tempfile.TemporaryDirectory() as tmp:
        store = StationStore(Path(tmp) / "radio.json")
        sweep = check_all(
            store,
            read_fn=lambda url: (200, "audio/mpeg", 1024, 0.01))
        check("radio-parallel-sweep",
              sweep["up"] == store.count() and sweep["down"] == 0,
              f"up={sweep['up']}")
        placements = PlacementStore(":memory:")
        added = placements.seed()
        check("placements-seed-batch", added > 0
              and placements.count() == added, f"added={added}")
        placements.close()
    check("qa", qa_self_check()["ok"])
    ok = all(c["ok"] for c in checks)
    record_music_sources_outcome("self_test", ok,
                                 detail=f"{len(checks)} checks")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks}


def speed_proof(count: int = 16, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: lanes vs serial, owner lane.

    The department's real bottlenecks are backend latencies
    (source pings, enrichment hops, stream probes), so the proof
    drives identical injected latency serially and on lanes —
    identical work, identical verdicts, no network. Then floods
    background lanes and times an owner-interactive job.
    """
    from .health import HealthProber
    from .registry import all_sources

    # Warm the lane executor once (one-time tune/import cost is
    # process startup, not per-sweep latency) so serial-vs-lanes
    # measures steady-state architecture.
    with MusicSourcesPipeline(workers=2, owner_reserve=1) as _warm:
        _warm.submit(lambda: None, owner=True).result(timeout=10)
    n = max(4, int(count))
    sources = (all_sources() * ((n // max(1, len(all_sources()))) + 1))[:n]
    ping = synthetic_ping(latency_s=0.02)
    serial_prober = HealthProber(ping_fn=ping)
    started = time.perf_counter()
    for source in sources:
        serial_prober.probe(source, force=True)
    probe_serial_s = time.perf_counter() - started
    lane_prober = HealthProber(ping_fn=ping)
    started = time.perf_counter()
    probed = lane_prober.probe_all(sources, force=True,
                                   workers=workers)
    probe_lane_s = time.perf_counter() - started

    chain = synthetic_enrichment_chain(latency_s=0.01)
    items = [f"item-{i}" for i in range(n)]
    started = time.perf_counter()
    for item in items:
        chain.resolve(item)
    enrich_serial_s = time.perf_counter() - started
    started = time.perf_counter()
    enriched = chain.resolve_batch(items, workers=workers)
    enrich_lane_s = time.perf_counter() - started

    with MusicSourcesPipeline(workers=workers,
                              owner_reserve=2) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)
        started = time.perf_counter()
        owner_result = pipe.submit(lambda: "owner-done",
                                   owner=True).result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (probe_lane_s < probe_serial_s
          and enrich_lane_s < enrich_serial_s
          and owner_wait_s < 0.3
          and all(r.status == "up" for r in probed)
          and all(r.musicbrainz_id for r in enriched))
    record_music_sources_outcome(
        "speed_proof", ok,
        detail=f"probe serial={probe_serial_s:.3f}s "
               f"lanes={probe_lane_s:.3f}s enrich "
               f"serial={enrich_serial_s:.3f}s "
               f"lanes={enrich_lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "ok": ok, "items": n, "workers": workers,
        "probe_serial_s": round(probe_serial_s, 3),
        "probe_lane_s": round(probe_lane_s, 3),
        "probe_speedup": (round(probe_serial_s / probe_lane_s, 2)
                          if probe_lane_s else None),
        "enrich_serial_s": round(enrich_serial_s, 3),
        "enrich_lane_s": round(enrich_lane_s, 3),
        "enrich_speedup": (round(enrich_serial_s / enrich_lane_s, 2)
                           if enrich_lane_s else None),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result, "lanes": lane_stats,
        "verdict": ("lanes beat serial on backend latency and the "
                    "owner lane does not queue behind background"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test + census sample (synthetic)."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "census": census()}

# -- tool dispatch (coordinator wires this into the registry) ---------

def run_music_sources_department(action: str, args: str = "",
                          context: Any = None,
                          **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action for the ``music_sources_department`` tool.

    Raises ValueError on an unknown action; known legacy
    actions record success/failure into learning. Parity verbs
    (or any verb with parity fields) delegate to the validated
    parity query, which records nothing on reads/computes. No
    action touches the network or real credentials — synthetic
    seams carry the proof.
    """
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    act = (action or "").strip().lower().replace("-", "_")
    _legacy = ("department_status", "health", "metrics",
               "learning", "capabilities", "qa", "census",
               "demo", "speed_proof")
    if act not in _legacy or kwargs:
        from .query import (MUSIC_SOURCES_QUERY_ACTIONS,
                            music_sources_query)
        if act in MUSIC_SOURCES_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return music_sources_query(act, context=context,
                                       **kwargs)
        if kwargs:
            return {"department": DEPARTMENT, "ok": False,
                    "error_kind": "bad_input",
                    "error": "unknown music_sources action"}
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
                       "sizing": music_sources_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "census":
            payload = census()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_music_sources_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown music_sources department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_music_sources_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_music_sources_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/census/…)."""
    parser = argparse.ArgumentParser(
        prog="nm music_sources department",
        description="music_sources department: doctor, capabilities, "
                    "census, stats, self-test, demo, speed-proof. "
                    "Synthetic seams only — no network touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "census", "stats",
                 "self-test", "demo", "speed-proof", "status", "qa"])
    parser.add_argument("--count", type=int, default=16,
                        help="items for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": music_sources_sizing()}
    elif args.action == "census":
        payload = census()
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
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
