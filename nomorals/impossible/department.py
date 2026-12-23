"""The impossible department: a complete corporation, one system.

Impossible used to be strong specialists — formulate, classify, prior art, digestion sources, transfer, first-principles, feasibility gate, hypothesis, attempt queue, honesty ledger, library, bridges, digest — with no department around them: no learning loop (the systemic learning_evolution = 0), serial network sweeps (six prior-art endpoints + fourteen digestion sources + digest problems/topics each queued behind the slowest dead endpoint), and no standalone proof.

This module is the corporation around those specialists, composed
into the one system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package plus the pipeline, learning/evolution and
  QA. QA verifies every capability is owned and every module is
  covered.
- **Pipeline** — :class:`ImpossiblePipeline` runs work on priority lanes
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
  without limit (``NM_IMPOSSIBLE_WORKERS``, ``NM_IMPOSSIBLE_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.impossible.department
  doctor|capabilities|census|stats|self-test|demo|speed-proof``
  (also runnable as a plain script path) exercises the whole
  department on synthetic seams: no network, no credentials.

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
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.impossible"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "ImpossiblePipeline",
    "Specialist", "capability_matrix", "census", "demo",
    "department_status", "doctor", "health", "learning_stats",
    "main", "metrics", "qa_self_check", "record_impossible_outcome",
    "run_impossible_department", "self_test", "speed_proof",
    "specialist_registry", "impossible_sizing",
]

DEPARTMENT = "impossible"
SCHEMA = "nomorals.impossible.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package — QA fails on an uncovered module.
MODULES = ('__init__', '_learning', 'attempt', 'bridges', 'charter', 'chat', 'classify', 'constants', 'core', 'department', 'digest', 'feasible', 'first_principles', 'formulate', 'human', 'hypothesis', 'lattice', 'ledger', 'library', 'physics', 'prior_art', 'sources', 'transfer')

#: Canonical capability set — identical on every profile.
CAPABILITIES = ('formulation', 'classification', 'charter_lattice', 'prior_art', 'digestion_sources', 'transfer', 'first_principles', 'feasibility_gate', 'hypothesis', 'human_simulation', 'attempt_queue', 'honesty_ledger', 'library_shelving', 'bridges_cross_query', 'physics_seat', 'digest_tick', 'chat_surface', 'pipeline_lanes', 'learning_evolution', 'qa_doctor', 'recovery', 'materials_constants')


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
        'nomorals.impossible.department.health',
        'Corporation direction: org chart, sizing, pipeline, health/doctor/QA, metrics, recovery.'),
    Specialist(
        'learning-seam', '_learning',
        ('learning_evolution',),
        ('department-learning',),
        'nomorals.impossible._learning.record',
        'True-label outcome recording on every real operation path.'),
    Specialist(
        'package-surface', '__init__',
        ('chat_surface',),
        ('package-exports',),
        'nomorals.impossible',
        'Package exports: ImpossibleMadePossible.'),
    Specialist(
        'core-pipeline', 'core',
        ('formulation', 'pipeline_lanes'),
        ('parallel-stages', 'submit-many'),
        'nomorals.impossible.core.ImpossibleMadePossible.submit',
        'Full dossier pipeline: parallel independent stages, submit_many, attempt rebuild.'),
    Specialist(
        'formulate', 'formulate',
        ('formulation',),
        ('wish-stripping', 'clarifications'),
        'nomorals.impossible.formulate.formulate',
        'Problem formulation; underspecified returns clarifications, never a guess.'),
    Specialist(
        'classify', 'classify',
        ('classification',),
        ('kind-taxonomy',),
        'nomorals.impossible.classify.classify',
        'Impossibility classification against the charter kinds.'),
    Specialist(
        'charter', 'charter',
        ('charter_lattice',),
        ('status-lifecycle',),
        'nomorals.impossible.charter.charter',
        'Charter: kinds, statuses, nothing-refused stance.'),
    Specialist(
        'lattice', 'lattice',
        ('charter_lattice',),
        ('zones-courses', 'known-impossible'),
        'nomorals.impossible.lattice.lattice',
        'Zone/course lattice and known-impossible walls.'),
    Specialist(
        'prior-art', 'prior_art',
        ('prior_art',),
        ('openalex', 'arxiv', 'semantic-scholar', 'pubmed', 'crossref', 'patentsview', 'key-gated-honest'),
        'nomorals.impossible.prior_art.prior_art',
        'Parallel prior-art sweep incl. failed-attempt query; key-gated sources honest.'),
    Specialist(
        'digestion-sources', 'sources',
        ('digestion_sources',),
        ('free-sources', 'key-gated-honest', 'manual-honest'),
        'nomorals.impossible.sources.digest_sources',
        'Question-led digestion across the source registry, parallel fetch.'),
    Specialist(
        'transfer', 'transfer',
        ('transfer',),
        ('triz', 'scamper', 'morphological', 'inversion'),
        'nomorals.impossible.transfer.transfer_all',
        'Cross-domain transfer moves: TRIZ/SCAMPER/morphology/inversion.'),
    Specialist(
        'first-principles', 'first_principles',
        ('first_principles',),
        ('decompose', 'worked-examples'),
        'nomorals.impossible.first_principles.decompose',
        'Requirement questioning, deletion/simplification/optimisation rebuild.'),
    Specialist(
        'feasibility-gate', 'feasible',
        ('feasibility_gate',),
        ('dimensional', 'conservation', 'thermo', 'materials', 'scale', 'cost', 'manufacturability'),
        'nomorals.impossible.feasible.gate',
        'Physics/economics feasibility gate with named checks.'),
    Specialist(
        'hypothesis', 'hypothesis',
        ('hypothesis',),
        ('ranked-hypotheses', 'falsifiers', 'reframe'),
        'nomorals.impossible.hypothesis.hypothesize',
        'Ranked competing hypotheses, cheapest killing experiment, achievable reframe.'),
    Specialist(
        'human', 'human',
        ('human_simulation',),
        ('common-sense', 'mental-simulation', 'backtracking'),
        'nomorals.impossible.human.common_sense',
        'Common-sense checks, mental simulation, learn-from-failure.'),
    Specialist(
        'attempt-queue', 'attempt',
        ('attempt_queue',),
        ('hardware-spec', 'software-brief', 'dormancy'),
        'nomorals.impossible.attempt.AttemptQueue',
        'Standing attempt queue: dedup, persisted dormancy, spec/brief deliverables.'),
    Specialist(
        'honesty-ledger', 'ledger',
        ('honesty_ledger',),
        ('evidence-graded-status', 'conflicts', 'audit-trail'),
        'nomorals.impossible.ledger.HonestyLedger',
        'Evidence-graded claim ledger; never promoted past evidence; corrupt store quarantined.'),
    Specialist(
        'library', 'library',
        ('library_shelving',),
        ('knowledge-graph-seam', 'provenance'),
        'nomorals.impossible.library.shelve_digestion',
        'Shelve/retrieve digested knowledge with provenance.'),
    Specialist(
        'bridges', 'bridges',
        ('bridges_cross_query',),
        ('wisdomkeeper', 'bookforge', 'science-gate'),
        'nomorals.impossible.bridges.cross_query',
        'Three knowledge systems hand in hand, asked in parallel.'),
    Specialist(
        'physics-seat', 'physics',
        ('physics_seat',),
        ('physics-sources', 'feasibility-gate'),
        'nomorals.impossible.physics.ask_physics',
        'Physics seat: sourced answers through the feasibility gate.'),
    Specialist(
        'digest', 'digest',
        ('digest_tick',),
        ('parallel-problems', 'standing-topics', 'budget'),
        'nomorals.impossible.digest.digest_tick',
        'Always-on digest tick: parallel problems/topics, persisted dormancy, shelving.'),
    Specialist(
        'constants', 'constants',
        ('materials_constants',),
        ('materials-table', 'pareto-front'),
        'nomorals.impossible.constants.get_material',
        'Materials/constants table with Pareto selection.'),
    Specialist(
        'chat-surface', 'chat',
        ('chat_surface',),
        ('chat-control', 'cli-control'),
        'nomorals.impossible.chat.control_impossible',
        '/impossible solve|digest|library|sources|cross|department surface.'),
)

TOOL_SPEC = {
    "name": "impossible_department",
    "description": "Impossible department: formulate/classify/prior-art/transfer/gate/hypothesis/attempt/ledger/digest, plus health/metrics/learning/QA surfaces.",
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "census", "demo", "speed_proof"),
    "handler": "nomorals.impossible.department.run_impossible_department",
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
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


# -- profile-aware sizing (capability invariant) -------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE = {"embedded": (1, 1024), "termux": (4, 4096),
              "mobile": (4, 4096), "vps": (4, 8192),
              "pc": (8, 16384), "workstation": (16, 65536)}


def impossible_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals; owner env pins
    (``NM_IMPOSSIBLE_WORKERS`` / ``NM_IMPOSSIBLE_OWNER_RESERVE``) win without limit. The capability
    set alongside is the invariant — same on Termux as on a
    workstation; fast never means design down.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_IMPOSSIBLE_WORKERS", ""),
                 os.environ.get("NM_IMPOSSIBLE_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import (ENVELOPES, EnvironmentProfile,
                                    LiveSignals)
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
        _log.debug("impossible sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_IMPOSSIBLE_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_IMPOSSIBLE_OWNER_RESERVE") or "").strip()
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
        sizing = impossible_sizing(kind)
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
            _log.debug("impossible metrics record failed", exc_info=True)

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
    """Owner override: ``NM_IMPOSSIBLE_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_IMPOSSIBLE_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_impossible_outcome(action: str, success: bool, *,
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
        _log.debug("impossible learning record failed: %s", exc)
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
                _log.warning("impossible circuit breaker open: %s "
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

class ImpossiblePipeline:
    """Parallel impossible pipeline on priority lanes.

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

        sizing = impossible_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-impossible",
            # Generic door: stages mix network waits and local
            # deterministic reasoning; per-job work_kind= declares.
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
                record_impossible_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_impossible_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_impossible_outcome(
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
                    record_impossible_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_impossible_outcome(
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
            from ..core.lanes import (BACKGROUND, INTERACTIVE,
                                      STANDARD, normalize_work_kind)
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
                record_impossible_outcome(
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

    def __enter__(self) -> "ImpossiblePipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: ImpossiblePipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> ImpossiblePipeline:
    """The process-wide impossible pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = ImpossiblePipeline()
        return _PIPELINE


# -- department operations (specialists, supervised + recorded) ------

def census() -> dict[str, Any]:
    """Sources/lattice/charter census — honest counts, no network."""
    from . import sources as _sources
    from .charter import charter as _charter
    from .lattice import lattice as _lattice

    rows = _sources.sources()
    access: dict[str, int] = {}
    for row in rows:
        access[row["access"]] = access.get(row["access"], 0) + 1
    return {
        "ok": True, "department": DEPARTMENT,
        "digestion_sources": len(rows), "access": access,
        "domains": _sources.domains(),
        "lattice_zones": sorted(_lattice().get("zones", {})),
        "charter_statuses": list(_charter().get("statuses", [])),
        "summary": (f"{len(rows)} digestion sources "
                    f"({access.get('free', 0)} free, "
                    f"{access.get('needs_key', 0)} key-gated, "
                    f"{access.get('manual', 0)} manual)"),
        "unverified": ("live prior-art/digestion backends are "
                       "unverified until a sweep is run against "
                       "them; key-gated/manual sources never "
                       "report found"),
    }


def synthetic_searchers(latency_s: float = 0.0) -> dict[str, Any]:
    """Fake prior-art searchers (proof seam, no network)."""
    from .prior_art import FREE_SEARCHERS

    def make(name):
        def search(query, limit=3):
            if latency_s:
                time.sleep(latency_s)
            return [{"source": name, "status": "found",
                     "title": f"synthetic {name} hit for {query}"}]
        return search

    return {name: make(name) for name in FREE_SEARCHERS}


def synthetic_fetch(latency_s: float = 0.0) -> Callable[..., Any]:
    """Fake digestion fetcher (proof seam, no network)."""
    def fetch(key, query, limit=2):
        if latency_s:
            time.sleep(latency_s)
        return [{"source": key, "status": "found",
                 "title": f"synthetic {key} hit"}]
    return fetch


def prior_art_sweep(query: str, *, searchers: dict | None = None,
                    workers: int | None = None,
                    owner: bool = False) -> dict[str, Any]:
    """Prior-art sweep in parallel (prior-art specialist)."""
    from .prior_art import prior_art

    return prior_art(query, searchers=searchers, workers=workers,
                     owner=owner)


def digestion_sweep(query: str, *,
                    domains: list[str] | None = None,
                    fetch_fn: Callable[..., Any] | None = None,
                    workers: int | None = None,
                    owner: bool = False) -> dict[str, Any]:
    """Digestion sweep in parallel (sources specialist)."""
    from .sources import digest_sources

    return digest_sources(query, domains=domains, fetch_fn=fetch_fn,
                          workers=workers, owner=owner)

# -- status / health / doctor / QA -----------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, census, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": impossible_sizing(),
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
            importlib.import_module(f"nomorals.impossible.{module}")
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
    report["sizing"] = impossible_sizing()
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
    sizing = impossible_sizing("termux")
    check("capability-invariant-termux",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "impossible_department"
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

    from .core import ImpossibleMadePossible
    from .digest import digest_tick
    from .prior_art import prior_art
    from .sources import digest_sources

    art = prior_art("synthetic problem",
                    searchers=synthetic_searchers())
    check("parallel-prior-art",
          len(art["results"]) == 6
          and all(rows and rows[0]["status"] == "found"
                  for rows in art["results"].values()),
          art["summary"])
    dig = digest_sources("synthetic", domains=["physics"],
                         fetch_fn=synthetic_fetch())
    check("parallel-digestion", bool(dig["sources_read"])
          and any(r.get("status") == "found"
                  for rows in dig["results"].values() for r in rows),
          dig["summary"])
    with tempfile.TemporaryDirectory() as tmp:
        imp = ImpossibleMadePossible(
            ledger_path=str(Path(tmp) / "ledger.json"),
            queue_path=str(Path(tmp) / "queue.json"),
            spec_dir=str(Path(tmp) / "specs"))
        dossier = imp.submit(
            "a software tool that schedules focus sessions "
            "for a small team", domain="software")
        check("submit-dossier", bool(dossier.get("claim_id")),
              dossier.get("status", ""))
        attempt = imp.attempt(dossier["claim_id"])
        check("software-attempt-kind",
              attempt.get("kind") == "software",
              str(attempt.get("kind")))
        # Dormancy persists across ticks (regression: in-memory
        # counter never accumulated, nothing went cold).
        imp2 = ImpossibleMadePossible(
            ledger_path=str(Path(tmp) / "ledger2.json"),
            queue_path=str(Path(tmp) / "queue2.json"),
            spec_dir=str(Path(tmp) / "specs2"))
        d2 = imp2.submit("a cooler that keeps drinks cold for "
                         "48 hours without power")
        for _ in range(3):
            digest_tick(queue=imp2.queue, ledger=imp2.ledger,
                        max_problems=1, standing_topics=[],
                        prior_art_fn=lambda q: {
                            "results": {}, "summary": "stub"})
        item = imp2.queue.get(d2["claim_id"])
        check("dormancy-persists",
              item is not None and item["status"] == "cold"
              and item["cycles_no_delta"] >= 3,
              str(item and item["status"]))
        many = imp.submit_many([
            "a cheap roof that lasts 20 years in Lagos humidity",
            "a house in Lagos that stays cool without grid power",
            "a bicycle that carries 100kg of market goods"])
        check("submit-many-parallel",
              len(many) == 3
              and all(m.get("claim_id") for m in many))
    check("qa", qa_self_check()["ok"])
    ok = all(c["ok"] for c in checks)
    record_impossible_outcome("self_test", ok,
                              detail=f"{len(checks)} checks")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks}


def speed_proof(count: int = 16, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: lanes vs serial, owner lane.

    The department's real bottlenecks are source latencies
    (prior-art endpoints, digestion fetches — 15 s timeouts,
    formerly serial), so the proof drives identical injected
    latency serially and on lanes. Then floods background lanes
    and times an owner-interactive job.
    """
    from .prior_art import prior_art
    from .sources import digest_sources

    # Warm the lane executor once (one-time tune/import cost is
    # process startup, not per-sweep latency) so serial-vs-lanes
    # measures steady-state architecture.
    with ImpossiblePipeline(workers=2, owner_reserve=1) as _warm:
        _warm.submit(lambda: None, owner=True).result(timeout=10)
    searchers = synthetic_searchers(latency_s=0.02)
    started = time.perf_counter()
    for fn in searchers.values():
        fn("synthetic", 3)
    searchers["openalex"]("synthetic failed", 3)
    art_serial_s = time.perf_counter() - started
    started = time.perf_counter()
    art = prior_art("synthetic", searchers=searchers,
                    workers=workers)
    art_lane_s = time.perf_counter() - started

    fetch = synthetic_fetch(latency_s=0.02)
    from .sources import free_sources

    free_keys = [row["key"] for row in free_sources()]
    started = time.perf_counter()
    for key in free_keys:
        fetch(key, "synthetic", 2)
    dig_serial_s = time.perf_counter() - started
    started = time.perf_counter()
    dig = digest_sources("synthetic", fetch_fn=fetch,
                         workers=workers)
    dig_lane_s = time.perf_counter() - started

    with ImpossiblePipeline(workers=workers,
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
    ok = (art_lane_s < art_serial_s and dig_lane_s < dig_serial_s
          and owner_wait_s < 0.3
          and len(art["results"]) == 6
          and len(dig["sources_read"]) == len(free_keys))
    record_impossible_outcome(
        "speed_proof", ok,
        detail=f"prior-art serial={art_serial_s:.3f}s "
               f"lanes={art_lane_s:.3f}s digestion "
               f"serial={dig_serial_s:.3f}s lanes={dig_lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "ok": ok, "workers": workers,
        "prior_art_serial_s": round(art_serial_s, 3),
        "prior_art_lane_s": round(art_lane_s, 3),
        "prior_art_speedup": (round(art_serial_s / art_lane_s, 2)
                              if art_lane_s else None),
        "digestion_serial_s": round(dig_serial_s, 3),
        "digestion_lane_s": round(dig_lane_s, 3),
        "digestion_speedup": (round(dig_serial_s / dig_lane_s, 2)
                              if dig_lane_s else None),
        "digestion_sources": len(free_keys),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result, "lanes": lane_stats,
        "verdict": ("lanes beat serial on source latency and the "
                    "owner lane does not queue behind background"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test + census sample (synthetic)."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "census": census()}

# -- tool dispatch (coordinator wires this into the registry) ---------

def run_impossible_department(action: str, args: str = "",
                          context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``impossible_department`` tool.

    Raises ValueError on an unknown action; known actions record
    success/failure into learning. No action touches the network
    or real credentials — synthetic seams carry the proof.
    """
    act = (action or "").strip().lower().replace("-", "_")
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
                       "sizing": impossible_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "census":
            payload = census()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_impossible_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown impossible department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_impossible_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_impossible_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/census/…)."""
    parser = argparse.ArgumentParser(
        prog="nm impossible department",
        description="impossible department: doctor, capabilities, "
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
                   "sizing": impossible_sizing()}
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
