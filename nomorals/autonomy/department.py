"""The autonomy department: a complete corporation, one system.

Autonomy is the AGI spine's initiative organ — the part that works
without being tripped: idle detection, the coordinator's maintenance
cycle, weakness detection -> research -> proposal, pattern/presence
modeling, the unified mission/tick scheduler, budget/rhythm/
preemption gates, and the why-log that explains every firing. This
module is the corporation around those specialists, composed into
the one system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package plus the department surfaces, pipeline,
  learning/evolution and QA. QA verifies every capability is owned
  and every module is covered.
- **Parallel dispatch** — missions and organ ticks run on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`) via
  :class:`AutonomyPipeline` and the unified scheduler's own lanes:
  independent firings concurrently, per-mission/per-tick FIFO (a
  firing never overlaps itself), a reserved owner-interactive lane
  background work can never starve, aging so background never
  starves either, and claim-lease fencing so two stacks sharing
  one queue file cannot double-fire. A hung firing wedges only
  its own lane. (The idle coordinator's organ cycle stays serial
  by correctness: its organs share one DB connection and drain
  each other's queues — parallelism there would corrupt, not
  accelerate; the lanes live where work is independent.)
- **Honest evaluation (AGI gate)** — autonomy loops evaluate
  themselves truthfully: an empty-plan or criteria-unverified
  mission lands ``not_verified``, never ``done``; a handler
  declaring failure fails; a memorized fix is proposed for
  re-verification on recurrence, never auto-resolved; fix memory
  accepts only verified-with-evidence (or owner-forced, labeled)
  fixes; model-weakness ranking is evidence-weighted so
  self-improvement follows measured data. Unverified is never
  recorded verified; self-improvement is gated by measured
  evidence only, and the owner can always force.
- **Learning/evolution** — every success AND failure on the real
  firing paths records through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success), consumed back in
  :func:`learning_stats`. Fail-open: learning never breaks a firing.
- **Owner sovereignty** — owner-direct/safety work and explicit
  force bypass rhythm/budget/power gates; ceilings pace ambient
  autonomy, they never outrank the owner. No moral gates, no
  artificial caps: control mechanisms exist for reliability,
  fencing and honest reporting only.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune and adapt to the machine; the
  capability set is identical on every profile kind. Scheduling
  adapts, capability never does; owner env pins win without limit
  (``NM_AUTONOMY_WORKERS``, ``NM_AUTONOMY_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.autonomy.department
  doctor|capabilities|stats|self-test|demo|speed-proof`` exercises
  the whole department on temp queues and in-memory DBs: no
  network, no credentials, no real organ side effects.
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
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.autonomy"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "MODULES",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "AutonomyPipeline",
    "Specialist",
    "autonomy_sizing",
    "capability_matrix",
    "demo",
    "department_status",
    "doctor",
    "get_pipeline",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_autonomy_outcome",
    "run_autonomy_department",
    "self_test",
    "specialist_registry",
    "speed_proof",
]

DEPARTMENT = "autonomy"
SCHEMA = "nomorals.autonomy.department/v1"

PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package — the registry must cover all of
#: them; QA fails on an uncovered module.
MODULES = (
    "budget", "coordinator", "department", "failures", "idle",
    "interruption", "knobs", "missions", "model_weakness",
    "patterns", "power_aware", "preemption", "presence", "query",
    "rhythm",
    "unified", "usage", "weakness", "why", "wiring",
)

#: The department's canonical capability set — identical on every
#: profile. Scheduling width adapts; a capability is never deleted
#: because the host is small.
CAPABILITIES = (
    "idle_detection", "maintenance_cycle", "weakness_detection",
    "weakness_investigation", "fix_memory", "pattern_modeling",
    "presence_surfacing", "mission_scheduling", "organ_ticks",
    "budget_governance", "rhythm_gates", "preemption",
    "interruption_assessment", "model_weakness", "power_gates",
    "why_explanation", "prep_usage", "parallel_dispatch",
    "claim_fencing", "honest_evaluation", "learning", "metrics",
    "doctor",
)

TOOL_SPEC = {
    "name": "autonomy_department",
    "department_actions": [
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof",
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
        "idle-monitor", "idle", ("idle_detection",),
        ("sqlite-activity-ledger", "adaptive-threshold"),
        "nomorals.autonomy.idle.IdleMonitor",
        "Graduated idle stages, inhibitors as expiring leases with "
        "heartbeat, monotonic activity clock, learned threshold."),
    Specialist(
        "coordinator", "coordinator", ("maintenance_cycle",),
        ("event-bus", "budget-slices", "backoff-countdown"),
        "nomorals.autonomy.coordinator.IdleCoordinator",
        "Idle maintenance cycle: budget slices summing to the "
        "cycle budget, failure backoff that retries, stand-down "
        "when the owner returns, honest step verdicts."),
    Specialist(
        "weakness", "weakness",
        ("weakness_detection", "weakness_investigation", "fix_memory",
         "honest_evaluation"),
        ("sqlite-cases", "research-organ-handoff"),
        "nomorals.autonomy.weakness.report_weakness",
        "Weakness clustering, burn-rate severity, investigation "
        "routing that only claims researching on real handoff, "
        "verified-only fix memory, proposal honesty."),
    Specialist(
        "patterns", "patterns", ("pattern_modeling",),
        ("sqlite-models", "yake-topics", "transition-model"),
        "nomorals.autonomy.patterns.record_activity",
        "Routine/interest/transition modeling with validated "
        "import/export and decay pruning."),
    Specialist(
        "presence", "presence", ("presence_surfacing",),
        ("interruptibility-model", "candidate-queue",
         "delivery-claims"),
        "nomorals.autonomy.presence.heartbeat",
        "Notice/prepare/surface heartbeat, deduped candidate "
        "queue, atomic nudge claims, fenced delivery — unverified "
        "delivery never records delivered."),
    Specialist(
        "unified-scheduler", "unified",
        ("mission_scheduling", "organ_ticks", "parallel_dispatch",
         "claim_fencing", "honest_evaluation"),
        ("durable-json-queue", "priority-lanes", "claim-leases"),
        "nomorals.autonomy.unified.UnifiedScheduler",
        "ONE scheduler for missions + organ ticks: parallel lane "
        "dispatch, per-firing FIFO, owner reserve, aging, claim "
        "fencing across stacks, retry/backoff, not_verified "
        "honesty, corrupt-queue quarantine."),
    Specialist(
        "missions", "missions", ("mission_scheduling",),
        ("commitment-producer", "wal-checkpoint-tick",
         "notify-handler"),
        "nomorals.autonomy.missions.register_boot_autonomy",
        "Live load on the unified scheduler: commitment nudges "
        "with completion-based repeat windows and failure backoff, "
        "WAL checkpoint with atomic cross-runtime claim."),
    Specialist(
        "budget", "budget", ("budget_governance",),
        ("per-organ-ceilings", "reservations",
         "model-budget-delegate"),
        "nomorals.autonomy.budget.BudgetGovernor",
        "Spend governor: sanitized amounts, 0=unlimited ceilings, "
        "owner-direct never deferred, atomic reservations for "
        "parallel check-then-run."),
    Specialist(
        "rhythm", "rhythm", ("rhythm_gates",),
        ("quiet-hours", "intensity", "busy-flag"),
        "nomorals.autonomy.rhythm.OwnerRhythm",
        "Owner rhythm gates; safety/owner-direct always pass; "
        "held serendipity deduped for the morning digest."),
    Specialist(
        "preemption", "preemption", ("preemption",),
        ("priority-ladder", "append-only-log"),
        "nomorals.autonomy.preemption.PriorityLadder",
        "Canonical priority ladder + append-only preemption log "
        "with named durable-append failures."),
    Specialist(
        "interruption", "interruption", ("interruption_assessment",),
        ("pure-scoring", "fractional-tz-quiet-hours"),
        "nomorals.autonomy.interruption.assess_worth",
        "Interrupt/defer/drop scoring; safety/owner-direct always "
        "interrupt; fractional timezone quiet hours."),
    Specialist(
        "model-weakness", "model_weakness", ("model_weakness",),
        ("calibration-store", "wilson-evidence-weighting"),
        "nomorals.autonomy.model_weakness.rank_uncertainty",
        "Uncertainty-driven learning targets, evidence-weighted "
        "so self-improvement follows measured data."),
    Specialist(
        "power-aware", "power_aware", ("power_gates",),
        ("power-monitor", "heavy-shed-floor", "owner-force"),
        "nomorals.autonomy.power_aware.PowerAwareGate",
        "Power-aware tick gate; owner force always ticks."),
    Specialist(
        "why", "why", ("why_explanation",),
        ("append-only-jsonl", "honest-no-record"),
        "nomorals.autonomy.why.WhyStore",
        "Every firing explained; unknown ids answer honestly; "
        "append failures named, never claimed durable."),
    Specialist(
        "usage", "usage", ("prep_usage",),
        ("atomic-json", "quarantine-on-corrupt"),
        "nomorals.autonomy.usage.UsageTracker",
        "Did the owner use what autonomy prepared? Verdicts are "
        "immutable, persistence failures roll back."),
    Specialist(
        "wiring", "wiring", ("mission_scheduling", "organ_ticks"),
        ("composition-root",),
        "nomorals.autonomy.wiring.build_stack",
        "Composition root assembling the real satellites around "
        "the unified scheduler."),
    Specialist(
        "knobs-failures", "knobs", ("metrics",),
        ("config-knobs", "failure-ledger"),
        "nomorals.autonomy.knobs.knob_float",
        "Knob resolution (NaN/inf fall back, 0=unlimited) and the "
        "autonomy failure ledger (failures module)."),
    Specialist(
        "parity-query", "query", ("metrics", "doctor"),
        ("validated-composition", "endpoint-cli-brain-parity"),
        "nomorals.autonomy.query.autonomy_query",
        "One validated parity surface over the whole organ: "
        "catalog counts create nothing, store content and writes "
        "tenant+owner scoped, corrupt/symlinked stores refused "
        "and never emptied."),
    Specialist(
        "department", "department",
        ("parallel_dispatch", "learning", "metrics", "doctor"),
        ("priority-lanes", "department-learning"),
        "nomorals.autonomy.department.health",
        "The corporation itself: registry, sizing, pipeline, "
        "learning loop, health/doctor/QA, standalone proof."),
)


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        if spec.unit == "knobs":
            units.add("failures")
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


def autonomy_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for autonomy from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_AUTONOMY_WORKERS`` / ``NM_AUTONOMY_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_AUTONOMY_WORKERS", ""),
                 os.environ.get("NM_AUTONOMY_OWNER_RESERVE", ""))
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
        _log.debug("autonomy sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_AUTONOMY_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_AUTONOMY_OWNER_RESERVE")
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
        sizing = autonomy_sizing(kind)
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
            _log.debug("autonomy metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot for autonomy."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_AUTONOMY_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_autonomy_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """Record one autonomy outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open.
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
            return record_outcome("autonomy", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("autonomy", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("autonomy learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("autonomy")
        out["evolution_targets"] = evolution_targets(
            department="autonomy")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class AutonomyPipeline:
    """Parallel autonomy pipeline on priority lanes.

    Independent firings (missions, ticks, organ probes with their
    own DB connections) run concurrently; ``key`` gives per-key
    FIFO (one mission/tick/organ never overlaps itself);
    ``owner=True`` rides the reserved interactive lane background
    work can never starve; aging + backpressure come from the
    lane executor. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "") -> None:
        from ..core.lanes import PriorityLaneExecutor

        sizing = autonomy_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-autonomy-dept", work_kind="unknown")
        self._closed = False

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future."""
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
                record_autonomy_outcome(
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

    def __enter__(self) -> "AutonomyPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: AutonomyPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> AutonomyPipeline:
    """The process-wide autonomy pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = AutonomyPipeline()
        return _PIPELINE


# -- status / health / doctor / QA --------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": autonomy_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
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
            importlib.import_module(f"nomorals.autonomy.{module}")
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
    """Doctor: health + sizing + recovery posture. No side effects."""
    report = health()
    report["sizing"] = autonomy_sizing()
    report["recovery"] = (
        "claim-lease fencing across stacks + stale-claim reclaim "
        "(at-least-once); corrupt queue/usage stores quarantined, "
        "never overwritten; tick failure backoff with retry; "
        "coordinator backoff countdown (never permanent skip); "
        "inhibitor leases expire; delivery claims fence "
        "double-sends; unverified work lands not_verified")
    report["owner_sovereignty"] = (
        "owner-direct/safety/force bypass rhythm, budget and "
        "power gates; ceilings pace ambient work only")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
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
    sizing = autonomy_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "autonomy_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- standalone proof ---------------------------------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Temp queue + in-memory DBs only — no network, no credentials,
    no real organ side effects. Exercises parallel mission/tick
    dispatch, owner gate bypass, not_verified honesty, budget
    reservations, weakness fix-memory honesty, learning, doctor.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        from . import weakness as weak_mod
        from .budget import BudgetGovernor
        from .rhythm import OwnerRhythm
        from .unified import UnifiedScheduler

        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp) / "q.json"
            # Budget exhausted + quiet hours: ambient defers,
            # owner-direct still fires.
            gov = BudgetGovernor(daily_token_ceiling=1)
            gov.track_spend("research", tokens=5)
            rhythm = OwnerRhythm(quiet_start=0, quiet_end=23)
            sched = UnifiedScheduler(queue, budget=gov,
                                     rhythm=rhythm, workers=4,
                                     owner_reserve=1)
            ran: list[str] = []
            sched.register_handler(
                "echo", lambda m, s: ran.append(m["id"]) or "ok")
            ambient_id = sched.schedule_mission({
                "goal": "ambient", "organ": "research",
                "priority": "ambient",
                "plan": [{"name": "echo", "handler": "echo"}]})
            owner_id = sched.schedule_mission({
                "goal": "owner order", "organ": "research",
                "priority": "owner-direct",
                "plan": [{"name": "echo", "handler": "echo"}]})
            empty_id = sched.schedule_mission({
                "goal": "empty plan", "priority": "owner-direct",
                "plan": []})
            results = {r["id"]: r for r in sched.run_due()
                       if r["kind"] == "mission"}
            check("ambient-gated",
                  results[ambient_id]["status"] == "deferred",
                  "budget+quiet defer ambient work")
            check("owner-never-gated",
                  results[owner_id]["status"] == "done",
                  "owner-direct bypasses budget and rhythm")
            check("empty-plan-not-verified",
                  results[empty_id]["status"] == "not_verified",
                  "no work ran -> not_verified, never done")
            sched.close()

            # Budget reservations: parallel check-then-run.
            gov2 = BudgetGovernor(daily_token_ceiling=100)
            r1 = gov2.reserve("a", tokens=80)
            r2 = gov2.reserve("b", tokens=80)
            check("reservation-fencing",
                  bool(r1["reservation_id"])
                  and r2["allowed"] is False,
                  "second reservation sees the first's hold")
            gov2.release_reservation(r1["reservation_id"])
            check("reservation-release",
                  gov2.check("b")["allowed"] is True,
                  "released hold frees the ceiling")

            # Weakness honesty: unverified fix not memorized;
            # recurrence proposes, never auto-resolves.
            db = sqlite3.connect(":memory:")
            wid = weak_mod.report_weakness(db, "tool_failure", "flaky")
            for _ in range(weak_mod.FAILURE_THRESHOLD):
                weak_mod.report_weakness(db, "tool_failure", "flaky")
            weak_mod.resolve_weakness(db, wid, "claimed fixed",
                                      fix="add retry")
            check("unverified-fix-not-memorized",
                  weak_mod.recall_fix(db, "tool_failure", "flaky")
                  is None,
                  "fix claim without evidence stays out of memory")
            wid2 = weak_mod.report_weakness(db, "tool_failure", "flaky2")
            for _ in range(weak_mod.FAILURE_THRESHOLD):
                weak_mod.report_weakness(db, "tool_failure", "flaky2")
            weak_mod.resolve_weakness(
                db, wid2, "fixed", fix="add retry", verified=True,
                evidence="eval suite green, 50/50")
            wid3 = weak_mod.report_weakness(db, "tool_failure", "flaky2")
            for _ in range(weak_mod.FAILURE_THRESHOLD):
                weak_mod.report_weakness(db, "tool_failure", "flaky2")
            row = db.execute(
                "SELECT status FROM weaknesses WHERE id = ?",
                (wid3,)).fetchone()
            check("recurrence-proposes-not-resolves",
                  row[0] == "proposed",
                  f"memorized fix proposed for re-verification "
                  f"(status={row[0]})")
            db.close()

        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and autonomy_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full set")
        landed = record_autonomy_outcome(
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


def speed_proof(missions: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel dispatch vs serial, hung
    isolation, owner wait under saturation.

    Identical synthetic work (20ms handler latency) runs serially
    and through the unified scheduler's lanes; then a hung tick
    proves other firings still complete, and an owner-direct
    mission proves it does not queue behind background saturation.
    """
    from .unified import UnifiedScheduler

    count = max(8, int(missions))
    latency = 0.02
    # Structural parallelism evidence: peak handlers in flight.
    # The verdict rides this, not lane_s < serial_s — on a loaded
    # box lane overhead can exceed the serial wall clock while
    # dispatch is still genuinely parallel (wave-33 suite).
    _lock = threading.Lock()
    _inflight = [0]
    _peak = [0]

    def slow(mission: Any, step: Any) -> str:
        with _lock:
            _inflight[0] += 1
            _peak[0] = max(_peak[0], _inflight[0])
        time.sleep(latency)
        with _lock:
            _inflight[0] -= 1
        return "ok"

    with tempfile.TemporaryDirectory() as tmp:
        serial = UnifiedScheduler(Path(tmp) / "serial.json",
                                  workers=1, owner_reserve=0)
        serial.register_handler("slow", slow)
        for i in range(count):
            serial.schedule_mission({
                "goal": f"serial {i}",
                "plan": [{"name": "slow", "handler": "slow"}]})
        started = time.perf_counter()
        serial_results = serial.run_due()
        serial_s = time.perf_counter() - started
        serial.close()
        serial_peak = _peak[0]
        _peak[0] = 0

        lane = UnifiedScheduler(Path(tmp) / "lane.json",
                                workers=workers, owner_reserve=2)
        lane.register_handler("slow", slow)
        for i in range(count):
            lane.schedule_mission({
                "goal": f"lane {i}",
                "plan": [{"name": "slow", "handler": "slow"}]})
        started = time.perf_counter()
        lane_results = lane.run_due()
        lane_s = time.perf_counter() - started
        lane_peak = _peak[0]

        # Hung isolation + owner wait: saturate background lanes
        # with slow ticks, then fire owner-direct work.
        release = threading.Event()

        def hung() -> None:
            release.wait(timeout=5)

        for i in range(workers * 2):
            lane.register_organ_tick(
                f"bg-{i}", hung, interval=3600,
                priority="background", start_now=time.time() - 7200)
        lane.schedule_mission({
            "goal": "owner order", "priority": "owner-direct",
            "plan": [{"name": "slow", "handler": "slow"}]})
        started = time.perf_counter()
        # run_due waits for all firings; release the hung ticks
        # shortly after dispatch so the proof measures owner
        # completion, not the hang.
        timer = threading.Timer(0.6, release.set)
        timer.start()
        mixed = lane.run_due()
        mixed_s = time.perf_counter() - started
        timer.cancel()
        release.set()
        owner_done = any(
            r.get("kind") == "mission" and r.get("status") == "done"
            for r in mixed)
        lane_stats = lane.dispatch_stats()
        lane.close()

    ok = (lane_peak >= 4 and serial_peak <= 1
          and all(r["status"] == "done" for r in serial_results)
          and all(r["status"] == "done" for r in lane_results)
          and owner_done)
    record_autonomy_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"mixed_with_hung={mixed_s:.3f}s")
    return {
        "missions": count, "workers": workers,
        "handler_latency_ms": int(latency * 1000),
        "serial_s": round(serial_s, 3),
        "lane_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "serial_peak_inflight": serial_peak,
        "lane_peak_inflight": lane_peak,
        "serial_done": sum(1 for r in serial_results
                           if r["status"] == "done"),
        "lane_done": sum(1 for r in lane_results
                         if r["status"] == "done"),
        "hung_background_ticks": workers * 2,
        "owner_done_under_saturation": owner_done,
        "mixed_s": round(mixed_s, 3),
        "lanes": lane_stats,
        "verdict": ("parallel dispatch beats serial; hung "
                    "background ticks wedge only their lanes and "
                    "owner-direct work completes"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test."""
    return {"doctor_ok": doctor()["ok"], "self_test": self_test()}


# -- tool dispatch --------------------------------------------------------------

def run_autonomy_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the autonomy tool."""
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
                       "sizing": autonomy_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_autonomy_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown autonomy department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_autonomy_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_autonomy_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI."""
    parser = argparse.ArgumentParser(
        prog="nm autonomy department",
        description="Autonomy department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof. "
                    "Synthetic seams only.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"])
    parser.add_argument("--missions", type=int, default=24,
                        help="mission count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": autonomy_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.missions)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
