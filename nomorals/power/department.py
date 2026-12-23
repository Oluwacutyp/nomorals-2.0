"""The power department: a complete corporation, one system.

``nomorals/power`` is battery/thermal/degradation-aware scheduling:
light always flows, medium flows while degradation is mild, heavy
flows only at level 0 with a clean advisory; tiers shed bottom-up,
subsystem budgets gate admission, deferred work waits durably with
jittered backoff and escalates instead of starving. This module is
the corporation around its specialists, never parallel truth:

- **Specialist registry** — every module is a named sub-department
  (config, monitor, scheduler, jobs/tick, backoff, energy, errors,
  telemetry, pipeline, learning/QA), each declaring capabilities,
  backend chain and entry point. QA verifies coverage.
- **Battery/thermal sizing adapts scheduling only, never
  capability** — degradation narrows lane widths and defers
  classes/tiers in time; it never deletes a capability, a class or
  a task. Deferred is not dropped: escalation (deferral count /
  deadline) and owner force (``force``/``force_heavy``, env pins)
  always reopen the gate. Capability set is identical on every
  profile and at every degradation level.
- **Pipeline** — :class:`PowerPipeline` runs batch dispatch/poll/
  status work on priority lanes (``core.lanes.PriorityLaneExecutor``):
  per-key FIFO (one worker/subsystem ordered), reserved
  owner-interactive lane background batches cannot starve, aging,
  backpressure. Inside the scheduler, poll claims fairly across
  flowing classes — a light backlog cannot starve heavy work that
  power currently allows.
- **Learning/evolution** — every success AND failure recorded
  through ``core.department_learning.record_outcome`` under its
  true label (errored=failure, denied=access-path, stale=failure,
  permission never success); stats + evolution targets consumed
  back. Fail-open.
- **Recovery/supervision** — per-backend circuit breakers, retry
  with backoff, generation-fenced claims (doc 18 leases), honest
  fail-open sampling (unknown battery never blocks work), thread-
  safe monitor/ledger/backoff/claims for the parallel lanes.
- **Standalone proof** — ``python -m nomorals.power
  doctor|capabilities|status|batch|stats|self-test|demo|speed-proof``
  on synthetic samplers + temp databases: it never reads the live
  box unless the owner passes ``--live``.

Truly free: power state schedules work in time; it never filters,
gates or moralises what the owner runs. The owner can force any
class, pin any width, and override every threshold.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.power"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "PowerPipeline",
    "Specialist", "capability_matrix", "demo", "department_status",
    "dispatch_many", "doctor", "get_pipeline", "health", "main",
    "metrics", "power_sizing", "qa_self_check",
    "record_power_outcome", "run_power_department", "self_test",
    "specialist_registry", "speed_proof", "synthetic_monitor",
    "synthetic_scheduler", "synthetic_status",
]

DEPARTMENT = "power"
SCHEMA = "nomorals.power.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

MODULES = ("__init__", "__main__", "backoff", "config", "department", "energy",
           "errors", "jobs", "monitor", "scheduler", "telemetry")

CAPABILITIES = (
    "configuration", "battery_monitoring", "thermal_monitoring",
    "degradation_ladder", "drain_forecast", "power_scheduling",
    "tier_shedding", "subsystem_budgets", "constraints",
    "deferral_backoff", "anti_starvation_escalation",
    "claim_fencing", "energy_ledger", "tick", "telemetry",
    "error_taxonomy", "batch_pipeline", "learning", "metrics",
    "doctor",
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

    name: str
    unit: str
    module: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "module": self.module,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "configuration", "config", "config",
        ("configuration",),
        ("env-overrides", "caps-registry"),
        "nomorals.power.config.power_config",
        "Every scheduler/monitor knob in one env-overridable "
        "place; tool, CLI and tick agree on one configuration."),
    Specialist(
        "monitor", "monitor", "monitor",
        ("battery_monitoring", "thermal_monitoring",
         "degradation_ladder", "drain_forecast"),
        ("injected-sampler", "psutil", "sysfs-power-supply",
         "sysfs-thermal"),
        "nomorals.power.monitor.PowerMonitor",
        "Battery/thermal/degradation state with hysteresis, "
        "drain forecast, transition events; sampler injected, "
        "fail-open unknown."),
    Specialist(
        "scheduler", "scheduler", "scheduler",
        ("power_scheduling", "tier_shedding", "subsystem_budgets",
         "constraints", "anti_starvation_escalation",
         "claim_fencing"),
        ("durable-work-queue", "lease-fencing", "fair-class-claim"),
        "nomorals.power.scheduler.PowerAwareScheduler",
        "Light/medium/heavy classes, tier ladder, budgets, "
        "WorkManager constraints, escalation, generation-fenced "
        "claims, fair poll across flowing classes."),
    Specialist(
        "tick-jobs", "jobs", "jobs",
        ("tick", "power_scheduling"),
        ("durable-tick-job", "shared-scheduler"),
        "nomorals.power.jobs.run_power_tick_once",
        "The 5-minute heartbeat: samples, reports flowing vs "
        "deferred by name; one shared scheduler constructor."),
    Specialist(
        "backoff", "backoff", "backoff",
        ("deferral_backoff",),
        ("full-jitter", "equal-jitter", "decorrelated-jitter"),
        "nomorals.power.backoff.BackoffPolicy",
        "AWS-family jittered exponential backoff, thread-safe, "
        "bounded decorrelated state, injectable RNG."),
    Specialist(
        "energy", "energy", "energy",
        ("energy_ledger",),
        ("learned-duration-ledger",),
        "nomorals.power.energy.EnergyLedger",
        "Learned duration-per-task-type -> Wh estimates; "
        "cheapest-first batch ordering; unknown is never 0."),
    Specialist(
        "errors", "errors", "errors",
        ("error_taxonomy",),
        ("structured-codes", "retryable-flags"),
        "nomorals.power.errors.PowerError",
        "Machine-readable failure taxonomy: stable code, "
        "retryable flag, retry_after, details."),
    Specialist(
        "telemetry", "telemetry", "telemetry",
        ("telemetry",),
        ("event-bus-fail-open",),
        "nomorals.power.telemetry.emit_event",
        "One fail-open emit path for every power module; "
        "telemetry never breaks scheduling."),
    Specialist(
        "pipeline", "operations", "department",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.power.department.PowerPipeline",
        "Parallel batch dispatch/poll/status: per-key FIFO, "
        "reserved owner lane, aging, backpressure, isolation."),
    Specialist(
        "learning-qa", "qa", "department",
        ("learning", "metrics", "doctor"),
        ("department-learning", "self-test", "speed-proof"),
        "nomorals.power.department.doctor",
        "Outcome ledger (true labels), metrics, doctor/health, "
        "synthetic standalone proof, speed/starvation proof."),
    Specialist(
        "standalone-entry", "standalone", "__main__",
        ("doctor",),
        ("synthetic-proof-cli",),
        "nomorals.power.department.main",
        "python -m nomorals.power standalone proof entry."),
    Specialist(
        "package", "package", "__init__",
        ("power_scheduling", "battery_monitoring"),
        ("public-api",),
        "nomorals.power.PowerAwareScheduler",
        "Public package surface: monitor + scheduler + tick "
        "exports, lazy department names."),
)

TOOL_SPEC = {
    "name": "power_department",
    "description": (
        "Power department: battery/thermal monitor, degradation "
        "ladder, power-aware scheduler, tick, plus department "
        "health/metrics/learning/QA surfaces."),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "status", "batch", "qa", "demo",
        "speed_proof"),
    "handler": "nomorals.power.department.run_power_department",
    "parameters": {
        "action": "str — health|metrics|learning|qa|...",
        "args": "str (optional) — synthetic degradation level "
                "for status (0-3); task count for batch",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module coverage maps."""
    owners: dict[str, list[str]] = {}
    covered: set[str] = set()
    for spec in SPECIALISTS:
        covered.add(spec.module)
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
        "uncovered_modules": [m for m in MODULES if m not in covered],
    }


# -- profile + power-aware sizing (capability invariant) ---------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}

#: Scheduling-width factor per degradation level. Widths shrink in
#: time under power pressure; capabilities never do, and the owner
#: pin below overrides the factor entirely.
_DEGRADATION_WIDTH = {0: 1.0, 1: 0.75, 2: 0.5, 3: 0.25, 4: 0.25}


def power_sizing(profile_kind: str = "", *,
                 degradation_level: int = 0) -> dict[str, Any]:
    """Scheduling widths from profile + degradation; capability fixed.

    Battery/thermal state (via ``degradation_level``) adapts only
    *when/how wide* work runs. Owner pins ``NM_POWER_DEPT_WORKERS``
    / ``NM_POWER_DEPT_OWNER_RESERVE`` win without limit, including
    under degradation — owner override is absolute.
    """
    kind = (profile_kind or "").strip().lower()
    level = max(0, min(4, int(degradation_level or 0)))
    cache_key = (kind, os.environ.get("NM_POWER_DEPT_WORKERS", ""),
                 os.environ.get("NM_POWER_DEPT_OWNER_RESERVE", ""))
    base: dict[str, Any] | None = None
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        base = dict(_SIZING_CACHE[cache_key])
    if base is None:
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
                live = LiveSignals(cpu_count=ref_cpu,
                                   ram_total_mb=ref_mem,
                                   ram_available_mb=ref_mem)
                tune = build_tune(None, profile=profile, live=live,
                                  environ={})
            else:
                tune = build_tune(None)
                kind = tune.profile.kind
            sizing = tune.sizing.to_dict()
            capability = tune.capability_dict()
        except Exception as exc:  # noqa: BLE001 - sizing never breaks
            _log.debug("power sizing fell back: %s", exc)
            kind = kind or "pc"
            sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                      "tool_batch_width": 8, "background_width": 4,
                      "aging_s": 5.0}
        base = {
            "profile_kind": kind,
            "workers": int(sizing.get("lane_workers") or 8),
            "owner_reserve": int(
                sizing.get("lane_interactive_reserve") or 1),
            "batch_width": int(sizing.get("tool_batch_width") or 8),
            "background_width": int(
                sizing.get("background_width") or 2),
            "aging_s": float(sizing.get("aging_s") or 5.0),
            "capability_invariants": capability,
        }
        if kind in PROFILE_KINDS:
            _SIZING_CACHE[cache_key] = dict(base)
    workers = int(base["workers"])
    reserve = int(base["owner_reserve"])
    owner_pinned = False
    for env_name, is_workers in (("NM_POWER_DEPT_WORKERS", True),
                                 ("NM_POWER_DEPT_OWNER_RESERVE", False)):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)  # owner override, no cap
                owner_pinned = True
                if is_workers:
                    workers = max(1, value)
                else:
                    reserve = max(0, value)
            except ValueError:
                pass
    factor = _DEGRADATION_WIDTH[level]
    if not owner_pinned and factor < 1.0:
        # Scheduling adapts: narrower lanes under power pressure,
        # owner reserve always kept (owner never starves), floor 2
        # so interactive + one background lane always exist.
        workers = max(2, int(round(workers * factor)))
    return {
        **base, "workers": workers, "owner_reserve": reserve,
        "degradation_level": level,
        "degradation_width_factor": factor,
        "owner_pinned": owner_pinned,
        "capabilities": list(CAPABILITIES),
        "rule": "battery/thermal/profile adapt scheduling widths "
                "and timing only; capability is identical at every "
                "degradation level and profile, owner override "
                "unlimited and absolute",
    }


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile x degradation — invariant proof."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        matrix[kind] = {}
        for level in (0, 1, 2, 3):
            sizing = power_sizing(kind, degradation_level=level)
            matrix[kind][f"level_{level}"] = {
                "capabilities": sizing["capabilities"],
                "workers": sizing["workers"],
                "owner_reserve": sizing["owner_reserve"]}
    sets = {tuple(cell["capabilities"])
            for per_kind in matrix.values()
            for cell in per_kind.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES)}


# -- metrics + learning ---------------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring. Thread-safe, O(1)."""

    def __init__(self) -> None:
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
            _log.debug("power metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit tail."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot for power."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_POWER_DEPT_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_POWER_DEPT_LEARNING")
           or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_power_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None
                         ) -> dict[str, Any]:
    """Record one power outcome, success AND failure, true label.

    A deferral is not a failure of the work (it is scheduling);
    callers label it via ``status`` honestly. Denied = access-path,
    stale = failure, permission never success. Fail-open.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action,
                              bool(success) if not status else False,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("power outcome record failed: %s", exc)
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


# -- recovery: circuit breaker + retry/backoff --------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe."""

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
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
                _log.warning("power circuit breaker open: %s "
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


# -- synthetic fixtures (never the live box) ------------------------------------

_LEVELS = {
    0: {"battery": 92.0, "thermal": "nominal", "throttled": False,
        "ok": True, "charging": True, "name": "full",
        "tiers": ["critical", "important", "background", "bulk"]},
    1: {"battery": 55.0, "thermal": "warm", "throttled": True,
        "ok": True, "charging": False, "name": "reduced",
        "tiers": ["critical", "important", "background", "bulk"]},
    2: {"battery": 24.0, "thermal": "hot", "throttled": True,
        "ok": True, "charging": False, "name": "low",
        "tiers": ["critical", "important"]},
    3: {"battery": 9.0, "thermal": "hot", "throttled": True,
        "ok": False, "charging": False, "name": "critical",
        "tiers": ["critical"]},
}


def synthetic_monitor(level: int = 0, *, latency_s: float = 0.0) -> Any:
    """A deterministic PowerMonitor over a synthetic sampler.

    The standalone/self-test seam: exact battery/thermal/degradation
    on any machine, zero live-box reads.
    """
    from .monitor import PowerMonitor

    spec = _LEVELS[max(0, min(3, int(level)))]

    class _Sampler:
        """Synthetic ResourceManager-shaped sampler."""

        def sample(self) -> Any:
            if latency_s:
                time.sleep(latency_s)
            return SimpleNamespace(
                battery_percent=spec["battery"],
                thermal_state=spec["thermal"],
                battery_status=("Charging" if spec["charging"]
                                else "Discharging"),
                environment={"synthetic": True})

        def consult(self, mission: Any = None) -> dict[str, Any]:
            return {
                "throttled": spec["throttled"], "ok": spec["ok"],
                "reasons": ([] if level == 0 else
                            [f"synthetic degradation level {level}"]),
                "degradation_level": int(level),
                "degradation": {"level": int(level),
                                "name": spec["name"],
                                "allowed_tiers": list(spec["tiers"])},
                "battery_forecast": {"charging": spec["charging"]},
            }

    return PowerMonitor(sampler=_Sampler)


def synthetic_status(level: int = 0) -> dict[str, Any]:
    """Synthetic power status dict at ``level`` (labelled synthetic)."""
    status = synthetic_monitor(level).status()
    out = status.to_dict()
    out["synthetic"] = True
    out["should_defer_heavy"] = status.should_defer_heavy
    out["should_defer_medium"] = status.should_defer_medium
    out["sizing"] = power_sizing(degradation_level=level)
    return out


def synthetic_scheduler(db_path: str, *, level: int = 0) -> Any:
    """A PowerAwareScheduler on a temp DB with a synthetic monitor."""
    from ..storage.db import Database
    from .jobs import _ensure_work_queue
    from .scheduler import PowerAwareScheduler

    db = Database(db_path)
    _ensure_work_queue(db)
    return PowerAwareScheduler(
        db, monitor=synthetic_monitor(level),
        deferral_backoff_s=0.01, budget_backoff_s=0.01,
        deferral_backoff_cap=0.05, budget_backoff_cap=0.05,
        backoff_strategy="none")


# -- pipeline ---------------------------------------------------------------------

class PowerPipeline:
    """Parallel power pipeline on priority lanes.

    Batch dispatch/poll/status work fans out; per-key FIFO keeps
    one worker/subsystem ordered; ``owner=True`` rides the reserved
    interactive lane; aging + backpressure from the lane executor;
    breakers/retry/isolation supervised here. Every outcome records.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 degradation_level: int = 0,
                 stage_timeout_s: float = 120.0) -> None:
        from ..core.lanes import PriorityLaneExecutor

        sizing = power_sizing(profile_kind,
                              degradation_level=degradation_level)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-power", work_kind="unknown")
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
        """Run one stage with breaker, retry/backoff, fallback, record."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_power_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_power_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_power_outcome(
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
                    record_power_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_power_outcome(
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

    def dispatch_many(self, scheduler: Any,
                      tasks: Sequence[dict[str, Any]], *,
                      owner: bool = False, background: bool = False,
                      record: bool = True,
                      timeout_s: float | None = None
                      ) -> list[dict[str, Any]]:
        """Dispatch many tasks in parallel; input order preserved.

        Per-key FIFO by subsystem (one subsystem's submissions stay
        ordered; different subsystems never wait on each other).
        One bad spec yields its own ``ok: False`` slot.
        """
        items = list(tasks)
        if not items:
            return []
        started = time.perf_counter()
        timeout = timeout_s or self.stage_timeout_s

        def _one(spec: dict[str, Any]) -> dict[str, Any]:
            try:
                job_id = scheduler.dispatch(
                    str(spec.get("task_type") or ""),
                    dict(spec.get("payload") or {}),
                    power_class=str(spec.get("power_class") or "light"),
                    priority=int(spec.get("priority") or 0),
                    subsystem=spec.get("subsystem"),
                    tier=str(spec.get("tier") or "background"),
                    mem_mb=float(spec.get("mem_mb") or 0.0),
                    cpu_pct=float(spec.get("cpu_pct") or 0.0),
                    constraints=dict(spec.get("constraints") or {}),
                    preemptible=bool(spec.get("preemptible", True)),
                    max_deferrals=int(spec.get("max_deferrals", 10)),
                    deadline=spec.get("deadline"))
                return {"ok": True, "job_id": job_id,
                        "task_type": spec.get("task_type")}
            except Exception as exc:  # noqa: BLE001 - isolated slot
                return {"ok": False,
                        "task_type": spec.get("task_type"),
                        "error": f"{type(exc).__name__}: {exc}"}

        futures = [self.submit(
            lambda spec=spec: _one(spec),
            key=f"subsystem:{spec.get('subsystem') or 'none'}",
            owner=owner, background=background) for spec in items]
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if record:
            ok_count = sum(1 for r in out if r.get("ok"))
            record_power_outcome(
                "dispatch_many", ok_count == len(out),
                detail=f"{ok_count}/{len(out)} dispatched",
                status=None if ok_count == len(out) else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out

    def status_many(self, monitors: Sequence[Any], *,
                    owner: bool = False,
                    timeout_s: float | None = None
                    ) -> list[dict[str, Any]]:
        """Sample many monitors in parallel (fleet/peer status)."""
        items = list(monitors)
        if not items:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = [self.submit(lambda m=m: m.status().to_dict(),
                               key=f"monitor:{i}", owner=owner)
                   for i, m in enumerate(items)]
        out = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker states."""
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "PowerPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: PowerPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> PowerPipeline:
    """The process-wide power pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = PowerPipeline()
        return _PIPELINE


def dispatch_many(scheduler: Any, tasks: Sequence[dict[str, Any]],
                  **kwargs: Any) -> list[dict[str, Any]]:
    """Batch-dispatch tasks on the shared pipeline lanes."""
    return get_pipeline().dispatch_many(scheduler, tasks, **kwargs)


# -- status / health / doctor ------------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, config, learning.

    Synthetic status by design — department status never reads the
    live box; the live surface is the ``power`` tool / ``--live``.
    """
    from .config import power_config

    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": power_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "config": power_config(),
        "synthetic_status": synthetic_status(0),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health: coverage, invariant, synthetic monitor/scheduler."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("all-modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile x degradation")
    try:
        full = synthetic_monitor(0).status()
        critical = synthetic_monitor(3).status()
        check("degradation-ladder",
              full.degradation_level == 0
              and not full.should_defer_heavy
              and critical.degradation_level == 3
              and critical.should_defer_heavy
              and critical.tier_allowed("critical")
              and not critical.tier_allowed("bulk"),
              "synthetic ladder: full flows, critical sheds to "
              "critical tier (scheduling, never capability)")
    except Exception as exc:  # noqa: BLE001
        check("degradation-ladder", False, str(exc))
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-power-health-") as tmp:
            sched = synthetic_scheduler(str(Path(tmp) / "power.db"))
            job_id = sched.dispatch("health-probe", {},
                                    power_class="light")
            tasks = sched.poll("health", batch=1)
            sched.complete(job_id)
            check("scheduler-round-trip",
                  bool(tasks) and tasks[0].job_id == job_id,
                  "dispatch/poll/complete on synthetic scheduler")
    except Exception as exc:  # noqa: BLE001
        check("scheduler-round-trip", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing per degradation + recovery posture."""
    report = health()
    report["sizing"] = {f"level_{level}": power_sizing(
        degradation_level=level) for level in (0, 1, 2, 3)}
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff; generation-"
        "fenced claims; durable deferral with escalation; fail-open "
        "sampling; thread-safe monitor/ledger/backoff/claims")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("all-modules-covered", not registry["uncovered_modules"])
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
    degraded = power_sizing("termux", degradation_level=3)
    check("degraded-full-capability",
          degraded["capabilities"] == list(CAPABILITIES)
          and degraded["workers"] >= 2,
          "critical degradation narrows lanes, never capability")
    check("tool-spec", TOOL_SPEC["name"] == "power_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- standalone proof --------------------------------------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: whole department on synthetics + temp DBs.

    Exercises monitor ladder, scheduler classes/tiers/constraints,
    fair poll under light flood, deferral + escalation, owner
    force, claim fencing smoke, batch pipeline, capability
    invariant under degradation, learning loop and doctor. Never
    raises; never reads the live box.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-power-selftest-") as tmp:
            sched = synthetic_scheduler(str(Path(tmp) / "full.db"),
                                        level=0)
            ids = {}
            for cls in ("light", "medium", "heavy"):
                ids[cls] = sched.dispatch(f"{cls}-job", {},
                                          power_class=cls)
            tasks = sched.poll("selftest", batch=3)
            check("all-classes-flow-at-level-0",
                  {t.power_class for t in tasks}
                  == {"light", "medium", "heavy"},
                  f"polled {[t.power_class for t in tasks]}")
            for task in tasks:
                sched.complete(task.job_id)
            check("energy-ledger", bool(sched.energy.summary()),
                  "completions feed the energy ledger")

            # Fair poll: light flood must not starve heavy.
            fair = synthetic_scheduler(str(Path(tmp) / "fair.db"),
                                       level=0)
            for i in range(10):
                fair.dispatch(f"light-{i}", {}, power_class="light")
            heavy_id = fair.dispatch("heavy-important", {},
                                     power_class="heavy",
                                     tier="critical")
            batch = fair.poll("selftest", batch=4)
            check("fair-poll-no-class-starvation",
                  any(t.job_id == heavy_id for t in batch),
                  f"batch classes {[t.power_class for t in batch]}")

            # Degraded: heavy defers (not dropped), owner force flows.
            low = synthetic_scheduler(str(Path(tmp) / "low.db"),
                                      level=3)
            low.dispatch("heavy-waiting", {}, power_class="heavy",
                         tier="critical")
            light_id = low.dispatch("light-critical", {},
                                    power_class="light",
                                    tier="critical")
            polled = low.poll("selftest", batch=5)
            check("degraded-defers-heavy",
                  [t.job_id for t in polled] == [light_id]
                  and low.deferred_heavy_count() == 1,
                  "heavy waits durably at critical degradation")
            forced = low.poll("selftest", batch=5, force=True)
            check("owner-force-reopens",
                  any(t.task_type == "heavy-waiting" for t in forced),
                  "owner force admits deferred work immediately")

            # Constraints + escalation shape.
            con = synthetic_scheduler(str(Path(tmp) / "con.db"),
                                      level=2)
            con.dispatch("needs-charge", {}, power_class="light",
                         tier="critical",
                         constraints={"requires_charging": True})
            check("constraint-defers",
                  con.poll("selftest", batch=5) == []
                  and len(con.deferred_tasks()) == 1,
                  "requires_charging defers while unplugged")

            with PowerPipeline(workers=4, owner_reserve=1) as pipe:
                pipe_sched = synthetic_scheduler(
                    str(Path(tmp) / "pipe.db"), level=0)
                specs = [{"task_type": f"batch-{i}",
                          "power_class": ("light", "medium",
                                          "heavy")[i % 3],
                          "subsystem": f"sub-{i % 3}"}
                         for i in range(9)]
                specs.append({"task_type": "bad",
                              "power_class": "ultra"})
                results = pipe.dispatch_many(pipe_sched, specs)
                check("batch-pipeline",
                      sum(1 for r in results if r.get("ok")) == 9
                      and results[-1].get("ok") is False,
                      "9 dispatched in parallel, bad spec isolated")
                statuses = pipe.status_many(
                    [synthetic_monitor(level) for level in range(4)])
                check("status-many",
                      [s["degradation_level"] for s in statuses]
                      == [0, 1, 2, 3],
                      "parallel synthetic sampling, order preserved")
            from .jobs import run_power_tick_once

            tick = run_power_tick_once(
                db=synthetic_scheduler(
                    str(Path(tmp) / "tick.db"), level=0).db,
                monitor=synthetic_monitor(0))
            check("tick", bool(tick.get("ok"))
                  and tick.get("flowing_classes")
                  == ["light", "medium", "heavy"],
                  f"flowing={tick.get('flowing_classes')}")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and power_sizing("termux", degradation_level=3)
              ["capabilities"] == list(CAPABILITIES),
              "termux at critical degradation: full capability")
        landed = record_power_outcome(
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


def speed_proof(monitors: int = 16, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    Sampling is the I/O bottleneck (sysfs/psutil/peer reads), so
    the proof samples synthetic monitors with 25 ms latency
    serially and on lanes — identical readings. Then background
    lanes are flooded and an owner-interactive job is timed.
    """
    count = max(4, int(monitors))
    fleet = [synthetic_monitor(i % 4, latency_s=0.025)
             for i in range(count)]
    started = time.perf_counter()
    serial = [m.status().to_dict() for m in fleet]
    serial_s = time.perf_counter() - started
    with PowerPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = pipe.status_many(fleet)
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
    same = ([s["degradation_level"] for s in serial]
            == [s["degradation_level"] for s in results])
    record_power_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3
        and same,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "monitors": count, "workers": workers,
        "io_latency_ms_per_sample": 25,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "readings_identical": same,
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial sampling and the "
                    "owner lane does not queue behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + synthetic ladder snapshot."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "ladder": {f"level_{level}": synthetic_status(level)
                       for level in range(4)}}


# -- tool dispatch -------------------------------------------------------------------

def run_power_department(action: str, args: str = "",
                         context: Any = None) -> dict[str, Any]:
    """Dispatch one department action; unknown actions raise ValueError."""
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
                       "sizing": power_sizing()}
        elif act == "status":
            level = int(tail) if tail.isdigit() else 0
            status = synthetic_status(level)
            payload = {**status, "ok": True,
                       "power_ok": status["ok"]}
        elif act == "batch":
            count = int(tail) if tail.isdigit() else 9
            with tempfile.TemporaryDirectory(
                    prefix="nm-power-batch-") as tmp:
                sched = synthetic_scheduler(
                    str(Path(tmp) / "power.db"), level=0)
                with PowerPipeline() as pipe:
                    results = pipe.dispatch_many(sched, [
                        {"task_type": f"batch-{i}",
                         "power_class": ("light", "medium",
                                         "heavy")[i % 3],
                         "subsystem": f"sub-{i % 3}"}
                        for i in range(count)])
                tasks = sched.poll("department", batch=count)
            payload = {"ok": all(r.get("ok") for r in results),
                       "dispatched": len(results),
                       "polled": [t.task_type for t in tasks],
                       "synthetic": True}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_power_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                f"unknown power department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_power_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_power_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/status/…)."""
    parser = argparse.ArgumentParser(
        prog="nm power department",
        description="Power department: doctor, capabilities, "
                    "status, batch, stats, self-test, demo, "
                    "speed-proof. Synthetic unless --live (owner "
                    "override: read the real box).")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "status", "batch",
                 "stats", "self-test", "demo", "speed-proof",
                 "department-status", "qa"])
    parser.add_argument("text", nargs="*", default=[],
                        help="degradation level for status")
    parser.add_argument("--tasks", type=int, default=16,
                        help="monitor/task count for speed-proof/batch")
    parser.add_argument("--live", action="store_true",
                        help="status from the live local sampler")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": power_sizing()}
    elif args.action == "status":
        if args.live:
            from .monitor import PowerMonitor, local_sampler

            status = PowerMonitor(sampler=local_sampler()).status()
            payload = {"ok": True, "live": True, **status.to_dict(),
                       "should_defer_heavy": status.should_defer_heavy,
                       "should_defer_medium":
                           status.should_defer_medium}
        else:
            level = (int(args.text[0])
                     if args.text and args.text[0].isdigit() else 0)
            status = synthetic_status(level)
            payload = {**status, "ok": True,
                       "power_ok": status["ok"]}
    elif args.action == "batch":
        payload = run_power_department("batch", str(args.tasks))[
            "result"]
    elif args.action == "stats":
        payload = {"metrics": metrics(), "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.tasks)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
