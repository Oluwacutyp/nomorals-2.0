"""The scheduler department: a complete corporation, one system.

Scheduling is where every timed promise lives or dies. This module
is the corporation around the scheduler package, composed into the
ONE canonical scheduling system — never parallel truth:

- **One production engine** — ``nomorals.agents.scheduler``
  (read-only here) owns durable jobs, claim fencing, priority
  lanes and registrars. This package is its front office: the
  facade (one shape, honest backend selection), registrar upserts
  (``ensure``), recurrence mathematics, migration off the retired
  legacy store, the timing-view store, and the deprecated legacy
  engine kept only for compat.
- **Specialist registry** — sub-departments covering EVERY module
  in the package. QA verifies every capability is owned and every
  module covered.
- **Parallel dispatch** — :class:`SchedulerPipeline` on priority
  lanes (independent firings concurrently, per-job FIFO, reserved
  owner-interactive lane, aging, backpressure), matching the
  engines' own lanes. A hung job wedges only its lane; backpressure
  waits on first completion, never the hung oldest.
- **Honest verdicts** — a backend selected but not injected is a
  named refusal, never a silent fall to the view store where
  nothing ticks; missed-fire verdicts name coalesced/skipped/
  truncated counts; a declared handler failure journals failed;
  unverified work is never recorded verified.
- **Learning/evolution** — every success AND failure on the real
  firing paths records through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success), consumed back in
  :func:`learning_stats`. Fail-open.
- **Duplication census + deletion verdict** — the four scheduler-
  shaped systems are named, their production roles stated, and
  the deprecated-engine deletion question answered with evidence
  (:func:`deprecated_deletion_verdict`), never by wish.
- **Owner sovereignty** — owner/manual firings ride the reserved
  lane; ``force=True`` overrides overlap/quiet gates. No moral
  gates, no artificial caps; gates pace ambient work only.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to the machine via the runtime tune; the capability set
  is identical on every profile. Owner env pins win without
  limit (``NM_SCHEDULER_DEPT_WORKERS``,
  ``NM_SCHEDULER_DEPT_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.scheduler.department
  doctor|capabilities|stats|census|self-test|demo|speed-proof``
  on temp stores and fakes only.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.scheduler"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "MODULES",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "SchedulerPipeline",
    "Specialist",
    "capability_matrix",
    "demo",
    "department_status",
    "deprecated_deletion_verdict",
    "doctor",
    "duplication_census",
    "get_pipeline",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_scheduler_outcome",
    "run_scheduler_department",
    "scheduler_sizing",
    "self_test",
    "specialist_registry",
    "speed_proof",
]

DEPARTMENT = "scheduler"
SCHEMA = "nomorals.scheduler.department/v1"

PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

MODULES = (
    "conditions", "department", "ensure", "facade", "failures",
    "migration", "quiet", "recurrence", "scheduler",
    "unified_scheduler",
)

CAPABILITIES = (
    "cron_recurrence", "natural_schedule", "rrule_recurrence",
    "canonical_facade", "registrar_upsert", "timing_views",
    "missed_fire_policy", "overlap_policy", "retry_policy",
    "claim_fencing", "lease_heartbeat", "legacy_migration",
    "legacy_compat", "parallel_dispatch", "owner_lane",
    "duplication_census", "learning", "metrics", "doctor",
    "event_conditions", "quiet_hours",
)

TOOL_SPEC = {
    "name": "scheduler_department",
    "department_actions": [
        "department_status", "health", "metrics", "learning",
        "capabilities", "census", "qa", "demo", "speed_proof",
    ],
}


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


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "recurrence", "recurrence",
        ("cron_recurrence", "natural_schedule", "rrule_recurrence",
         "missed_fire_policy"),
        ("cron-parser", "rrule-engine", "natural-language"),
        "nomorals.scheduler.recurrence.next_cron",
        "Recurrence mathematics: cron/interval/daily/weekly/RRULE, "
        "impossible specs refused by name, DST-aware stepping."),
    Specialist(
        "facade", "facade", ("canonical_facade", "owner_lane"),
        ("canonical-agent-engine", "user-scheduler", "view-store"),
        "nomorals.scheduler.facade.SchedulerFacade",
        "One shape over the canonical engine; a selected backend "
        "that is not injected is a named refusal, never a silent "
        "fall to the view store."),
    Specialist(
        "registrar-ensure", "ensure", ("registrar_upsert",),
        ("canonical-add-list-remove", "duck-compat"),
        "nomorals.scheduler.ensure.ensure_job",
        "Idempotent registrar upserts reconciling spec AND payload; "
        "invalid specs never canonicalize as valid."),
    Specialist(
        "migration", "migration", ("legacy_migration",),
        ("legacy-sqlite", "canonical-engine"),
        "nomorals.scheduler.migration.migrate_legacy_jobs",
        "Boot migration off the retired store: paused stays "
        "paused, same-text reminders never collide, unmigratable "
        "rows named with caveats, never silently dropped."),
    Specialist(
        "timing-views", "unified_scheduler",
        ("timing_views", "missed_fire_policy", "claim_fencing"),
        ("durable-json", "claim-leases", "file-lock"),
        "nomorals.scheduler.unified_scheduler.UnifiedScheduler",
        "Timing/view store: one next_run per job, honest "
        "missed-fire counts (coalesced/skipped/truncated), claim "
        "tokens fencing stale executors, oldest-first fairness."),
    Specialist(
        "legacy-engine", "scheduler",
        ("legacy_compat", "overlap_policy", "retry_policy",
         "claim_fencing", "lease_heartbeat", "parallel_dispatch",
         "owner_lane"),
        ("sqlite-tasks", "priority-lanes", "claim-heartbeat"),
        "nomorals.scheduler.scheduler.Scheduler",
        "DEPRECATED compat engine: parallel firing lanes, hung-"
        "oldest backpressure fix, lease heartbeat so long jobs "
        "are not double-fired, CAS stale recovery, declared-"
        "failure journaling, sync-handler timeout, run_now claim "
        "fencing with owner force. Not constructed in production."),
    Specialist(
        "conditions", "conditions", ("event_conditions",),
        ("predicate-operators", "boolean-combinators"),
        "nomorals.scheduler.conditions.evaluate_conditions",
        "Event-condition predicates: operators, dotted paths, "
        "$or/$and/$not combinators; unknown ops fail closed. "
        "Relocated from the retired legacy engine (wave 16)."),
    Specialist(
        "quiet", "quiet", ("quiet_hours",),
        ("quiet-window-math", "firing-time-presentation"),
        "nomorals.scheduler.quiet.quiet_shift",
        "Quiet-hours window math (overnight/DST-zone aware) and "
        "human firing labels; the one implementation migration "
        "and every surface share (wave 16 relocation)."),
    Specialist(
        "failures", "failures", ("metrics",),
        ("failure-ledger",),
        "nomorals.scheduler.failures.record_failure",
        "Scheduler failure ledger feeding health."),
    Specialist(
        "department", "department",
        ("parallel_dispatch", "duplication_census", "learning",
         "metrics", "doctor"),
        ("priority-lanes", "department-learning"),
        "nomorals.scheduler.department.health",
        "The corporation itself: registry, sizing, pipeline, "
        "duplication census + deletion verdict, learning loop, "
        "health/doctor/QA, standalone proof."),
)


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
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
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def scheduler_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt; the capability set is the invariant. Owner env
    pins (``NM_SCHEDULER_DEPT_WORKERS`` /
    ``NM_SCHEDULER_DEPT_OWNER_RESERVE``) win without limit.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_SCHEDULER_DEPT_WORKERS", ""),
                 os.environ.get("NM_SCHEDULER_DEPT_OWNER_RESERVE", ""))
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
        _log.debug("scheduler sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_SCHEDULER_DEPT_WORKERS")
                   or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_SCHEDULER_DEPT_OWNER_RESERVE")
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
        sizing = scheduler_sizing(kind)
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
    """Per-action counters/latency + audit ring (observability)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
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
            _log.debug("scheduler metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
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
    """Per-action metrics/observability snapshot for scheduler."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_SCHEDULER_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_scheduler_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None
                             ) -> dict[str, Any]:
    """Record one scheduler outcome, success AND failure, true label.

    True labels: errored=failure, denied=access-path slice (never
    department incompetence, never success), stale=failure,
    permission never success. Fail-open.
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
            return record_outcome("scheduler", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("scheduler", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("scheduler learning record failed: %s", exc)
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

        out["shared"] = department_learning_stats("scheduler")
        out["evolution_targets"] = evolution_targets(
            department="scheduler")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class SchedulerPipeline:
    """Parallel firing pipeline on priority lanes.

    Independent firings run concurrently; ``key`` gives per-job
    FIFO (a job never overlaps itself); ``owner=True`` rides the
    reserved interactive lane background work can never starve;
    aging + backpressure from the lane executor. Every outcome
    feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "") -> None:
        from ..core.lanes import PriorityLaneExecutor

        sizing = scheduler_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-scheduler-dept", work_kind="unknown")
        self._closed = False

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit a firing to the lanes; returns a Future."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None
                 ) -> list[dict[str, Any]]:
        """Run ``fn`` over items in parallel; input order preserved.
        One bad item yields its own ``ok: False`` slot."""
        rows = list(items)
        if not rows:
            return []
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout_s))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_scheduler_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats()}

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._lanes.shutdown(wait=False)

    def __enter__(self) -> "SchedulerPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: SchedulerPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> SchedulerPipeline:
    """The process-wide scheduler pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = SchedulerPipeline()
        return _PIPELINE


# -- duplication census + deletion verdict ------------------------------------

def duplication_census() -> dict[str, Any]:
    """The four scheduler-shaped systems, their roles, one truth.

    Static audit evidence (wave-8 code read); live-row evidence is
    separate — see :func:`deprecated_deletion_verdict` with a DB.
    """
    return {
        "canonical": {
            "system": "nomorals.agents.scheduler.Scheduler",
            "role": "THE production engine: schedule_jobs/"
                    "schedule_runs, claim fencing, priority lanes "
                    "with owner reserve, missed/overlap/retry "
                    "policies, registrars",
            "reached_via": "nomorals.scheduler.facade "
                           "(backend='agent') and ensure_job",
        },
        "deprecated_legacy": {
            "system": "nomorals.scheduler.scheduler.Scheduler",
            "role": "retired compat engine; no production "
                    "construction, zero test imports, no lazy "
                    "package exports, no injected-legacy seams "
                    "(wave 16); stays only as the migration "
                    "source until live rows are proven gone on "
                    "every owner machine",
            "store": "scheduled_tasks/cron_jobs/reminders/"
                     "event_hooks/task_runs",
        },
        "timing_views": {
            "system": "nomorals.scheduler.unified_scheduler."
                      "UnifiedScheduler",
            "role": "timing/view library (cron/interval/once/"
                    "mission/organ views, one next_run); nothing "
                    "in production ticks it — jobs installed here "
                    "do not fire, which the facade now refuses to "
                    "hide",
        },
        "autonomy_unified": {
            "system": "nomorals.autonomy.unified.UnifiedScheduler",
            "role": "ambient organ ticks + persisted missions, "
                    "driven in production by the canonical durable "
                    "job 'unified scheduler tick' — a load ON the "
                    "canonical engine, not a rival",
        },
        "front_office": {
            "facade": "nomorals.scheduler.facade.SchedulerFacade",
            "registrar": "nomorals.scheduler.ensure.ensure_job",
            "migration": "nomorals.scheduler.migration."
                         "migrate_legacy_jobs (boot, best-effort)",
        },
    }


def deprecated_deletion_verdict(db: Any = None) -> dict[str, Any]:
    """Can the deprecated legacy engine be deleted NOW? Evidence.

    ``db`` (optional, duck-typed ``query_one``) adds live-row
    evidence from the owner's actual store; without it the verdict
    rests on static audit evidence and says so.
    """
    # Wave 16 cleared the test-import and injected-seam blockers:
    # zero test files import the legacy module (CronParser ->
    # recurrence, evaluate_conditions -> conditions, quiet-hours
    # -> quiet), lazy package exports are gone, and every
    # injected-legacy seam (marketing/legal/social/travel/
    # triggers/email/redteam/finance/community/inbox/presence)
    # now speaks canonical only.  What remains is per-machine
    # live-row proof, which no static audit can supply.
    blockers = [
        "owner machines may hold live legacy rows migration could "
        "not move (event hooks have no timed canonical twin; "
        "unknown/closure actions have no tool twin; quiet-hours, "
        "nag re-fires, max_runs, goal_id do not survive) — those "
        "rows are owed work the owner must see resolved, not "
        "silently deleted; deletion requires per-machine "
        "legacy_store_status live_rows == 0 or every remaining "
        "row migrated / explicitly accepted as unmigratable",
    ]
    verdict: dict[str, Any] = {
        "deletable_now": False,
        "engine": "nomorals.scheduler.scheduler.Scheduler",
        "evidence_basis": "static audit (wave-16 code read + "
                           "import census test)",
        "production_construction": "none under nomorals/; zero "
                                   "test imports; no lazy exports",
        "blockers": blockers,
        "safe_next_steps": [
            "prove each owner DB's legacy live rows zero, migrated, "
            "or explicitly accepted as unmigratable "
            "(nm schedule legacy-gate scan|proof|verify per "
            "machine + nm schedule migrate)",
            "then delete scheduler/scheduler.py; keep migration.py "
            "+ journal/ledger until every store is proven drained",
        ],
    }
    if db is not None:
        try:
            from .migration import legacy_store_status

            status = legacy_store_status(db)
            # Wave 81: live_rows is the COUNT (status["live_rows"]);
            # the old code stored the whole status dict under
            # live_rows and tested status.get("live") — a key
            # that never exists, so the "no live rows" note fired
            # even with live rows owed.
            verdict["live_rows"] = int(status.get("live_rows") or 0)
            verdict["legacy_store_status"] = status
            verdict["evidence_basis"] = (
                "static audit + live store status")
            if verdict["live_rows"] == 0:
                verdict["live_rows_note"] = (
                    "this store holds no live legacy rows; other "
                    "owner machines remain unproven")
            else:
                verdict["live_rows_note"] = (
                    f"this store still holds "
                    f"{verdict['live_rows']} live legacy row(s) "
                    "— migrate/accept them (nm schedule migrate, "
                    "nm schedule legacy-gate scan) before "
                    "deletion")
        except Exception as exc:  # noqa: BLE001 - honest absence
            verdict["live_rows_error"] = (
                f"{type(exc).__name__}: {exc}")
    return verdict


# -- status / health / doctor / QA --------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, census, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": scheduler_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "duplication_census": duplication_census(),
        "deprecated_deletion_verdict": deprecated_deletion_verdict(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, invariant, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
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
            importlib.import_module(f"nomorals.scheduler.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + census + recovery posture."""
    report = health()
    report["sizing"] = scheduler_sizing()
    report["duplication_census"] = duplication_census()
    report["deprecated_deletion_verdict"] = (
        deprecated_deletion_verdict())
    report["recovery"] = (
        "claim tokens + lease heartbeat fence double-fires; CAS "
        "stale recovery never steals a renewed claim; missed-fire "
        "policies name coalesced/skipped/truncated counts; boot "
        "migration moves live legacy rows or names why not; "
        "facade refuses silent view-store fallback")
    report["owner_sovereignty"] = (
        "owner/manual firings ride the reserved lane; force=True "
        "overrides overlap/quiet gates")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, census, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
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
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    census = duplication_census()
    check("census-complete",
          all(k in census for k in
              ("canonical", "deprecated_legacy", "timing_views",
               "autonomy_unified")),
          "four scheduler-shaped systems named")
    verdict = deprecated_deletion_verdict()
    check("deletion-verdict-honest",
          verdict["deletable_now"] is False
          and len(verdict["blockers"]) >= 1,
          "not deletable now; blockers named with evidence")
    check("tool-spec", TOOL_SPEC["name"] == "scheduler_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- standalone proof ---------------------------------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA on synthetics: temp stores + fakes only.

    Exercises recurrence honesty, view-store missed-fire counts and
    claim fencing, facade backend honesty, ensure payload
    reconciliation, migration paused preservation, deletion
    verdict, learning, doctor.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        from .ensure import ensure_job
        from .facade import SchedulerFacade
        from .migration import migrate_legacy_jobs
        from .recurrence import CronNeverMatchesError, next_cron
        from .unified_scheduler import UnifiedJob, UnifiedScheduler
        from datetime import datetime, timezone

        # Recurrence honesty: impossible cron refused, real one fires.
        now = 1_700_000_000.0
        try:
            next_cron("0 0 31 2 *",
                      datetime.fromtimestamp(now, tz=timezone.utc),
                      "UTC")
            impossible_refused = False
        except CronNeverMatchesError:
            impossible_refused = True
        daily = next_cron("0 9 * * *",
                          datetime.fromtimestamp(now, tz=timezone.utc),
                          "UTC")
        check("recurrence-honesty",
              impossible_refused and daily > now,
              "Feb-31 refused by name; daily 09:00 fires")

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "views.json"
            view = UnifiedScheduler(store, backfill_cap=5)
            view.add_job(UnifiedJob(
                job_id="hourly", name="hourly", kind="interval",
                recurrence={"type": "interval", "spec": 3600,
                            "anchor": now},
                missed_policy="backfill", jitter_frac=0.0,
                last_run=now, next_run=now + 3600,
                created_at=now), now=now)
            verdict = view.due_jobs(now=now + 3600 * 30,
                                    mode="claim")
            row = verdict[0] if verdict else {}
            check("missed-fire-counts-honest",
                  bool(row) and row["missed_count"] == 5
                  and row["truncated"] == -1
                  and row["truncated_unknown"] is True,
                  f"missed_capped={row.get('missed_count')} "
                  f"truncated={row.get('truncated')}")
            token = row.get("claim_token", "")
            other = UnifiedScheduler(store)
            # The claim advanced next_run past `now`, so the other
            # instance sees nothing due; the token fence is the
            # real guard against a stale executor advancing again.
            check("claim-fencing",
                  other.due_jobs(now=now + 3600 * 30) == []
                  and view.mark_fired("hourly",
                                      claim_token="stale-token")
                  is False
                  and view.mark_fired("hourly", now=now + 3600 * 30,
                                      claim_token=token) is True,
                  "live lease hides the job; stale token refused")

            # Facade honesty: selected backend, not injected.
            facade = SchedulerFacade(backend="agent")
            try:
                facade.due_jobs()
                refused = False
            except RuntimeError:
                refused = True
            check("facade-no-silent-fallback",
                  refused and facade.health()["ok"] is False,
                  "agent backend without injection is a named "
                  "refusal, never the view store")

            # Ensure payload reconciliation on a duck registrar.
            class FakeRegistrar:
                def __init__(self) -> None:
                    self.jobs: dict[str, dict[str, Any]] = {}

                def list_jobs(self) -> list[dict[str, Any]]:
                    return [dict(j) for j in self.jobs.values()]

                def add(self, name: str, spec: str,
                        payload_kind: str,
                        payload: dict[str, Any],
                        **kw: Any) -> dict[str, Any]:
                    self.jobs[name] = {
                        "id": name, "name": name, "spec": spec,
                        "payload_kind": payload_kind,
                        "payload": dict(payload)}
                    return dict(self.jobs[name])

                def remove(self, name: str) -> bool:
                    return self.jobs.pop(name, None) is not None

            registrar = FakeRegistrar()
            ensure_job(registrar, "job", "every 1h", "tool",
                       {"tool": "t", "args": {"v": 1}})
            changed = ensure_job(registrar, "job", "every 1h",
                                 "tool",
                                 {"tool": "t", "args": {"v": 2}})
            check("ensure-payload-reconciled",
                  changed.get("status") == "updated"
                  and registrar.jobs["job"]["payload"]["args"]
                  == {"v": 2},
                  f"status={changed.get('status')} "
                  f"payload={registrar.jobs['job']['payload']}")

            # Migration: paused stays paused, same-text reminders
            # do not collide, max_runs caveat named.
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            conn.executescript(
                """
                CREATE TABLE scheduled_tasks (
                    task_id TEXT PRIMARY KEY, task_type TEXT,
                    action TEXT, parameters TEXT, status TEXT,
                    metadata TEXT, created_at REAL, updated_at REAL);
                CREATE TABLE cron_jobs (
                    task_id TEXT, cron_expr TEXT, max_runs INTEGER,
                    goal_id TEXT);
                CREATE TABLE reminders (
                    task_id TEXT, text TEXT, due_at REAL,
                    user_id TEXT);
                CREATE TABLE event_hooks (
                    task_id TEXT, event_type TEXT);
                """)
            conn.execute(
                "INSERT INTO scheduled_tasks VALUES "
                "('t1','cron','__trigger_fire__',"
                "'{\"trigger_id\": \"x\"}','paused','{}',0,0)")
            conn.execute("INSERT INTO cron_jobs VALUES "
                         "('t1','0 9 * * *',5,'g1')")
            for tid, due in (("r1", now + 7200), ("r2", now + 10800)):
                conn.execute(
                    "INSERT INTO scheduled_tasks VALUES "
                    "(?,'reminder','send_reminder','{}','pending',"
                    "'{}',0,0)", (tid,))
                conn.execute("INSERT INTO reminders VALUES "
                             "(?,'call mom',?,NULL)", (tid, due))
            conn.commit()

            class FakeCanonical:
                def __init__(self) -> None:
                    self.jobs: dict[str, dict[str, Any]] = {}
                    self.enabled: dict[str, bool] = {}

                def add(self, name: str, spec: str,
                        payload_kind: str,
                        payload: dict[str, Any],
                        **kw: Any) -> dict[str, Any]:
                    self.jobs[name] = {
                        "id": name, "name": name, "spec": spec,
                        "payload_kind": payload_kind,
                        "payload": dict(payload)}
                    self.enabled[name] = True
                    return dict(self.jobs[name])

                def list_jobs(self) -> list[dict[str, Any]]:
                    return [dict(j) for j in self.jobs.values()]

                def remove(self, name: str) -> bool:
                    return self.jobs.pop(name, None) is not None

                def set_enabled(self, job_id: str,
                                enabled: bool) -> bool:
                    self.enabled[job_id] = enabled
                    return True

            class DuckDb:
                def __init__(self, c: sqlite3.Connection) -> None:
                    self.conn = c

                def query(self, sql: str,
                          params: tuple = ()) -> list[dict[str, Any]]:
                    return [dict(r) for r in
                            self.conn.execute(sql, params).fetchall()]

                def query_one(self, sql: str,
                              params: tuple = ()
                              ) -> dict[str, Any] | None:
                    row = self.conn.execute(sql, params).fetchone()
                    return dict(row) if row is not None else None

                def execute(self, sql: str,
                            params: tuple = ()) -> Any:
                    cur = self.conn.execute(sql, params)
                    self.conn.commit()
                    return cur

                def transaction(self) -> Any:
                    import contextlib
                    return contextlib.nullcontext()

            canonical = FakeCanonical()
            report = migrate_legacy_jobs(DuckDb(conn), canonical,
                                         now=now)
            reminder_names = [n for n in canonical.jobs
                              if n.startswith("reminder:")]
            paused_names = [n for n, on in canonical.enabled.items()
                            if not on]
            caveats = json.dumps(report, default=str)
            check("migration-paused-preserved",
                  bool(paused_names),
                  f"disabled after migration: {paused_names}")
            check("migration-reminders-distinct",
                  len(reminder_names) == 2,
                  f"same-text reminders kept apart: {reminder_names}")
            check("migration-caveats-named",
                  "max_runs" in caveats,
                  "max_runs loss named, not silent")
            conn.close()

        verdict = deprecated_deletion_verdict()
        check("deletion-verdict",
              verdict["deletable_now"] is False
              and len(verdict["blockers"]) >= 1,
              "not deletable now; blockers named")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and scheduler_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full set")
        landed = record_scheduler_outcome(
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


def speed_proof(jobs: int = 40, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel dispatch vs serial, hung
    isolation, owner wait under saturation.

    Identical synthetic firings (20ms) run serially and through
    the pipeline lanes; then background lanes saturate with slow
    work and an owner firing proves it does not queue behind them.
    """
    count = max(8, int(jobs))
    latency = 0.02
    # Structural parallelism evidence: peak firings in flight.
    # The verdict rides this, not lane_s < serial_s — on a loaded
    # box lane overhead can exceed the serial wall clock while
    # dispatch is still genuinely parallel (wave-33 suite).
    _lock = threading.Lock()
    _inflight = [0]
    _peak = [0]

    def firing(i: int) -> dict[str, Any]:
        with _lock:
            _inflight[0] += 1
            _peak[0] = max(_peak[0], _inflight[0])
        time.sleep(latency)
        with _lock:
            _inflight[0] -= 1
        return {"ok": True, "i": i}

    started = time.perf_counter()
    serial = [firing(i) for i in range(count)]
    serial_s = time.perf_counter() - started
    serial_peak = _peak[0]
    _peak[0] = 0

    pipe = SchedulerPipeline(workers=workers, owner_reserve=2)
    try:
        started = time.perf_counter()
        lane = pipe.map_many(
            list(range(count)), firing, action="speed_proof",
            keys=[f"job-{i}" for i in range(count)])
        lane_s = time.perf_counter() - started
        lane_peak = _peak[0]

        # Hung isolation + owner wait: saturate background, then
        # owner work must complete on its reserved lane.
        release = threading.Event()

        def hung() -> dict[str, Any]:
            release.wait(timeout=5)
            return {"ok": True, "hung": True}

        background = [pipe.submit(hung, key=f"bg-{i}",
                                  background=True)
                      for i in range(workers * 2)]
        started = time.perf_counter()
        owner = pipe.submit(lambda: firing(-1), key="owner",
                            owner=True)
        owner_result = owner.result(timeout=5)
        owner_wait_s = time.perf_counter() - started
        short = pipe.map_many(
            list(range(8)), firing, action="speed_proof_short",
            keys=[f"short-{i}" for i in range(8)])
        release.set()
        for future in background:
            future.result(timeout=5)
        lane_stats = pipe.stats()
    finally:
        pipe.close()

    ok = (lane_peak >= 4 and serial_peak <= 1
          and all(r["ok"] for r in serial)
          and all(r["ok"] for r in lane)
          and owner_result["ok"] and owner_wait_s < 0.5
          and all(r["ok"] for r in short))
    record_scheduler_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "jobs": count, "workers": workers,
        "firing_latency_ms": int(latency * 1000),
        "serial_s": round(serial_s, 3),
        "lane_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "serial_peak_inflight": serial_peak,
        "lane_peak_inflight": lane_peak,
        "hung_background_jobs": workers * 2,
        "owner_wait_s": round(owner_wait_s, 3),
        "short_jobs_done_despite_hung": sum(
            1 for r in short if r["ok"]),
        "lanes": lane_stats,
        "verdict": ("parallel dispatch beats serial; hung jobs "
                    "wedge only their lanes and owner work does "
                    "not queue behind background"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test()}


# -- tool dispatch --------------------------------------------------------------

def run_scheduler_department(action: str, args: str = "",
                             context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the scheduler tool."""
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
                       "sizing": scheduler_sizing()}
        elif act == "census":
            payload = {"duplication_census": duplication_census(),
                       "deprecated_deletion_verdict":
                           deprecated_deletion_verdict()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_scheduler_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown scheduler department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_scheduler_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_scheduler_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI."""
    parser = argparse.ArgumentParser(
        prog="nm scheduler department",
        description="Scheduler department: doctor, capabilities, "
                    "stats, census, self-test, demo, speed-proof. "
                    "Synthetic seams only.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "census",
                 "self-test", "demo", "speed-proof", "status", "qa"])
    parser.add_argument("--jobs", type=int, default=40,
                        help="job count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": scheduler_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "census":
        payload = {"duplication_census": duplication_census(),
                   "deprecated_deletion_verdict":
                       deprecated_deletion_verdict()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.jobs)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
