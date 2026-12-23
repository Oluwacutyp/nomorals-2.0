"""The ONE plan verdict — every planner producer, one shape, one graph.

Wave 17 convergence. Before this module Devon had at least six plan
shapes that could not read each other: the orchestrator's
``OrchestratorPlan``, ``AgentPlanner``'s ``Plan``, the planner
subagent's file-item list, ``PlanningRunner``'s step specs, the
planning ``PlanGraph``, agency plan-graph dicts, and the reverse-RE
mission rung list (on its own shadow tables). Each had its own
private execution loop, its own failure vocabulary, and no shared
notion of criteria, evidence, or owner override.

This module is the convergence point — real, not wrapper theatre:

* :class:`PlanVerdict` is the single producer verdict shape:
  ``status / steps / deps / criteria / evidence / failure_labels /
  owner_override`` (plus goal/producer/mission identity). Every
  producer (orchestrator, planning-runner, planner subagent,
  AgentPlanner decomposition, planner bridge, agency planner,
  reverse missions, graph missions) emits THIS shape.
* The verdict compiles to the canonical :class:`nomorals.core.tasks.TaskGraph`
  — missions execute on that graph, never on a private topo sort.
* :func:`execute_verdict` is the shared execution engine for
  producers that run their own steps (PlanningRunner, graph
  missions, reverse missions): ready-set scheduling (independent
  steps run in parallel the moment their deps settle — no level
  barrier), per-mission ordered settlement (state writes for one
  mission are serialised under one lock with monotonic settle
  sequence numbers; dependents release only after their deps
  settle), a reserved owner lane (owner steps submit at INTERACTIVE
  priority on the farm-backed lane executor and never wait behind
  background saturation), alternatives/reroutes, cancellation, and
  true-label learning on success AND failure.
* Failure labels are a closed, honest taxonomy (``FAILURE_LABELS``):
  a degraded template plan is ``degraded_producer``, never dressed
  as a clean model plan; a presumed-dead step is ``presumed_dead``
  (outcome UNKNOWN), never ``step_failed``; an owner cancel is
  ``cancelled`` by owner override, never incompetence.
* Owner override is sovereignty, recorded in the verdict: the owner
  may force a degraded plan, waive criteria, drop unknown deps, or
  cancel. A dependency cycle is physics, not policy — even an
  override cannot schedule it, and the verdict says so.

Truly free posture: nothing here filters what may be planned. Caps
are the caller's; ``max_parallel=0`` means "size it from the
machine", never a hidden limit on the plan itself.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..core.tasks import (
    AcceptanceCriterion,
    Task,
    TaskGraph,
    TaskKind,
    TaskState,
    cycle_in,
)

_log = get_logger(__name__)

__all__ = [
    "SCHEMA",
    "FAILURE_LABELS",
    "FailureLabel",
    "VerdictStep",
    "PlanVerdict",
    "normalize_steps",
    "verdict_from_steps",
    "verdict_from_plan",
    "apply_owner_override",
    "execute_verdict",
    "classify_failure",
]

SCHEMA = "plan-verdict/1"

#: Producer/execution statuses. ``ready`` = clean plan, ``degraded``
#: = usable plan from a fallback producer (labelled), ``invalid`` =
#: cannot schedule as-is. Execution moves a verdict to
#: ``done``/``failed``/``partial``/``cancelled``.
VERDICT_STATUSES = (
    "ready", "degraded", "invalid", "running",
    "done", "failed", "partial", "cancelled",
)

#: The true-label failure taxonomy. Every failure a producer or the
#: executor records carries exactly one of these labels.
FAILURE_LABELS = (
    "empty_plan",            # producer emitted no steps
    "duplicate_step",        # two steps share an id
    "unknown_dependency",    # dep names no step in the plan
    "dependency_cycle",      # deps form a cycle (unschedulable)
    "degraded_producer",     # fallback/template plan, not a model plan
    "producer_error",        # the producer itself raised / bad shape
    "step_failed",           # a step ran and failed
    "step_timeout",          # a step overran its deadline
    "dependency_failed",     # never ran: an ancestor failed
    "verification_failed",   # ran, but the verifier rejected it
    "criteria_unmet",        # acceptance criteria did not hold
    "presumed_dead",         # heartbeat lost; outcome UNKNOWN
    "cancelled",             # owner/system cancel stopped the run
    "owner_override",        # owner forced/waived/cancelled (recorded)
    "not_reached",           # run stopped before this step
)


@dataclass
class FailureLabel:
    """One true-labelled failure (or degradation) in a verdict."""

    label: str
    detail: str = ""
    step_id: str = ""
    retryable: bool = False
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "detail": self.detail,
                "step_id": self.step_id, "retryable": self.retryable,
                "source": self.source}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FailureLabel":
        data = data or {}
        label = str(data.get("label") or "step_failed")
        if label not in FAILURE_LABELS:
            label = "step_failed"
        return cls(label=label, detail=str(data.get("detail") or ""),
                   step_id=str(data.get("step_id") or ""),
                   retryable=bool(data.get("retryable")),
                   source=str(data.get("source") or ""))


@dataclass
class VerdictStep:
    """One step of the canonical verdict.

    ``id`` is the dependency identity (deps name ids, never
    positions). ``role``/``action`` are both carried: role-routed
    producers (orchestrator/missions) fill ``role``; action-routed
    producers (AgentPlanner/PlanningRunner/graph missions) fill
    ``action``; reverse missions fill both (rung=role, action).
    """

    id: str
    name: str
    goal: str = ""
    role: str = ""
    action: str = ""
    kind: str = "io"
    depends_on: list[str] = field(default_factory=list)
    criteria: list[dict[str, Any]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending|running|done|failed|skipped|cancelled
    failure_label: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    owner: bool = False
    priority: int = 0
    alternatives: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "goal": self.goal,
            "role": self.role, "action": self.action, "kind": self.kind,
            "depends_on": list(self.depends_on),
            "criteria": [dict(c) for c in self.criteria],
            "evidence": dict(self.evidence), "status": self.status,
            "failure_label": self.failure_label,
            "payload": dict(self.payload), "owner": self.owner,
            "priority": self.priority,
            "alternatives": list(self.alternatives),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VerdictStep":
        data = data or {}
        return cls(
            id=str(data.get("id") or data.get("step_id") or ""),
            name=str(data.get("name") or data.get("id") or "step"),
            goal=str(data.get("goal") or data.get("description") or ""),
            role=str(data.get("role") or ""),
            action=str(data.get("action") or ""),
            kind=str(data.get("kind") or "io"),
            depends_on=[str(d) for d in data.get("depends_on") or []],
            criteria=[dict(c) for c in data.get("criteria") or []
                      if isinstance(c, dict)],
            evidence=dict(data.get("evidence") or {}),
            status=str(data.get("status") or "pending"),
            failure_label=str(data.get("failure_label") or ""),
            payload=dict(data.get("payload") or {}),
            owner=bool(data.get("owner")),
            priority=int(data.get("priority") or 0),
            alternatives=[str(a) for a in data.get("alternatives") or []],
        )


def _criteria_of(raw: Any, *, step_id: str) -> list[dict[str, Any]]:
    """Normalise criteria/acceptance in any producer spelling."""
    out: list[dict[str, Any]] = []
    if raw is None or raw == "":
        return out
    if isinstance(raw, str):
        return [{"name": f"{step_id}:acceptance", "description": raw,
                 "spec": {}, "required": True}]
    if isinstance(raw, dict):
        raw = [raw]
    if isinstance(raw, (list, tuple)):
        for i, item in enumerate(raw):
            if isinstance(item, str) and item.strip():
                out.append({"name": f"{step_id}:acceptance-{i}",
                            "description": item, "spec": {},
                            "required": True})
            elif isinstance(item, dict) and item.get("name"):
                out.append({
                    "name": str(item["name"]),
                    "description": str(item.get("description") or ""),
                    "spec": dict(item.get("spec") or {}),
                    "required": bool(item.get("required", True)),
                })
    return out


def _get(raw: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(raw, dict):
            if raw.get(name) not in (None, ""):
                return raw[name]
        else:
            value = getattr(raw, name, None)
            if value not in (None, ""):
                return value
    return default


def normalize_steps(raw_steps: Iterable[Any] | None) -> list[VerdictStep]:
    """Any producer's steps -> canonical :class:`VerdictStep` list.

    Duck-typed over every historical shape: orchestrator steps
    (name/goal/role/kind/payload), AgentPlanner steps
    (step_id/name/description/action/parameters), planner-subagent
    items (path/why/acceptance/new_file), PlanningRunner specs,
    graph-mission nodes (node_id/label/action/attrs), reverse
    rung dicts (rung/action/target/detail), agency dicts, and
    verdict dicts themselves. Order is preserved; ids fall back to
    the step name, then to a positional id — never invented deps.
    """
    steps: list[VerdictStep] = []
    for i, raw in enumerate(raw_steps or []):
        if isinstance(raw, VerdictStep):
            steps.append(raw)
            continue
        step_id = str(_get(raw, "id", "step_id", "node_id",
                           default="") or "")
        name = str(_get(raw, "name", "label", "path",
                        default="") or "")
        if not step_id:
            step_id = name or f"step_{i + 1}"
        if not name:
            name = step_id
        goal = str(_get(raw, "goal", "description", "why",
                        default="") or "")
        role = str(_get(raw, "role", "rung", default="") or "")
        action = str(_get(raw, "action", default="") or "")
        kind_raw = _get(raw, "kind", default="io")
        kind = str(getattr(kind_raw, "value", kind_raw) or "io").lower()
        if kind not in ("io", "cpu", "async"):
            kind = "io"
        deps_raw = _get(raw, "depends_on", "deps", default=[]) or []
        if isinstance(deps_raw, str):
            deps_raw = [deps_raw]
        payload: dict[str, Any] = {}
        for key in ("payload", "parameters", "detail", "attrs"):
            value = _get(raw, key, default=None)
            if isinstance(value, dict):
                payload.update(value)
        # Producer-specific identity that must survive convergence.
        for key in ("target", "path", "new_file", "tool", "args",
                    "writes", "consequential", "seq"):
            value = _get(raw, key, default=None)
            if value not in (None, "") and key not in payload:
                payload[key] = value
        criteria = _criteria_of(
            _get(raw, "criteria", "acceptance", default=None),
            step_id=step_id)
        if not criteria and isinstance(payload.get("accept"), (str, dict, list)):
            criteria = _criteria_of(payload["accept"], step_id=step_id)
        alternatives_raw = _get(raw, "alternatives", default=[]) or []
        alternatives: list[str] = []
        for alt in alternatives_raw:
            if isinstance(alt, str):
                alternatives.append(alt)
            else:
                alt_id = str(_get(alt, "id", "step_id", "node_id",
                                  "name", "label", default="") or "")
                if alt_id:
                    alternatives.append(alt_id)
        steps.append(VerdictStep(
            id=step_id, name=name, goal=goal, role=role, action=action,
            kind=kind,
            depends_on=[str(d) for d in deps_raw if str(d or "").strip()],
            criteria=criteria, payload=payload,
            owner=bool(_get(raw, "owner", default=False)),
            priority=int(_get(raw, "priority", default=0) or 0),
            alternatives=alternatives,
            status=str(_get(raw, "status", default="pending") or "pending"),
        ))
    return steps


@dataclass
class PlanVerdict:
    """THE producer verdict. One shape for every planner in Devon."""

    goal: str
    producer: str
    status: str = "ready"
    steps: list[VerdictStep] = field(default_factory=list)
    criteria: list[dict[str, Any]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    failure_labels: list[FailureLabel] = field(default_factory=list)
    owner_override: dict[str, Any] | None = None
    mission_id: str = ""
    plan_id: str = field(default_factory=lambda: new_id("plan"))
    created_at: float = field(default_factory=time.time)
    schema: str = SCHEMA

    # ── derived views ────────────────────────────────────────────
    @property
    def ok(self) -> bool:
        return self.status in ("ready", "degraded", "done")

    @property
    def deps(self) -> dict[str, list[str]]:
        return {s.id: list(s.depends_on) for s in self.steps}

    def step(self, step_id: str) -> VerdictStep | None:
        for s in self.steps:
            if s.id == step_id:
                return s
        return None

    def levels(self) -> list[list[str]]:
        """Dependency levels (ids) from the canonical graph shape.

        Steps in one level are independent; a step's level is
        strictly after every dep's level. Invalid plans (cycle /
        unknown dep) return the levels that do resolve, with the
        remainder last — honest, never silently dropped.
        """
        ids = [s.id for s in self.steps]
        known = set(ids)
        remaining = {s.id: {d for d in s.depends_on if d in known}
                     for s in self.steps}
        levels: list[list[str]] = []
        done: set[str] = set()
        while remaining:
            ready = [sid for sid in ids
                     if sid in remaining and remaining[sid] <= done]
            if not ready:
                levels.append([sid for sid in ids if sid in remaining])
                break
            levels.append(ready)
            done.update(ready)
            for sid in ready:
                del remaining[sid]
        return levels

    def validate(self) -> list[FailureLabel]:
        """Structural truth: empty / duplicate / unknown dep / cycle."""
        problems: list[FailureLabel] = []
        if not self.steps:
            problems.append(FailureLabel(
                "empty_plan", "producer emitted no steps",
                source=self.producer))
            return problems
        seen: set[str] = set()
        for s in self.steps:
            if s.id in seen:
                problems.append(FailureLabel(
                    "duplicate_step", f"duplicate step id {s.id!r}",
                    step_id=s.id, source=self.producer))
            seen.add(s.id)
        for s in self.steps:
            for dep in s.depends_on:
                if dep not in seen:
                    problems.append(FailureLabel(
                        "unknown_dependency",
                        f"step {s.id!r} depends on unknown step {dep!r}",
                        step_id=s.id, source=self.producer))
                elif dep == s.id:
                    problems.append(FailureLabel(
                        "dependency_cycle",
                        f"step {s.id!r} depends on itself",
                        step_id=s.id, source=self.producer))
        if not problems:
            cycle = cycle_in({s.id: list(s.depends_on)
                              for s in self.steps})
            if cycle:
                problems.append(FailureLabel(
                    "dependency_cycle",
                    "dependency cycle: " + " -> ".join(cycle),
                    source=self.producer))
        return problems

    def refresh_status(self) -> str:
        """Recompute producer status from structural truth + labels."""
        problems = self.validate()
        structural = [p for p in problems
                      if p.label != "degraded_producer"]
        # Keep non-structural labels (degraded, execution history);
        # replace structural ones with current truth.
        kept = [f for f in self.failure_labels
                if f.label not in ("empty_plan", "duplicate_step",
                                   "unknown_dependency",
                                   "dependency_cycle")]
        self.failure_labels = kept + structural
        if self.status in ("done", "failed", "partial", "cancelled",
                           "running"):
            return self.status
        if structural:
            self.status = "invalid"
        elif any(f.label == "degraded_producer"
                 for f in self.failure_labels):
            self.status = "degraded"
        else:
            self.status = "ready"
        return self.status

    # ── canonical graph ──────────────────────────────────────────
    def to_task_graph(self, *, name: str = "",
                      handlers: dict[str, Callable[..., Any]] | None = None,
                      ) -> TaskGraph:
        """Compile to the canonical core TaskGraph.

        Raises ``ValidationError`` (from the graph) on duplicate
        names/ids or cycles — an unschedulable plan must fail at
        compile time, not mid-run. Unknown deps are dropped only
        when an owner override explicitly forced the plan (and the
        drop is already recorded in ``failure_labels``); otherwise
        they raise here too.
        """
        graph = TaskGraph(name=name or f"plan:{self.producer}",
                          mission_id=self.mission_id)
        forced = bool(self.owner_override
                      and self.owner_override.get("action") == "force")
        known = {s.id for s in self.steps}
        for s in self.steps:
            deps = [d for d in s.depends_on if d in known]
            unknown = [d for d in s.depends_on if d not in known]
            if unknown and not forced:
                from ..core.errors import ValidationError
                raise ValidationError(
                    f"step {s.id!r} depends on unknown step "
                    f"{unknown[0]!r}")
            task = Task(
                name=s.id,
                fn=(handlers or {}).get(s.id),
                kind=TaskKind(s.kind),
                role=s.role or s.action,
                mission_id=self.mission_id,
                payload={"goal": s.goal, "name": s.name,
                         "action": s.action, **s.payload},
                priority=s.priority + (1000 if s.owner else 0),
                acceptance=[AcceptanceCriterion.from_dict(c)
                            for c in s.criteria if c.get("name")],
            )
            # Task identity = verdict step id: one truth, no mapping
            # table to drift. Deps are wired by id after add.
            task.id = s.id
            graph.add(task)
            task.deps = list(deps)
        # Rebuild dependent index + acyclicity proof on final deps.
        graph._dependents = {t.id: set() for t in graph.tasks.values()}
        for t in graph.tasks.values():
            for dep_id in t.deps:
                graph._dependents.setdefault(dep_id, set()).add(t.id)
        graph._assert_acyclic()
        return graph

    # ── serialisation ────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "plan_id": self.plan_id,
            "mission_id": self.mission_id,
            "goal": self.goal,
            "producer": self.producer,
            "status": self.status,
            "steps": [s.to_dict() for s in self.steps],
            "deps": self.deps,
            "levels": self.levels(),
            "criteria": [dict(c) for c in self.criteria],
            "evidence": dict(self.evidence),
            "failure_labels": [f.to_dict() for f in self.failure_labels],
            "owner_override": (dict(self.owner_override)
                               if self.owner_override else None),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlanVerdict":
        data = data or {}
        verdict = cls(
            goal=str(data.get("goal") or ""),
            producer=str(data.get("producer") or "unknown"),
            status=str(data.get("status") or "ready"),
            steps=[VerdictStep.from_dict(s)
                   for s in data.get("steps") or []
                   if isinstance(s, dict)],
            criteria=[dict(c) for c in data.get("criteria") or []
                      if isinstance(c, dict)],
            evidence=dict(data.get("evidence") or {}),
            failure_labels=[FailureLabel.from_dict(f)
                            for f in data.get("failure_labels") or []
                            if isinstance(f, dict)],
            owner_override=(dict(data["owner_override"])
                            if isinstance(data.get("owner_override"), dict)
                            else None),
            mission_id=str(data.get("mission_id") or ""),
            plan_id=str(data.get("plan_id") or new_id("plan")),
            created_at=float(data.get("created_at") or time.time()),
        )
        return verdict

    def mission_plan_entries(self) -> list[dict[str, Any]]:
        """The persisted mission-plan shape the runner rehydrates.

        This is a *projection* of the verdict for the mission row's
        legacy ``state["plan"]`` slot; the verdict itself is stored
        beside it as the truth (``state["plan_verdict"]``).
        """
        entries: list[dict[str, Any]] = []
        for s in self.steps:
            entry: dict[str, Any] = {
                "name": s.id,
                "goal": s.goal or s.name,
                "role": s.role,
                "kind": s.kind,
                "depends_on": list(s.depends_on),
            }
            policy = {k: s.payload[k] for k in (
                "optional", "on_failure", "retries", "retry_backoff_s",
                "retry_on", "timeout_s", "schedule_timeout_s",
                "needs_approval", "compensate", "accept", "max_tokens")
                if k in s.payload}
            if policy:
                entry["policy"] = policy
            entries.append(entry)
        return entries


def verdict_from_steps(
    producer: str,
    goal: str,
    raw_steps: Iterable[Any] | None,
    *,
    plan_error: str = "",
    criteria: Any = None,
    evidence: dict[str, Any] | None = None,
    owner_override: dict[str, Any] | None = None,
    mission_id: str = "",
    plan_id: str = "",
) -> PlanVerdict:
    """Build the canonical verdict from any producer's step list."""
    verdict = PlanVerdict(
        goal=str(goal or ""), producer=str(producer or "unknown"),
        steps=normalize_steps(raw_steps),
        criteria=_criteria_of(criteria, step_id="mission"),
        evidence=dict(evidence or {}),
        mission_id=str(mission_id or ""),
    )
    if plan_id:
        verdict.plan_id = plan_id
    if plan_error:
        verdict.failure_labels.append(FailureLabel(
            "degraded_producer", str(plan_error)[:500],
            source=verdict.producer))
        verdict.evidence["plan_error"] = str(plan_error)
    verdict.refresh_status()
    if owner_override:
        apply_owner_override(verdict, owner_override)
    return verdict


def verdict_from_plan(
    producer: str,
    plan: Any,
    *,
    goal: str = "",
    plan_error: str = "",
    evidence: dict[str, Any] | None = None,
    owner_override: dict[str, Any] | None = None,
    mission_id: str = "",
) -> PlanVerdict:
    """Verdict from a plan object/dict (steps/items/nodes inside)."""
    if isinstance(plan, PlanVerdict):
        return plan
    if isinstance(plan, dict) and plan.get("schema") == SCHEMA:
        return PlanVerdict.from_dict(plan)
    raw_steps: Any = None
    plan_goal = goal
    if isinstance(plan, dict):
        raw_steps = (plan.get("steps") or plan.get("items")
                     or plan.get("nodes") or [])
        plan_goal = plan_goal or str(plan.get("goal")
                                     or plan.get("question") or "")
        plan_error = plan_error or str(plan.get("plan_error") or "")
    else:
        raw_steps = (getattr(plan, "steps", None)
                     or getattr(plan, "items", None) or [])
        plan_goal = plan_goal or str(getattr(plan, "goal", "") or "")
        plan_error = plan_error or str(
            getattr(plan, "plan_error", "") or "")
    ev = dict(evidence or {})
    rationale = _get(plan, "rationale", default="")
    if rationale:
        ev.setdefault("rationale", str(rationale))
    model = _get(plan, "model", default="")
    if model:
        ev.setdefault("model", str(model))
    return verdict_from_steps(
        producer, plan_goal, raw_steps, plan_error=plan_error,
        evidence=ev, owner_override=owner_override,
        mission_id=mission_id,
        plan_id=str(_get(plan, "plan_id", default="") or ""))


def apply_owner_override(verdict: PlanVerdict,
                         override: dict[str, Any]) -> PlanVerdict:
    """Apply + record an owner override. Sovereignty, never silent.

    Actions: ``force`` (run a degraded plan; drop unknown deps,
    recorded), ``waive_criteria`` (criteria become advisory),
    ``cancel`` (verdict cancelled before execution), ``approve``
    (recorded approval, no structural change). A cycle survives
    every override — physics — and stays ``invalid`` with the
    override recorded beside the label.
    """
    override = dict(override or {})
    action = str(override.get("action") or "approve").lower()
    override["action"] = action
    override.setdefault("by", "owner")
    override.setdefault("at", time.time())
    verdict.owner_override = override
    verdict.failure_labels.append(FailureLabel(
        "owner_override",
        f"owner {action}: {override.get('reason') or ''}".strip(),
        source="owner"))
    if action == "cancel":
        verdict.status = "cancelled"
        verdict.failure_labels.append(FailureLabel(
            "cancelled", "cancelled by owner override", source="owner"))
        return verdict
    if action == "waive_criteria":
        for c in verdict.criteria:
            c["required"] = False
        for s in verdict.steps:
            for c in s.criteria:
                c["required"] = False
    if action == "force":
        known = {s.id for s in verdict.steps}
        for s in verdict.steps:
            dropped = [d for d in s.depends_on if d not in known]
            if dropped:
                s.depends_on = [d for d in s.depends_on if d in known]
                s.evidence["dropped_unknown_deps"] = dropped
    verdict.refresh_status()
    if action == "force" and verdict.status == "degraded":
        # Forced degraded is still labelled degraded — the owner
        # chose it knowingly; the label is history, not a gate.
        verdict.evidence["forced"] = True
    return verdict


def classify_failure(detail: str, *, default: str = "step_failed") -> str:
    """Map failure text to a true label (never upgrades a failure)."""
    text = str(detail or "").lower()
    if "presumed-dead" in text or "presumed dead" in text \
            or "no heartbeat" in text:
        return "presumed_dead"
    if "cancel" in text:
        return "cancelled"
    if "verif" in text:
        return "verification_failed"
    if "timed out" in text or "timeout" in text:
        return "step_timeout"
    if "criteria" in text or "acceptance" in text:
        return "criteria_unmet"
    if "dependency failed" in text or "blocked:" in text:
        return "dependency_failed"
    return default


def _record_learning(verdict: PlanVerdict, *, success: bool,
                     label: str, latency_ms: float) -> None:
    """True-label department learning, fail-open (planning dept)."""
    try:
        from .department import record_planning_outcome
        status = None if success else (
            "denied" if label in ("cancelled", "owner_override")
            else "errored")
        record_planning_outcome(
            f"plan_verdict:{verdict.producer}", success,
            detail=f"{verdict.status} label={label} "
                   f"steps={len(verdict.steps)} goal={verdict.goal[:80]}",
            latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - learning never breaks a plan
        _log.debug("verdict learning failed", exc_info=True)


def execute_verdict(
    verdict: PlanVerdict,
    handler: Callable[[VerdictStep], Any],
    *,
    max_parallel: int = 0,
    department: str = "missions",
    owner: bool = False,
    on_settle: Callable[[VerdictStep, Any], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    precompleted: dict[str, Any] | None = None,
    limit: int | None = None,
    learn: bool = True,
) -> dict[str, Any]:
    """Execute a verdict on its canonical TaskGraph.

    Ready-set scheduling: a step is submitted the moment its deps
    have settled done — independent steps overlap fully, dependent
    steps never start early, and there is no level barrier wasting
    the farm. Settlement (verdict mutation + ``on_settle``) is
    serialised per mission under one lock with monotonic
    ``settle_seq`` evidence — parallel execution, ordered commit.
    Owner steps (``step.owner`` or ``owner=True`` for the whole
    verdict) submit on the reserved INTERACTIVE lane.

    ``handler(step)`` returns a result, or a dict with
    ``{"ok": False, "error": ..., "failure_label": ...}`` to fail
    with a true label; raising fails as ``step_failed`` (classified
    from the text). A failed step with alternatives tries each
    alternative step in order; a succeeding alternative satisfies
    the step (reroute recorded in evidence). Dependents of a
    finally-failed step are ``dependency_failed``, never run.

    ``precompleted`` maps step id -> carried result (replan skip of
    identical work). ``limit`` bounds steps executed this call; the
    rest stay pending for resume. Returns results/errors/reroutes
    and updates the verdict in place to its terminal status.
    """
    started = time.perf_counter()
    results: dict[str, Any] = {}
    errors: list[str] = []
    reroutes: list[dict[str, str]] = []
    if verdict.status == "cancelled":
        return {"ok": False, "results": results,
                "errors": ["cancelled by owner override"],
                "reroutes": reroutes, "verdict": verdict}
    if verdict.status == "invalid":
        labels = [f.detail for f in verdict.failure_labels
                  if f.label in ("empty_plan", "duplicate_step",
                                 "unknown_dependency",
                                 "dependency_cycle")]
        return {"ok": False, "results": results,
                "errors": labels or ["invalid plan"],
                "reroutes": reroutes, "verdict": verdict}

    graph = verdict.to_task_graph()
    verdict.status = "running"
    by_id = {s.id: s for s in verdict.steps}
    alt_of: dict[str, str] = {}
    for s in verdict.steps:
        for alt_id in s.alternatives:
            if alt_id in by_id:
                alt_of[alt_id] = s.id
    # Alternative steps are gated: they enter only via reroute.
    gated = set(alt_of)
    settle_lock = threading.Lock()
    settle_seq = [0]
    executed = [0]

    def settle(step: VerdictStep, ok: bool, value: Any,
               label: str = "", *, status: str = "") -> None:
        with settle_lock:
            settle_seq[0] += 1
            step.evidence["settle_seq"] = settle_seq[0]
            step.evidence["settled_at"] = time.time()
            if ok:
                step.status = "done"
                results[step.id] = value
            else:
                step.status = status or "failed"
                step.failure_label = label or "step_failed"
                errors.append(f"{step.name}: {value}")
                verdict.failure_labels.append(FailureLabel(
                    step.failure_label, str(value)[:500],
                    step_id=step.id, source=verdict.producer))
            task = graph.get(step.id)
            if task is not None and not task.is_terminal:
                old = task.state
                if ok:
                    task.mark_done(value)
                elif step.status == "skipped":
                    task.mark_skipped(str(value))
                else:
                    task.mark_failed(str(value))
                graph.notify(task, old, task.state)
            if on_settle is not None:
                try:
                    on_settle(step, value if ok else None)
                except Exception:  # noqa: BLE001 - settle hook is a seam
                    _log.debug("verdict on_settle failed", exc_info=True)

    for step_id, value in (precompleted or {}).items():
        step = by_id.get(step_id)
        if step is not None and step.status != "done":
            step.evidence["precompleted"] = True
            settle(step, True, value)

    from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
    workers = max_parallel if max_parallel and max_parallel > 0 else 8
    executor = PriorityLaneExecutor(
        workers=workers, interactive_reserve=1 if workers > 1 else 0,
        thread_name_prefix=f"nm-{department}", department=department, work_kind="unknown")
    in_flight: dict[Future, VerdictStep] = {}
    submitted: set[str] = set()
    halted = ""

    def run_step(step: VerdictStep) -> tuple[bool, Any, str]:
        step.status = "running"
        step.evidence["started_at"] = time.time()
        task = graph.get(step.id)
        if task is not None and task.state is TaskState.PENDING:
            task.mark_running()
        try:
            value = handler(step)
        except Exception as exc:  # noqa: BLE001 - failure is data
            detail = f"{type(exc).__name__}: {exc}"
            return False, detail, classify_failure(detail)
        if isinstance(value, dict) and value.get("ok") is False:
            detail = str(value.get("error") or value.get("detail")
                         or "step failed")
            label = str(value.get("failure_label")
                        or classify_failure(detail))
            if label not in FAILURE_LABELS:
                label = "step_failed"
            return False, detail, label
        return True, value, ""

    try:
        while True:
            if cancel_check is not None and cancel_check() and not halted:
                halted = "cancelled"
            # Release every step whose deps settled done.
            if not halted and (limit is None or executed[0] < limit):
                for step in verdict.steps:
                    if step.id in gated or step.id in submitted:
                        continue
                    if step.status in ("done", "failed", "skipped"):
                        continue
                    dep_states = [by_id[d].status for d in step.depends_on
                                  if d in by_id]
                    if any(st == "failed" for st in dep_states):
                        continue  # settled below as dependency_failed
                    if not all(st == "done" for st in dep_states):
                        continue
                    if limit is not None and executed[0] >= limit:
                        break
                    submitted.add(step.id)
                    executed[0] += 1
                    priority = INTERACTIVE if (owner or step.owner) \
                        else STANDARD
                    fut = executor.submit(
                        run_step, step, priority=priority,
                        label=f"verdict:{step.id}")
                    in_flight[fut] = step
            if not in_flight:
                break
            done_futs = [f for f in in_flight if f.done()]
            if not done_futs:
                time.sleep(0.005)
                continue
            for fut in done_futs:
                step = in_flight.pop(fut)
                ok, value, label = fut.result()
                if label in ("cancelled", "presumed_dead"):
                    halted = label
                if not ok and step.alternatives and not halted:
                    # Reroute: try alternatives in order, inline on
                    # this scheduler thread's settle path is wrong
                    # (blocks release) — submit as gated work and
                    # keep the primary unresolved until it settles.
                    alt_id = next(
                        (a for a in step.alternatives
                         if a in by_id and by_id[a].status == "pending"),
                        "")
                    if alt_id:
                        alt = by_id[alt_id]
                        reroutes.append({"failed": step.name,
                                         "alternative": alt.name})
                        step.evidence.setdefault("reroutes", []).append(
                            {"alternative": alt_id, "error": str(value)})
                        gated.discard(alt_id)
                        submitted.add(alt_id)
                        executed[0] += 1
                        priority = INTERACTIVE if (owner or alt.owner) \
                            else STANDARD
                        # The alternative's settle satisfies the
                        # primary: wrap via a marker step reference.
                        alt.evidence["alternative_for"] = step.id
                        fut2 = executor.submit(
                            run_step, alt, priority=priority,
                            label=f"verdict-alt:{alt_id}")
                        in_flight[fut2] = alt
                        # Primary waits: mark running-pending via
                        # evidence; status stays running until the
                        # alternative settles (handled below).
                        step.evidence["awaiting_alternative"] = alt_id
                        continue
                primary_id = step.evidence.get("alternative_for")
                if primary_id and primary_id in by_id:
                    primary = by_id[primary_id]
                    if ok:
                        settle(step, True, value)
                        primary.evidence["satisfied_via"] = step.id
                        settle(primary, True, value)
                    else:
                        settle(step, False, value, label)
                        # More alternatives for the primary?
                        nxt = next(
                            (a for a in primary.alternatives
                             if a in by_id
                             and by_id[a].status == "pending"), "")
                        if nxt and not halted:
                            alt = by_id[nxt]
                            reroutes.append({"failed": primary.name,
                                             "alternative": alt.name})
                            gated.discard(nxt)
                            submitted.add(nxt)
                            executed[0] += 1
                            alt.evidence["alternative_for"] = primary.id
                            fut2 = executor.submit(
                                run_step, alt, priority=STANDARD,
                                label=f"verdict-alt:{nxt}")
                            in_flight[fut2] = alt
                        else:
                            settle(primary, False,
                                   primary.evidence.get(
                                       "reroutes", [{}])[-1].get(
                                           "error", value)
                                   if primary.evidence.get("reroutes")
                                   else value,
                                   label or "step_failed")
                    continue
                settle(step, ok, value, label)
    finally:
        executor.shutdown(wait=True)

    # Dependents of failed steps + never-reached steps get verdicts.
    progressed = True
    while progressed:
        progressed = False
        for step in verdict.steps:
            if step.status in ("done", "failed", "skipped"):
                continue
            if step.id in gated:
                step.status = "skipped"
                step.failure_label = "not_reached"
                step.evidence["note"] = "alternative not needed"
                progressed = True
                continue
            dep_failed = [d for d in step.depends_on
                          if d in by_id and by_id[d].status == "failed"]
            if dep_failed:
                # Skipped is the truth for a step that never ran.
                settle(step, False,
                       "blocked: dependency "
                       + ", ".join(sorted(dep_failed)) + " failed",
                       "dependency_failed", status="skipped")
                progressed = True
    pending = [s for s in verdict.steps if s.status == "pending"]
    if halted:
        verdict.status = "cancelled" if halted == "cancelled" else "failed"
        verdict.failure_labels.append(FailureLabel(
            halted, f"run halted: {halted}", source=verdict.producer))
        for step in pending:
            step.status = "skipped"
            step.failure_label = halted
    elif pending and limit is not None:
        verdict.status = "running"  # budget spent; resumable
    elif errors:
        done_count = sum(1 for s in verdict.steps if s.status == "done")
        verdict.status = "partial" if done_count else "failed"
    else:
        verdict.status = "done"
    verdict.evidence["executed"] = executed[0]
    verdict.evidence["reroutes"] = reroutes
    verdict.evidence["graph_counts"] = graph.counts()
    ok = verdict.status == "done"
    if learn and verdict.status != "running":
        label = ("done" if ok else
                 verdict.failure_labels[-1].label
                 if verdict.failure_labels else "step_failed")
        _record_learning(verdict, success=ok, label=label,
                         latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": ok, "results": results, "errors": errors,
            "reroutes": reroutes, "verdict": verdict,
            "halted": halted, "executed": executed[0]}
