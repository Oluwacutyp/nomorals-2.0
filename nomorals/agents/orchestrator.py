"""Master Orchestrator.

The loop that makes this an *agent system* rather than a pile of utilities:

    plan → decompose → assign roles → execute in parallel → aggregate → reflect

Planning and reflection are themselves model calls, so the loop improves its own
plan over time: the reflector writes lessons into memory, and the next plan is
built with those lessons in context.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..llm.brain import brain_for
from ..core.errors import NoMoralsError, classify
from ..core.ids import new_id
from ..core.jsonutil import extract_json as _extract_json
from ..core.logging_setup import get_logger
from ..core.result import Ok, Err
from .base import Budget
from .blackboard import Blackboard
from .checkpoints import CheckpointStore
from .debate import (
    DEFAULT_RUBRIC,
    Critique,
    Debate,
    Issue,
    WorkArtifact,
)
from .role_specs import RoleRegistry, RoleAgent, default_registry
from .runtime import ExecutionReport, HybridExecutor
from .supervisor import Supervisor
from ..core.tasks import Task, TaskGraph, TaskKind, TaskState

__all__ = ["MasterOrchestrator", "OrchestratorPlan", "Plan", "OrchestratorPlanStep", "PlanStep", "OrchestrationResult",
           "Reevaluation", "StopDirective"]

_log = get_logger(__name__)


@dataclass
class OrchestratorPlanStep:
    """One unit of a plan."""

    name: str
    goal: str
    role: str = "execution"
    kind: TaskKind = TaskKind.IO
    depends_on: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "goal": self.goal,
            "role": self.role,
            "kind": self.kind.value,
            "depends_on": self.depends_on,
        }


# Compatibility alias (slice 8, census #7): the pre-rename name stays
# importable so existing callers keep working. new code uses OrchestratorPlanStep; the old name stays importable.
PlanStep = OrchestratorPlanStep


@dataclass
class OrchestratorPlan:
    """A decomposed goal.

    Wave 17: the orchestrator is a plan *producer* — its plan
    carries the ONE plan verdict (``verdict``) every producer emits,
    and execution compiles that verdict to the canonical TaskGraph.
    """

    goal: str
    steps: list[OrchestratorPlanStep] = field(default_factory=list)
    rationale: str = ""
    model: str = ""
    plan_error: str = ""
    verdict: Any = field(default=None, compare=False, repr=False)

    def to_dict(self) -> dict[str, Any]:
        out = {
            "goal": self.goal,
            "rationale": self.rationale,
            "model": self.model,
            "steps": [s.to_dict() for s in self.steps],
        }
        if self.verdict is not None:
            out["verdict"] = self.verdict.to_dict()
        return out

    def produce_verdict(self, *, mission_id: str = "",
                        owner_override: dict[str, Any] | None = None):
        """The ONE verdict shape for this plan (cached on the plan)."""
        if self.verdict is not None and not owner_override:
            if mission_id:
                self.verdict.mission_id = mission_id
            return self.verdict
        from ..planning.verdict import verdict_from_steps
        self.verdict = verdict_from_steps(
            "orchestrator", self.goal, self.steps,
            plan_error=self.plan_error, mission_id=mission_id,
            owner_override=owner_override,
            evidence={"rationale": self.rationale, "model": self.model})
        return self.verdict

    def as_task_graph(self, name: str = "mission") -> TaskGraph:
        """Compile the verdict to the canonical TaskGraph.

        Handlers are attached by the orchestrator. Dependencies on
        undefined steps (a hand-built plan that skipped repair) are
        dropped with the drop recorded in verdict evidence — the
        historical lenient behaviour, now labelled, never silent.
        """
        verdict = self.produce_verdict()
        known = {s.id for s in verdict.steps}
        dropped = {s.id: [d for d in s.depends_on if d not in known]
                   for s in verdict.steps}
        dropped = {k: v for k, v in dropped.items() if v}
        if dropped:
            verdict.evidence["dropped_unknown_deps"] = dropped
            for s in verdict.steps:
                s.depends_on = [d for d in s.depends_on if d in known]
            verdict.refresh_status()
        graph = verdict.to_task_graph(name=name)
        # Task payloads keep the historical shape (goal + step payload).
        for step in self.steps:
            task = graph.get(step.name)
            if task is not None:
                task.payload = {"goal": step.goal, **step.payload}
        return graph


# Compatibility alias (slice 8, census #7): the pre-rename name stays
# importable so existing callers keep working. new code uses OrchestratorPlan; the old name stays importable.
Plan = OrchestratorPlan


@dataclass
class StopDirective:
    """A typed STOP at the orchestrator seam (doc 18 G8).

    Two legacy producers feed this seam, and compatibility is law —
    neither is rewritten here:

    * the reasoning layer's course-correct pivot, historically a
      ``stop: ...`` TEXT prefix parsed by a startswith check;
    * a step result's ``{"revise_plan": {"abort": ...}}`` dict,
      historically read as a raw mapping.

    ``from_text`` / ``from_mapping`` are the ONE migration point: they
    parse the legacy forms into this schema, and ``to_text`` renders
    the legacy text back — for text-born directives the verbatim
    original is kept, so consumers that still read text (the graph
    cancel reason, the reevaluation record) see byte-identical
    strings.
    """

    reason: str = ""
    scope: str = "run"
    source: str = ""
    # The verbatim legacy rendering for text-born directives (excluded
    # from equality: two directives with the same reason are the same
    # directive however they were spelled).
    text: str = field(default="", compare=False)

    @classmethod
    def from_text(cls, text: Any) -> StopDirective | None:
        """Parse the legacy ``stop:`` text form. None when the text is
        not a stop — the predicate is the historical one exactly
        (stripped, case-insensitive ``startswith("stop")``), so texts
        that fired before fire now and no others start firing."""
        raw = str(text or "").strip()
        if not raw.lower().startswith("stop"):
            return None
        body = raw[4:].lstrip()
        if body.startswith(":"):
            reason = body[1:].strip()
        elif body:
            # No colon form ("stopping the rollout"): the text itself
            # is the reason — nothing is invented or dropped.
            reason = raw
        else:
            reason = ""
        return cls(reason=reason[:300], source="course_correct",
                   text=raw[:300])

    @classmethod
    def from_mapping(cls, directive: Any) -> StopDirective | None:
        """Parse a ``{"revise_plan": {...}}``-shaped directive's abort
        into a StopDirective. None when the mapping carries no abort
        (the historical truthiness rule exactly)."""
        if not isinstance(directive, dict) or not directive.get("abort"):
            return None
        reason = str(directive["abort"])[:300] or "handler signalled abort"
        return cls(reason=reason, source="revise_plan")

    def to_text(self) -> str:
        """The legacy text rendering: verbatim for text-born
        directives, the canonical ``stop: <reason>`` form otherwise."""
        if self.text:
            return self.text
        return f"stop: {self.reason}" if self.reason else "stop"


@dataclass
class Reevaluation:
    """One mid-flight plan checkpoint decision.

    ``action`` is one of:

    * ``continue`` — the plan is still valid; nothing changed.
    * ``trim``     — remaining step(s) were superseded (an identical goal
                     already completed) and marked skipped.
    * ``revise``   — a settled task's result carried an explicit
                     ``revise_plan`` directive; the named remaining steps
                     were dropped.
    * ``abort``    — the plan's assumptions are invalid (failure cascade
                     or an explicit stop signal); remaining work cancelled.
    """

    action: str
    reason: str
    affected: list[str] = field(default_factory=list)
    at_task: str = ""
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "reason": self.reason,
            "affected": list(self.affected),
            "at_task": self.at_task,
            "seconds": round(self.seconds, 3),
        }


@dataclass
class OrchestrationResult:
    goal: str
    plan: OrchestratorPlan
    report: ExecutionReport
    answer: str = ""
    lessons: list[str] = field(default_factory=list)
    score: float = 0.0
    seconds: float = 0.0
    #: every mid-flight checkpoint decision, in order (``continue`` included)
    reevaluations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.report.failed == 0

    def to_dict(self) -> dict[str, Any]:
        verdict = self.plan.produce_verdict()
        if verdict.status in ("ready", "degraded", "running"):
            verdict.status = "done" if self.ok else "failed"
            if not self.ok:
                from ..planning.verdict import FailureLabel
                for name, error in (self.report.failures or {}).items():
                    verdict.failure_labels.append(FailureLabel(
                        "step_failed", str(error)[:500], step_id=name,
                        source="orchestrator"))
        return {
            "goal": self.goal,
            "ok": self.ok,
            "answer": self.answer,
            "lessons": self.lessons,
            "score": self.score,
            "seconds": round(self.seconds, 3),
            "reevaluations": self.reevaluations,
            "plan": self.plan.to_dict(),
            "verdict": verdict.to_dict(),
            "report": self.report.to_dict(),
        }


def _resolve_checkpoint_store(
        store: CheckpointStore | bool | None) -> CheckpointStore | None:
    """Resolve the checkpoint-store option (H-8, new user rule).

    ``None`` (the default) -> the default store under
    ``~/.nomorals/checkpoints/agent_state`` (checkpointing ON).
    ``False`` -> explicit opt-out (no store, unresumable run).
    A store -> that store. A store that cannot be constructed falls
    back to None with a warning, never a crash.
    """
    if store is False:
        return None
    if store is not None:
        return store  # type: ignore[return-value]
    try:
        return CheckpointStore()
    except Exception as exc:  # noqa: BLE001 - checkpointing never breaks a run
        _log.warning("default checkpoint store unavailable: %s", exc)
        return None


class MasterOrchestrator:
    """Plans, fans out, aggregates, and reflects.

    Mid-flight checkpoints: every ``checkpoint_every`` settled tasks (and
    always on a task failure) the remaining plan is re-evaluated against
    current state via :meth:`reevaluate`.  The plan can be revised, trimmed,
    or aborted with a recorded reason — long runs never blindly continue a
    plan the evidence has already invalidated.
    """

    def __init__(
        self,
        context: Any,
        *,
        executor: HybridExecutor | None = None,
        supervisor: Supervisor | None = None,
        blackboard: Blackboard | None = None,
        max_steps: int | None = None,
        planner_prompt: str = "",
        roles: RoleRegistry | None = None,
        checkpoint_every: int = 1,
        debate_critic: Callable[[WorkArtifact, tuple[str, ...]], Critique] | None = None,
    ) -> None:
        self.context = context
        self.executor = executor or (
            getattr(context, "executor", None)
            if context is not None else None)
        self.supervisor = supervisor or Supervisor()
        if blackboard is not None:
            self.blackboard = blackboard
        elif context is not None and getattr(context, "blackboard", None) is not None:
            self.blackboard = context.blackboard
        else:
            self.blackboard = Blackboard()
        # OrchestratorPlan-step cap: explicit > settings.agents
        # .orchestrator_max_steps > unlimited (0, the default; was a
        # hardcoded 12 that silently truncated plans).
        if max_steps is None:
            _agents_cfg = getattr(
                getattr(context, "settings", None), "agents", None)
            max_steps = getattr(_agents_cfg, "orchestrator_max_steps", 0)
        self.max_steps = max(0, int(max_steps or 0))
        self.planner_prompt = planner_prompt
        # Prompt 02: when a RoleRegistry is wired, plan roles resolve to
        # locked RoleSpecs (unknown roles get the safe execution spec).
        # When None, dispatch behaves exactly as before (backward compat).
        self.roles = roles
        self.history: list[OrchestrationResult] = []
        # Prompt 02: per-role telemetry — tasks, ok/failed, seconds, denials.
        self._role_stats: dict[str, dict[str, Any]] = {}
        # Wave F2: mid-flight plan checkpoints.  Every checkpoint_every
        # settled tasks (and always on failure) the remaining plan is
        # re-evaluated; decisions land here (bounded) and on each run's
        # result.reevaluations.
        self.checkpoint_every = max(1, int(checkpoint_every))
        self.reevaluation_log: deque[Reevaluation] = deque(maxlen=64)
        # Injected critic for per-step debate (see _debate_step). When None,
        # a model critic is built on demand; with no model available the
        # debate is skipped honestly and the step result passes through.
        self.debate_critic = debate_critic
        # Run-state persistence (set per run() call, not at construction).
        self._run_checkpoint_store: CheckpointStore | None = None
        self._run_id: str = ""
        self._run_plan: OrchestratorPlan | None = None

    # ── planning ─────────────────────────────────────────────────────────────
    def plan(self, goal: str, *, context_hint: str = "") -> OrchestratorPlan:
        """Ask the model for a decomposition, then validate and repair it.

        The repair step is not optional: models routinely emit steps that depend
        on names they never defined, or duplicate names. Accepting that verbatim
        turns into a graph that cannot schedule.
        """
        _step_bound = (f"at most {self.max_steps} concrete steps"
                       if self.max_steps > 0 else
                       "as many concrete steps as the goal needs")
        prompt = self.planner_prompt or (
            f"Decompose the goal into {_step_bound}. "
            "Reply with JSON only, shaped as "
            '{"rationale": "...", "steps": [{"name": "short_id", "goal": "...", '
            '"role": "research|coding|vision|data_collection|training|social|'
            'execution|memory|critic|reflection", '
            '"kind": "io|cpu|async", "depends_on": ["short_id"], '
            '"debate": true, "writes": ["<file or resource it changes>"]}]}.\n'
            'Every step MUST name the role that will execute it — a step '
            'without a valid role is rejected, never reassigned. Match the '
            'role to the step\'s work: "research" gathers and synthesizes '
            'sources, "coding" writes and runs code, "execution" runs one '
            'explicit shell command, "critic" verifies a deliverable.\n'
            'Set "debate": true only on high-stakes steps whose output must '
            'survive a critic before it counts as done.\n'
            'List in "writes" every file or resource a step changes; a '
            'step with writes runs under a delegation contract — its '
            'result is independently verified before it counts.\n'
            f"Goal: {goal}"
        )
        if context_hint:
            prompt = f"{prompt}\n\nContext: {context_hint}"
        # Repo orientation for self-referential goals ("link Spotify",
        # "where is the X code"): the decomposer must know Devon's real
        # layout and connector catalog instead of guessing.
        try:
            import re as _re
            from .orientation import repo_orientation_block
            if _re.search(r"\b(devon|nomorals|connect|link|integrat|"
                          r"connector|repo|codebase|spotify|github|gmail)\b",
                          goal, _re.I):
                prompt = f"{prompt}\n\n{repo_orientation_block()}"
        except Exception:  # noqa: BLE001 — orientation is a bonus
            pass
        # Prompt 01: lesson-memory injection at the planner choke point —
        # the decomposition sees known failure patterns before emitting steps.
        try:
            if self.context is not None:
                from .failure import enrich_with_lessons
                lessons_block = enrich_with_lessons(
                    self.context, goal, limit=3)
                if lessons_block:
                    prompt = f"{prompt}\n\n{lessons_block}"
        except Exception:  # noqa: BLE001 — lessons are a bonus, never fatal
            pass

        plan = OrchestratorPlan(goal=goal)
        router = getattr(self.context, "router", None) if self.context is not None else None
        plan_error = ""
        if router is None:
            # No model to ask: the template plan below is a degradation and
            # must carry the reason — a silent fallback would look like a
            # clean model-made plan.
            plan_error = "no LLM router configured — using template plan"
        else:
            from ..llm.base import Message, SamplingParams

            response = brain_for(self.context).chat(
                [Message.user(prompt)],
                SamplingParams(temperature=0.2, max_tokens=2048, json_mode=True),
            task_kind="plan")
            if response.ok:
                plan = self._parse_plan(goal, response.text) or plan
                plan.model = response.model
            if not plan.steps:
                if not response.ok:
                    reason = _plan_model_failure_reason(response)
                else:
                    reason = "model returned no usable plan"
                plan_error = f"{reason} — using template plan"
        if not plan.steps:
            plan = self._fallback_plan(goal)
        # plan_error is "" on the clean model path; non-empty whenever the
        # template fallback ran, so callers (mission runner, telemetry) can
        # tell a degraded plan from a model-made one.
        plan.plan_error = plan_error
        plan = self._repair(plan)
        plan.plan_error = plan_error
        # Producer verdict: degraded template plans carry the
        # degraded_producer label; clean model plans are ready.
        plan.verdict = None
        plan.produce_verdict()
        return plan

    def produce_verdict(self, goal: str, *, context_hint: str = "",
                        mission_id: str = "",
                        owner_override: dict[str, Any] | None = None):
        """Plan a goal and return ONLY the ONE verdict shape.

        The producer contract (wave 17): orchestrator, planning
        runner and planner subagent all emit this shape; missions
        execute it on the canonical TaskGraph.
        """
        plan = self.plan(goal, context_hint=context_hint)
        return plan.produce_verdict(mission_id=mission_id,
                                    owner_override=owner_override)

    def repair_step(self, goal: str, subtask: str,
                    failures: list[dict[str, Any]]) -> dict[str, Any]:
        """Repair one subtask after verification failed it twice.

        Named trigger ``verification_failed_twice``: the planner
        produces a REVISED subtask brief that names what changed, so
        the retry runs against the revised plan, not the old one.
        The record is plain JSON-safe data: trigger, goal, original
        + revised brief, the changes list, and the failure history
        it was built from.

        Model path: ask the brain to revise the subtask given the
        failures (same call shape as :meth:`plan`). Template path
        (no router / model failure): deterministic revision built
        FROM the failure evidence — the failure notes become hard
        constraints in the revised brief, and the changes list names
        exactly what was added. A model reply that is empty,
        identical to the original, or unparseable falls back to the
        template revision — a vacuous repair is never returned.
        """
        subtask = " ".join(str(subtask or "").split()).strip()
        if not subtask:
            raise ValueError(
                "repair needs a subtask — what failed?")
        clean_failures: list[dict[str, Any]] = []
        for entry in failures or []:
            if not isinstance(entry, dict):
                continue
            digest = str(entry.get("digest") or "").strip()[:400]
            notes = [str(n).strip()[:400]
                     for n in (entry.get("notes") or [])
                     if str(n).strip()]
            clean_failures.append({
                "attempt": entry.get("attempt", len(clean_failures) + 1),
                "digest": digest,
                "notes": notes,
            })
        if not clean_failures:
            raise ValueError(
                "repair needs the failure history — what went wrong?")
        revised, changes = self._template_repair(subtask, clean_failures)
        router = getattr(self.context, "router", None) \
            if self.context is not None else None
        if router is not None:
            try:
                from ..llm.base import Message, SamplingParams

                failure_lines = "\n".join(
                    self._failure_lines(clean_failures))
                prompt = (
                    "Revise ONE subtask after verification failed it "
                    "twice. Reply with JSON only, shaped as "
                    '{"revised": "<the full revised subtask brief>", '
                    '"changes": ["<what changed>", ...]}.\n'
                    f"Goal: {goal}\nSubtask: {subtask}\nFailures:\n"
                    f"{failure_lines}\nThe revised brief MUST differ "
                    "from the original, MUST address every listed "
                    "failure, and MUST NOT repeat the failing approach. "
                    "The changes list names each difference "
                    "concretely.")
                response = brain_for(self.context).chat(
                    [Message.user(prompt)],
                    SamplingParams(temperature=0.2, max_tokens=1024,
                                   json_mode=True),
                    task_kind="plan")
                if response.ok:
                    data = _extract_json(response.text or "")
                    model_revised = ""
                    model_changes: list[str] = []
                    if isinstance(data, dict):
                        model_revised = str(
                            data.get("revised") or "").strip()
                        model_changes = [
                            str(c).strip()
                            for c in (data.get("changes") or [])
                            if str(c).strip()]
                    if (model_revised and model_revised != subtask
                            and model_changes):
                        revised, changes = model_revised, model_changes
            except Exception:  # noqa: BLE001 — model repair is a
                # bonus; the template revision below always stands.
                pass
        return {
            "trigger": "verification_failed_twice",
            "goal": str(goal or ""),
            "original": subtask,
            "revised": revised,
            "changes": changes,
            "failures": clean_failures,
        }

    @staticmethod
    def _failure_lines(failures: list[dict[str, Any]]) -> list[str]:
        """One evidence line per failure, notes included."""
        lines: list[str] = []
        for failure in failures:
            attempt = failure.get("attempt", "?")
            digest = str(failure.get("digest") or "").strip()
            lines.append(f"attempt {attempt}: "
                         f"{digest or 'failed'}")
            for note in failure.get("notes") or []:
                lines.append(f"  - {note}")
        return lines

    @staticmethod
    def _template_repair(
            subtask: str,
            failures: list[dict[str, Any]]) -> tuple[str, list[str]]:
        """Deterministic revision from the failure evidence."""
        lines = MasterOrchestrator._failure_lines(failures)
        constraints = "\n".join(f"- {line}" for line in lines)
        revised = (
            f"{subtask}\n\n"
            "Revised plan (verification failed twice — do it "
            "differently):\n"
            f"{constraints}\n"
            "Do NOT repeat any failure above. Work around each "
            "listed failure explicitly and say how in your digest.")
        changes: list[str] = []
        for failure in failures:
            attempt = failure.get("attempt", "?")
            digest = str(failure.get("digest") or "").strip()
            short = (digest[:80] + "…") if len(digest) > 80 else digest
            changes.append(
                f"attempt {attempt} failure is now a hard constraint"
                + (f": {short}" if short else ""))
        changes.append("added an explicit do-not-repeat list")
        return revised, changes

    def _parse_plan(self, goal: str, text: str) -> OrchestratorPlan | None:
        data = _extract_json(text)
        if not isinstance(data, dict):
            return None
        raw_steps = data.get("steps") or []
        if not isinstance(raw_steps, list):
            return None
        steps: list[OrchestratorPlanStep] = []
        for index, entry in enumerate(
                raw_steps[: self.max_steps] if self.max_steps > 0
                else raw_steps):
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or f"step{index + 1}").strip().replace(" ", "_")[:48]
            kind_raw = str(entry.get("kind") or "io").lower()
            try:
                kind = TaskKind(kind_raw)
            except ValueError:
                kind = TaskKind.IO
            deps = entry.get("depends_on") or []
            # Step execution policies ride in the payload for the mission
            # runner: "optional" (a failed step degrades instead of failing
            # the mission) and "on_failure" ("fail_fast" | "continue").
            # "debate": true routes the step's output through coder→critic
            # rounds before it counts as done.
            # Doc 18 G9 declarations ride the same way: "writes" (the
            # files/resources the step changes) and "consequential": true
            # are the plan-level signals the contract seam reads.
            payload: dict[str, Any] = {}
            if isinstance(entry.get("optional"), bool):
                payload["optional"] = entry["optional"]
            on_failure = str(entry.get("on_failure") or "").strip().lower()
            if on_failure in {"fail_fast", "continue"}:
                payload["on_failure"] = on_failure
            if entry.get("debate") is True:
                payload["debate"] = True
            writes = entry.get("writes")
            if isinstance(writes, list):
                declared = [str(w).strip() for w in writes if str(w).strip()]
                if declared:
                    payload["writes"] = declared
            if entry.get("consequential") is True:
                payload["consequential"] = True
            steps.append(
                OrchestratorPlanStep(
                    name=name,
                    goal=str(entry.get("goal") or name),
                    # The brain picks the role; code never invents one.
                    # A missing role stays missing so the mission
                    # layer's validation can reject the step by name —
                    # coercing it to "execution" here is what silently
                    # routed research steps to a shell-only agent.
                    role=str(entry.get("role") or "").strip().lower(),
                    kind=kind,
                    depends_on=[str(d) for d in deps] if isinstance(deps, list) else [],
                    payload=payload,
                )
            )
        if not steps:
            return None
        return OrchestratorPlan(goal=goal, steps=steps, rationale=str(data.get("rationale") or ""))

    def _fallback_plan(self, goal: str) -> OrchestratorPlan:
        """A sane plan when no model is available. Keeps the system usable offline."""
        return OrchestratorPlan(
            goal=goal,
            rationale="model returned no usable plan; using the default research→act→verify pipeline",
            steps=[
                OrchestratorPlanStep(name="research", goal=f"Gather what is needed for: {goal}", role="research"),
                OrchestratorPlanStep(
                    name="execute", goal=f"Produce the deliverable for: {goal}",
                    role="execution", depends_on=["research"],
                ),
                OrchestratorPlanStep(
                    name="verify", goal=f"Check the result against: {goal}",
                    role="critic", depends_on=["execute"],
                ),
            ],
        )

    def _repair(self, plan: OrchestratorPlan) -> OrchestratorPlan:
        """Make a model-produced plan schedulable."""
        seen: set[str] = set()
        repaired: list[OrchestratorPlanStep] = []
        for index, step in enumerate(plan.steps):
            name = step.name or f"step{index + 1}"
            while name in seen:
                name = f"{name}_{index}"
            seen.add(name)
            step.name = name
            repaired.append(step)
        # Drop dependencies on names that do not exist, and any self-dependency.
        for step in repaired:
            step.depends_on = [d for d in step.depends_on if d in seen and d != step.name]
        # Break cycles by removing back-edges in topological order.
        order: list[str] = []
        remaining = list(repaired)
        while remaining:
            ready = [s for s in remaining if all(d in order for d in s.depends_on)]
            if not ready:
                for step in remaining:
                    step.depends_on = [d for d in step.depends_on if d in order]
                ready = remaining[:1]
            for step in ready:
                order.append(step.name)
                remaining.remove(step)
        plan.steps = (repaired[: self.max_steps]
                      if self.max_steps > 0 else repaired)
        return plan

    # ── bench mode (Lane 4: planner-only) ─────────────────────────────────
    def bench_plan(
        self,
        goal: str,
        monitor: Any,
        *,
        plan: OrchestratorPlan | None = None,
        base_revision: str = "",
        now: float | None = None,
    ) -> dict[str, Any]:
        """Bench mode: decompose a goal into BENCH TASKS and
        register them on a bench run — and nothing more.

        The orchestrator is PLANNER-ONLY here (multi-cursor
        bench dossier, Wall 1): its executor, handlers,
        checkpoints and mid-flight re-evaluation do not run,
        because execution state for bench work is owned by the
        bench monitor alone — claims, staging, verification and
        promotion are the monitor's organs (agents/bench). A
        re-evaluation of a bench plan is a proposal to the
        monitor between promotions (a new plan generation), never
        this class mutating a live run.

        Each plan step becomes one bench task: the step's goal
        is the task's instructions, its declared ``writes``
        payload is the task's write-set, and its ``acceptance``
        payload is the task's acceptance. A step that declares
        no write-set or no acceptance is SKIPPED with the reason
        recorded — the monitor refuses unfenceable specs and
        this adapter never invents either field. A step whose
        plan dependency was skipped is skipped with it. The run
        also registers as a mission (bench wiring), so the
        owner's surfaces read it like any other long work.

        Returns ``{"run_id", "mission_id", "tasks", "skipped",
        "plan_error"}`` — task keys map to bench task ids; the
        bench work itself has not started."""
        from .bench.model import TaskSpec
        from .bench.wiring import register_run_as_mission

        plan = plan if plan is not None else self.plan(goal)
        run = monitor.open_run(goal, base_revision, now=now)
        run_id = run["id"]
        registered: dict[str, str] = {}
        skipped: list[dict[str, str]] = []
        skipped_names: set[str] = set()
        remaining = list(plan.steps)
        while remaining:
            progressed = False
            for step in list(remaining):
                if any(dep in skipped_names
                       for dep in step.depends_on):
                    skipped.append({
                        "step": step.name,
                        "reason": "dependency_not_registered"})
                    skipped_names.add(step.name)
                    remaining.remove(step)
                    progressed = True
                    continue
                if any(dep not in registered
                       and dep in {s.name for s in plan.steps}
                       for dep in step.depends_on):
                    continue  # a plan dep registers first
                remaining.remove(step)
                progressed = True
                writes = step.payload.get("writes")
                acceptance = step.payload.get("acceptance")
                if not writes:
                    skipped.append({"step": step.name,
                                    "reason": "no_write_set"})
                    skipped_names.add(step.name)
                    continue
                if not acceptance:
                    skipped.append({"step": step.name,
                                    "reason": "no_acceptance"})
                    skipped_names.add(step.name)
                    continue
                spec = TaskSpec(
                    instructions=step.goal,
                    acceptance=tuple(str(a) for a in acceptance),
                    role=str(step.role or "coder"),
                    write_set=tuple(str(w) for w in writes),
                    deps=tuple(dep for dep in step.depends_on
                               if dep in registered))
                task = monitor.register_task(run_id, step.name,
                                             spec, now=now)
                registered[step.name] = task["id"]
            if not progressed:
                for step in remaining:
                    skipped.append({
                        "step": step.name,
                        "reason": "dependency_not_registered"})
                break
        monitor.store.append_event(
            run_id, "", "plan_registered", "orchestrator",
            detail={"goal": goal,
                    "tasks": sorted(registered),
                    "skipped": skipped,
                    "planner_model": plan.model},
            now=now)
        mission_id = register_run_as_mission(monitor.db, run,
                                             now=now)
        return {"run_id": run_id, "mission_id": mission_id,
                "tasks": registered, "skipped": skipped,
                "plan_error": str(getattr(plan, "plan_error", "")
                                  or "")}

    # ── execution ────────────────────────────────────────────────────────────
    def run(
        self,
        goal: str,
        *,
        plan: OrchestratorPlan | None = None,
        handlers: dict[str, Callable[[Task], Any]] | None = None,
        default_handler: Callable[[Task], Any] | None = None,
        budget: Budget | None = None,
        fail_fast: bool = False,
        reflect: bool = True,
        checkpoint_store: CheckpointStore | bool | None = None,
        run_id: str = "",
    ) -> OrchestrationResult:
        """Execute a goal end to end.

        Mid-flight checkpoints: the executor calls back after every
        settled task; every ``checkpoint_every`` tasks (and always on a
        failure) the remaining plan is re-evaluated and can be revised,
        trimmed, or aborted with a recorded reason.  A checkpoint never
        raises and never blocks the run.

        With ``checkpoint_store``, the plan plus every task's state is
        persisted at each checkpoint under ``run_id`` — a dead run can be
        continued later with :meth:`resume` instead of restarting.

        Checkpointing is ON by default (H-8): ``checkpoint_store=None``
        builds the default :class:`CheckpointStore` under
        ``~/.nomorals/checkpoints/agent_state``. Pass
        ``checkpoint_store=False`` to opt out explicitly (unresumable
        run — the caller owns that choice). Pass a store to use a
        custom location.
        """
        started = time.perf_counter()
        plan = plan or self.plan(goal)
        graph = plan.as_task_graph(name=goal[:48])
        checkpoint_store = _resolve_checkpoint_store(checkpoint_store)
        self._begin_run_state(goal, graph, plan, checkpoint_store, run_id)
        self.supervisor.budget = budget

        handler = default_handler or self._default_handler
        role_handlers = handlers or {}
        dispatch = self._make_dispatch(goal, handler, role_handlers)
        for task in graph.tasks.values():
            task.fn = dispatch
            task.args = (task,)

        return self._execute_graph(
            graph, plan=plan, goal=goal, dispatch=dispatch,
            fail_fast=fail_fast, reflect=reflect, started=started)

    def resume(
        self,
        run_id: str,
        checkpoint_store: CheckpointStore | bool | None = None,
        *,
        handlers: dict[str, Callable[[Task], Any]] | None = None,
        default_handler: Callable[[Task], Any] | None = None,
        budget: Budget | None = None,
        fail_fast: bool = False,
        reflect: bool = True,
        state_id: str = "",
    ) -> OrchestrationResult:
        """Continue an interrupted run from a checkpoint snapshot.

        Rebuilds the plan and task graph from the newest snapshot for
        ``run_id`` (or ``state_id`` explicitly), restores DONE / FAILED /
        SKIPPED tasks with their results, and executes only what is still
        PENDING — finished work is never re-run. Handlers are attached
        fresh, so new code or credentials apply to the resumed run.

        Raises ``ValueError`` when no usable snapshot exists.
        ``checkpoint_store=None`` uses the default store (the one
        :meth:`run` writes to by default); ``False`` opts out and
        raises the same ValueError (nothing to resume from).
        """
        checkpoint_store = _resolve_checkpoint_store(checkpoint_store)
        if checkpoint_store is None:
            raise ValueError(
                f"no checkpoint snapshots for run {run_id!r} "
                "(checkpointing was opted out for this run)")
        started = time.perf_counter()
        states = checkpoint_store.list_states(run_id)
        if state_id:
            states = [s for s in states if s["state_id"] == state_id]
        if not states:
            raise ValueError(f"no checkpoint snapshots for run {run_id!r}")
        record = checkpoint_store.load_state(states[0]["state_id"])
        if record is None:
            raise ValueError(
                f"checkpoint {states[0]['state_id']!r} is missing or corrupt")
        payload = record.get("payload") or {}
        goal = str(payload.get("goal") or "")
        raw_steps = payload.get("steps") or []
        if not goal or not raw_steps:
            raise ValueError(
                f"checkpoint {states[0]['state_id']!r} has no goal/steps")

        plan = _plan_from_state(goal, raw_steps,
                                rationale=str(payload.get("rationale") or ""))
        graph = plan.as_task_graph(name=goal[:48])
        restored = self._restore_task_states(graph, payload.get("tasks") or {})
        self._begin_run_state(goal, graph, plan, checkpoint_store, run_id)
        self.supervisor.budget = budget

        handler = default_handler or self._default_handler
        role_handlers = handlers or {}
        dispatch = self._make_dispatch(goal, handler, role_handlers)
        for task in graph.tasks.values():
            task.fn = dispatch
            task.args = (task,)

        _log.info("resuming run %s from %s: %d task(s) restored, %d pending",
                  run_id, states[0]["state_id"], restored,
                  sum(1 for t in graph.tasks.values()
                      if t.state is TaskState.PENDING))
        return self._execute_graph(
            graph, plan=plan, goal=goal, dispatch=dispatch,
            fail_fast=fail_fast, reflect=reflect, started=started)

    def resume_all(
        self,
        checkpoint_store: CheckpointStore | bool | None = None,
        *,
        handlers: dict[str, Callable[[Task], Any]] | None = None,
        default_handler: Callable[[Task], Any] | None = None,
        budget: Budget | None = None,
        fail_fast: bool = False,
        reflect: bool = True,
    ) -> list[OrchestrationResult]:
        """Startup resume-all equivalent for orchestrator runs (H-8).

        Resumes every run id with a checkpoint snapshot in the store,
        newest snapshot first per run. One bad run never aborts the
        batch: its failure is recorded in the log and the rest still
        resume. Returns the successful results only.
        """
        store = _resolve_checkpoint_store(checkpoint_store)
        if store is None:
            return []
        run_ids: list[str] = []
        for meta in store.list_states():
            rid = str(meta.get("run_id") or "")
            if rid and rid not in run_ids:
                run_ids.append(rid)
        results: list[OrchestrationResult] = []
        for run_id in run_ids:
            try:
                results.append(self.resume(
                    run_id, store, handlers=handlers,
                    default_handler=default_handler, budget=budget,
                    fail_fast=fail_fast, reflect=reflect))
            except Exception as exc:  # noqa: BLE001 - one bad run never kills the batch
                _log.warning("resume_all: run %s could not resume: %s", run_id, exc)
        return results

    # ── run internals (shared by run() and resume()) ─────────────────────
    def _begin_run_state(self, goal: str, graph: TaskGraph, plan: OrchestratorPlan,
                         store: CheckpointStore | None, run_id: str) -> None:
        """Per-run bookkeeping shared by :meth:`run` and :meth:`resume`."""
        self._settled = 0
        self._run_reevaluations = []
        self._run_goal = goal
        self._run_graph = graph
        self._run_plan = plan
        self._run_checkpoint_store = store
        self._run_id = (run_id or "").strip() or f"run-{new_id()[-8:]}"

    def _execute_graph(
        self,
        graph: TaskGraph,
        *,
        plan: OrchestratorPlan,
        goal: str,
        dispatch: Callable[[Task], Any],
        fail_fast: bool,
        reflect: bool,
        started: float,
    ) -> OrchestrationResult:
        """Execute an already-built, dispatch-wired graph to completion.

        Shared tail of :meth:`run` and :meth:`resume`: parallel execution
        with mid-flight checkpoints, supervised retry of failures,
        aggregation, reflection, and the finished result.
        """
        if self.executor is None:
            raise RuntimeError("orchestrator has no executor")
        report = self.executor.run(
            graph, fail_fast=fail_fast, on_task_done=self._checkpoint)

        # Give failed tasks one supervised retry before declaring the mission done.
        if report.failed and not fail_fast:
            self.supervisor.watch_graph(graph, dispatch)
            report = self._recount(graph, report)

        answer = self._aggregate(goal, graph)
        lessons: list[str] = []
        score = 0.0
        if reflect:
            score, lessons = self.reflect(goal, graph, report)

        result = OrchestrationResult(
            goal=goal,
            plan=plan,
            report=report,
            answer=answer,
            lessons=lessons,
            score=score,
            seconds=time.perf_counter() - started,
            reevaluations=[ev.to_dict() for ev in self._run_reevaluations],
        )
        self.history.append(result)
        if self.context is not None:
            self.context.emit(
                "mission.finished", goal=goal, ok=result.ok, score=score, seconds=result.seconds
            )
        return result

    def _make_dispatch(
        self,
        goal: str,
        handler: Callable[[Task], Any],
        role_handlers: dict[str, Callable[[Task], Any]],
    ) -> Callable[[Task], Any]:
        """Build the per-task dispatch closure: budget check, role routing,
        named errors, optional coder→critic debate, blackboard posting."""

        def dispatch(task: Task) -> Any:
            self.supervisor.check_budget()
            chosen = role_handlers.get(task.role) or role_handlers.get(task.name) or handler
            if self.context:
                self.context.emit("task.started", task=task.name, role=task.role, goal=goal)
            # Doc 18 G9: a step meeting the shipped consequential rule
            # gets its delegation contract BEFORE it executes; a
            # creation failure fails OPEN (recorded + stamped onto the
            # result below) and the step runs uncontracted.
            contract, contract_error = self._open_step_contract(task)
            started = time.perf_counter()
            try:
                result = chosen(task)
            except Exception as exc:
                self._fail_step_contract(
                    contract, f"step {task.name!r} raised: {exc}")
                self._record_role(task.role, time.perf_counter() - started,
                                  ok=False, denials=0)
                # Name the step, its role, and the handler behind the
                # failure — the surfaced error must never be a bare
                # "something went wrong".  The original classification
                # (code/retryable) is preserved on the wrapper.
                raise _named_step_error(task, chosen, exc) from exc
            elapsed = time.perf_counter() - started
            denials = _result_denials(result)
            reported = result.get("error") if isinstance(result, dict) else ""
            if (not reported and isinstance(result, dict)
                    and result.get("status") == "no handler"):
                # A step nobody handled did not succeed — it must
                # fail the step (retry/reevaluate/final ok flag),
                # never settle as a silent success.
                reported = (f"no handler for role {task.role!r} "
                            f"(step {task.name!r})")
            if reported:
                # A handler that reports failure in its result failed the
                # step — returning it as a success would hide the failure
                # from the supervised retry, the mid-flight re-evaluation,
                # and the final ok flag.  Fail fast and name it.
                self._fail_step_contract(
                    contract, f"step {task.name!r} reported: {reported}")
                self._record_role(task.role, elapsed, ok=False, denials=denials)
                raise _named_step_error(task, chosen, str(reported))
            # Opt-in quality gate: high-stakes steps survive a critic
            # before they count as done.
            if task.payload.get("debate"):
                try:
                    result = self._debate_step(task, chosen, result)
                except Exception as exc:
                    self._fail_step_contract(
                        contract, f"step {task.name!r} debate failed: {exc}")
                    raise
            if contract is not None:
                result = self._settle_step_contract(contract, task, result)
            elif contract_error:
                result = self._stamp_contract(
                    result, {"error": contract_error})
            self._record_role(task.role, time.perf_counter() - started,
                              ok=True, denials=denials)
            self.blackboard.post(
                f"task.{task.name}", result, author=task.role, topic=goal,
                metadata={"role": task.role},
            )
            return result

        return dispatch

    # ── planner-created contracts (doc 18 G9) ─────────────────────
    # The reusable seam lives in agents/plan_contracts.py; these are
    # the orchestrator's adapters over it. Contracts are keyed by the
    # RUN id (never a mission id), so the mission DONE gate — which
    # consults contracts under the mission's own id — is untouched.

    @staticmethod
    def _contract_step(task: Task) -> dict[str, Any]:
        """The duck-typed step mapping the contract seam consumes."""
        payload = task.payload if isinstance(task.payload, dict) else {}
        return {"name": task.name, "goal": payload.get("goal", ""),
                "role": task.role, "payload": payload,
                "writes": payload.get("writes")}

    def _step_contract_store(self) -> Any:
        """The delegation store over the run's database, lazily built.

        None when the run has no database — the contract seam is off,
        which is exactly today's behavior, not an error: absence of
        substrate.
        """
        store = getattr(self, "_plan_contract_store", None)
        if store is not None:
            return store
        db = (getattr(self.context, "db", None)
              if self.context is not None else None)
        if db is None:
            return None
        from .delegation import DelegationStore

        store = DelegationStore(db)
        self._plan_contract_store = store
        return store

    def _open_step_contract(self, task: Task) -> tuple[Any, str]:
        """(contract, "") for a consequential step; (None, "") for a
        step below the rule or a run without substrate; (None, error)
        when creation itself failed — the caller fails OPEN: the step
        executes uncontracted and the error is stamped on its result.
        """
        from .plan_contracts import open_step_contract, step_consequentiality

        step = self._contract_step(task)
        consequential, _reasons = step_consequentiality(step)
        if not consequential:
            return None, ""
        store = self._step_contract_store()
        if store is None:
            return None, ""
        try:
            contract = open_step_contract(
                store, mission_id=self._run_id or "", step=step)
            return contract, ""
        except Exception as exc:  # noqa: BLE001 — fail open, recorded
            from ..core.failures import record_failure

            record_failure("agents.orchestrator.plan_contract", exc)
            return None, f"delegation contract creation failed: {exc}"

    def _settle_step_contract(self, contract: Any, task: Task,
                              result: Any) -> Any:
        """Flow a finished step's result through its contract and
        stamp the outcome. Settling never breaks the step: a settle
        failure is recorded and lands in the stamp instead."""
        from .plan_contracts import settle_step_contract

        try:
            outcome = settle_step_contract(
                self._step_contract_store(), contract,
                step=self._contract_step(task), result=result,
                mission_id=self._run_id or "")
        except Exception as exc:  # noqa: BLE001 — recorded, stamped
            from ..core.failures import record_failure

            record_failure("agents.orchestrator.plan_contract_settle", exc)
            outcome = {"contract_id": contract.id, "completed": False,
                       "reasons": [f"contract settle failed: {exc}"]}
        return self._stamp_contract(result, outcome)

    def _fail_step_contract(self, contract: Any, detail: str) -> None:
        """Record a step failure on its contract. Never raises —
        reporting must not mask the step's real failure."""
        if contract is None:
            return
        try:
            from .plan_contracts import fail_step_contract

            fail_step_contract(
                self._step_contract_store(), contract, detail=detail)
        except Exception as exc:  # noqa: BLE001 — recorded, swallowed
            from ..core.failures import record_failure

            record_failure("agents.orchestrator.plan_contract_fail", exc)

    @staticmethod
    def _stamp_contract(result: Any, outcome: dict[str, Any]) -> Any:
        """Stamp a contract outcome onto a step result — the
        _stamp_debate precedent: dicts gain the key, anything else is
        wrapped with its value under "output"."""
        stamp = {"delegation_contract": outcome}
        if isinstance(result, dict):
            return {**result, **stamp}
        return {"output": result, **stamp}

    # ── per-step debate ──────────────────────────────────────────────────
    def _debate_step(self, task: Task, handler: Callable[[Task], Any],
                     handler_result: Any) -> Any:
        """Route a step's output through coder→critic rounds.

        The handler already did the work; the "coder" packages its output
        as a :class:`WorkArtifact` and the critic grades it against
        :data:`DEFAULT_RUBRIC`. ``approved`` passes the artifact through;
        ``rejected`` fails the step loudly (the supervisor retry and the
        mid-flight re-evaluation both see it); anything else keeps the
        artifact but stamps the verdict on the result so it is never
        silently accepted.
        """
        critic_fn = self.debate_critic
        if critic_fn is None:
            router = (getattr(self.context, "router", None)
                      if self.context is not None else None)
            if router is None:
                _log.warning("step %r asked for debate but no model is "
                             "available for the critic; passing the result "
                             "through unstamped", task.name)
                return handler_result
            critic_fn = self._model_critic

        summary = _stringify(handler_result)[:1500]
        first = WorkArtifact(content=handler_result,
                             summary=f"step {task.name!r}: {summary[:200]}")

        def coder_fn(brief: str, feedback: list[Issue] | None,
                     artifact: WorkArtifact | None) -> WorkArtifact:
            # Post-hoc review: the work is already done; the coder just
            # re-presents the artifact each round.
            return artifact if artifact is not None else first

        debate = Debate(
            coder_fn=coder_fn,
            critic_fn=critic_fn,
            blackboard=self.blackboard,
            max_rounds=2,
            context=self.context,
        )
        result = debate.run(
            f"Review the output of plan step {task.name!r} "
            f"(role {task.role!r}) for goal: {task.payload.get('goal', '')}",
            initial_artifact=first,
        )
        verdict = result.verdict
        if verdict == "approved":
            _log.info("debate approved step %r (%d round(s), score %.1f)",
                      task.name, result.rounds, result.score)
            return self._stamp_debate(handler_result, result)
        if verdict == "rejected":
            raise _named_step_error(
                task, handler,
                f"debate rejected the output: {result.reason}")
        _log.warning("debate %s on step %r: %s",
                     verdict, task.name, result.reason)
        return self._stamp_debate(handler_result, result)

    @staticmethod
    def _stamp_debate(handler_result: Any, result: Any) -> Any:
        """Stamp a debate verdict onto a step result without hiding it."""
        stamp = {"debate_verdict": result.verdict,
                 "debate_score": round(result.score, 1),
                 "debate_reason": result.reason}
        if isinstance(handler_result, dict):
            return {**handler_result, **stamp}
        return {"output": handler_result, **stamp}

    def _model_critic(self, artifact: WorkArtifact,
                      rubric: tuple[str, ...]) -> Critique:
        """Default critic: grades the artifact with the brain.

        Only used when a router exists (checked by the caller); the
        no-router path degrades to an explicit request_changes instead of
        crashing the debate contract.
        """
        router = getattr(self.context, "router", None) if self.context is not None else None
        if router is None:
            return Critique(verdict="request_changes", score=0.0,
                            notes="no model available for the critic")
        from ..llm.base import Message, SamplingParams

        rubric_lines = "\n".join(f"- {r}" for r in rubric)
        response = brain_for(self.context).chat(
            [
                Message.system(
                    "You are a ruthless critic reviewing an agent's work. "
                    "Grade it against this rubric:\n" + rubric_lines +
                    "\nReply with ONLY a JSON object: "
                    '{"verdict": "approve|request_changes|reject", '
                    '"score": 0-100, "notes": "...", '
                    '"issues": [{"id": "i1", "severity": "critical|major|minor", '
                    '"location": "...", "detail": "..."}]}'),
                Message.user(f"Work summary: {artifact.summary}\n\n"
                             f"Content:\n{_stringify(artifact.content)[:6000]}"),
            ],
            SamplingParams(temperature=0.1, max_tokens=800, json_mode=True),
        task_kind="chat")
        if not response.ok:
            return Critique(verdict="request_changes", score=0.0,
                            notes="critic model call failed: "
                                  f"{getattr(response, 'error', 'unknown')}")
        data = _extract_json(response.text or "")
        if not isinstance(data, dict):
            return Critique(verdict="request_changes", score=0.0,
                            notes="critic returned unparseable output")
        verdict = str(data.get("verdict") or "request_changes")
        if verdict not in {"approve", "request_changes", "reject"}:
            verdict = "request_changes"
        issues: list[Issue] = []
        for raw in (data.get("issues") or [])[:12]:
            if not isinstance(raw, dict):
                continue
            issues.append(Issue(
                id=str(raw.get("id") or f"i{len(issues) + 1}"),
                severity=str(raw.get("severity") or "minor"),
                location=str(raw.get("location") or ""),
                detail=str(raw.get("detail") or "")))
        try:
            score = float(data.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        return Critique(verdict=verdict, issues=issues, score=score,
                        notes=str(data.get("notes") or ""))

    # ── run-state persistence ────────────────────────────────────────────
    def _persist_run_state(self) -> None:
        """Snapshot plan + task states to the checkpoint store.

        Called from :meth:`_checkpoint`; best-effort and never raises —
        persistence must not break a run.
        """
        store = getattr(self, "_run_checkpoint_store", None)
        graph = getattr(self, "_run_graph", None)
        plan = getattr(self, "_run_plan", None)
        if store is None or graph is None or plan is None:
            return
        try:
            tasks: dict[str, Any] = {}
            for task in graph.tasks.values():
                tasks[task.name] = {
                    "state": task.state.value,
                    "result": getattr(task, "result", None),
                    "error": task.error,
                    "attempts": task.attempts,
                }
            payload = {
                "goal": self._run_goal,
                "rationale": plan.rationale,
                "steps": [
                    {
                        "name": s.name, "goal": s.goal, "role": s.role,
                        "kind": s.kind.value, "depends_on": s.depends_on,
                        "payload": s.payload,
                    }
                    for s in plan.steps
                ],
                "tasks": tasks,
                "settled": self._settled,
            }
            # CheckpointStore.save_state coerces to JSON-safe itself.
            outcome = store.save_state(self._run_id, payload,
                                       label=f"checkpoint@{self._settled}")
            if not outcome.get("ok"):
                _log.debug("run-state snapshot failed: %s",
                           outcome.get("error"))
        except Exception as exc:  # noqa: BLE001 - persistence never breaks a run
            _log.debug("run-state snapshot crashed: %s", exc)

    @staticmethod
    def _restore_task_states(graph: TaskGraph,
                             states: dict[str, Any]) -> int:
        """Mark tasks DONE/FAILED/SKIPPED from a snapshot. Returns count."""
        restored = 0
        for task in graph.tasks.values():
            saved = states.get(task.name)
            if not isinstance(saved, dict):
                continue
            state = str(saved.get("state") or "")
            error = str(saved.get("error") or "")
            try:
                attempts = int(saved.get("attempts") or 0)
            except (TypeError, ValueError):
                attempts = 0
            task.attempts = attempts
            if state == TaskState.DONE.value:
                task.result = saved.get("result")
                task.mark_done(task.result)
                restored += 1
            elif state == TaskState.FAILED.value:
                task.mark_failed(error or "failed before checkpoint")
                restored += 1
            elif state in (TaskState.SKIPPED.value, TaskState.CANCELLED.value):
                task.state = TaskState.SKIPPED
                task.error = error or "skipped before checkpoint"
                task.finished_at = time.time()
                restored += 1
        return restored

    @staticmethod
    def _recount(graph: TaskGraph, report: ExecutionReport) -> ExecutionReport:
        counts = graph.counts()
        report.done = counts.get(TaskState.DONE.value, 0)
        report.failed = counts.get(TaskState.FAILED.value, 0)
        report.skipped = counts.get(TaskState.SKIPPED.value, 0)
        report.cancelled = counts.get(TaskState.CANCELLED.value, 0)
        report.results = graph.results()
        report.failures = graph.failures()
        return report

    # ── mid-flight plan re-evaluation (wave F2) ─────────────────────────────
    def _checkpoint(self, task: Task) -> None:
        """Executor ``on_task_done`` hook: reassess the remaining plan.

        Runs every ``checkpoint_every`` settled tasks, and always on a
        task failure.  The decision is recorded on the run's result and
        in the bounded :attr:`reevaluation_log`; non-``continue``
        decisions are logged, emitted on the event bus, and persisted to
        the router telemetry so ``nm mind`` can show them.  Never raises.
        """
        try:
            self._settled += 1
            graph = getattr(self, "_run_graph", None)
            if graph is None:
                return
            failed = task.state is TaskState.FAILED
            if not failed and self._settled % self.checkpoint_every:
                return
            evaluation = self.reevaluate(self._run_goal, graph, trigger=task)
        except Exception as exc:  # noqa: BLE001 — a checkpoint must not kill the run
            _log.warning("plan checkpoint failed: %s", exc)
            return
        self._run_reevaluations.append(evaluation)
        self.reevaluation_log.append(evaluation)
        # Persist run state at every checkpoint when a store is wired, so
        # a dead run can resume from here instead of restarting.
        self._persist_run_state()
        if evaluation.action == "continue":
            _log.debug("plan checkpoint @%s: %s",
                       evaluation.at_task, evaluation.reason)
            return
        _log.info("plan %s @%s: %s (affected: %s)",
                  evaluation.action, evaluation.at_task, evaluation.reason,
                  ",".join(evaluation.affected) or "-")
        self._emit_reevaluation(evaluation)

    def reevaluate(self, goal: str, graph: TaskGraph, *,
                   trigger: Task | None = None) -> Reevaluation:
        """Reassess the remaining plan against current state.

        Rules, in order of severity:

        1. **abort** — failure cascade: at least 2 failures and at least
           half of the settled steps failed.  "Failed" means the FAILED
           state *or* a DONE step whose result carries error evidence —
           a step that reports ``{"error": ...}`` in its result failed
           just as loudly as one that raised.  The plan's assumptions
           look invalid, so every non-terminal step is cancelled (the
           executor sees the cancelled graph and exits promptly).
        2. **revise** — a settled task's result carried an explicit
           ``revise_plan`` directive
           (``{"drop": [...step names...], "note": "..."}`` or
           ``{"abort": "reason"}``); the named remaining steps are
           dropped, or the run aborted.
        3. **abort** — the reasoning layer's ``course_correct`` returned a
           ``stop: ...`` pivot for the failed trigger task.
        4. **trim** — a remaining step's goal is identical (normalized)
           to an already-completed step's goal: it is superseded and
           marked skipped.

        Rules 2 and 4 can both apply in one pass; the returned action is
        the more severe one (``revise`` over ``trim``).  Otherwise the
        plan is still valid and ``continue`` is recorded with the
        evidence.  Applies real graph mutations — never advisory-only.
        """
        started = time.perf_counter()
        at = trigger.name if trigger is not None else ""
        settled = [t for t in graph.tasks.values()
                   if t.state in (TaskState.DONE, TaskState.FAILED)]
        # A DONE step whose result carries error evidence counts as failed:
        # through run() such results are converted to FAILED up front, but
        # reevaluate() is also called on hand-built graphs, and a result
        # that contradicts the plan's premise must trip the cascade rule.
        failed = [t for t in settled if not _step_succeeded(t)]
        remaining = [t for t in graph.tasks.values() if not t.is_terminal]

        def _finish(action: str, reason: str,
                    affected: list[str]) -> Reevaluation:
            return Reevaluation(
                action=action, reason=reason, affected=affected, at_task=at,
                seconds=time.perf_counter() - started)

        # 1) failure cascade → abort
        if len(failed) >= 2 and len(failed) / max(1, len(settled)) >= 0.5:
            names = [t.name for t in remaining]
            reason = (f"{len(failed)} of {len(settled)} settled steps failed "
                      f"— the plan's assumptions look invalid")
            cancelled = graph.cancel(reason)
            return _finish(
                "abort",
                f"{reason}; cancelled {cancelled} remaining step(s)", names)

        # 2) explicit handler directives → revise (or abort)
        revised: list[str] = []
        revised_note = ""
        for task in settled:
            directive = _revise_directive(getattr(task, "result", None))
            if not directive:
                continue
            stop = StopDirective.from_mapping(directive)
            if stop is not None:
                why = stop.reason
                names = [t.name for t in remaining]
                graph.cancel(why)
                return _finish(
                    "abort",
                    f"step {task.name!r} signalled abort: {why}", names)
            drops = directive.get("drop") or []
            if isinstance(drops, str):
                drops = [drops]
            note = str(directive.get("note") or "").strip()[:300]
            for name in drops:
                candidate = graph.get(str(name))
                if candidate is not None and not candidate.is_terminal:
                    candidate.state = TaskState.SKIPPED
                    candidate.error = (
                        f"plan revised mid-flight by {task.name!r}"
                        + (f": {note}" if note else ""))
                    candidate.finished_at = time.time()
                    revised.append(candidate.name)
            if revised:
                revised_note = note

        # 3) reasoning-layer stop signal → abort
        if trigger is not None and trigger.state is TaskState.FAILED:
            pivot = self._course_correct_pivot(trigger)
            if pivot is not None:
                names = [t.name for t in remaining]
                graph.cancel(pivot)
                return _finish(
                    "abort",
                    f"reasoning course-correct stop after {trigger.name!r} "
                    f"failed: {pivot}", names)

        # 4) superseded steps → trim
        done_goals = {_norm_goal(t.payload.get("goal", ""))
                      for t in settled if _step_succeeded(t)}
        done_goals.discard("")
        trimmed: list[str] = []
        for task in remaining:
            if task.state is not TaskState.PENDING:
                continue
            if _norm_goal(task.payload.get("goal", "")) in done_goals:
                task.state = TaskState.SKIPPED
                task.error = ("superseded: an identical goal already "
                              "completed earlier in this run")
                task.finished_at = time.time()
                trimmed.append(task.name)

        if revised:
            return _finish(
                "revise",
                f"step(s) {', '.join(revised)} dropped mid-flight"
                + (f": {revised_note}" if revised_note else ""),
                revised)
        if trimmed:
            return _finish(
                "trim",
                f"{len(trimmed)} remaining step(s) superseded — an identical "
                f"goal already completed", trimmed)
        return _finish(
            "continue",
            f"plan still valid: {len(remaining)} step(s) remaining, "
            f"{len(failed)} failed of {len(settled)} settled", [])

    def _course_correct_pivot(self, task: Task) -> str | None:
        """Ask the reasoning layer whether the approach itself is wrong.

        Returns the ``stop: ...`` pivot text when ``course_correct``
        says the current approach should stop, else None.  Never raises;
        the deterministic signals work with no model at all.
        """
        try:
            from .reasoning import ReasoningAgent

            agent = ReasoningAgent(self.context)
            # Feed the failed attempt into the failure ledger BEFORE the
            # consult, so course-correction (here and on later attempts)
            # sees task-level failures — a step that failed without a
            # tool exception otherwise never reaches the ledger the
            # signals read. Best-effort bookkeeping; never raises.
            agent.record_outcome("orchestrator", task.name, False,
                                 task.error or "")
            verdict = agent.course_correct(
                task.error or task.name, attempts=max(1, task.attempts))
        except Exception as exc:  # noqa: BLE001 — advisory, never fatal
            _log.debug("course-correct consult failed: %s", exc)
            return None
        if not isinstance(verdict, dict) or not verdict.get("should_pivot"):
            return None
        pivot = str(verdict.get("pivot") or "").strip()
        # Doc 18 G8: the legacy text prefix parses into the typed
        # StopDirective at this one seam; to_text() renders the
        # verbatim legacy string back for the text consumers.
        stop = StopDirective.from_text(pivot)
        return stop.to_text() if stop is not None else None

    def _emit_reevaluation(self, evaluation: Reevaluation) -> None:
        """Make a non-``continue`` decision visible: event bus + telemetry.

        Never raises — observability must not break the run.
        """
        if self.context is None:
            return
        try:
            self.context.emit(
                "plan.reevaluated", action=evaluation.action,
                reason=evaluation.reason, affected=evaluation.affected,
                at_task=evaluation.at_task, goal=self._run_goal)
        except Exception:  # noqa: BLE001 - telemetry never breaks a run
            pass
        try:
            from ..storage import router_telemetry

            router_telemetry.record_reevaluation(
                getattr(self.context, "db", None), evaluation.action,
                evaluation.reason, goal=self._run_goal)
        except Exception:  # noqa: BLE001 - telemetry never breaks a run
            _log.debug("reevaluation telemetry write failed", exc_info=True)

    def _default_handler(self, task: Task) -> Any:
        """Delegate to the agent registered for this task's role.

        Every role resolves: ``coding`` keeps the real
        CodingRoleAgent (via ``tools.agent_for``); every other role
        gets a generic RoleAgent bound to its locked RoleSpec
        allowlist — from the wired RoleRegistry when one is passed,
        else the process default registry (production callers pass
        no registry, and previously every non-coding step fell
        through to ``{"status": "no handler"}`` and settled as a
        SUCCESS). Unknown roles resolve to the safe read-only
        ``execution`` spec, never full tool access. Only a run with
        no context at all has no handler — and that result carries
        an ``error`` so dispatch fails the step honestly.
        """
        if self.context is not None:
            tools = getattr(self.context, "tools", None)
            if task.role in ("coding", "coder"):
                agent_factory = getattr(tools, "agent_for", None)
                if callable(agent_factory):
                    agent = agent_factory("coding")
                    if agent is not None:
                        return agent.run(task.payload).output
            elif self.roles is None:
                # No wired registry: the tools seam resolves RoleSpec
                # roles too (tools.agents.agent_for); fall through to
                # the default registry when it has no answer.
                agent_factory = getattr(tools, "agent_for", None)
                if callable(agent_factory):
                    agent = agent_factory(task.role)
                    if agent is not None:
                        return agent.run(task.payload).output
            registry = self.roles or default_registry()
            spec = registry.resolve(task.role)
            agent = RoleAgent(self.context, spec, registry=tools)
            return agent.run(task.payload).output
        return {"task": task.name, "goal": task.payload.get("goal", ""),
                "status": "no handler",
                "error": f"no handler for role {task.role!r}: "
                         "orchestrator has no context"}

    def _record_role(self, role: str, seconds: float, *,
                     ok: bool, denials: int) -> None:
        """Prompt 02: per-role telemetry for stats() and the event bus."""
        entry = self._role_stats.setdefault(
            role, {"tasks": 0, "ok": 0, "failed": 0,
                   "seconds": 0.0, "denials": 0})
        entry["tasks"] += 1
        entry["ok" if ok else "failed"] += 1
        entry["seconds"] = round(entry["seconds"] + seconds, 3)
        entry["denials"] += denials
        if self.context is not None:
            try:
                self.context.emit(
                    "swarm.task_done", role=role, ok=ok,
                    seconds=round(seconds, 3), denials=denials)
            except Exception:  # noqa: BLE001 - telemetry never breaks dispatch
                pass

    # ── aggregation & reflection ─────────────────────────────────────────────
    def _aggregate(self, goal: str, graph: TaskGraph) -> str:
        """Compose the final answer from completed step outputs."""
        router = getattr(self.context, "router", None) if self.context is not None else None
        results = {name: _stringify(value) for name, value in graph.results().items()}
        if router is None or not results:
            parts = [f"## {name}\n{value}" for name, value in results.items()]
            return "\n\n".join(parts) if parts else "(no steps completed)"

        from ..llm.base import Message, SamplingParams

        digest = "\n\n".join(f"[{name}]\n{value[:2000]}" for name, value in results.items())
        response = brain_for(self.context).chat(
            [
                Message.system("Combine the step outputs into one coherent answer. Be concise."),
                Message.user(f"Goal: {goal}\n\nStep outputs:\n{digest}"),
            ],
            SamplingParams(temperature=0.3, max_tokens=2048),
        task_kind="plan")
        return response.text if response.ok else "\n\n".join(f"## {k}\n{v}" for k, v in results.items())

    def reflect(
        self, goal: str, graph: TaskGraph, report: ExecutionReport
    ) -> tuple[float, list[str]]:
        """Score the run and extract lessons. Persists them to memory.

        The score is mostly mechanical (did the steps succeed?) with a model-based
        adjustment when one is available — a purely model-judged score is not
        trustworthy enough to drive promotion decisions.
        """
        total = len(graph) or 1
        base = report.done / total
        if report.failed:
            base *= 0.5
        lessons: list[str] = []

        router = getattr(self.context, "router", None) if self.context is not None else None
        if router is not None:
            from ..llm.base import Message, SamplingParams

            failures = "; ".join(f"{k}: {v[:120]}" for k, v in report.failures.items()) or "none"
            response = brain_for(self.context).chat(
                [
                    Message.user(
                        f"Goal: {goal}\nCompleted: {report.done}/{total}\nFailures: {failures}\n"
                        "Reply with one or two concrete lessons, each on its own line."
                    )
                ],
                SamplingParams(temperature=0.2, max_tokens=512),
            task_kind="plan")
            if response.ok and response.text.strip():
                lessons = [
                    line.strip("-• ").strip()
                    for line in response.text.strip().splitlines()
                    if line.strip()
                ][:4]

        if report.failures and not lessons:
            lessons = [f"step {name!r} failed: {error[:120]}" for name, error in list(report.failures.items())[:3]]

        score = round(min(1.0, max(0.0, base)), 3)
        memory = getattr(self.context, "memory", None) if self.context is not None else None
        if memory is not None and lessons:
            try:
                memory.remember(
                    f"Mission {goal[:80]!r} scored {score}. Lessons: " + " | ".join(lessons),
                    kind="lesson",
                    importance=max(0.4, score),
                    source="reflector",
                )
            except Exception as exc:  # noqa: BLE001 - reflection must not fail the mission
                _log.debug("could not persist reflection: %s", exc)
        return score, lessons

    # ── reporting ────────────────────────────────────────────────────────────
    def stats(self) -> dict[str, Any]:
        runs = len(self.history)
        roles = {}
        for role, entry in self._role_stats.items():
            tasks = entry["tasks"] or 1
            roles[role] = {
                "tasks": entry["tasks"],
                "success_rate": round(entry["ok"] / tasks, 3),
                "avg_seconds": round(entry["seconds"] / tasks, 3),
                "denials": entry["denials"],
            }
        return {
            "runs": runs,
            "successes": sum(1 for r in self.history if r.ok),
            "avg_score": round(sum(r.score for r in self.history) / runs, 3) if runs else 0.0,
            "avg_seconds": round(sum(r.seconds for r in self.history) / runs, 3) if runs else 0.0,
            "supervisor": self.supervisor.snapshot(),
            "roles": roles,
            "tool_denials": sum(e["denials"] for e in self._role_stats.values()),
            "reevaluations": _reevaluation_summary(self.reevaluation_log),
        }


def _result_denials(result: Any) -> int:
    """Best-effort denial count from a handler's return value."""
    if result is None:
        return 0
    denials = getattr(result, "denials", None)
    if isinstance(denials, (int, float)):
        return int(denials)
    if isinstance(result, dict):
        value = result.get("denials", 0)
        return int(value) if isinstance(value, (int, float)) else 0
    return 0


def _norm_goal(text: Any) -> str:
    """Normalize a step goal for duplicate detection."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def _step_succeeded(task: Task) -> bool:
    """A DONE task whose result carries no error evidence."""
    if task.state is not TaskState.DONE:
        return False
    result = getattr(task, "result", None)
    return not (isinstance(result, dict) and result.get("error"))


def _plan_model_failure_reason(response: Any) -> str:
    """Name what failed when the planner model call fails.

    Keeps the router's whole attempt chain — every provider that failed,
    in order — so the surfaced degradation names names instead of a bare
    "something went wrong".  Tolerates duck-typed routers (tests, stubs)
    that only set ``error``.
    """
    detail = getattr(response, "error", "") or "unknown error"
    reason = f"model call failed ({detail})"
    provider = getattr(response, "provider", "") or ""
    model = getattr(response, "model", "") or ""
    who = provider or model
    if who:
        reason += f" [provider: {who}]"
    chain = getattr(response, "fallback_note", "") or ""
    if chain and chain not in reason:
        reason += f" — {chain}"
    return reason


def _plan_from_state(goal: str, raw_steps: list[Any],
                     rationale: str = "") -> OrchestratorPlan:
    """Rebuild a :class:`OrchestratorPlan` from a checkpoint snapshot's step dicts.

    Tolerates the enriched step shape written by
    :meth:`MasterOrchestrator._persist_run_state` (name/goal/role/kind/
    depends_on/payload) and the leaner :meth:`OrchestratorPlanStep.to_dict` shape.
    """
    steps: list[OrchestratorPlanStep] = []
    for entry in raw_steps:
        if not isinstance(entry, dict):
            continue
        kind_raw = str(entry.get("kind") or "io").lower()
        try:
            kind = TaskKind(kind_raw)
        except ValueError:
            kind = TaskKind.IO
        deps = entry.get("depends_on") or []
        payload = entry.get("payload")
        steps.append(OrchestratorPlanStep(
            name=str(entry.get("name") or f"step{len(steps) + 1}"),
            goal=str(entry.get("goal") or ""),
            role=str(entry.get("role") or "execution"),
            kind=kind,
            depends_on=[str(d) for d in deps] if isinstance(deps, list) else [],
            payload=dict(payload) if isinstance(payload, dict) else {},
        ))
    return OrchestratorPlan(goal=goal, steps=steps, rationale=rationale)


def _named_step_error(task: Task, handler: Callable, cause: Any) -> NoMoralsError:
    """Wrap a step failure so the surfaced error names the step, its role,
    and the handler/tool behind it.

    The original error's ``code``/``retryable`` classification is preserved
    on the wrapper, so downstream retry and routing logic still sees the
    real failure kind — only the message gains its attribution.
    """
    name = getattr(handler, "__name__", None) or type(handler).__name__
    if isinstance(cause, BaseException):
        original = classify(cause)
        detail = f"{type(cause).__name__}: {original.message}"
        code, retryable = original.code, original.retryable
    else:
        detail, code, retryable = str(cause), "step.reported_error", False
    return NoMoralsError(
        f"step {task.name!r} (role {task.role!r}, handler {name}) failed: {detail}",
        code=code,
        retryable=retryable,
    )


def _revise_directive(result: Any) -> dict[str, Any] | None:
    """Extract a handler's explicit mid-flight plan directive.

    A task handler may return ``{"revise_plan": {"drop": [...],
    "note": "..."}}`` to drop remaining steps, or
    ``{"revise_plan": {"abort": "reason"}}`` to stop the run.  Anything
    else (including non-dict results) is not a directive.
    """
    if isinstance(result, dict):
        directive = result.get("revise_plan")
        if isinstance(directive, dict):
            return directive
    return None


def _reevaluation_summary(log: deque[Reevaluation]) -> dict[str, Any]:
    """Aggregate the bounded re-evaluation log for stats()."""
    entries = list(log)
    last = entries[-1].to_dict() if entries else None
    return {
        "total": len(entries),
        "aborts": sum(1 for e in entries if e.action == "abort"),
        "revises": sum(1 for e in entries if e.action == "revise"),
        "trims": sum(1 for e in entries if e.action == "trim"),
        "last": last,
    }


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(value)
