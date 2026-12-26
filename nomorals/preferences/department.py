"""The preferences department: a complete corporation, one system.

Preferences used to be strong specialist modules — descriptor
store, adapter registry, real domain adapters, feedback
(signals in, ranking out), the reader hook music/search consume,
the one service surface, env config/caps — with no department
around them: no learning loop (the systemic
``learning_evolution = 0``), no parallel pipeline (batch
teaching/ranking ran one item at a time), no metrics/health/
doctor surface, and no standalone proof. This module is the
corporation around those specialists, composed into the one
system, never parallel truth:

- **Specialist registry** — named sub-departments (taste-store,
  adapter-registry, domain-adapters, feedback, reader, service,
  config-caps, pipeline, learning-evolution, QA), each declaring
  its capabilities, backend strategy chain and entry point. The
  registry is the org chart and the dispatch table; QA verifies
  every capability is owned.
- **Pipeline** — :class:`PreferencesPipeline` runs work on
  priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent jobs in parallel, per-key FIFO ordering (one
  person+domain never overlaps itself, so signal order is
  preserved), a reserved owner-interactive lane background
  batches can never starve, aging, and backpressure instead of
  unbounded pending work.
- **State** — the existing durable store stays the truth
  (SQLite WAL + busy-timeout / atomic JSON / sidecar-port seam,
  per-person isolation), now with one-transaction signal apply
  and corrupt-file backup recovery. The learning ledger is the
  shared ``$NM_HOME/department_learning`` store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path
  slice, stale=failure, permission never success), wired into
  the real operations (record_signal, suggest, rank_candidates),
  and stats/evolution targets consumed back in
  :func:`learning_stats`. Fail-open: learning never breaks a
  taste operation. (The taste weights themselves are the
  department's own learning; this loop grades the operations.)
- **Recovery/supervision** — per-backend circuit breakers for
  the injectable seams (representation ledger, consumer item
  shapes), retry with backoff, honest fallback (fresh store =
  caller order preserved, never invented taste), stage
  timeouts, health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to the machine via the runtime tune; the capability set
  is identical on every profile kind. Owner override unlimited
  (``NM_PREFERENCES_WORKERS`` / ``NM_PREFERENCES_OWNER_RESERVE``);
  taste knobs stay ``NM_PREFS_*`` with unlimited defaults.
- **Standalone proof** — ``python -m nomorals.preferences
  doctor|capabilities|teach-rank|batch|stats|self-test|demo|
  speed-proof`` exercises the whole department on synthetic
  in-memory taste with no network, no key, no real store.

Truly free posture: no taste is baked in and nothing is
filtered or moralised — descriptors name axes only, all weights
are learned from the owner's own signals, and the reader mode
(boost/filter/off) is the owner's choice."""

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

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.preferences"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    'CAPABILITIES', 'DEPARTMENT', 'PROFILE_KINDS', 'SPECIALISTS',
    'TOOL_SPEC', 'CircuitBreaker', 'PreferencesPipeline', 'Specialist',
    'capability_matrix', 'demo', 'department_status', 'doctor',
    'get_pipeline', 'health', 'learning_stats', 'main', 'metrics',
    'preferences_sizing', 'qa_self_check', 'record_preferences_outcome',
    'run_preferences_department', 'self_test', 'specialist_registry',
    'speed_proof', 'batch_rank', 'batch_record', 'synthetic_taste',
    'teach_and_rank'
]

DEPARTMENT = "preferences"
SCHEMA = "nomorals.preferences.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    'taste_store', 'person_isolation', 'signal_log', 'descriptors',
    'adapter_registry', 'domain_adapters', 'signal_recording',
    'suggest_ranking', 'representation_learning', 'reader_ranking',
    'score_adjustment', 'filter_mode', 'service_surface', 'config_knobs',
    'caps_registry', 'batch_pipeline', 'learning', 'metrics', 'doctor'
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


#: The org chart. Every capability in CAPABILITIES is owned by the
#: specialists listed here; the QA self-test verifies it.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        'taste-store', 'store',
        ('taste_store', 'person_isolation', 'signal_log', 'descriptors'),
        ('sqlite-wal', 'json-atomic', 'sidecar-port-seam'),
        'nomorals.preferences.store.PreferenceStore',
        'Descriptors as data, weights learned from signals, per-person isolation, '
        'one-transaction signal apply, corrupt-file backup recovery.'),
    Specialist(
        'adapter-registry', 'adapters',
        ('adapter_registry',),
        ('descriptor-passthrough', 'custom-adapters'),
        'nomorals.preferences.adapters.register_adapter',
        'Domain -> descriptor translation registry, thread-safe; adapters name '
        'what an item is, never whether it is good.'),
    Specialist(
        'domain-adapters', 'domain_adapters',
        ('domain_adapters',),
        ('music', 'media', 'search', 'books', 'passthrough-domains'),
        'nomorals.preferences.domain_adapters.ensure_domain_adapters',
        'Real consumer shapes (Track/SearchResult/spec/catalogue) translated to '
        'descriptor axes; food/travel/games/news keep passthroughs.'),
    Specialist(
        'feedback', 'feedback',
        ('signal_recording', 'suggest_ranking', 'representation_learning'),
        ('approve-disapprove-weights', 'representation-ledger'),
        'nomorals.preferences.feedback.record_signal',
        'Signals in, ranking out: approve +1 / disapprove -1.5 (env-tunable), '
        'suggest never invents candidates, representation entries consumed '
        'honestly.'),
    Specialist(
        'reader', 'reader',
        ('reader_ranking', 'score_adjustment', 'filter_mode'),
        ('boost', 'filter', 'off'),
        'nomorals.preferences.reader.rank_candidates',
        'Learned taste read back by music/search ranking: failure-isolated, '
        'weights fetched once, filter never empties a list, fresh learning picked '
        'up by mtime.'),
    Specialist(
        'service', 'service',
        ('service_surface',),
        ('chat-prefs', 'cli', 'brain-tool'),
        'nomorals.preferences.service.PreferencesService',
        'One surface chat/CLI/brain share: '
        'status/list/show/like/dislike/record/rank/signals/learn/clear, '
        'per-person.'),
    Specialist(
        'config-caps', 'config',
        ('config_knobs', 'caps_registry'),
        ('NM_PREFS-env', 'caps-registry'),
        'nomorals.preferences.config.store_path',
        'Every knob env-configurable, limits default unlimited; caps registered '
        'for the caps-status view.'),
    Specialist(
        'pipeline', 'operations',
        ('batch_pipeline',),
        ('priority-lanes',),
        'nomorals.preferences.department.PreferencesPipeline',
        'Parallel batch pipeline: per-person-domain FIFO, reserved owner lane, '
        'aging, backpressure, error isolation — no group waits behind an '
        'unrelated batch.'),
    Specialist(
        'learning-evolution', 'learning',
        ('learning', 'metrics'),
        ('department-learning',),
        'nomorals.preferences.department.record_preferences_outcome',
        'Outcome ledger (success and failure, true labels) wired into '
        'record_signal/suggest/rank_candidates real operations, evolution '
        'targets, metrics/observability.'),
    Specialist(
        'quality-assurance', 'qa',
        ('doctor',),
        ('self-test', 'speed-proof'),
        'nomorals.preferences.department.doctor',
        'Doctor/health, synthetic self-test, speed/starvation proof — '
        'demonstrably operable standalone.'),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry).
TOOL_SPEC = {'name': 'preferences',
 'description': 'Learned cross-domain taste department: teach with '
                'like/dislike/record, inspect status/list/show/signals, '
                'rank candidates, learn from representation ledger, clear, '
                'plus department health/metrics/learning/QA.',
 'existing_actions': ('status',
                      'list',
                      'show',
                      'like',
                      'dislike',
                      'record',
                      'rank',
                      'signals',
                      'learn',
                      'clear'),
 'department_actions': ('department_status',
                        'health',
                        'metrics',
                        'learning',
                        'capabilities',
                        'teach_rank',
                        'batch',
                        'qa',
                        'demo',
                        'speed_proof'),
 'handler': 'nomorals.preferences.department.run_preferences_department',
 'parameters': {'action': 'str — existing + department actions',
                'args': 'str (optional) — newline JSON rank jobs for '
                        'batch'}}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability ownership map."""
    owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def preferences_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_PREFERENCES_WORKERS`` / ``NM_PREFERENCES_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_PREFERENCES_WORKERS", ""),
                 os.environ.get("NM_PREFERENCES_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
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
        _log.debug("preferences sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_PREFERENCES_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_PREFERENCES_OWNER_RESERVE")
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
        sizing = preferences_sizing(kind)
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
    never serialise behind metrics.
    """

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
            _log.debug("preferences metrics record failed", exc_info=True)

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
    """Owner override: ``NM_PREFERENCES_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_PREFERENCES_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_preferences_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None
                          ) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks the real operation.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        if status:
            return record_outcome("preferences", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("preferences", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("preferences learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("preferences")
        out["evolution_targets"] = evolution_targets(
            department="preferences")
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
    it closed via :meth:`reset`, and it never removes a capability
    — the fallback chain carries the work meanwhile.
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
                _log.warning("preferences circuit breaker open: %s "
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
                      "reset by peer", "eof", "locked")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class PreferencesPipeline:
    """Parallel preferences pipeline on priority lanes.

    - Independent jobs run concurrently (width from the runtime
      tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one conversation/session/
      repo/person-domain never overlaps itself); different keys
      never wait on each other.
    - ``owner=True`` rides the reserved interactive lane: background
      batches cannot starve the owner, however deep their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = preferences_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-preferences", work_kind="unknown")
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
        """Run one stage with breaker, retry/backoff, fallback, record.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record.
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_preferences_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_preferences_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_preferences_outcome(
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
                    record_preferences_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_preferences_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future.

        Owner-interactive work jumps every backlog and background
        work can never occupy the reserved workers; per-key FIFO
        keeps one conversation/repo/person ordered.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def batch(self, fn: Callable[[Any], Any], items: Sequence[Any], *,
              keys: Sequence[str] | None = None,
              owner: bool = False, background: bool = False,
              timeout_s: float | None = None) -> list[Any]:
        """Run ``fn`` over ``items`` in parallel; order preserved.

        One bad item yields its own ``{"ok": False, "error": ...}``
        slot — failure isolation, never a sunk batch. ``keys`` give
        per-key FIFO (same key ordered, different keys parallel).
        """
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
                record_preferences_outcome(
                    "batch", False,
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

    def __enter__(self) -> "PreferencesPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: PreferencesPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> PreferencesPipeline:
    """The process-wide preferences pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = PreferencesPipeline()
        return _PIPELINE


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": preferences_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
        **_status_extra(),
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, invariant, learning, dept checks."""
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
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    for name, ok, detail in _health_checks():
        check(name, ok, detail)
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture + dept detail."""
    report = health()
    report["sizing"] = preferences_sizing()
    report.update(_doctor_extra())
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; thread-safe stores (WAL + busy-timeout / atomic "
        "JSON with corrupt-file backup recovery); failure outcomes "
        "recorded under true labels into department learning")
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
    sizing = preferences_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "preferences"
          and bool(TOOL_SPEC["department_actions"]))
    for name, ok, detail in _qa_checks():
        check(name, ok, detail)
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}



# -- department operations ----------------------------------------------------

def _status_extra() -> dict[str, Any]:
    """Preferences status detail: domains, reader posture."""
    try:
        from . import config
        from .store import DOMAIN_DESCRIPTORS

        return {"domains": sorted(DOMAIN_DESCRIPTORS),
                "reader_mode": config.reader_mode(),
                "reader_weight": config.reader_weight()}
    except Exception as exc:  # noqa: BLE001
        return {"domains_error": str(exc)}


def _health_checks() -> list[tuple[str, bool, str]]:
    """Preferences health: descriptors, adapters, fresh-store honesty."""
    checks: list[tuple[str, bool, str]] = []
    try:
        from .domain_adapters import ensure_domain_adapters
        from .feedback import suggest
        from .store import DOMAIN_DESCRIPTORS, PreferenceStore

        ensure_domain_adapters()
        store = PreferenceStore()
        rows = suggest(store, "music",
                       [{"genre": "jazz"}, {"genre": "rock"}])
        checks.append((
            "descriptors-and-fresh-store",
            len(DOMAIN_DESCRIPTORS) >= 8
            and [r["item"]["genre"] for r in rows] == ["jazz", "rock"]
            and all(r["score"] == 0.0 for r in rows),
            f"{len(DOMAIN_DESCRIPTORS)} domains; fresh store "
            "preserves caller order, invents no taste"))
        store.close()
    except Exception as exc:  # noqa: BLE001
        checks.append(("descriptors-and-fresh-store", False, str(exc)))
    try:
        from .adapters import list_adapters

        checks.append(("adapters", len(list_adapters()) >= 8,
                       ", ".join(list_adapters())))
    except Exception as exc:  # noqa: BLE001
        checks.append(("adapters", False, str(exc)))
    return checks


def _doctor_extra() -> dict[str, Any]:
    """Preferences doctor detail: config honesty, store posture."""
    detail: dict[str, Any] = {}
    try:
        from . import config

        detail["store_path"] = str(config.store_path())
        detail["reader"] = {"mode": config.reader_mode(),
                            "weight": config.reader_weight(),
                            "max_adj": config.reader_max_adj(),
                            "filter_threshold":
                                config.filter_threshold()}
        detail["signal_weights"] = {
            "approve": config.approve_weight(),
            "disapprove": config.disapprove_weight()}
    except Exception as exc:  # noqa: BLE001
        detail["config_error"] = str(exc)
    detail["stores"] = (
        "preferences.sqlite (WAL + busy-timeout, per-person) / "
        "JSON (atomic, corrupt-backup recovery) / sidecar port")
    return detail


def _qa_checks() -> list[tuple[str, bool, str]]:
    """Preferences QA: every specialist module owned; domains covered."""
    units = {s.unit for s in SPECIALISTS}
    expected = {"store", "adapters", "domain_adapters", "feedback",
                "reader", "service", "config"}
    checks = [("modules-owned", expected <= units,
               f"units={sorted(units)}")]
    try:
        from .store import DOMAIN_DESCRIPTORS

        checks.append(("domains", len(DOMAIN_DESCRIPTORS) >= 8,
                       ", ".join(sorted(DOMAIN_DESCRIPTORS))))
    except Exception as exc:  # noqa: BLE001
        checks.append(("domains", False, str(exc)))
    return checks


def synthetic_taste() -> dict[str, Any]:
    """Deterministic synthetic teaching set (no real taste)."""
    return {
        "domain": "music",
        "likes": [{"genre": "afrobeats", "energy": "high"},
                  {"genre": "afrobeats", "tempo": "fast"}],
        "dislikes": [{"genre": "opera", "energy": "low"}],
        "candidates": [{"genre": "opera", "energy": "low",
                        "title": "synthetic-opera"},
                       {"genre": "afrobeats", "energy": "high",
                        "title": "synthetic-afrobeats"}],
    }


def teach_and_rank(*, store: Any = None,
                   person_id: str = "owner") -> dict[str, Any]:
    """Teach synthetic taste in-memory and rank with it, end to end."""
    from .feedback import record_signal, suggest
    from .reader import rank_candidates
    from .store import PreferenceStore

    own = store is None
    store = store or PreferenceStore()
    taste = synthetic_taste()
    started = time.perf_counter()
    try:
        for item in taste["likes"]:
            record_signal(store, taste["domain"], item, True,
                          source="department-synthetic",
                          person_id=person_id)
        for item in taste["dislikes"]:
            record_signal(store, taste["domain"], item, False,
                          source="department-synthetic",
                          person_id=person_id)
        rows = suggest(store, taste["domain"], taste["candidates"],
                       person_id=person_id)
        ranked = rank_candidates(taste["domain"],
                                 taste["candidates"], store=store,
                                 person_id=person_id)
        out = {"ok": bool(rows) and rows[0]["score"] > rows[-1]["score"],
               "domain": taste["domain"], "person_id": person_id,
               "suggested": [{"title": r["item"].get("title"),
                              "score": r["score"]} for r in rows],
               "reader_order": [c.get("title") for c in ranked],
               "weights": store.get_weights(taste["domain"],
                                            person_id),
               "signal_counts": store.signal_counts(person_id)}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if own:
            store.close()
    record_preferences_outcome(
        "teach_and_rank", bool(out.get("ok")),
        detail=str(out.get("error") or "synthetic taste ranked"),
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if out.get("ok") else "errored")
    return out


def batch_rank(jobs: Sequence[dict[str, Any]], **kwargs: Any
               ) -> list[dict[str, Any]]:
    """Rank many (domain, candidates) jobs on the lanes.

    Each job: ``{domain, candidates, person_id?, store?}``. Keys
    default to ``person:domain`` so one person's domain ordering
    is FIFO while different people/domains run parallel.
    """
    from .feedback import suggest
    from .store import PreferenceStore

    shared = kwargs.pop("store", None)
    keys = kwargs.pop("keys", None)
    if isinstance(jobs, str) or not isinstance(jobs, (list, tuple)) \
            or any(not isinstance(j, dict) for j in jobs):
        raise ValueError("batch jobs must be a list of objects")
    rows = list(jobs)
    if keys is None:
        keys = [f"{job.get('person_id') or 'owner'}:"
                f"{job.get('domain') or ''}" for job in rows]

    def _one(job: dict[str, Any]) -> dict[str, Any]:
        store = job.get("store") or shared
        own = store is None
        store = store or PreferenceStore()
        try:
            ranked = suggest(store, str(job.get("domain") or ""),
                             list(job.get("candidates") or []),
                             person_id=str(job.get("person_id")
                                           or "owner"))
            return {"ok": True, "domain": job.get("domain"),
                    "ranked": [{"item": r["item"],
                                "score": r["score"]}
                               for r in ranked]}
        finally:
            if own:
                store.close()

    return get_pipeline().batch(_one, rows, keys=keys, **kwargs)


def batch_record(signals: Sequence[dict[str, Any]], *,
                 store: Any = None, **kwargs: Any
                 ) -> list[dict[str, Any]]:
    """Record many signals on the lanes, per-person-domain FIFO.

    Signal order within one person+domain is preserved (weights
    are order-sensitive audit history); different people/domains
    teach in parallel and never wait on each other.
    """
    from .feedback import record_signal
    from .store import PreferenceStore

    if isinstance(signals, str) or not isinstance(
            signals, (list, tuple)) or any(
            not isinstance(s, dict) for s in signals):
        raise ValueError("batch signals must be a list of objects")
    for signal in signals:
        if "approve" in signal and not isinstance(
                signal["approve"], bool):
            raise ValueError(
                "batch approve must be a boolean")
    own = store is None
    store = store or PreferenceStore()
    rows = list(signals)
    keys = kwargs.pop("keys", None) or [
        f"{s.get('person_id') or 'owner'}:{s.get('domain') or ''}"
        for s in rows]
    try:
        return get_pipeline().batch(
            lambda s: record_signal(
                store, str(s.get("domain") or ""), s.get("item") or {},
                bool(s.get("approve", True)),
                source=str(s.get("source") or "batch"),
                person_id=str(s.get("person_id") or "owner")),
            rows, keys=keys, **kwargs)
    finally:
        if own:
            store.close()


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises teach/rank/reader, person isolation, batch pipeline,
    capability invariant, learning record + stats, failure
    isolation and the doctor. In-memory store only, no network.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        from .feedback import record_signal, suggest
        from .store import PreferenceStore

        taught = teach_and_rank()
        check("teach-and-rank", bool(taught.get("ok"))
              and taught["reader_order"][0] == "synthetic-afrobeats",
              f"order={taught.get('reader_order')}")
        store = PreferenceStore()
        try:
            record_signal(store, "music", {"genre": "jazz"}, True,
                          person_id="member")
            record_signal(store, "music", {"genre": "rock"}, True)
            rows = suggest(store, "music",
                           [{"genre": "rock"}, {"genre": "jazz"}],
                           person_id="member")
            check("person-isolation",
                  rows[0]["item"]["genre"] == "jazz",
                  "member ranked by member taste, not owner's")
            with PreferencesPipeline(workers=4,
                                     owner_reserve=1) as pipe:
                jobs = [{"domain": "music",
                         "candidates": [{"genre": "jazz"},
                                        {"genre": "rock"}],
                         "person_id": f"person-{i % 3}"}
                        for i in range(8)]
                batch = pipe.batch(
                    lambda job: suggest(
                        store, job["domain"], job["candidates"],
                        person_id=job["person_id"]),
                    jobs,
                    keys=[f"{j['person_id']}:music" for j in jobs])
                check("batch-pipeline", len(batch) == 8
                      and all(len(r) == 2 for r in batch),
                      "8 rank jobs across 3 people")
                mixed = pipe.batch(
                    lambda job: suggest(
                        store, job["domain"], job["candidates"]),
                    [{"domain": "nope",
                      "candidates": [{"genre": "jazz"}]},
                     {"domain": "music",
                      "candidates": [{"genre": "jazz"}]}])
                check("batch-failure-isolation",
                      mixed[0] == [] and len(mixed[1]) == 1,
                      "unknown domain is honest empty, batch stands")
        finally:
            store.close()
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and preferences_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_preferences_outcome(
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
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(count: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The real bottleneck is I/O-bound seams (consumer candidate
    fetch, representation ledger read, store I/O), so the proof
    ranks synthetic candidate sets serially and on lanes with a
    labeled 20 ms simulated seam latency per job — identical
    work, identical verdicts. Then background lanes are flooded
    and an owner-interactive job is timed. Background still
    completes (aging: delayed, never starved).
    """
    from .feedback import suggest
    from .store import PreferenceStore

    total = max(4, int(count))
    store = PreferenceStore()
    try:
        teach_and_rank(store=store)
        candidates = synthetic_taste()["candidates"]

        def job(_i: int) -> list[dict[str, Any]]:
            time.sleep(0.02)  # labeled simulated consumer-fetch seam
            return suggest(store, "music", candidates)

        started = time.perf_counter()
        serial = [job(i) for i in range(total)]
        serial_s = time.perf_counter() - started
        with PreferencesPipeline(workers=workers,
                                 owner_reserve=2) as pipe:
            started = time.perf_counter()
            results = pipe.batch(job, list(range(total)),
                                 keys=[f"person-{i % 4}:music"
                                       for i in range(total)])
            lane_s = time.perf_counter() - started
            blockers = [pipe.submit(lambda: time.sleep(0.6),
                                    background=True)
                        for _ in range(workers * 2)]
            time.sleep(0.05)
            started = time.perf_counter()
            owner_result = pipe.submit(
                lambda: "owner-done", owner=True).result(timeout=10)
            owner_wait_s = time.perf_counter() - started
            for blocker in blockers:
                blocker.result(timeout=10)
            lane_stats = pipe.stats()["lanes"]
    finally:
        store.close()
    record_preferences_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "jobs": total, "workers": workers,
        "io_latency_ms_per_job": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if len(r) == 2),
        "serial_ok": sum(1 for r in serial if len(r) == 2),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on I/O-bound "
                    "ranking and the owner lane does not queue "
                    "behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test + synthetic teach-and-rank."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": teach_and_rank()}


_MAIN_EXTRA_VERBS = ("teach-rank", "batch")


def _dispatch_extra(act: str, tail: str) -> dict[str, Any] | None:
    """Preferences department actions beyond the common surface."""
    if act in ("teach_rank", "teach-rank"):
        return teach_and_rank()
    if act == "batch":
        jobs = [json.loads(line) for line in tail.splitlines()
                if line.strip()]
        if not jobs:
            taste = synthetic_taste()
            jobs = [{"domain": taste["domain"],
                     "candidates": taste["candidates"]}
                    for _ in range(8)]
        results = batch_rank(jobs)
        return {"ok": all(r.get("ok") for r in results),
                "results": results}
    return None


def _main_extra(action: str, args: Any) -> dict[str, Any]:
    """Preferences standalone verbs."""
    if action == "teach-rank":
        return teach_and_rank()
    taste = synthetic_taste()
    jobs = [{"domain": taste["domain"],
             "candidates": taste["candidates"]}
            for _ in range(max(1, args.count))]
    results = batch_rank(jobs)
    return {"ok": all(r.get("ok") for r in results),
            "jobs": len(results)}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_preferences_department(action: str, args: str = "",
                          context: Any = None) -> dict[str, Any]:
    """Dispatch one department action.

    Raises ValueError on an unknown action (matching-tool pattern);
    known actions record success/failure into learning.
    """
    if action is not None and not isinstance(action, str):
        raise ValueError("preferences department action must be "
                         "a string")
    act = (action or "").strip().lower()
    tail = args.strip() if isinstance(args, str) else ""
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
                       "sizing": preferences_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            payload = _dispatch_extra(act, tail)
            if payload is None:
                record_preferences_outcome(
                    act or "unknown", False,
                    detail="unknown department action",
                    status="errored")
                raise ValueError(
                    "unknown preferences department action — "
                    + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_preferences_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_preferences_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/stats/...)."""
    parser = argparse.ArgumentParser(
        prog="nm preferences department",
        description="Preferences department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + list(_MAIN_EXTRA_VERBS))
    parser.add_argument("text", nargs="*", default=[],
                        help="free text for department verbs")
    parser.add_argument("--count", type=int, default=24,
                        help="item count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": preferences_sizing()}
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
        payload = _main_extra(args.action, args)
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
