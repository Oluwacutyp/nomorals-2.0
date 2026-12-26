"""L5 — missions: long-running autonomous goals that survive process death.

A mission is the unit of work that outlives a single agent run. It persists its
plan, its progress, and its budget to SQLite, so ``kill -9`` in the middle of an
eight-hour task costs one step rather than the whole goal.

Public surface::

    from nomorals.missions import MissionRunner, MissionStore, wired_runner

    store = MissionStore(db)
    runner = wired_runner(context)  # runner + os state-machine hook attached
    result = runner.start("research X and write a report", budget_wall=3600)

    # after a crash, on startup: PartnerRuntime.start kicks off boot
    # resumption on a background thread — interrupted missions
    # (RUNNING, or PENDING with drive evidence, whose driver is dead
    # or stale) are claimed and driven to completion, PAUSED stays
    # paused, and terminal pushes lost in the save→send gap are
    # re-delivered exactly once. runner.resume_all() remains the
    # manual whole-fleet resume (the CLI uses it).
"""

from __future__ import annotations

from .golden import (
    GOLDEN_BASELINES,
    GOLDEN_MISSIONS,
    CompensateFn,
    GoldenContext,
    GoldenMission,
    GoldenResult,
    GoldenRunner,
    GoldenStep,
    check_regression,
    list_golden_missions,
    normalize_output,
    render_golden_report,
)
from .idempotency import (
    COMPLETED as IDEMPOTENCY_COMPLETED,
)
from .idempotency import (
    FAILED as IDEMPOTENCY_FAILED,
)
from .idempotency import (
    RUNNING as IDEMPOTENCY_RUNNING,
)
from .idempotency import (
    DedupeTimeout,
    DedupResult,
    IdempotencyConflict,
    IdempotencyStore,
    create_mission_once,
    dedupe,
    idempotency_key,
    mission_idempotency_key,
    step_idempotency_key,
)
from .mission import (
    ACCEPTANCE_STATE_KEY,
    MISSION_TEMPLATES,
    Checkpoint,
    MissionCheckpoint,
    Mission,
    MissionStatus,
    MissionStore,
    list_mission_templates,
    mission_liveness,
    normalize_acceptance,
)
from .progress import (
    STALL_AFTER_FAILURES,
    STATUS_STYLES,
    MissionMilestones,
    MissionWatchers,
    StallCode,
    box_lines,
    clear_stall,
    estimate_eta,
    eta_breakdown,
    final_result_digest,
    fmt_duration,
    output_step_order,
    payload_text,
    record_stall,
    render_mission_card,
    render_mission_table,
    render_progress_bar,
    render_result_card,
    render_results_text,
    render_sparkline,
    render_status_card,
    render_status_text,
)
from .render_driver import (
    MAX_STAGE_FAILURES,
    RENDER_JOB,
    RENDER_SPEC,
    RENDER_TOOL,
    default_render_cache_dir,
    ensure_render_tick_job,
    run_render_tick_once,
    stage_render_fn,
)
from .render_queue import (
    RENDER_STAGES,
    advance_render,
    enqueue_render,
    render_mission_status,
)
from .runner import (
    ERROR_PERMANENT,
    ERROR_RATE_LIMIT,
    ERROR_SERVER,
    ERROR_TRANSIENT,
    MissionResult,
    MissionRunner,
    StepOutcome,
    render_plan_text,
)
from .wiring import mission_acceptance, preview_mission, set_acceptance, wired_runner
from .query import (MISSIONS_QUERY_ACTIONS, format_missions_query,
                    missions_is_write, missions_query)

__all__ = [
    "ACCEPTANCE_STATE_KEY",
    "Checkpoint",
    "MissionCheckpoint",
    "CompensateFn",
    "DedupResult",
    "DedupeTimeout",
    "ERROR_PERMANENT",
    "ERROR_RATE_LIMIT",
    "ERROR_SERVER",
    "ERROR_TRANSIENT",
    "GOLDEN_BASELINES",
    "GOLDEN_MISSIONS",
    "GoldenContext",
    "GoldenMission",
    "GoldenResult",
    "GoldenRunner",
    "GoldenStep",
    "IDEMPOTENCY_COMPLETED",
    "IDEMPOTENCY_FAILED",
    "IDEMPOTENCY_RUNNING",
    "MISSION_TEMPLATES",
    "IdempotencyConflict",
    "IdempotencyStore",
    "MAX_STAGE_FAILURES",
    "Mission",
    "MissionPipeline",
    "MissionResult",
    "MissionRunner",
    "MissionStatus",
    "MissionStore",
    "MissionMilestones",
    "MissionWatchers",
    "RENDER_JOB",
    "RENDER_SPEC",
    "RENDER_STAGES",
    "RENDER_TOOL",
    "STALL_AFTER_FAILURES",
    "STATUS_STYLES",
    "StallCode",
    "StepOutcome",
    "advance_render",
    "box_lines",
    "check_regression",
    "clear_stall",
    "create_mission_once",
    "dedupe",
    "default_render_cache_dir",
    "enqueue_render",
    "ensure_render_tick_job",
    "estimate_eta",
    "eta_breakdown",
    "final_result_digest",
    "fmt_duration",
    "idempotency_key",
    "list_golden_missions",
    "list_mission_templates",
    "mission_acceptance",
    "mission_idempotency_key",
    "mission_liveness",
    "missions_department_health",
    "missions_department_status",
    "missions_sizing",
    "normalize_acceptance",
    "normalize_output",
    "output_step_order",
    "payload_text",
    "preview_mission",
    "record_stall",
    "render_golden_report",
    "render_mission_card",
    "render_mission_status",
    "render_mission_table",
    "render_plan_text",
    "render_progress_bar",
    "render_result_card",
    "render_results_text",
    "render_sparkline",
    "render_status_card",
    "record_mission_outcome",
    "render_status_text",
    "resume_parallel",
    "run_missions_department",
    "run_render_tick_once",
    "stage_render_fn",
    "set_acceptance",
    "step_idempotency_key",
    "wired_runner",
    "MISSIONS_QUERY_ACTIONS", "missions_query", "missions_is_write",
    "format_missions_query",
    "PlanVerdict",
    "VerdictStep",
    "execute_verdict",
    "verdict_from_steps",
]


# Department organ surface, lazily loaded so
# ``python -m nomorals.missions.department`` stays clean.
_DEPARTMENT_EXPORTS = {
    "MissionPipeline": "MissionPipeline",
    "missions_sizing": "missions_sizing",
    "record_mission_outcome": "record_mission_outcome",
    "resume_parallel": "resume_parallel",
    "run_missions_department": "run_missions_department",
    "missions_department_status": "department_status",
    "missions_department_health": "health",
}


_VERDICT_EXPORTS = {"PlanVerdict", "VerdictStep", "execute_verdict",
                    "verdict_from_steps"}


def __getattr__(name: str):
    if name in _VERDICT_EXPORTS:
        # Wave 17: the ONE plan verdict, lazily re-exported so
        # missions consumers read the same shape producers emit.
        from ..planning import verdict as _verdict
        return getattr(_verdict, name)
    target = _DEPARTMENT_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no "
                             f"attribute {name!r}")
    from . import department as _department
    return getattr(_department, target)
