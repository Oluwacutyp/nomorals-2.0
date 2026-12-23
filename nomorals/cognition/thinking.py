"""Thinking layer: plan -> act -> reflect -> remember.

One deliberate thought cycle for an autonomous task:

1. **ThinkingPlan** — :func:`make_plan` turns a goal + steps into a
   :class:`ThinkingPlan` (dataclass, pure: same inputs -> same shape, fresh id).
2. **Act** — :func:`record_act` turns one executed step into an
   :class:`ActRecord` (pure).
3. **Reflect** — :func:`reflect_on` splits acts into what worked / what
   failed and derives lessons + next steps (pure — no I/O, no model).
4. **Remember** — :meth:`ThinkingStore.remember` writes every act of a
   plan into the :class:`TrajectoryStore
   <nomorals.cognition.trajectories.TrajectoryStore>` so the broker and
   the failure KB learn from it, and returns the reflection.

:class:`ThinkingStore` is the SQLite-backed coordinator: it holds plans
and acts in the ``cog_plans`` / ``cog_acts`` tables of the same database
the :class:`TrajectoryStore
<nomorals.cognition.trajectories.TrajectoryStore>` uses, delegates the
pure steps to the module functions, and owns the single impure step
(writing trajectories).  Nothing here calls a model or takes an
autonomous outward action — thinking is deliberation, and deliberation
never acts on its own.
"""

from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..storage.db import Database

__all__ = [
    "ThinkingPlan", "Plan",
    "ActRecord",
    "ReflectResult",
    "make_plan",
    "record_act",
    "reflect_on",
    "ThinkingStore",
]

#: DDL for the durable plan/act tables. Same database as the
#: TrajectoryStore's ``cog_trajectories`` — one file, one backup story.
_THINKING_DDL = """
CREATE TABLE IF NOT EXISTS cog_plans (
    id                      TEXT PRIMARY KEY,
    goal                    TEXT NOT NULL DEFAULT '',
    steps                   TEXT NOT NULL DEFAULT '[]',
    task_kind               TEXT NOT NULL DEFAULT '',
    capability              TEXT NOT NULL DEFAULT '',
    model_id                TEXT NOT NULL DEFAULT '',
    predicted_confidence    REAL NOT NULL DEFAULT 0.5,
    status                  TEXT NOT NULL DEFAULT 'planned',
    created_at              REAL NOT NULL,
    metadata                TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS cog_acts (
    id              TEXT PRIMARY KEY,
    plan_id         TEXT NOT NULL,
    step_index      INTEGER NOT NULL DEFAULT 0,
    step            TEXT NOT NULL DEFAULT '',
    action_class    TEXT NOT NULL DEFAULT '',
    success         INTEGER NOT NULL DEFAULT 0,
    outcome         TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    latency_s       REAL NOT NULL DEFAULT 0.0,
    created_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cog_acts_plan
    ON cog_acts(plan_id, step_index);
CREATE INDEX IF NOT EXISTS idx_cog_plans_created
    ON cog_plans(created_at);
"""


@dataclass
class ThinkingPlan:
    """A deliberated plan: a goal decomposed into ordered steps."""

    id: str
    goal: str
    steps: list[str] = field(default_factory=list)
    task_kind: str = ""
    capability: str = ""
    model_id: str = ""
    predicted_confidence: float = 0.5
    status: str = "planned"  # planned | running | done | failed
    created_at: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


# Compatibility alias (slice 8, census #7): the pre-rename name stays
# importable so existing callers keep working. new code uses ThinkingPlan; the old name stays importable.
Plan = ThinkingPlan


@dataclass
class ActRecord:
    """One executed step of a plan."""

    id: str
    plan_id: str
    step_index: int
    step: str
    action_class: str
    success: bool
    outcome: str = ""
    error: str = ""
    latency_s: float = 0.0
    created_at: float = 0.0


@dataclass
class ReflectResult:
    """What :func:`reflect_on` learned from a plan's acts."""

    plan_id: str
    worked: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    lessons: list[str] = field(default_factory=list)
    success_rate: float = 0.5
    total: int = 0
    next_steps: list[str] = field(default_factory=list)


def make_plan(
    goal: str,
    steps: list[str] | tuple[str, ...],
    *,
    task_kind: str = "",
    capability: str = "",
    model_id: str = "",
    predicted_confidence: float = 0.5,
    metadata: dict[str, Any] | None = None,
) -> ThinkingPlan:
    """Build a :class:`ThinkingPlan`.  Pure: no I/O, no store writes."""
    if not (goal or "").strip():
        raise ValueError("goal is required")
    step_list = [str(s) for s in (steps or [])]
    if not step_list:
        raise ValueError("a plan needs at least one step")
    raw_conf = float(predicted_confidence)
    if not math.isfinite(raw_conf):
        raise ValueError("predicted_confidence must be finite")
    conf = min(1.0, max(0.0, raw_conf))
    return ThinkingPlan(
        id=new_short_id("plan_"),
        goal=goal.strip(),
        steps=step_list,
        task_kind=task_kind or "",
        capability=capability or "",
        model_id=model_id or "",
        predicted_confidence=conf,
        status="planned",
        created_at=time.time(),
        metadata=dict(metadata or {}),
    )


def record_act(
    plan: ThinkingPlan,
    step_index: int,
    action_class: str,
    success: bool,
    *,
    outcome: str = "",
    error: str = "",
    latency_s: float = 0.0,
) -> ActRecord:
    """Build an :class:`ActRecord` for one executed step.  Pure.

    ``step_index`` must address a step of ``plan``; the step text is
    copied onto the record so acts stay readable without the plan.
    """
    if not 0 <= int(step_index) < len(plan.steps):
        raise ValueError(
            f"step_index {step_index!r} out of range for {len(plan.steps)} steps")
    return ActRecord(
        id=new_short_id("act_"),
        plan_id=plan.id,
        step_index=int(step_index),
        step=plan.steps[int(step_index)],
        action_class=action_class or "",
        success=bool(success),
        outcome=outcome or "",
        error=error or "",
        latency_s=max(0.0, float(latency_s)),
        created_at=time.time(),
    )


def reflect_on(plan: ThinkingPlan, acts: list[ActRecord]) -> ReflectResult:
    """Reflect on a plan's acts: what worked, what failed, what next.

    Pure: no I/O.  Acts belonging to another plan are ignored.  With
    no acts the result is honest — 0.5 prior, no lessons invented.
    """
    mine = [a for a in (acts or []) if a.plan_id == plan.id]
    worked = [a.step for a in mine if a.success]
    failed_acts = [a for a in mine if not a.success]
    failed = [a.step for a in failed_acts]
    lessons: list[str] = []
    for act in failed_acts:
        detail = f" ({act.error})" if act.error else ""
        lessons.append(
            f"Step {act.step_index + 1} {act.step!r} failed{detail} —"
            " retry with a different approach before repeating it verbatim.")
    if mine and not failed_acts:
        lessons.append("All executed steps succeeded — this approach is verified for reuse.")
    if not mine:
        lessons.append("No steps executed yet — nothing to learn from.")
    next_steps: list[str] = []
    for act in failed_acts:
        next_steps.append(f"Retry step {act.step_index + 1}: {act.step}")
    if not next_steps:
        next_steps.append("Proceed to the next goal — no retries outstanding.")
    rate = (len(worked) / len(mine)) if mine else 0.5
    return ReflectResult(
        plan_id=plan.id,
        worked=worked,
        failed=failed,
        lessons=lessons,
        success_rate=rate,
        total=len(mine),
        next_steps=next_steps,
    )


class ThinkingStore:
    """SQLite-backed plan/act store + the single impure step (remember).

    The store never calls a model and never takes an outward action.
    ``remember`` is the only method that touches durable state beyond
    the plan/act tables, and it only *appends* trajectory rows — it
    never rewrites history.

    ``db`` accepts a :class:`Database`, a path, or ``None``. With
    ``None`` the store uses the trajectory store's database when one
    is given, else its own ``:memory:`` database — the old zero-arg
    construction keeps working. Writes are synchronous: callers read
    immediately after writing.
    """

    def __init__(
        self,
        trajectory_store: Any | None = None,
        db: Database | str | Path | None = None,
    ) -> None:
        if trajectory_store is None:
            from .trajectories import TrajectoryStore

            trajectory_store = TrajectoryStore(":memory:")
        self.trajectory_store = trajectory_store
        if db is not None:
            self.db = db if isinstance(db, Database) else Database(str(db))
        elif isinstance(getattr(trajectory_store, "db", None), Database):
            self.db = trajectory_store.db
        else:
            self.db = Database(":memory:")
        self.db.executescript(_THINKING_DDL)
        self._lock = threading.RLock()
        self._migrate_remembered()

    def _migrate_remembered(self) -> None:
        """cog_acts.remembered_at: remember() idempotence marker.

        Without it, calling remember() twice (a retry, a second
        surface) wrote every act into trajectories twice, inflating
        the very success rates the broker routes on."""
        try:
            cols = {r["name"] for r in self.db.query(
                "PRAGMA table_info(cog_acts)")}
            if "remembered_at" not in cols:
                self.db.execute(
                    "ALTER TABLE cog_acts ADD COLUMN remembered_at"
                    " REAL NOT NULL DEFAULT 0")
        except Exception:  # noqa: BLE001 - marker is recovery, not fatal
            pass

    # ── row mapping ──────────────────────────────────────────────────
    @staticmethod
    def _plan_from_row(row: dict[str, Any]) -> ThinkingPlan:
        try:
            steps = json.loads(row.get("steps") or "[]")
        except Exception:  # noqa: BLE001 — corrupt JSON degrades to []
            steps = []
        try:
            metadata = json.loads(row.get("metadata") or "{}")
        except Exception:  # noqa: BLE001
            metadata = {}
        return ThinkingPlan(
            id=str(row["id"]),
            goal=str(row.get("goal") or ""),
            steps=[str(s) for s in steps] if isinstance(steps, list) else [],
            task_kind=str(row.get("task_kind") or ""),
            capability=str(row.get("capability") or ""),
            model_id=str(row.get("model_id") or ""),
            predicted_confidence=float(row.get("predicted_confidence") or 0.5),
            status=str(row.get("status") or "planned"),
            created_at=float(row.get("created_at") or 0.0),
            metadata=metadata if isinstance(metadata, dict) else {},
        )

    @staticmethod
    def _act_from_row(row: dict[str, Any]) -> ActRecord:
        return ActRecord(
            id=str(row["id"]),
            plan_id=str(row["plan_id"]),
            step_index=int(row.get("step_index") or 0),
            step=str(row.get("step") or ""),
            action_class=str(row.get("action_class") or ""),
            success=bool(row.get("success")),
            outcome=str(row.get("outcome") or ""),
            error=str(row.get("error") or ""),
            latency_s=float(row.get("latency_s") or 0.0),
            created_at=float(row.get("created_at") or 0.0),
        )

    def _set_plan_status(self, plan_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE cog_plans SET status = ? WHERE id = ?",
            (status, plan_id))

    # ── plan ─────────────────────────────────────────────────────────
    def new_plan(self, goal: str, steps: list[str] | tuple[str, ...], **kwargs: Any) -> ThinkingPlan:
        """Create and store a plan (see :func:`make_plan`)."""
        plan = make_plan(goal, steps, **kwargs)
        with self._lock:
            self.db.execute(
                "INSERT INTO cog_plans "
                "(id, goal, steps, task_kind, capability, model_id, "
                "predicted_confidence, status, created_at, metadata) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (plan.id, plan.goal, json.dumps(plan.steps),
                 plan.task_kind, plan.capability, plan.model_id,
                 plan.predicted_confidence, plan.status, plan.created_at,
                 json.dumps(plan.metadata)))
        return plan

    def plan(self, plan_id: str) -> ThinkingPlan | None:
        with self._lock:
            rows = self.db.query(
                "SELECT * FROM cog_plans WHERE id = ?", (plan_id,))
        return self._plan_from_row(rows[0]) if rows else None

    # ── act ──────────────────────────────────────────────────────────
    def act(
        self,
        plan_id: str,
        step_index: int,
        action_class: str,
        success: bool,
        **kwargs: Any,
    ) -> ActRecord:
        """Execute (record) one step of a stored plan (see :func:`record_act`)."""
        with self._lock:
            plan = self.plan(plan_id)
            if plan is None:
                raise ValueError(f"unknown plan {plan_id!r}")
            if plan.status in ("done", "failed"):
                raise ValueError(
                    f"plan {plan_id!r} is {plan.status}; a finished"
                    " plan cannot silently resurrect to running —"
                    " start a new plan for new work")
            rec = record_act(plan, step_index, action_class, success, **kwargs)
            self.db.execute(
                "INSERT INTO cog_acts "
                "(id, plan_id, step_index, step, action_class, success, "
                "outcome, error, latency_s, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rec.id, rec.plan_id, rec.step_index, rec.step,
                 rec.action_class, 1 if rec.success else 0, rec.outcome,
                 rec.error, rec.latency_s, rec.created_at))
            self._set_plan_status(plan_id, "running")
            return rec

    def acts(self, plan_id: str) -> list[ActRecord]:
        with self._lock:
            rows = self.db.query(
                "SELECT * FROM cog_acts WHERE plan_id = ? "
                "ORDER BY step_index, created_at, id",
                (plan_id,))
        return [self._act_from_row(r) for r in rows]

    # ── reflect ──────────────────────────────────────────────────────
    def reflect(self, plan_id: str) -> ReflectResult:
        """Reflect on a stored plan's acts (see :func:`reflect_on`)."""
        plan = self.plan(plan_id)
        if plan is None:
            raise ValueError(f"unknown plan {plan_id!r}")
        return reflect_on(plan, self.acts(plan_id))

    # ── remember ─────────────────────────────────────────────────────
    def remember(self, plan_id: str) -> dict[str, Any]:
        """Write a plan's acts to the trajectory store + reflect.

        Every act becomes one trajectory row (``task_kind`` /
        ``capability`` / ``model_id`` from the plan; ``success`` /
        ``error`` from the act), so the broker's success rates and the
        failure KB learn from this thought cycle.  Returns
        ``{"plan_id", "trajectories_written", "already_remembered",
        "reflection"}`` and marks the plan ``done`` (``failed`` when
        every act failed and at least one act exists; a plan with no
        acts stays ``planned`` — nothing happened, so nothing is
        graded done).

        Idempotent: each act is marked ``remembered_at`` as it is
        written, so a retry/second call writes only acts not yet
        remembered — never double-counts an outcome in the learning
        store.  A crash mid-loop leaves the unwritten tail for the
        next call, which is exactly the recovery path.
        """
        plan = self.plan(plan_id)
        if plan is None:
            raise ValueError(f"unknown plan {plan_id!r}")
        acts = self.acts(plan_id)
        reflection = reflect_on(plan, acts)
        with self._lock:
            pending = {str(r["id"]) for r in self.db.query(
                "SELECT id FROM cog_acts WHERE plan_id = ?"
                " AND COALESCE(remembered_at, 0) = 0", (plan_id,))}
        written = 0
        for act in acts:
            if act.id not in pending:
                continue
            self.trajectory_store.record(
                task_kind=plan.task_kind,
                capability=plan.capability,
                model_id=plan.model_id,
                success=act.success,
                error=act.error,
                latency_s=act.latency_s,
            )
            with self._lock:
                self.db.execute(
                    "UPDATE cog_acts SET remembered_at = ? WHERE id = ?",
                    (time.time(), act.id))
            written += 1
        if acts:
            with self._lock:
                if all(not a.success for a in acts):
                    self._set_plan_status(plan_id, "failed")
                else:
                    self._set_plan_status(plan_id, "done")
        return {
            "plan_id": plan_id,
            "trajectories_written": written,
            "already_remembered": len(acts) - written,
            "reflection": reflection,
        }

    def summary(self, plan_id: str) -> str:
        """One-paragraph owner-readable summary of a thought cycle."""
        plan = self.plan(plan_id)
        if plan is None:
            return f"Unknown plan {plan_id!r}."
        acts = self.acts(plan_id)
        reflection = reflect_on(plan, acts)
        lines = [
            f"🧠 Plan {plan.goal!r} — {plan.status}"
            f" ({reflection.total} step(s),"
            f" {reflection.success_rate:.0%} succeeded)",
        ]
        if reflection.worked:
            lines.append("Worked: " + "; ".join(reflection.worked))
        if reflection.failed:
            lines.append("Failed: " + "; ".join(reflection.failed))
        for lesson in reflection.lessons:
            lines.append(f"• {lesson}")
        return "\n".join(lines)
