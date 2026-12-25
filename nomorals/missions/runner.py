"""Mission execution: plan, run, checkpoint, resume, reflect.

The contract is that a mission survives ``kill -9``. That is achieved by writing
progress to SQLite after *every* step, and by deriving "what is left to do" from
persisted state rather than from anything held in memory. On restart the runner
loads the latest checkpoint and continues from the first incomplete step.

Execution is dependency-aware and canonical (wave 17): every plan is
the ONE plan verdict (``nomorals.planning.verdict``) compiled to the
core ``TaskGraph`` — missions execute on that graph, never on a
private topo sort. Steps run in graph levels with independent steps
in parallel on farm lanes (owner missions on the reserved lane); a
cycle or dangling dependency fails fast at plan time, a failed step
blocks its dependents, and per-step
policies (``optional`` for degraded mode, ``on_failure: continue`` vs
``fail_fast``) decide what a failure means.  A fail-fast failure triggers
one replanning attempt (bounded, policy-gated) before the mission dies;
a terminal failure escalates to the owner with the evidence.

Two consequences worth stating:

- **A step may run twice.** If the process dies after a step completes but before
  the checkpoint lands, that step repeats. Steps must therefore be idempotent, or
  explicitly record their own completion. At-least-once is the honest guarantee;
  exactly-once would need distributed transactions we do not have.
- **Budget is persisted, not accumulated.** A mission cannot launder its budget by
  crashing and restarting, because spent wall-clock and tokens live in the row.
"""

from __future__ import annotations

import importlib
import json
import os
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..agents.autonomy_ledger import record_ledger
from ..agents.orchestrator import MasterOrchestrator
from ..core.errors import NoMoralsError, ValidationError, classify
from ..core.events import Event, global_bus
from ..core.logging_setup import get_logger
from ..core.tasks import TaskKind
from .mission import (
    Mission,
    MissionStatus,
    MissionStore,
    _process_alive,
    _stale_heartbeat_after,
    mission_liveness,
    step_role_problem,
    validate_plan_roles,
)
from .idempotency import (
    IdempotencyStore,
    dedupe,
    idempotency_key,
    step_idempotency_key,
)
from .progress import (
    STALL_AFTER_FAILURES,
    MissionMilestones,
    StallCode,
    clear_stall,
    record_stall,
    render_result_card,
)

__all__ = [
    "StepOutcome",
    "MissionResult",
    "MissionRunner",
    "render_plan_text",
    "ERROR_TRANSIENT",
    "ERROR_RATE_LIMIT",
    "ERROR_SERVER",
    "ERROR_PERMANENT",
]

_log = get_logger(__name__)

#: Health-watchdog default: a live mission with no fresh checkpoint *and* no
#: fresh heartbeat for this long counts as stuck (see ``MissionRunner.health``).
STUCK_AFTER_SECONDS = 1800.0

#: Per-step failure policies (read from ``step.payload``).
ON_FAILURE_FAIL_FAST = "fail_fast"
ON_FAILURE_CONTINUE = "continue"


def _step_policy(step: Any) -> dict[str, Any]:
    """Execution policy for one plan step, from ``step.payload``.

    * ``optional`` (bool): a failed optional step degrades instead of
      failing the mission — recorded, skipped, the mission continues and
      can still complete.
    * ``on_failure``: ``"fail_fast"`` (default — stop the mission, then
      try replanning) or ``"continue"`` (record the failure and keep
      going; the mission still ends FAILED, but later steps get a
      chance).
    * ``retries`` (int, default 0): how many *extra* attempts a failed
      step gets before the failure policy engages. Retries only fire for
      retryable errors (see ``retry_on``); attempts are counted in
      ``mission.state["step_attempts"]`` so a resumed mission keeps its
      retry budget. Capped at 10.
    * ``retry_backoff_s`` (float): base backoff between attempts;
      the actual delay is ``base * 2**(attempt-1)`` with full jitter,
      capped at 300s. Defaults to 2.0s when ``retries`` is set.
    * ``retry_on``: ``"transient"`` (default — retry only errors that
      look transient: timeouts, 429/5xx, connection resets),
      ``"any"`` (retry every failure except explicit non-retryable
      ones), or ``"none"`` (never retry; same as ``retries: 0``).
    * ``timeout_s`` (float, default 0 = none): hard per-step deadline.
      A step that overruns is recorded as failed ("timed out") so the
      mission — and the retry policy — can move on. The abandoned agent
      thread keeps running as a daemon; this is stated in the outcome,
      never hidden.
    * ``schedule_timeout_s`` (float, default 0 = none): how long a step may
      wait for an execution slot before it fails ("queued too long").
      Temporal's schedule-to-start timeout. Matters when ``max_parallel``
      batches queue steps; sequential runs rarely hit it.
    * ``needs_approval`` (bool, default False): a human-in-the-loop gate.
      When the step is reached the run *pauses* (mission → PAUSED, stall
      ``blocked_on_approval``) and waits for
      ``MissionRunner.approve(mission_id, approved)`` — the Temporal-signal
      pattern for approval workflows. The approval decision is persisted,
      so a crash while paused loses nothing.
    * ``compensate`` (str, default ""): how to undo this step if a *later*
      step fails — the orchestrated-saga pattern. On terminal failure the
      runner runs each completed step's compensation in reverse order.
      Compensations must be idempotent (they run under idempotency keys
      when a store is attached); a failed compensation is recorded, never
      fatal to teardown.
    """
    payload = getattr(step, "payload", None) or {}
    if not isinstance(payload, dict):
        payload = {}
    on_failure = str(payload.get("on_failure") or ON_FAILURE_FAIL_FAST).strip().lower()
    if on_failure not in {ON_FAILURE_FAIL_FAST, ON_FAILURE_CONTINUE}:
        on_failure = ON_FAILURE_FAIL_FAST
    retry_on = str(payload.get("retry_on") or "transient").strip().lower()
    if retry_on not in {"transient", "any", "none"}:
        retry_on = "transient"
    try:
        retries = int(payload.get("retries") or 0)
    except (TypeError, ValueError):
        retries = 0
    retries = max(0, min(10, retries))
    if retry_on == "none":
        retries = 0
    try:
        backoff = float(payload.get("retry_backoff_s") or 0.0)
    except (TypeError, ValueError):
        backoff = 0.0
    backoff = max(0.0, min(300.0, backoff))
    if retries and backoff <= 0.0:
        backoff = 2.0
    # H-7: an absent timeout_s takes the default bound (300s); an
    # explicit 0 opts out (no timeout, the old behaviour).
    _raw_timeout = payload.get("timeout_s")
    if _raw_timeout is None:
        timeout_s = DEFAULT_AGENT_STEP_TIMEOUT_S
    else:
        try:
            timeout_s = float(_raw_timeout)
        except (TypeError, ValueError):
            timeout_s = DEFAULT_AGENT_STEP_TIMEOUT_S
    timeout_s = max(0.0, timeout_s)
    try:
        schedule_timeout_s = float(payload.get("schedule_timeout_s") or 0.0)
    except (TypeError, ValueError):
        schedule_timeout_s = 0.0
    schedule_timeout_s = max(0.0, schedule_timeout_s)
    compensate = str(payload.get("compensate") or "").strip()
    return {
        "optional": bool(payload.get("optional")),
        "on_failure": on_failure,
        "retries": retries,
        "retry_backoff_s": backoff,
        "retry_on": retry_on,
        "timeout_s": timeout_s,
        "schedule_timeout_s": schedule_timeout_s,
        "needs_approval": bool(payload.get("needs_approval")),
        "compensate": compensate,
    }


#: Error-text markers that classify a step failure as transient (worth a
#: retry). A ``ValidationError``-prefixed detail is never retried: bad
#: arguments fail the same way every time.
_TRANSIENT_MARKERS = (
    "timeout", "timed out", "deadline exceeded", "rate limit",
    "ratelimited", "429", "502", "503", "504", "temporarily",
    "temporary failure", "connection reset", "connection refused",
    "connection aborted", "network unreachable", "network is unreachable",
    "econnreset", "econnrefused", "socket timeout", "broken pipe",
    "service unavailable", "overloaded", "try again",
)
_RATE_LIMIT_MARKERS = (
    "rate limit", "ratelimited", "429", "too many requests",
    "quota exceeded", "slow down",
)
_SERVER_ERROR_MARKERS = (
    "500", "502", "503", "504", "internal error", "bad gateway",
    "service unavailable", "overloaded",
)
_NONRETRYABLE_PREFIXES = ("ValidationError:",)

#: Error classes (adaptive-retry practice: rate_limit gets gentler,
#: longer backoff than a plain transient blip).
ERROR_TRANSIENT = "transient"

#: Default per-step agent timeout (H-7): a step with no explicit
#: ``timeout_s`` in its policy runs under this bound instead of
#: running forever. An explicit ``timeout_s: 0`` in the step policy
#: opts out (no timeout); an absent key takes this default.
DEFAULT_AGENT_STEP_TIMEOUT_S = 300.0

#: Sentinel for MissionRunner's ``idempotency`` parameter: omitted
#: (default) -> build an IdempotencyStore from the context db
#: (dedupe ON by default); ``None`` -> explicit opt-out (the old
#: always-execute path); a store -> that store.
_IDEMPOTENCY_UNSET = object()
ERROR_RATE_LIMIT = "rate_limit"
ERROR_SERVER = "server_error"
ERROR_PERMANENT = "permanent"


def _classify_error(detail: str) -> str:
    """Classify a step failure: transient | rate_limit | server_error |
    permanent. Never raises."""
    text = str(detail or "")
    for prefix in _NONRETRYABLE_PREFIXES:
        if text.startswith(prefix):
            return ERROR_PERMANENT
    lowered = text.lower()
    if any(m in lowered for m in _RATE_LIMIT_MARKERS):
        return ERROR_RATE_LIMIT
    if any(m in lowered for m in _SERVER_ERROR_MARKERS):
        return ERROR_SERVER
    if any(m in lowered for m in _TRANSIENT_MARKERS):
        return ERROR_TRANSIENT
    return ERROR_PERMANENT


def _retryable(detail: str, policy: dict[str, Any]) -> bool:
    """True when a failed attempt may be retried under ``policy``.

    ``"any"`` retries every failure except explicit non-retryable ones
    (the ``ValidationError:`` prefix — bad arguments fail identically
    every time). ``"transient"`` (default) retries only classified
    transient / rate-limit / server-error failures.
    """
    mode = policy.get("retry_on", "transient")
    if mode == "none":
        return False
    text = str(detail or "")
    for prefix in _NONRETRYABLE_PREFIXES:
        if text.startswith(prefix):
            return False
    if mode == "any":
        return True
    error_class = _classify_error(detail)
    return error_class in {ERROR_TRANSIENT, ERROR_RATE_LIMIT, ERROR_SERVER}


_RETRY_AFTER_RE = None


def _retry_after_seconds(detail: str) -> float:
    """Parse a server-asked delay from the error text.

    Production SDKs honor ``Retry-After`` instead of computing backoff —
    the server knows when it will recover. Matches ``retry-after: 12``,
    ``retry after 12s``, ``retry in 30 seconds``. Returns 0.0 when the
    text carries no usable hint. Never raises.
    """
    import re

    global _RETRY_AFTER_RE
    if _RETRY_AFTER_RE is None:
        _RETRY_AFTER_RE = re.compile(
            r"retry[\s\-]*after[\s:]+(\d+(?:\.\d+)?)\s*"
            r"(s(?:ec(?:ond)?s?)?|m(?:in(?:ute)?s?)?)?",
            re.IGNORECASE,
        )
    try:
        match = _RETRY_AFTER_RE.search(str(detail or ""))
    except Exception:  # noqa: BLE001
        return 0.0
    if not match:
        return 0.0
    try:
        value = float(match.group(1))
    except (TypeError, ValueError):
        return 0.0
    unit = (match.group(2) or "s").lower()
    if unit.startswith("m"):
        value *= 60.0
    return max(0.0, min(600.0, value))


def _backoff_delay(policy: dict[str, Any], attempt_no: int,
                   error_class: str = ERROR_TRANSIENT) -> float:
    """Full-jitter exponential backoff (AWS Architecture Blog canonical
    form): ``sleep = random_between(0, min(cap, base * 2 ** attempt))``.

    ``rate_limit`` errors get a 3x multiplier — hammering a throttled
    provider on the standard curve is how you turn a 429 into a ban.
    Capped at 300s. ``retry_after_s`` in the policy overrides the computed
    delay (server-asked wait wins).
    """
    override = float(policy.get("retry_after_s") or 0.0)
    if override > 0:
        return min(600.0, override)
    base = max(0.0, float(policy.get("retry_backoff_s") or 0.0))
    if error_class == ERROR_RATE_LIMIT:
        base *= 3.0
    cap = min(300.0, base * (2.0 ** max(0, attempt_no - 1)))
    return random.uniform(0.0, cap)


def _policy_for_retry(detail: str, policy: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``policy`` with the parsed Retry-After / error class
    folded in, for one backoff computation."""
    retry_after = _retry_after_seconds(detail)
    error_class = _classify_error(detail)
    merged = dict(policy)
    if retry_after > 0:
        merged["retry_after_s"] = retry_after
    merged["_error_class"] = error_class
    return merged


def _topo_levels(steps: list[Any]) -> list[list[Any]]:
    """Group plan steps into dependency levels via the canonical graph.

    Wave 17: the plan compiles to the ONE verdict + core TaskGraph;
    levels are read off that graph. Every step in level N may run
    only after all steps in levels < N completed; steps inside one
    level are independent and keep plan order (deterministic settle).

    Raises :class:`ValidationError` on an unknown dependency or a
    dependency cycle — a plan that cannot be scheduled must fail at
    plan time, not mid-run.
    """
    from ..planning.verdict import verdict_from_steps
    by_name: dict[str, Any] = {}
    for step in steps:
        name = str(getattr(step, "name", "") or "")
        if not name:
            raise ValidationError("plan step without a name")
        if name in by_name:
            raise ValidationError(f"duplicate plan step name: {name!r}")
        by_name[name] = step
    verdict = verdict_from_steps("missions", "", [
        {"id": s.name, "name": s.name,
         "goal": getattr(s, "goal", ""), "role": getattr(s, "role", ""),
         "kind": getattr(getattr(s, "kind", "io"), "value",
                         getattr(s, "kind", "io")),
         "depends_on": list(getattr(s, "depends_on", None) or []),
         "payload": dict(getattr(s, "payload", None) or {})}
        for s in steps])
    problems = [f for f in verdict.failure_labels
                if f.label in ("unknown_dependency",
                               "dependency_cycle", "duplicate_step")]
    if problems:
        raise ValidationError(problems[0].detail)
    graph = verdict.to_task_graph(name="mission-plan")
    # Levels from the graph itself (topological order grouped by
    # longest dep chain), plan order preserved inside a level.
    order = [s.name for s in steps]
    depth: dict[str, int] = {}
    for task in graph.topological_order():
        depth[task.name] = 1 + max(
            (depth[graph.tasks[d].name] for d in task.deps
             if d in graph.tasks), default=-1)
    if not depth:
        return []
    levels: list[list[Any]] = [[] for _ in range(max(depth.values()) + 1)]
    for name in order:
        levels[depth[name]].append(by_name[name])
    return levels


def _verdict_for_steps(mission: Mission, steps: list[Any], *,
                       producer: str = "orchestrator",
                       plan_error: str = ""):
    """The canonical verdict for a mission's plan steps (wave 17)."""
    from ..planning.verdict import verdict_from_steps
    override = (mission.metadata or {}).get("owner_override")
    return verdict_from_steps(
        producer, mission.goal, [
            {"id": s.name, "name": s.name,
             "goal": getattr(s, "goal", ""),
             "role": getattr(s, "role", ""),
             "kind": getattr(getattr(s, "kind", "io"), "value",
                             getattr(s, "kind", "io")),
             "depends_on": list(getattr(s, "depends_on", None) or []),
             "payload": dict(getattr(s, "payload", None) or {}),
             "owner": bool((mission.metadata or {}).get("owner"))}
            for s in steps],
        plan_error=plan_error, mission_id=mission.id,
        owner_override=override if isinstance(override, dict) else None,
        evidence={"mission_name": mission.name})


def _persist_verdict(mission: Mission, verdict: Any) -> None:
    """Verdict = truth in state; legacy plan = its projection."""
    mission.state["plan_verdict"] = verdict.to_dict()
    mission.state["task_graph"] = {
        "schema": verdict.schema, "status": verdict.status,
        "levels": verdict.levels(),
        "deps": verdict.deps,
    }


def render_plan_text(levels: list[list[Any]], *,
                     warnings: list[str] | None = None) -> str:
    """ASCII dependency tree of plan levels with per-step policies.

    The dry-run / preview face of a plan: which steps run in parallel,
    what each depends on, and which policies ride along — before anything
    executes.
    """
    if not levels:
        return "(empty plan)"
    lines = ["plan:"]
    for index, level in enumerate(levels):
        lines.append(
            f"  level {index} — "
            + ("parallel" if len(level) > 1 else "sequential"))
        for step in level:
            name = str(getattr(step, "name", "") or "step")
            role = str(getattr(step, "role", "") or "")
            policy = _step_policy(step)
            flags: list[str] = []
            if policy["optional"]:
                flags.append("optional")
            if policy["on_failure"] == ON_FAILURE_CONTINUE:
                flags.append("on-failure=continue")
            if policy["retries"]:
                flags.append(f"retries={policy['retries']}")
            if policy["timeout_s"]:
                flags.append(f"timeout={policy['timeout_s']:.0f}s")
            if policy["schedule_timeout_s"]:
                flags.append(f"queue-timeout={policy['schedule_timeout_s']:.0f}s")
            if policy["needs_approval"]:
                flags.append("needs-approval ⏸")
            if policy["compensate"]:
                flags.append("compensate ↩")
            deps = [str(d) for d in (getattr(step, "depends_on", None) or [])]
            bits = f" [{role}]" if role else ""
            if deps:
                bits += f" ← {', '.join(deps)}"
            if flags:
                bits += f" ({'; '.join(flags)})"
            lines.append(f"    • {name}{bits}")
    for warning in warnings or []:
        lines.append(f"  ⚠️ {warning}")
    return "\n".join(lines)


@dataclass
class _RunState:
    """Mutable per-run bookkeeping shared by the sequential and parallel
    level drivers. ``failure`` non-empty means the run is dying;
    ``replanned_levels`` carries the fresh graph after a replan."""

    completed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    steps: list["StepOutcome"] = field(default_factory=list)
    soft_failures: list[str] = field(default_factory=list)
    failure: str = ""
    step_index: int = 0
    replanned_levels: list[list[Any]] | None = None


@dataclass
class StepOutcome:
    """What one iteration of the mission loop produced."""

    step: str
    ok: bool
    detail: str = ""
    seconds: float = 0.0
    tokens: int = 0
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "ok": self.ok,
            "detail": self.detail,
            "seconds": round(self.seconds, 3),
            "tokens": self.tokens,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StepOutcome:
        """Rebuild from :meth:`to_dict` — used when an idempotency hit
        replays a stored step outcome without re-executing the agent."""
        data = data or {}
        payload = data.get("payload")
        return cls(
            step=str(data.get("step") or ""),
            ok=bool(data.get("ok")),
            detail=str(data.get("detail") or ""),
            seconds=float(data.get("seconds") or 0.0),
            tokens=int(data.get("tokens") or 0),
            payload=dict(payload) if isinstance(payload, dict) else {},
        )


@dataclass
class MissionResult:
    """Terminal summary of a mission run."""

    mission_id: str
    status: str
    success: float | None = None
    iterations: int = 0
    steps: list[StepOutcome] = field(default_factory=list)
    resumed_from: str = ""
    lessons: list[str] = field(default_factory=list)
    seconds: float = 0.0
    error: str = ""

    #: Process fallbacks + per-kind step counts (M-15): surfaced in
    #: every ExecutionReport / mission summary so a degraded run is
    #: visible, never silent. ``process_fallbacks`` counts steps whose
    #: executor fell back from a process pool to threads (0 when the
    #: runner never saw one); ``per_kind`` counts steps by plan kind.
    process_fallbacks: int = 0
    per_kind: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == MissionStatus.DONE

    def summary_card(self) -> str:
        """One-glance boxed card of the terminal result (see progress)."""
        return render_result_card(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "status": self.status,
            "ok": self.ok,
            "success": self.success,
            "iterations": self.iterations,
            "steps": [s.to_dict() for s in self.steps],
            "resumed_from": self.resumed_from,
            "lessons": self.lessons,
            "seconds": round(self.seconds, 3),
            "error": self.error,
            "process_fallbacks": self.process_fallbacks,
            "per_kind": dict(self.per_kind),
        }


class MissionRunner:
    """Drives a mission to a terminal state, checkpointing as it goes.

    The loop is deliberately simple: run steps in order, checkpoint after each,
    stop when the budget runs out or a step fails hard. Sophistication lives in
    the orchestrator; the runner's job is durability.
    """

    def __init__(
        self,
        context: Any,
        *,
        store: MissionStore | None = None,
        checkpoint_every: int = 1,
        on_step: Callable[[Mission, StepOutcome], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        milestones: bool = True,
        milestone_reporter: MissionMilestones | None = None,
        idempotency: Any = _IDEMPOTENCY_UNSET,
        artifact_store: Any | None = None,
        orchestrator_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.context = context
        self.store = store or MissionStore(context.db)
        self.checkpoint_every = max(1, checkpoint_every)
        self.on_step = on_step
        self._clock = clock
        # Run claims held by this runner (mission_id -> token), written
        # into the mission row by run() so a second driver — another
        # thread, another process — is refused instead of interleaving
        # whole-row saves and duplicating step side effects.
        self._run_claims: dict[str, str] = {}
        # Iteration-cap bookkeeping for the in-flight run (see run()):
        # the cap counts steps executed by THIS run, not the mission's
        # lifetime counter.
        self._iteration_cap = 0
        self._iteration_baseline = 0
        self._cancel = False
        # Guards shared mutable mission state when steps execute on worker
        # threads (``max_parallel > 1``). The settle phase stays single-
        # threaded; only attempt counting crosses the thread boundary.
        self._exec_lock = threading.Lock()
        # Factory for the planner/executor orchestrator.  Production uses
        # MasterOrchestrator; tests inject a stub so replanning is
        # deterministic.  None = build the real one lazily per use.
        self._orchestrator_factory = orchestrator_factory
        # Idempotency (Wave J, H-7): when set, each step execution is
        # wrapped in ``dedupe`` keyed by (mission, step name, goal,
        # role). A step that already completed is never re-executed on
        # resume/retry — its stored outcome is replayed instead — so a
        # crash between a step's side effects and its checkpoint cannot
        # duplicate them. A step that ran but reported ok=False is
        # recorded as *failed* and may retry. Wired by DEFAULT now:
        # omitted -> a store is built from the context db (opt-out is
        # ``idempotency=None``); a db-less context stays store-less.
        # NOTE (registry change needed, outside this worker's files):
        # destructive tools should additionally REQUIRE an
        # idempotency key at the registry boundary
        # (``nomorals/tools/registry.py`` ``registry.call``) — this
        # runner can only scope its own steps; see the worker report.
        if idempotency is _IDEMPOTENCY_UNSET:
            self.idempotency = self._default_idempotency_store()
        else:
            self.idempotency = idempotency
        # Artifact store for acceptance verification (see _verify_acceptance).
        # Injected in tests; otherwise built lazily from the context db so
        # merely constructing a runner never touches the filesystem.
        self.artifact_store = artifact_store
        # OS control-plane hooks (Wave H2). Plain optional callables — the
        # runner never imports nomorals.os (L6); whoever wires them provides
        # the callables (see nomorals.os.mission_state.attach_runner and
        # nomorals.os.resources.advisor_callable).
        self._os_transition_hook: Callable[..., Any] | None = None
        self._resource_advisor: Callable[..., Any] | None = None
        # Milestone pushes (started / step / stalled / done) go through the
        # existing Notifier — never a parallel channel. ``milestones=False``
        # disables them; ``milestone_reporter`` injects a pre-built one
        # (tests use this for a fake clock + fake gateway).
        if milestone_reporter is not None:
            self.reporter: MissionMilestones | None = milestone_reporter
        elif milestones:
            from .progress import MissionWatchers

            self.reporter = MissionMilestones(
                context, store=self.store,
                watch_store=MissionWatchers(getattr(context, "db", None)))
        else:
            self.reporter = None

    # ── lifecycle ────────────────────────────────────────────────────────────

    def _default_idempotency_store(self) -> IdempotencyStore | None:
        """Build the default IdempotencyStore from the context db.

        Best-effort: a db-less context, or a db that cannot create
        the table, yields None (no dedupe) instead of breaking
        construction — merely constructing a runner never touches
        the filesystem beyond the store's own schema ensure.
        """
        db = getattr(self.context, "db", None)
        if db is None:
            return None
        try:
            return IdempotencyStore(db)
        except Exception as exc:  # noqa: BLE001 - dedupe is best-effort at construction
            _log.debug("mission idempotency store unavailable: %s", exc)
            return None

    def cancel(self, reason: str = "cancelled") -> None:
        """Cooperative cancellation, checked between steps."""
        self._cancel = True
        _log.info("mission cancellation requested: %s", reason)

    # ── milestones & stalls ──────────────────────────────────────────────

    def _heartbeat(self, mission: Mission, *,
                   progress: Any = None) -> None:
        """Liveness marker for ``MissionStore.reconcile``.

        Written when a run starts and after every step. A mission that
        still says "running" with a stale heartbeat and a gone pid is a
        dead runner, not a live mission — reconcile() flips it to failed
        with an explicit reason instead of reporting "running" forever.

        ``progress`` (Temporal-style heartbeat payload) lets a long step
        report *what* it is doing ("4/10 files") instead of just proving
        it is alive — the watchdog and chat see progress, not a pulse.
        """
        hb: dict[str, Any] = {"pid": os.getpid(), "at": time.time()}
        current = mission.state.get("current_step") or ""
        if current:
            hb["step"] = current
        if progress is not None:
            hb["progress"] = progress
        mission.state["heartbeat"] = hb
        # A live driver refreshes its run claim on the same cadence, so
        # the claim's freshness tracks the heartbeat exactly: when the
        # driver dies (thread or process), both go stale together.
        claim = mission.state.get("run_claim")
        if (isinstance(claim, dict)
                and claim.get("token")
                and claim.get("token") == self._run_claims.get(mission.id)):
            claim["at"] = time.time()

    def heartbeat_progress(self, mission_id: str, payload: Any) -> bool:
        """Attach a progress payload to a mission's heartbeat.

        For long steps to report what they're doing between checkpoints.
        Best-effort: returns False when the mission is unknown or the save
        fails — progress telemetry never breaks a run.
        """
        try:
            mission = self.store.get(mission_id)  # raises NotFound when unknown
        except Exception:  # noqa: BLE001
            return False
        try:
            self._heartbeat(mission, progress=payload)
            self.store.save(mission)
            return True
        except Exception:  # noqa: BLE001
            _log.debug("heartbeat progress write failed", exc_info=True)
            return False

    def _report(self, method: str, *args: Any, **kwargs: Any) -> None:
        """Fire a milestone event. Telemetry: never breaks a run."""
        if self.reporter is None:
            return
        try:
            getattr(self.reporter, method)(*args, **kwargs)
        except Exception:  # noqa: BLE001 - milestone pushes are best-effort
            _log.debug("mission milestone %s failed", method, exc_info=True)

    def _emit_bus(self, topic: str, data: dict[str, Any]) -> None:
        """Publish a mission event for other systems (triggers, ledger,
        timeline).  Fail-open: a broken bus never breaks a run."""
        try:
            global_bus.publish(Event(topic=topic, data=data,
                                     source="nomorals.missions.runner"))
        except Exception:  # noqa: BLE001
            _log.debug("mission bus publish %s failed", topic, exc_info=True)

    def _ledger(self, kind: str, mission: Mission, summary: str, *,
                cost_seconds: float = 0.0, cost_tokens: int = 0,
                ok: bool = True, learned: str = "",
                metadata: dict[str, Any] | None = None) -> str:
        """Journal one entry to the unified autonomy ledger. Never raises."""
        try:
            return record_ledger(self.context, "mission", kind, mission.id,
                                 summary, cost_seconds=cost_seconds,
                                 cost_tokens=cost_tokens, ok=ok,
                                 learned=learned,
                                 metadata={"mission": mission.name, **(metadata or {})})
        except Exception:  # noqa: BLE001
            _log.debug("mission ledger write failed", exc_info=True)
            return ""

    def _make_orchestrator(self) -> Any:
        """Deprecated alias for :meth:`_new_orchestrator` (kept for any
        external callers)."""
        return self._new_orchestrator(8)

    def _new_orchestrator(self, max_steps: int) -> Any:
        """The planner/executor.  The injected factory wins (tests);
        otherwise the real MasterOrchestrator with the mission's
        max_steps — the historical default is 8."""
        if self._orchestrator_factory is not None:
            orch = self._orchestrator_factory()
            if hasattr(orch, "max_steps"):
                try:
                    orch.max_steps = max_steps
                except Exception:  # noqa: BLE001 - stub may be frozen
                    pass
            return orch
        from ..agents.orchestrator import MasterOrchestrator as _MO

        return _MO(self.context, max_steps=max_steps)

    def _os_transition(self, mission_id: str, to_state: str, note: str = "") -> Any:
        """Fire the os state-machine hook.

        Defensive by design: a missing hook, a hook failure, or an illegal
        transition must never break a run — the os state machine is an
        observer, not a gate. Returns the hook's result (the freshly
        persisted mission) on success, else None — callers re-read from the
        store so the hook's writes are not clobbered by a stale in-memory
        copy.
        """
        hook = getattr(self, "_os_transition_hook", None)
        if hook is None:
            return None
        try:
            return hook(mission_id, to_state, note)
        except Exception:  # noqa: BLE001 - hooks never break a run
            _log.debug("os transition hook failed for %s -> %s",
                       mission_id, to_state, exc_info=True)
            return None

    def _advise_resources(self, mission: Mission) -> None:
        """Consult the resource advisor before a step.

        Advisory only: the advice is logged, never acted on here. A failing
        advisor is ignored — it must not be able to stall a mission.
        """
        advisor = getattr(self, "_resource_advisor", None)
        if advisor is None:
            return
        try:
            advice = advisor(mission)
        except Exception:  # noqa: BLE001 - advisory only
            _log.debug("resource advisor failed", exc_info=True)
            return
        if isinstance(advice, dict) and advice.get("throttled"):
            _log.info("mission %s resource-throttled: %s",
                      mission.id, advice.get("reasons"))

    def mark_stalled(
        self,
        mission_id: str,
        code: str,
        message: str,
        *,
        step: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a concrete stall reason and push it to chat.

        For the reasons only an operator knows: ``waiting_on_provider``
        ("provider X is rate-limiting us"), ``blocked_on_approval``
        ("needs your go-ahead on Y"), ``dependency_missing`` ("Z is not
        installed"). The runner records ``retry_budget_exhausted`` and
        ``budget_exhausted`` itself.
        """
        mission = self.store.get(mission_id)  # raises NotFound when unknown
        if mission.terminal:
            raise ValidationError(
                f"mission {mission_id} is {mission.status}: "
                "a terminal mission cannot stall")
        changed = record_stall(mission, code, message, step=step, extra=extra)
        self.store.save(mission)
        if changed:
            self._report("on_stalled", mission)
        return {"mission_id": mission_id, "changed": changed,
                "stall": mission.state.get("stall")}

    def clear_stalled(self, mission_id: str) -> bool:
        """Drop the stall record (progress resumed)."""
        mission = self.store.get(mission_id)  # raises NotFound when unknown
        cleared = clear_stall(mission)
        if cleared:
            self.store.save(mission)
        return cleared

    # ── approval gates (human-in-the-loop) ──────────────────────────────
    #
    # A step with ``needs_approval`` in its policy pauses the run instead
    # of executing: the mission goes PAUSED with a ``blocked_on_approval``
    # stall and a ``state["pending_approval"]`` record, and waits for
    # ``approve()`` — the Temporal-signal pattern for approval workflows.
    # The decision is persisted in ``state["approvals"]``, so a crash while
    # paused loses nothing and resume re-checks the gate.

    def _check_approval(self, mission: Mission, step: Any) -> bool:
        """True when the step may execute now."""
        if not _step_policy(step).get("needs_approval"):
            return True
        approvals = mission.state.get("approvals") or {}
        decision = approvals.get(step.name)
        return (isinstance(decision, dict)
                and bool(decision.get("approved")))

    def _pause_for_approval(
        self,
        mission: Mission,
        step: Any,
        st: _RunState,
        started: float,
        resumed_from: str,
    ) -> MissionResult:
        """Park the run at an approval gate. Persists everything the
        approval decision needs; the mission stays PAUSED (resumable)
        until :meth:`approve` resolves it."""
        step_name = str(getattr(step, "name", "") or "step")
        mission.state["pending_approval"] = {
            "step": step_name,
            "goal": str(getattr(step, "goal", "") or ""),
            "role": str(getattr(step, "role", "") or ""),
            "at": time.time(),
        }
        mission.status = MissionStatus.PAUSED
        changed = record_stall(
            mission,
            StallCode.BLOCKED_ON_APPROVAL,
            f"waiting on owner approval to run step {step_name!r}",
            step=step_name,
        )
        self._heartbeat(mission)
        self.store.save(mission)
        self.store.checkpoint(mission, label=f"paused:approval:{step_name}")
        if changed:
            self._report("on_stalled", mission)
        self._ledger(
            "paused", mission,
            f"paused for approval on step {step_name}",
            ok=True, metadata={"step": step_name})
        self._emit_bus("mission.approval.requested", {
            "mission_id": mission.id, "mission_name": mission.name,
            "step": step_name,
            "goal": str(getattr(step, "goal", "") or "")[:200],
        })
        try:
            from .department import record_mission_outcome
            record_mission_outcome(
                "mission_approval", False, status="pending",
                detail=f"paused awaiting approval for step {step_name}")
        except Exception:  # noqa: BLE001
            _log.debug("pause learning failed", exc_info=True)
        _log.info("mission %s paused for approval on step %s",
                  mission.id, step_name)
        return MissionResult(
            mission_id=mission.id,
            status=MissionStatus.PAUSED,
            iterations=mission.iterations,
            steps=st.steps,
            resumed_from=resumed_from,
            seconds=self._clock() - started,
            error=f"awaiting approval for step {step_name!r}",
        )

    def _park_external_pause(
        self,
        mission: Mission,
        st: _RunState,
        started: float,
        resumed_from: str,
    ) -> MissionResult:
        """Stop because another process paused the mission mid-run.

        The persisted status is already PAUSED (the external writer set
        it; ``_settle_step`` adopted it into this copy before its save
        could clobber it). Park the progress and return — the mission
        stays resumable with its completed steps intact.
        """
        self._heartbeat(mission)
        self.store.save(mission)
        self.store.checkpoint(mission, label="paused:external")
        self._ledger("paused", mission,
                     "paused externally mid-run — progress parked",
                     ok=True)
        _log.info("mission %s parked: paused externally", mission.id)
        return MissionResult(
            mission_id=mission.id,
            status=MissionStatus.PAUSED,
            iterations=mission.iterations,
            steps=st.steps,
            resumed_from=resumed_from,
            seconds=self._clock() - started,
            error="paused externally — resume to continue",
        )

    def _sync_external_status(self, mission: Mission) -> None:
        """Adopt a status written by another process, before we save.

        The runner's saves are whole-row: without this, a pause/cancel
        persisted by the chat layer while a step was in flight would be
        silently overwritten by the settle save — the run would carry on
        and finish "done" over the owner's cancel (verified pre-fix).
        Only a live in-memory RUNNING status yields, and only to a
        persisted PAUSED/CANCELLED: the runner's own transitions are
        written by the runner itself, never adopted from the row it is
        about to write, and the os hook only writes "running" mid-run.
        Best-effort: a failed re-read keeps the run going and the
        ``_finish`` guard re-checks before any terminal verdict lands.
        """
        if mission.status != MissionStatus.RUNNING:
            return
        try:
            persisted = self.store.get(mission.id)
        except Exception:  # noqa: BLE001
            return
        if persisted.status in (MissionStatus.CANCELLED,
                                MissionStatus.PAUSED):
            _log.info("mission %s: adopting external status %s",
                      mission.id, persisted.status)
            mission.status = persisted.status

    def approve(self, mission_id: str, approved: bool = True,
                note: str = "") -> dict[str, Any]:
        """Resolve a pending approval gate (the signal half of the gate).

        Records the decision in ``state["approvals"]`` and clears the
        stall. An approved mission resumes immediately in this call; a
        rejected one fails with the note. Raises :class:`NotFound` for an
        unknown mission and :class:`ValidationError` when nothing is
        pending — approving twice is a caller bug, not a silent no-op.
        """
        mission = self.store.get(mission_id)  # raises NotFound when unknown
        pending = mission.state.get("pending_approval") or {}
        step_name = str(pending.get("step") or "")
        if mission.status != MissionStatus.PAUSED or not step_name:
            raise ValidationError(
                f"mission {mission_id} has no pending approval",
                field="mission_id",
            )
        approvals = mission.state.setdefault("approvals", {})
        approvals[step_name] = {
            "approved": bool(approved),
            "at": time.time(),
            "note": note or "",
        }
        mission.state.pop("pending_approval", None)
        clear_stall(mission)
        self.store.save(mission)
        self._ledger(
            "approval", mission,
            f"approval {'granted' if approved else 'denied'} for step "
            f"{step_name}: {(note or '')[:120]}",
            ok=approved, metadata={"step": step_name, "note": note or ""})
        self._emit_bus("mission.approval.resolved", {
            "mission_id": mission.id, "step": step_name,
            "approved": bool(approved), "note": (note or "")[:200],
        })
        # True labels (wave-9): granted = permission (access path
        # only, never success — the resumed run grades itself at
        # _finish); denied = denied (never incompetence/success).
        try:
            from .department import record_mission_outcome
            if approved:
                record_mission_outcome(
                    "mission_approval", True, status="permission",
                    detail=f"approval granted for step {step_name}")
            else:
                record_mission_outcome(
                    "mission_approval", False, status="denied",
                    detail=f"approval denied for step {step_name}: "
                           f"{(note or '')[:120]}")
        except Exception:  # noqa: BLE001
            _log.debug("approval learning failed", exc_info=True)
        if not approved:
            mission.status = MissionStatus.FAILED
            mission.state["last_error"] = (
                f"approval denied for step {step_name!r}: "
                f"{note or 'no reason given'}")
            self.store.save(mission)
            self._report("on_terminal", mission, MissionStatus.FAILED,
                         error=mission.state["last_error"])
            return {"mission_id": mission_id, "approved": False,
                    "status": MissionStatus.FAILED}
        _log.info("mission %s approval granted for step %s — resuming",
                  mission.id, step_name)
        result = self.run(mission)
        return {"mission_id": mission_id, "approved": True,
                "status": result.status, "result": result.to_dict()}

    def deny(self, mission_id: str, note: str = "") -> dict[str, Any]:
        """Reject a pending approval gate (``approve(..., approved=False)``)."""
        return self.approve(mission_id, approved=False, note=note)

    def pending_approval(self, mission_id: str) -> dict[str, Any] | None:
        """The pending approval record, or None when nothing is pending."""
        return self.store.get(mission_id).state.get("pending_approval")

    def _apply_step_result(
        self, mission: Mission, outcome: StepOutcome, step_name: str
    ) -> bool:
        """Track consecutive failures; declare a stall when the retry
        budget is spent. Returns True when a *new* stall was recorded
        (the caller pushes it). Mutates the in-memory mission; the caller
        saves.
        """
        if outcome.ok:
            mission.state["consec_failures"] = 0
            clear_stall(mission)  # progress resumed — the blocker is gone
            return False
        fails = int(mission.state.get("consec_failures") or 0) + 1
        mission.state["consec_failures"] = fails
        # The transition into stalled happens exactly once, at the budget
        # boundary — later failures keep the original stall record (and its
        # message) instead of manufacturing a "new" event per failure.
        if fails == STALL_AFTER_FAILURES:
            detail = (outcome.detail or "unknown error")[:160]
            return record_stall(
                mission,
                StallCode.RETRY_BUDGET_EXHAUSTED,
                f"{fails} consecutive step failures — last: {detail}",
                step=step_name,
            )
        return False

    def _record_budget_stall(self, mission: Mission) -> bool:
        """Stall with the exact budget numbers. Saves + reports; returns
        whether this is a new stall (duplicate pushes are suppressed)."""
        wall = f"{mission.spent_wall:.0f}s"
        if mission.budget_wall:
            wall += f"/{mission.budget_wall:.0f}s"
        tokens = f"{mission.spent_tokens}"
        if mission.budget_tokens:
            tokens += f"/{mission.budget_tokens}"
        changed = record_stall(
            mission,
            StallCode.BUDGET_EXHAUSTED,
            f"budget exhausted — wall {wall}, tokens {tokens}",
        )
        self.store.save(mission)
        if changed:
            self._report("on_stalled", mission)
        return changed

    def start(
        self,
        goal: str,
        *,
        name: str = "",
        budget_wall: float = 0.0,
        budget_tokens: int = 0,
        max_iterations: int = 8,
        reflect: bool = True,
        acceptance: dict[str, Any] | Any | None = None,
        metadata: dict[str, Any] | None = None,
        owner_override: dict[str, Any] | None = None,
    ) -> MissionResult:
        """Create a mission and run it immediately.

        ``acceptance`` (optional) sets the mission's acceptance criteria at
        creation — the runner then verifies the finished mission through
        VERIFYING before it may complete (see :meth:`_verify_acceptance`).

        ``metadata`` may carry ``lock_key``: when set, starting fails fast
        if a live (non-terminal) mission already holds the same key — two
        missions racing the same goal is how duplicate side effects
        happen.
        """
        # Reset here, not in run(): run() is also the resume path, and clearing the
        # flag there silently discards a cancel() requested from another thread.
        self._cancel = False
        metadata = dict(metadata or {})
        if owner_override:
            # Owner sovereignty, recorded in the verdict — force a
            # degraded plan, waive criteria, or cancel up front.
            metadata["owner_override"] = dict(owner_override)
            metadata["owner"] = True
        lock_key = str(metadata.get("lock_key") or "").strip()
        if lock_key:
            live = self.store.live_with_lock(lock_key)
            if live:
                raise ValidationError(
                    f"a live mission already holds lock {lock_key!r}: "
                    f"{live[0].id} ({live[0].name}) — resume or cancel it first")
        mission = self.store.create_new(
            goal, name=name, budget_wall=budget_wall, budget_tokens=budget_tokens,
            acceptance=acceptance, metadata=metadata,
        )
        # Refresh from the store: the hook persists its own copy, and the
        # stale in-memory mission must not clobber it on the next save.
        updated = self._os_transition(mission.id, "PLANNED", "mission created")
        return self.run(updated if updated is not None else mission,
                        max_iterations=max_iterations, reflect=reflect)

    def dry_run(self, goal: str, *, name: str = "",
                max_steps: int = 8) -> dict[str, Any]:
        """Plan without executing — the Inngest-dev-server experience.

        Builds the plan through the orchestrator, validates the
        dependency graph, and returns the rendered plan plus policy
        warnings. Nothing is persisted, nothing runs, no budget is
        touched. Powers ``/mission preview``.
        """
        orchestrator = self._new_orchestrator(max_steps)
        plan = orchestrator.plan(goal)
        plan_error = getattr(plan, "plan_error", "") or ""
        steps = list(getattr(plan, "steps", None) or [])
        warnings: list[str] = []
        if plan_error:
            warnings.append(f"planner degraded: {plan_error[:160]}")
        levels: list[list[Any]] = []
        if steps:
            try:
                levels = _topo_levels(steps)
            except ValidationError as exc:
                warnings.append(f"plan invalid: {exc}")
        for step in steps:
            step_name = str(getattr(step, "name", "") or "step")
            role_problem = step_role_problem(step)
            if role_problem:
                warnings.append(
                    f"{role_problem} — the mission would fail fast "
                    "before this step runs")
            policy = _step_policy(step)
            if policy["retries"] and self.idempotency is None:
                warnings.append(
                    f"step {step_name!r}: retries without an idempotency "
                    "store — a crash between side effects and checkpoint "
                    "can duplicate them")
            if policy["needs_approval"]:
                warnings.append(
                    f"step {step_name!r}: needs-approval — the run will "
                    "pause here for owner approval")
            if not policy["timeout_s"] and not policy["schedule_timeout_s"]:
                warnings.append(
                    f"step {step_name!r}: no timeout set — a hung agent "
                    "holds the mission open")
        text = (render_plan_text(levels, warnings=warnings) if levels
                else "(no steps planned)")
        from ..planning.verdict import verdict_from_steps
        verdict = verdict_from_steps(
            "orchestrator", goal, steps, plan_error=plan_error)
        return {
            "verdict": verdict.to_dict(),
            "goal": goal,
            "name": name or goal[:60],
            "step_count": len(steps),
            "levels": [[str(getattr(s, "name", "")) for s in level]
                       for level in levels],
            "warnings": warnings,
            "plan_error": plan_error,
            "text": text,
        }

    # ── run claims (one driver per mission) ─────────────────────────────
    #
    # run() writes a claim into the mission row (``state["run_claim"]``:
    # token + pid + timestamp, refreshed by every heartbeat). A second
    # live driver — a double /mission resume, resume racing replan, a
    # CLI resume racing the bot — is refused with ValidationError
    # instead of interleaving whole-row saves with the real driver
    # (lost updates) and re-executing its steps (duplicated side
    # effects). A claim is live while it is fresh (the driver
    # heartbeats every step) or held by a live foreign process (which
    # may be inside one long step — the same rule reconcile uses). A
    # dead driver's claim goes stale with its heartbeat and is stolen
    # by the next run, so crash recovery is never blocked for long.

    @staticmethod
    def _claim_is_live(claim: dict[str, Any]) -> bool:
        pid = claim.get("pid")
        if isinstance(pid, int) and pid > 0 and pid != os.getpid():
            # A foreign process: a live pid is a live driver (it may be
            # inside one long step — the rule reconcile uses); a dead
            # pid is a dead claim, however fresh its timestamp is.
            return _process_alive(pid)
        # Our own process: another thread holds the claim only while it
        # keeps refreshing it (heartbeat cadence); a stale same-pid
        # claim belonged to a thread that died without process death.
        try:
            age = time.time() - float(claim.get("at") or 0.0)
        except (TypeError, ValueError):
            return False
        return age <= _stale_heartbeat_after()

    def _claim_run_atomic(self, mission: Mission, token: str,
                          now: float) -> bool | None:
        """Atomic claim attempt (H-25).

        ``UPDATE missions SET state = json_set(state, '$.run_claim',
        ...) WHERE id = ? AND (no claim OR claim stale)`` — a single
        statement, so two drivers racing cannot both claim. Returns
        True when this driver won the claim, False when a live claim
        already holds it, and None when the DB cannot do the atomic
        path (caller falls back to the legacy check-then-save).
        """
        db = getattr(self.store, "db", None)
        if db is None:
            return None
        try:
            stale_after = _stale_heartbeat_after()
        except Exception:  # noqa: BLE001 - stale window is a constant
            stale_after = 300.0
        try:
            cur = db.execute(
                "UPDATE missions SET state = json_set("
                "state, '$.run_claim', json_object("
                "'token', ?, 'pid', ?, 'at', ?)) "
                "WHERE id = ? AND ("
                "json_extract(state, '$.run_claim.token') IS NULL "
                "OR json_extract(state, '$.run_claim.at') IS NULL "
                "OR json_extract(state, '$.run_claim.at') < ?)",
                (token, os.getpid(), now, mission.id, now - stale_after))
        except Exception as exc:  # noqa: BLE001 - atomic path unavailable
            _log.debug("mission atomic claim unavailable for %s: %s",
                       mission.id, exc)
            return None
        try:
            rowcount = int(getattr(cur, "rowcount", -1))
        except (TypeError, ValueError):
            return None
        if rowcount == 1:
            return True
        if rowcount == 0:
            return False
        return None

    def _claim_run(self, mission: Mission) -> str:
        """Claim ``mission`` for this run. Raises ValidationError when a
        live driver already holds it."""
        from ..core.ids import new_id

        _token = new_id("run")
        _now = time.time()
        _atomic = self._claim_run_atomic(mission, _token, _now)
        if _atomic is True:
            mission.state["run_claim"] = {
                "token": _token, "pid": os.getpid(), "at": _now}
            self._run_claims[mission.id] = _token
            return _token
        if _atomic is False:
            # A live claim holds it (or a stale one the SQL could not
            # steal — re-read to tell the two apart before refusing).
            persisted = (self.store.get(mission.id).state or {}).get(
                "run_claim") or {}
            if isinstance(persisted, dict) and persisted.get("token") \
                    and self._claim_is_live(persisted):
                raise ValidationError(
                    f"mission {mission.id} is already being driven "
                    f"(pid {persisted.get('pid')}) — refusing a second "
                    "concurrent driver; resume it after the current run "
                    "finishes or dies")
            # Stale claim the atomic path could not steal (odd DB):
            # fall through to the legacy path below, which re-checks
            # liveness and overwrites it.
        existing = (mission.state or {}).get("run_claim")
        if (isinstance(existing, dict) and existing.get("token")
                and self._claim_is_live(existing)):
            raise ValidationError(
                f"mission {mission.id} is already being driven "
                f"(pid {existing.get('pid')}) — refusing a second "
                "concurrent driver; resume it after the current run "
                "finishes or dies")
        token = new_id()
        mission.state["run_claim"] = {
            "token": token, "pid": os.getpid(), "at": time.time()}
        self.store.save(mission)
        # Re-read and verify: if a racer's claim landed after ours, the
        # persisted token is theirs and we back off.
        persisted = (self.store.get(mission.id).state or {}).get(
            "run_claim") or {}
        if persisted.get("token") != token:
            raise ValidationError(
                f"mission {mission.id} was claimed by another driver "
                "concurrently — refusing to drive it twice")
        self._run_claims[mission.id] = token
        return token

    def _release_run_claim(self, mission_id: str, token: str) -> None:
        """Drop this run's claim (fresh re-read: never clobber the row
        the run just finished writing). Best-effort — a stranded claim
        goes stale and is stolen, it never wedges the mission."""
        self._run_claims.pop(mission_id, None)
        try:
            row = self.store.get(mission_id)
        except Exception:  # noqa: BLE001
            return
        claim = (row.state or {}).get("run_claim") or {}
        if claim.get("token") == token:
            row.state.pop("run_claim", None)
            try:
                self.store.save(row)
            except Exception:  # noqa: BLE001
                _log.debug("run claim release failed for %s",
                           mission_id, exc_info=True)

    def _catch_up_terminal_report(self, mission: Mission) -> None:
        """Re-deliver a terminal milestone whose push was lost.

        ``_finish`` saves the terminal row BEFORE the milestone push
        fires; a crash in between loses the notification, and nothing
        else ever re-sends it (``resume_all`` skips terminal missions,
        ``resume`` returned early). The milestone reporter persists its
        marks in ``mission.state``, so an unmarked terminal mission is
        provably un-notified: fire it now. Marked ones stay silent —
        delivery stays exactly-once.
        """
        reporter = self.reporter
        if reporter is None:
            return
        marked = getattr(reporter, "_marked", None)
        if not callable(marked):
            return
        try:
            if marked(mission, f"terminal:{mission.status}"):
                return
        except Exception:  # noqa: BLE001 - telemetry never breaks a run
            return
        _log.info("mission %s: re-delivering lost terminal notification "
                  "(%s)", mission.id, mission.status)
        self._report("on_terminal", mission, mission.status,
                     error=str(mission.state.get("last_error") or ""))
        try:
            self.store.save(mission)
        except Exception:  # noqa: BLE001
            _log.debug("terminal catch-up save failed", exc_info=True)

    def run(
        self,
        mission: Mission,
        *,
        max_iterations: int = 8,
        reflect: bool = True,
    ) -> MissionResult:
        """Run (or resume) a mission to a terminal state.

        ``max_iterations`` caps the steps THIS run executes — a resumed
        mission's persisted ``iterations`` counter is lifetime history,
        not a budget it must re-fit under. ``max_iterations <= 0`` means
        unlimited: the mission's persisted budget is the only stop. (The
        chat spawner and the trigger action both pass 0 with exactly
        that intent.)

        One driver per mission: the run claims the mission in its row
        and a second live driver is refused (see ``_claim_run``).
        """
        started = self._clock()
        resumed_from = self._resume(mission)
        if mission.terminal:
            self._catch_up_terminal_report(mission)
            return MissionResult(
                mission_id=mission.id,
                status=mission.status,
                success=mission.success,
                iterations=mission.iterations,
                resumed_from=resumed_from,
                seconds=self._clock() - started,
            )
        token = self._claim_run(mission)
        try:
            result = self._run_body(
                mission, max_iterations=max_iterations, reflect=reflect,
                resumed_from=resumed_from)
            # Living-learning journal: mission outcome graded with
            # every other Devon action.  Fail-open.
            try:
                from ..cognition.living_learning import record_action
                if result.success is not None:
                    record_action(
                    self.context, kind="mission",
                    name=str(getattr(mission, "kind", "") or "mission"),
                    success=float(result.success) >= 0.5,
                    latency_s=float(result.seconds or 0.0),
                    surface="missions",
                    detail=str(result.status))
            except Exception:  # noqa: BLE001
                pass
            return result
        finally:
            self._release_run_claim(mission.id, token)

    def _run_body(
        self,
        mission: Mission,
        *,
        max_iterations: int = 8,
        reflect: bool = True,
        resumed_from: str = "",
    ) -> MissionResult:
        """The run itself (see :meth:`run` for the contract). The
        caller holds the run claim and has handled terminal missions."""
        started = self._clock()
        # The iteration cap buys steps for THIS run; the persisted
        # counter is lifetime history. <= 0 = no cap (budget only).
        try:
            self._iteration_cap = max(0, int(max_iterations or 0))
        except (TypeError, ValueError):
            self._iteration_cap = 0
        self._iteration_baseline = mission.iterations

        mission.status = MissionStatus.RUNNING
        self._heartbeat(mission)
        self.store.save(mission)
        self._report("on_started", mission)
        updated = self._os_transition(mission.id, "RUNNING", "run started")
        if updated is not None:
            mission = updated

        plan_steps = self._plan(mission)
        # Dependency-aware execution: steps run in topological levels, so a
        # plan that fans out (research_a + research_b -> synthesize) actually
        # honors its graph instead of running flat in plan order.  A cycle
        # or dangling dependency fails fast here — never mid-run.
        levels = _topo_levels(plan_steps)
        # Canonical substrate: the verdict + TaskGraph this run
        # executes on. Completed steps from a prior run are marked
        # done on the graph; settle mirrors every outcome back.
        self._run_verdict = _verdict_for_steps(
            mission, plan_steps,
            plan_error=str(mission.state.get("plan_error") or ""))
        self._run_graph = self._run_verdict.to_task_graph(
            name=f"mission:{mission.id[:8]}")
        st = _RunState(completed=set(mission.state.get("completed_steps") or []))
        for _name in st.completed:
            _task = self._run_graph.get(_name)
            if _task is not None and not _task.is_terminal:
                _task.mark_done(
                    (mission.state.get("outputs") or {}).get(_name))
            _vstep = self._run_verdict.step(_name)
            if _vstep is not None:
                _vstep.status = "done"
        _persist_verdict(mission, self._run_verdict)
        max_parallel = self._max_parallel(mission)

        level_idx = 0
        while level_idx < len(levels):
            level = levels[level_idx]
            if max_parallel > 1:
                action = self._run_level_parallel(
                    mission, level, st, plan_steps,
                    max_parallel=max_parallel, max_iterations=max_iterations)
                if action == "cancelled":
                    return self._finish(mission, MissionStatus.CANCELLED,
                                        st.steps, started, resumed_from,
                                        error="cancelled")
                if action == "paused":
                    gate = next(
                        (s for s in level
                         if not self._check_approval(mission, s)),
                        level[0] if level else None,
                    )
                    return self._pause_for_approval(
                        mission, gate, st, started, resumed_from)
                if action == "paused_external":
                    return self._park_external_pause(
                        mission, st, started, resumed_from)
                if action == "replanned":
                    # same restart protocol as the sequential path: the
                    # outer loop's `level_idx += 1` lands on level 0 and
                    # completed steps skip fast.
                    levels = st.replanned_levels or []
                    st.replanned_levels = None
                    level_idx = -1
                    plan_steps = [s for lvl in levels for s in lvl]
                elif action == "stop":
                    break
                level_idx += 1
                continue
            stop_levels = False
            for step in level:
                if self._cancel:
                    return self._finish(mission, MissionStatus.CANCELLED, st.steps, started,
                                        resumed_from, error="cancelled")
                # a status written by another process (chat pause /
                # cancel) is adopted by _settle_step before each save —
                # honor it here, before executing anything else: the
                # owner's word outranks the run's momentum.
                if mission.status == MissionStatus.CANCELLED:
                    return self._finish(mission, MissionStatus.CANCELLED,
                                        st.steps, started, resumed_from,
                                        error="cancelled")
                if mission.status == MissionStatus.PAUSED:
                    return self._park_external_pause(
                        mission, st, started, resumed_from)
                if (self._iteration_cap
                        and mission.iterations - self._iteration_baseline
                        >= self._iteration_cap):
                    st.failure = (f"iteration limit {self._iteration_cap} "
                                  "reached")
                    stop_levels = True
                    break
                if mission.budget_exhausted:
                    st.failure = "budget exhausted"
                    self._record_budget_stall(mission)
                    stop_levels = True
                    break
                if step.name in st.completed:
                    _log.debug("mission %s skipping completed step %s", mission.id, step.name)
                    continue
                if step.name in st.failed:
                    # a step that failed in THIS run already got its verdict
                    # (fail_fast / replan) — the fresh graph covers recovery;
                    # re-executing it would double-charge iterations.
                    _log.debug("mission %s skipping failed step %s",
                               mission.id, step.name)
                    continue
                # a failed dependency blocks its dependents: they never run
                dep_failed = [d for d in (step.depends_on or []) if d in st.failed]
                if dep_failed:
                    self._record_blocked(mission, step, dep_failed, st)
                    continue

                # human-in-the-loop gate: the run pauses here until
                # approve() records a decision (Temporal-signal pattern).
                if not self._check_approval(mission, step):
                    return self._pause_for_approval(
                        mission, step, st, started, resumed_from)
                mission.state["current_step"] = step.name
                outcome = self._execute_step(mission, step)
                # ── failure: degraded / continue / fail-fast ──────────
                verdict = self._settle_outcome(
                    mission, step, outcome, st, plan_steps=plan_steps)
                if verdict == "replanned":
                    _log.info("mission %s continuing on replanned graph",
                              mission.id)
                    levels = st.replanned_levels or []
                    st.replanned_levels = None
                    # restart the level scan on the fresh graph: the outer
                    # loop's `level_idx += 1` below lands this on level 0
                    # (completed steps skip fast).
                    level_idx = -1
                    plan_steps = [s for lvl in levels for s in lvl]
                    break
                if verdict == "fail":
                    stop_levels = True
                    break
            if stop_levels:
                break
            level_idx += 1

        # an external pause/cancel that landed during the final step
        # (adopted into mission.status by _settle_step) outranks the
        # computed verdict. When the mission genuinely failed first,
        # _finish's own guard applies the cancel on top instead.
        if not st.failure and mission.status == MissionStatus.CANCELLED:
            return self._finish(mission, MissionStatus.CANCELLED, st.steps,
                                started, resumed_from, error="cancelled")
        if not st.failure and mission.status == MissionStatus.PAUSED:
            return self._park_external_pause(mission, st, started,
                                             resumed_from)

        # observability: when the mission dies, the steps that never ran
        # get a verdict instead of vanishing — transitively blocked by a
        # failed dependency, or simply not reached.
        failure = st.failure
        steps = st.steps
        completed = st.completed
        failed = st.failed
        soft_failures = st.soft_failures
        step_index = st.step_index
        if failure:
            seen_steps = {s.step for s in steps}
            blocked: set[str] = set()
            progressed = True
            while progressed:
                progressed = False
                for step in plan_steps:
                    if (step.name in completed or step.name in failed
                            or step.name in blocked
                            or step.name in seen_steps):
                        continue
                    dep_failed = [d for d in (step.depends_on or [])
                                  if d in failed or d in blocked]
                    if dep_failed:
                        outcome = StepOutcome(
                            step=step.name, ok=False,
                            detail=(f"blocked: not executed — dependenc"
                                    f"{'y' if len(dep_failed) == 1 else 'ies'} "
                                    f"{', '.join(sorted(dep_failed))} failed"),
                        )
                        steps.append(outcome)
                        blocked.add(step.name)
                        self._settle_step(mission, step, outcome, step_index,
                                          track_failure=False)
                        step_index += 1
                        progressed = True
            for step in plan_steps:
                if (step.name in completed or step.name in failed
                        or step.name in blocked
                        or step.name in seen_steps):
                    continue
                outcome = StepOutcome(
                    step=step.name, ok=False,
                    detail=(f"not reached — mission stopped: "
                            f"{failure[:120]}"),
                )
                steps.append(outcome)
                self._settle_step(mission, step, outcome, step_index,
                                  track_failure=False)
                step_index += 1

        if not failure and soft_failures:
            failure = "failed steps (on_failure=continue): " + "; ".join(soft_failures)
        final = MissionStatus.DONE if not failure else MissionStatus.FAILED
        return self._finish(mission, final, steps, started, resumed_from,
                            error=failure, reflect=reflect)

    def _max_parallel(self, mission: Mission) -> int:
        """Bounded intra-level parallelism, from ``metadata["max_parallel"]``.

        Default 2 (M-15, bounded > 1): independent steps of one
        dependency level run on a thread pool (levels stay the
        synchronization barrier). Clamped to 1..8. An explicit
        ``max_parallel: 1`` in metadata still opts back to the
        strictly-sequential path; agents share ``self.context``, so
        parallel steps must be thread-safe.
        """
        try:
            raw = (mission.metadata or {}).get("max_parallel")
            n = int(raw) if raw is not None else 2
        except (TypeError, ValueError):
            n = 2
        return max(1, min(8, n))

    def _record_blocked(self, mission: Mission, step: Any,
                        dep_failed: list[str], st: _RunState) -> None:
        """A step whose dependency failed never runs: record the verdict."""
        outcome = StepOutcome(
            step=step.name, ok=False,
            detail=(f"blocked: not executed — dependenc"
                    f"{'y' if len(dep_failed) == 1 else 'ies'} "
                    f"{', '.join(sorted(dep_failed))} failed"),
        )
        st.steps.append(outcome)
        st.failed.add(step.name)
        self._settle_step(mission, step, outcome, st.step_index,
                          track_failure=False)
        st.step_index += 1

    def _settle_outcome(self, mission: Mission, step: Any,
                        outcome: StepOutcome, st: _RunState, *,
                        plan_steps: list[Any]) -> str:
        """Apply one finished step outcome: degraded / continue / fail-fast.

        Returns ``"continue"`` (keep going), ``"fail"`` (stop the run —
        ``st.failure`` is set), or ``"replanned"`` (a fresh graph is on
        ``st.replanned_levels`` and ``st.failure`` was cleared; the caller
        restarts its level scan). Shared by the sequential and parallel
        level drivers so the policy ladder behaves identically in both.
        """
        st.steps.append(outcome)
        mission.iterations += 1
        mission.charge(wall=outcome.seconds, tokens=outcome.tokens)
        st.step_index += 1
        policy = _step_policy(step)

        if outcome.ok:
            st.completed.add(step.name)
            # Union, never replace: a parallel sibling may already
            # be checkpointed in completed_steps ahead of its
            # plan-order settle (wave 71) — replacing would erase
            # that checkpoint and re-run its effect on resume.
            mission.state["completed_steps"] = sorted(
                st.completed
                | set(mission.state.get("completed_steps") or []))
            mission.state.setdefault("outputs", {})[step.name] = outcome.payload
            self._settle_step(mission, step, outcome, st.step_index)
            return "continue"

        # ── failure: degraded / continue / fail-fast ──────────
        st.failed.add(step.name)
        step_failure = outcome.detail or f"step {step.name} failed"
        mission.state["last_error"] = step_failure
        if policy["optional"]:
            # degraded mode: the step failed, but the mission was designed
            # to survive it — record and carry on.
            outcome.payload["degraded"] = True
            self._ledger(
                "step", mission,
                f"step {step.name} failed but is optional — degraded, continuing",
                cost_seconds=outcome.seconds, cost_tokens=outcome.tokens,
                ok=True, learned=step_failure[:200],
                metadata={"step": step.name, "degraded": True})
            self._settle_step(mission, step, outcome, st.step_index,
                              track_failure=False)
            return "continue"
        self._settle_step(mission, step, outcome, st.step_index)
        if policy["on_failure"] == ON_FAILURE_CONTINUE:
            st.soft_failures.append(f"{step.name}: {step_failure[:120]}")
            return "continue"
        # fail_fast: try to replan the remaining work before dying
        st.failure = step_failure
        replanned = self._maybe_replan(
            mission, plan_steps, step.name, step_failure,
            st.completed, st.failed)
        if replanned is not None:
            st.failure = ""  # the replan takes over; the failure is history
            st.replanned_levels = replanned
            return "replanned"
        return "fail"

    def _run_level_parallel(
        self,
        mission: Mission,
        level: list[Any],
        st: _RunState,
        plan_steps: list[Any],
        *,
        max_parallel: int,
        max_iterations: int,
    ) -> str:
        """Run one dependency level with bounded parallelism.

        Steps whose dependencies failed are recorded blocked (never run).
        The runnable steps execute on a thread pool in waves; outcomes are
        settled single-threaded in plan order through
        :meth:`_settle_outcome`, so the degraded/continue/fail-fast policy
        ladder and stall tracking behave exactly like the sequential path.
        Levels remain the barrier: a level's outcomes are all settled
        before the next level starts.

        If a fail-fast failure replans mid-batch, the batch is abandoned at
        that point — like the sequential path abandoning the rest of the
        level. Steps that already executed keep their idempotency records
        (a re-driven step replays instead of re-executing), but their
        outcomes are not settled into this run's ledger.

        Returns ``"continue"`` (next level), ``"stop"`` (``st.failure`` is
        set — break out), ``"cancelled"``, ``"paused"`` (an approval gate
        fired — the caller resolves it via ``_pause_for_approval``),
        ``"paused_external"`` (another process paused the mission — the
        caller parks it via ``_park_external_pause``), or
        ``"replanned"`` (fresh graph on ``st.replanned_levels``).
        """
        for step in level:
            if self._cancel:
                return "cancelled"
            if step.name in st.completed or step.name in st.failed:
                continue
            dep_failed = [d for d in (step.depends_on or [])
                          if d in st.failed]
            if dep_failed:
                self._record_blocked(mission, step, dep_failed, st)

        pending = [s for s in level
                   if s.name not in st.completed and s.name not in st.failed]
        while pending:
            if self._cancel:
                return "cancelled"
            # external pause/cancel adopted by _settle_step (see the
            # sequential driver): honor before executing anything else
            if mission.status == MissionStatus.CANCELLED:
                return "cancelled"
            if mission.status == MissionStatus.PAUSED:
                return "paused_external"
            # an approval gate anywhere in the pending set pauses the
            # whole run — the gate is found by the caller via _check_approval
            if any(not self._check_approval(mission, s) for s in pending):
                return "paused"
            if mission.budget_exhausted:
                st.failure = "budget exhausted"
                self._record_budget_stall(mission)
                return "stop"
            if self._iteration_cap:
                slots = (self._iteration_cap
                         - (mission.iterations - self._iteration_baseline))
                if slots <= 0:
                    st.failure = (f"iteration limit {self._iteration_cap} "
                                  "reached")
                    return "stop"
            else:
                slots = len(pending)
            # A wave is at most max_parallel steps: bounding the batch
            # by iteration slots alone executed the WHOLE level before
            # any settle, so external pause/cancel, fail-fast and
            # approval checks between waves never fired within a level
            # (wave-26 campaign: cancel during step a still ran b, c).
            wave = min(slots, max_parallel)
            batch, pending = pending[:wave], pending[wave:]
            # Checkpoint each OK outcome the moment it lands, but
            # SETTLE in plan order. The two were conflated (wave 53
            # settled on land so a blocked sibling could not hold a
            # finished step's checkpoint hostage — its effect
            # already happened, and an uncheckpointed completion
            # re-runs on resume), which broke the plan-order settle
            # contract: on_step/ledger/bus fired fast-before-slow
            # (wave-71 campaign). Split them: landing persists
            # completed_steps+output immediately (resume never
            # re-runs it), while the full settle — steps ledger,
            # charge, on_step, verdict mirror — drains strictly in
            # plan order as predecessors land. A failure landing
            # blocks the drain past it, so fail-fast/replan still
            # see the wave exactly as the sequential driver would.
            settled_ok: set[str] = set()
            landed_ok: dict[str, tuple[Any, StepOutcome]] = {}
            checkpointed: set[str] = set()
            drain_at = 0

            def _checkpoint_ok(step: Any, outcome: StepOutcome) -> None:
                checkpointed.add(step.name)
                mission.state["completed_steps"] = sorted(
                    st.completed | checkpointed)
                mission.state.setdefault("outputs", {})[step.name] = \
                    outcome.payload
                self._heartbeat(mission)
                self._sync_external_status(mission)
                self.store.save(mission)

            def _settle_ok(step: Any, outcome: StepOutcome) -> None:
                nonlocal drain_at
                if not outcome.ok or step.name in landed_ok:
                    return
                landed_ok[step.name] = (step, outcome)
                _checkpoint_ok(step, outcome)
                while drain_at < len(batch):
                    nxt = batch[drain_at]
                    if nxt.name not in landed_ok:
                        break
                    drain_at += 1
                    settled_ok.add(nxt.name)
                    nstep, noutcome = landed_ok[nxt.name]
                    self._settle_outcome(
                        mission, nstep, noutcome, st,
                        plan_steps=plan_steps)

            for step, outcome in self._execute_batch(
                    mission, batch, max_parallel,
                    on_complete=_settle_ok):
                if step.name in settled_ok:
                    continue
                verdict = self._settle_outcome(
                    mission, step, outcome, st, plan_steps=plan_steps)
                if verdict == "fail":
                    return "stop"
                if verdict == "replanned":
                    _log.info("mission %s continuing on replanned graph",
                              mission.id)
                    return "replanned"
        return "continue"

    def _execute_batch(self, mission: Mission, batch: list[Any],
                       max_parallel: int,
                       on_complete: Any = None,
                       ) -> list[tuple[Any, StepOutcome]]:
        """Execute one wave of independent steps; return ``(step, outcome)``
        pairs in plan order. A worker that raises becomes a failed outcome —
        a thread must never take the batch down with it.

        Queue wait (Temporal's schedule-to-start) is measured per step:
        ``done_at - enqueued_at - outcome.seconds`` approximates how long
        the step waited for a worker slot. When the step's
        ``schedule_timeout_s`` policy is set and the wait exceeds it, the
        outcome becomes a failure ("queued too long") instead of silently
        absorbing the delay — a wedged worker pool must surface, not hide.
        """
        results: dict[str, tuple[Any, StepOutcome]] = {}
        enqueued_at: dict[str, float] = {}
        # Farm lanes (wave 17): independent steps of the level run
        # on the shared VirtualCPUFarm department core; an owner
        # mission's steps take the reserved INTERACTIVE lane and
        # never wait behind background missions. Per-mission settle
        # order is preserved by the caller (plan-order settle).
        from ..core.lanes import INTERACTIVE, STANDARD, \
            PriorityLaneExecutor
        owner_mission = bool((mission.metadata or {}).get("owner")
                             or (mission.metadata or {}).get(
                                 "owner_override"))
        pool = PriorityLaneExecutor(
            workers=min(max_parallel, len(batch)),
            interactive_reserve=1 if max_parallel > 1 else 0,
            thread_name_prefix=f"mission-{mission.id[:8]}",
            department="missions",
            # Steps are arbitrary tool/model/local work bound to
            # mission state; honest unknown, observed.
            work_kind="unknown")
        try:
            futures = {}
            for step in batch:
                enqueued_at[step.name] = self._clock()
                futures[pool.submit(
                    self._execute_step, mission, step,
                    priority=INTERACTIVE if owner_mission else STANDARD,
                    label=f"mission-step:{step.name}")] = step
            waiting = list(futures)
            while waiting:
                for future in list(waiting):
                    if not future.done():
                        continue
                    waiting.remove(future)
                    step = futures[future]
                    done_at = self._clock()
                    try:
                        outcome = future.result()
                    except (KeyboardInterrupt, SystemExit):
                        # Process-death signals are not step failures:
                        # settling them FAILED would burn a mission a
                        # kill leaves RUNNING for boot resume.
                        raise
                    except BaseException as exc:  # noqa: BLE001 - a thread must not kill the batch
                        _log.warning("mission %s step %s raised in worker: %s",
                                     mission.id, step.name, exc)
                        outcome = StepOutcome(
                            step=step.name, ok=False,
                            detail=f"{type(exc).__name__}: {exc}")
                    queued_s = max(
                        0.0, done_at - enqueued_at.get(step.name, done_at)
                        - max(0.0, outcome.seconds))
                    outcome.payload["_queued_s"] = round(queued_s, 3)
                    outcome = self._enforce_schedule_timeout(
                        step, outcome, queued_s)
                    results[step.name] = (step, outcome)
                    if on_complete is not None:
                        # Main-thread, as each future lands — the
                        # caller checkpoints finished work without
                        # waiting for a blocked sibling.
                        on_complete(step, outcome)
                if waiting:
                    time.sleep(0.05)
        finally:
            pool.shutdown(wait=True)
        # Plan order: deterministic settle order regardless of finish order.
        return [results[s.name] for s in batch if s.name in results]

    @staticmethod
    def _enforce_schedule_timeout(step: Any, outcome: StepOutcome,
                                  queued_s: float) -> StepOutcome:
        """Fail a step that waited longer than its ``schedule_timeout_s``."""
        limit = _step_policy(step).get("schedule_timeout_s") or 0.0
        if limit > 0 and outcome.ok and queued_s > limit:
            return StepOutcome(
                step=outcome.step, ok=False,
                detail=(f"step waited {queued_s:.1f}s for an execution slot "
                        f"(schedule_timeout_s={limit:.0f}s) — queued too long"),
                seconds=outcome.seconds, tokens=outcome.tokens,
                payload={**outcome.payload, "schedule_timeout": True},
            )
        return outcome

    def _settle_step(self, mission: Mission, step: Any, outcome: StepOutcome,
                     index: int, *, track_failure: bool = True) -> None:
        """Post-step bookkeeping: stall tracking, heartbeat, checkpoint,
        callbacks, milestone reports, ledger, bus.  ``track_failure=False``
        for blocked/degraded steps — they are not real step failures, so
        they must not feed the consecutive-failure stall budget."""
        if track_failure:
            new_stall = self._apply_step_result(mission, outcome, step.name)
        else:
            new_stall = False
        # Mirror the settle onto the canonical TaskGraph + verdict
        # (per-mission ordered settlement: this method is the single
        # settle path for both sequential and parallel drivers).
        try:
            from ..planning.verdict import classify_failure
            graph = getattr(self, "_run_graph", None)
            verdict = getattr(self, "_run_verdict", None)
            if graph is not None:
                task = graph.get(step.name)
                if task is not None and not task.is_terminal:
                    old = task.state
                    if outcome.ok:
                        task.mark_done(outcome.payload)
                    elif not track_failure and "blocked" in (
                            outcome.detail or ""):
                        task.mark_skipped(outcome.detail)
                    else:
                        task.mark_failed(outcome.detail)
                    graph.notify(task, old, task.state)
            if verdict is not None:
                vstep = verdict.step(step.name)
                if vstep is not None:
                    vstep.status = ("done" if outcome.ok else
                                    "skipped" if not track_failure
                                    and "blocked" in (outcome.detail or "")
                                    else "failed")
                    if not outcome.ok:
                        vstep.failure_label = classify_failure(
                            outcome.detail or "")
                    vstep.evidence["seconds"] = round(outcome.seconds, 3)
                    vstep.evidence["tokens"] = outcome.tokens
                _persist_verdict(mission, verdict)
        except Exception:  # noqa: BLE001 - mirror never breaks settle
            _log.debug("mission verdict mirror failed", exc_info=True)
        self._heartbeat(mission)
        self._sync_external_status(mission)
        self.store.save(mission)
        if index % self.checkpoint_every == 0:
            self.store.checkpoint(mission, label=f"after:{step.name}")
        if self.on_step is not None:
            self.on_step(mission, outcome)
        if new_stall:
            self._report("on_stalled", mission)
        elif outcome.ok:
            self._report("on_step", mission, outcome)
        self._ledger(
            "step", mission,
            f"step {step.name}: {'ok' if outcome.ok else 'FAILED'} — "
            f"{(outcome.detail or '')[:140]}",
            cost_seconds=outcome.seconds, cost_tokens=outcome.tokens,
            ok=outcome.ok,
            metadata={"step": step.name,
                      "role": str(getattr(step, "role", "") or "")})
        self._emit_bus("mission.step.finished", {
            "mission_id": mission.id, "mission_name": mission.name,
            "step": step.name, "ok": outcome.ok,
            "seconds": round(outcome.seconds, 2),
            "tokens": outcome.tokens,
        })

    def _maybe_replan(
        self,
        mission: Mission,
        plan_steps: list[Any],
        failed_step_name: str,
        failure_detail: str,
        completed: set[str],
        failed: set[str],
    ) -> list[list[Any]] | None:
        """Replan the remaining work after a fail-fast step failure.

        Returns fresh topological levels, or None when replanning is
        disabled, exhausted, or produced nothing usable.  The failed step
        stays failed — the new plan covers only the remaining work, with
        names uniquified and dependencies restricted to known steps.
        ``replan_policy`` (mission metadata): ``auto`` (default, once per
        mission) | ``always`` (up to 3) | ``off``.
        """
        policy = str((mission.metadata or {}).get("replan_policy")
                     or "auto").strip().lower()
        if policy not in {"auto", "always", "off"}:
            policy = "auto"
        replans = int(mission.state.get("replans") or 0)
        limit = {"auto": 1, "always": 3, "off": 0}[policy]
        if replans >= limit:
            _log.info("mission %s replan budget spent (%d/%d)",
                      mission.id, replans, limit)
            return None
        remaining = [s.name for s in plan_steps
                     if s.name not in completed and s.name not in failed]
        recovery_goal = (
            f"Recover the mission {mission.name!r} (goal: {mission.goal[:200]}). "
            f"Step {failed_step_name!r} just failed: {failure_detail[:300]} "
            f"Already completed: {sorted(completed) or 'none'}. "
            f"Still outstanding: {remaining or 'none'}. "
            f"Produce a revised plan for the REMAINING work only — "
            f"do not redo completed steps.")
        try:
            orchestrator = self._new_orchestrator(
                int(mission.metadata.get("max_steps", 8)))
            plan = orchestrator.plan(recovery_goal)
        except Exception as exc:  # noqa: BLE001 - a broken planner fails the mission, never the runner
            _log.warning("mission %s replan crashed: %s", mission.id, exc)
            return None
        plan_error = getattr(plan, "plan_error", "") or ""
        new_steps = list(getattr(plan, "steps", None) or [])
        if plan_error or not new_steps:
            _log.info("mission %s replan unusable (%s)",
                      mission.id, plan_error or "no steps")
            return None
        # sanitize: unique names, deps anchored on completed work or on
        # other new steps only — never on failed steps or on old steps
        # the replan is replacing.
        known = set(completed) | set(failed) | {s.name for s in plan_steps}
        dep_ok = set(completed)
        taken = set(known)
        clean: list[Any] = []
        for step in new_steps:
            base = str(getattr(step, "name", "") or "step").strip() or "step"
            name, i = base, 2
            while name in taken:
                name = f"{base}_r{i}"
                i += 1
            taken.add(name)
            try:
                step.name = name
            except Exception:  # noqa: BLE001 - frozen stub steps
                pass
            deps = [str(d) for d in (getattr(step, "depends_on", None) or [])
                    if str(d) in dep_ok]
            try:
                step.depends_on = deps
            except Exception:  # noqa: BLE001
                pass
            dep_ok.add(name)
            clean.append(step)
        if not clean:
            return None
        # A replanned step gets its role from the same assignment
        # machinery as the original plan (the brain's decomposition) —
        # and the same validation. A role-less or unknown-role
        # replacement step rejects the replan loudly (ledger + log,
        # naming the step) instead of inheriting a silent default.
        role_problems = [p for p in
                         (step_role_problem(s) for s in clean) if p]
        if role_problems:
            _log.warning("mission %s replan rejected: %s",
                         mission.id, "; ".join(role_problems))
            self._ledger("replan_rejected", mission,
                         "replan rejected: " + "; ".join(role_problems),
                         ok=False,
                         learned=failure_detail[:200],
                         metadata={"failed_step": failed_step_name,
                                   "role_problems": role_problems})
            return None
        from types import SimpleNamespace

        combined = ([s for s in plan_steps
                     if s.name in completed or s.name in failed]
                    + clean)
        mission.state["plan"] = _serialize_plan(SimpleNamespace(steps=combined))
        _persist_verdict(mission, _verdict_for_steps(
            mission, combined, producer="orchestrator-replan"))
        mission.state["replans"] = replans + 1
        mission.state["last_replan"] = {
            "at": time.time(),
            "failed_step": failed_step_name,
            "new_steps": [s.name for s in clean],
        }
        self.store.save(mission)
        self._ledger("replanned", mission,
                     f"replanned after {failed_step_name} failed: "
                     f"{len(clean)} new step(s)",
                     ok=True, learned=failure_detail[:200],
                     metadata={"failed_step": failed_step_name,
                               "new_steps": [s.name for s in clean]})
        self._emit_bus("mission.replanned", {
            "mission_id": mission.id, "failed_step": failed_step_name,
            "new_steps": [s.name for s in clean],
        })
        _log.info("mission %s replanned (%d new steps)", mission.id, len(clean))
        return _topo_levels(combined)

    def resume(self, mission_id: str, *, max_iterations: int = 8, reflect: bool = True) -> MissionResult:
        """Reload a mission from storage and continue it."""
        return self.run(self.store.get(mission_id), max_iterations=max_iterations, reflect=reflect)

    def resume_all(self, *, max_iterations: int = 8) -> list[MissionResult]:
        """Continue every interrupted mission. Called on startup.

        Wave-9: the fleet resumes IN PARALLEL on the department
        lanes (per-mission FIFO, priority-aware, owner reserve;
        width ``NM_MISSIONS_RESUME_WORKERS``). The old serial loop
        made one long mission starve every other interrupted
        mission behind its whole run — a slow queue at the exact
        moment (boot recovery) the fleet most needs speed. One bad
        row must not abort the batch: errors are logged per
        mission, recorded as errored learning, and the rest still
        resume. Results keep resumable() order.
        """
        from .department import resume_parallel

        fleet = self.store.resumable()
        for mission in fleet:
            _log.info("resuming interrupted mission %s", mission.id)

        def _on_error(mission: Any, exc: BaseException) -> None:
            if isinstance(exc, NoMoralsError):
                _log.error("could not resume mission %s: %s",
                           mission.id, classify(exc).message)
            else:
                _log.error("could not resume mission %s: %s: %s",
                           mission.id, type(exc).__name__, exc)

        return resume_parallel(self, fleet,
                               max_iterations=max_iterations,
                               on_error=_on_error)

    # ── watchdog ─────────────────────────────────────────────────────────────

    def health(self, *, limit: int = 50,
               stuck_after_seconds: float | None = None) -> dict[str, Any]:
        """Live-mission watchdog snapshot.

        A mission counts as *stuck* when it is live (running/paused) but has
        neither a fresh checkpoint nor a fresh heartbeat for longer than
        ``stuck_after_seconds`` — i.e. no sign of a worker at all. A mission
        on a long step keeps a fresh heartbeat and is *not* stuck.

        Returns ``{"active", "stuck", "stuck_after_seconds"}``; each active
        entry carries ``id``/``mission_id``, ``name``, ``status``,
        ``checkpoint_age_seconds`` (None when never checkpointed),
        ``heartbeat_age_seconds`` (None when never heartbeated),
        ``stuck`` and the ``stall`` record.
        Read-only: never mutates a mission.
        """
        threshold = (STUCK_AFTER_SECONDS if stuck_after_seconds is None
                     else max(1.0, float(stuck_after_seconds)))
        now = time.time()
        active: list[dict[str, Any]] = []
        stuck: list[str] = []
        # Wave-9: scan the WHOLE fleet. The old loop broke at the
        # display limit, so a stuck mission past position `limit`
        # was invisible to the watchdog — health reported ok while
        # missions rotted. `limit` caps only the returned `active`
        # page; `stuck` and `total_active` are complete.
        fleet = self.store.resumable()
        for mission in fleet:
            point = self.store.latest_checkpoint(mission.id)
            cp_age = (now - point.created_at) if point is not None else None
            hb_age = mission_liveness(mission)["heartbeat_age_s"]
            # None when never heartbeated: not fresh, never compared
            # against the threshold (same guard as cp_fresh below).
            hb_fresh = hb_age is not None and hb_age <= threshold
            cp_fresh = cp_age is not None and cp_age <= threshold
            is_stuck = (
                mission.status in (MissionStatus.RUNNING, MissionStatus.PAUSED)
                and not hb_fresh and not cp_fresh
            )
            if len(active) >= max(1, limit):
                if is_stuck:
                    stuck.append(mission.id)
                continue
            active.append({
                "id": mission.id,
                "mission_id": mission.id,
                "name": mission.name,
                "status": mission.status,
                "checkpoint_age_seconds": cp_age,
                "heartbeat_age_seconds": hb_age,
                "stuck": is_stuck,
                "stall": (mission.state or {}).get("stall"),
            })
            if is_stuck:
                stuck.append(mission.id)
        return {"active": active, "stuck": stuck,
                "total_active": len(fleet),
                "truncated": len(fleet) > len(active),
                "stuck_after_seconds": threshold}

    def self_heal(self, mission_id: str, *, background: bool = True,
                  max_iterations: int = 8) -> dict[str, Any]:
        """One best-effort heal attempt for a stuck mission. Never raises.

        - unknown/terminal mission: not attempted (history is not rewritten);
        - worker provably dead (no live process *and* stale heartbeat, the
          same probe ``MissionStore.reconcile`` uses): the stale heartbeat is
          dropped and the mission is resumed so its remaining steps re-drive;
        - worker alive: not attempted — the watchdog cried wolf on a long step.

        The heal is recorded on the mission row (``state["self_heal"]``);
        callers gate repeat attempts themselves. Returns
        ``{"attempted": bool, "mission_id", ...}``.
        """
        try:
            mission = self.store.get(mission_id)  # raises NotFound when unknown
        except Exception as exc:  # noqa: BLE001 - healing never raises
            return {"attempted": False, "mission_id": mission_id,
                    "error": f"{type(exc).__name__}: {exc}"}
        if mission.terminal:
            return {"attempted": False, "mission_id": mission_id,
                    "reason": f"mission is {mission.status}"}
        try:
            if mission_liveness(mission)["alive"]:
                return {"attempted": False, "mission_id": mission_id,
                        "reason": "worker appears alive"}
            # The worker is dead: drop the stale heartbeat and re-drive the
            # remaining steps. Status stays live (running/paused), so the os
            # state machine needs no repair — run() re-fires RUNNING, which
            # is an idempotent no-op on the transition hook. The dead
            # worker's run claim goes too: its pid is provably gone, so
            # the heal must not wait out the claim's freshness window.
            mission.state.pop("heartbeat", None)
            mission.state.pop("run_claim", None)
            mission.state["self_heal"] = {"at": time.time(),
                                         "reason": "worker dead; resumed remaining steps"}
            self.store.save(mission)
            _log.warning("self-healing mission %s (dead worker)", mission_id)
            if background:
                thread = threading.Thread(
                    target=self._self_heal_job,
                    args=(mission_id, max_iterations),
                    name=f"mission-selfheal-{mission_id[:8]}",
                    daemon=True,
                )
                thread.start()
                return {"attempted": True, "mission_id": mission_id,
                        "background": True}
            result = self.resume(mission_id, max_iterations=max_iterations)
            return {"attempted": True, "mission_id": mission_id,
                    "background": False, "status": result.status,
                    "ok": result.ok}
        except Exception as exc:  # noqa: BLE001 - healing never raises
            _log.warning("self-heal for mission %s failed: %s", mission_id, exc)
            return {"attempted": False, "mission_id": mission_id,
                    "error": f"{type(exc).__name__}: {exc}"}

    def _self_heal_job(self, mission_id: str, max_iterations: int) -> None:
        """Background half of :meth:`self_heal` — exceptions stay in the log."""
        try:
            self.resume(mission_id, max_iterations=max_iterations)
        except Exception:  # noqa: BLE001 - chat/watchdog must stay alive
            _log.exception("background self-heal failed for mission %s",
                           mission_id)

    # ── internals ────────────────────────────────────────────────────────────

    def _resume(self, mission: Mission) -> str:
        """Restore state from the newest checkpoint. Returns the label used."""
        point = self.store.latest_checkpoint(mission.id)
        if point is None:
            return ""
        # The row is newer than or equal to the checkpoint; prefer the row for
        # counters (they are written every step) but take the checkpoint's step
        # state if the row somehow lost it.
        if not mission.state.get("completed_steps") and point.state.get("completed_steps"):
            mission.state["completed_steps"] = point.state["completed_steps"]
        _log.info(
            "mission %s resuming from checkpoint %s (%d steps done)",
            mission.id, point.label or "unnamed",
            len(mission.state.get("completed_steps") or []),
        )
        return point.label or point.id

    def _plan(self, mission: Mission) -> list[Any]:
        """Ask the orchestrator for a decomposition, memoized in mission state.

        A degraded (template-fallback) plan is persisted to the router
        telemetry so ``nm mind`` shows the last plan_error — a mission that
        planned without a model must never look like a clean model plan.
        """
        cached = mission.state.get("plan")
        if cached:
            steps = _rehydrate_plan(mission.goal, cached)
            if not mission.state.get("plan_verdict"):
                # Legacy mission migration: derive + persist the
                # canonical verdict beside the legacy projection.
                _persist_verdict(mission, _verdict_for_steps(
                    mission, steps, producer="missions-legacy-plan",
                    plan_error=str(mission.state.get("plan_error")
                                   or "")))
                self.store.save(mission)
            return steps
        max_steps = int(mission.metadata.get("max_steps", 8))
        orchestrator = self._new_orchestrator(max_steps)
        plan = orchestrator.plan(mission.goal)
        # Fail fast, before any step runs: every decomposed step must
        # carry a role from the real catalog (the brain picks it; this
        # verifies it). A role-less or unknown-role step raises
        # ValidationError naming the step — the same fail-fast posture
        # _topo_levels takes for a broken dependency graph. (The
        # persisted-plan path above is exempt on purpose: legacy plans
        # rehydrate as-is and their bad steps settle as failures at
        # execution time.)
        validate_plan_roles(getattr(plan, "steps", None), source="plan")
        plan_error = getattr(plan, "plan_error", "") or ""
        if plan_error:
            mission.state["plan_error"] = plan_error
            try:
                from ..storage import router_telemetry

                router_telemetry.record_plan_error(
                    getattr(self.context, "db", None), plan_error, route="mission")
            except Exception:  # noqa: BLE001 - telemetry never breaks a mission
                _log.debug("mission plan-error telemetry failed", exc_info=True)
        mission.state["plan"] = _serialize_plan(plan, plan_error=plan_error)
        # The verdict is the truth; state["plan"] is its legacy
        # projection for rehydration. Producer verdict when the
        # orchestrator emitted one, else built from the same steps.
        verdict = getattr(plan, "verdict", None)
        if verdict is None:
            verdict = _verdict_for_steps(
                mission, list(plan.steps), plan_error=plan_error)
        else:
            verdict.mission_id = mission.id
        _persist_verdict(mission, verdict)
        self.store.save(mission)
        return plan.steps

    def _execute_step(self, mission: Mission, step: Any) -> StepOutcome:
        """Run one plan step through the orchestrator's agent for that role.

        Honors the step's retry policy (``retries`` / ``retry_backoff_s`` /
        ``retry_on`` from :func:`_step_policy`): a failed attempt retries
        while attempts remain, the error is retryable, the mission isn't
        cancelled and the budget isn't exhausted. Backoff is exponential
        with full jitter and sleeps cooperatively (cancel-aware).

        With an idempotency store attached, each attempt goes through
        :func:`dedupe`: a step whose key already completed returns its
        stored outcome (no duplicate side effects on the retry path), while
        a step that failed may retry. Real executions are counted in
        ``state["step_attempts"]`` — idempotency replays are not attempts.
        """
        policy = _step_policy(step)
        _payload = getattr(step, "payload", None) or {}
        if not (isinstance(_payload, dict)
                and _payload.get("timeout_s") is not None):
            # No explicit step timeout: mission metadata outranks the
            # H-7 default bound _step_policy filled in (it shadowed
            # the metadata entirely — wave-26 sibling find).  An
            # explicit step timeout_s (including 0 = opt out) wins.
            try:
                _meta = max(0.0, float(
                    (mission.metadata or {}).get("step_timeout_s") or 0.0))
            except (TypeError, ValueError):
                _meta = 0.0
            if _meta:
                policy["timeout_s"] = _meta
        max_attempts = 1 + policy["retries"]
        outcome: StepOutcome | None = None
        attempts = 0
        backoff_wait_s = 0.0
        for attempt_no in range(1, max_attempts + 1):
            outcome, executed = self._attempt_once(mission, step, policy)
            if executed:
                attempts = self._note_attempt(mission, step.name)
                self._record_step_duration(mission, step.name, outcome.seconds)
            if outcome.ok:
                break
            if attempt_no >= max_attempts:
                break
            if self._cancel or mission.budget_exhausted:
                break
            if not _retryable(outcome.detail, policy):
                break
            retry_policy = _policy_for_retry(outcome.detail, policy)
            delay = _backoff_delay(retry_policy, attempt_no,
                                   retry_policy["_error_class"])
            _log.info("mission %s step %s attempt %d failed (%s; class=%s); "
                      "retrying in %.1fs",
                      mission.id, step.name, attempt_no,
                      (outcome.detail or "")[:120],
                      retry_policy["_error_class"], delay)
            slept_from = self._clock()
            cancelled_mid_wait = not self._sleep_cancel_aware(delay)
            backoff_wait_s += self._clock() - slept_from
            if cancelled_mid_wait:
                outcome.detail += " [retry backoff interrupted by cancel]"
                break
        assert outcome is not None  # max_attempts >= 1 always
        if backoff_wait_s > 0:
            # The mission really spent this wall time waiting to retry —
            # charge it so the wall budget stays honest.
            outcome.seconds += backoff_wait_s
        if attempts > 1:
            # honest attempt count on the outcome (persisted with it)
            outcome.payload["_attempts"] = attempts
        return outcome

    def _attempt_once(self, mission: Mission, step: Any,
                      policy: dict[str, Any]) -> tuple[StepOutcome, bool]:
        """One execution of the step. Returns ``(outcome, executed)``.

        With an idempotency store, a completed key replays its stored
        outcome (``executed=False``); without one the step always runs.
        """
        started = self._clock()
        if self.idempotency is None:
            return self._run_step_agent(mission, step, started, policy), True
        key = step_idempotency_key(mission.id, step)

        def attempt() -> dict[str, Any]:
            return self._run_step_agent(mission, step, started,
                                        policy).to_dict()

        result = dedupe(
            self.idempotency,
            key,
            attempt,
            owner=f"mission:{mission.id}",
            succeeded=lambda value: bool(
                value.get("ok")) if isinstance(value, dict) else True,
            # the Stripe 422 rule: replaying a stored outcome is only safe
            # when the step is the same operation — a fingerprint mismatch
            # fails fast instead of replaying a stale outcome.
            fingerprint={"step": step.name,
                         "goal": str(getattr(step, "goal", "") or ""),
                         "role": str(getattr(step, "role", "") or "")},
            label="mission_step",
        )
        if not isinstance(result.value, dict):
            _log.error("idempotency record for step %s of mission %s is not "
                       "a dict; re-running without the stored outcome",
                       step.name, mission.id)
            return self._run_step_agent(mission, step, started, policy), True
        return StepOutcome.from_dict(result.value), result.executed

    def _note_attempt(self, mission: Mission, step_name: str) -> int:
        """Count a real step execution. Thread-safe; returns the new count."""
        with self._exec_lock:
            attempts = mission.state.setdefault("step_attempts", {})
            attempts[step_name] = int(attempts.get(step_name) or 0) + 1
            return attempts[step_name]

    def _record_step_duration(self, mission: Mission, step_name: str,
                              seconds: float) -> None:
        """Per-step wall time for the trailing-window ETA. Thread-safe,
        insertion-ordered (last entries = most recent steps), bounded."""
        with self._exec_lock:
            try:
                durations = mission.state.setdefault("step_durations", {})
                durations[step_name] = round(max(0.0, seconds), 3)
                while len(durations) > 64:
                    durations.pop(next(iter(durations)))
            except Exception:  # noqa: BLE001 - timing telemetry never breaks a run
                _log.debug("step duration record failed", exc_info=True)

    def _sleep_cancel_aware(self, seconds: float) -> bool:
        """Sleep in small slices. Returns False when cancelled mid-sleep."""
        deadline = self._clock() + max(0.0, seconds)
        while not self._cancel:
            remaining = deadline - self._clock()
            if remaining <= 0:
                return True
            time.sleep(min(0.25, remaining))
        return False

    def _run_step_agent(self, mission: Mission, step: Any,
                        started: float,
                        policy: dict[str, Any] | None = None) -> StepOutcome:
        """The actual agent invocation for one step (always executes).

        Runs under the step's idempotency scope
        (``mission:<id>:step:<step key>``): the missions dedupe layer
        above replays a COMPLETED step wholesale, but a step that dies
        mid-agent — after some of its tool calls already landed — is
        retried, and without scoped registry keys those calls would
        re-apply their effects. The scope is set HERE, not by the
        caller, because the timed path runs this on a raw daemon thread
        that inherits no context from the retry loop.
        """
        from ..core.idempotency_keys import idempotency_scope

        scope = (f"mission:{mission.id}:step:"
                 f"{step_idempotency_key(mission.id, step)}")
        with idempotency_scope(scope):
            return self._run_step_agent_inner(mission, step, started,
                                              policy)

    def _run_step_agent_inner(self, mission: Mission, step: Any,
                              started: float,
                              policy: dict[str, Any] | None = None
                              ) -> StepOutcome:
        """The agent invocation itself (see :meth:`_run_step_agent`).

        ``policy`` is optional (older monkeypatches pass three args); when
        it carries ``timeout_s`` the step runs under a hard deadline.
        """
        # Role gate, before anything runs: a step whose role is missing
        # (a persisted legacy plan) or unknown settles FAILED here —
        # it is never handed to a default agent. Fresh plans are
        # validated earlier (see _plan); this is the execution-time
        # backstop that legacy rows and replans also pass through.
        role = str(getattr(step, "role", "") or "").strip().lower()
        if not role:
            return StepOutcome(
                step=step.name,
                ok=False,
                detail="no role recorded for step",
                seconds=self._clock() - started,
            )
        if step_role_problem(step):
            return StepOutcome(
                step=step.name,
                ok=False,
                detail=f"unknown role recorded for step: {role!r}",
                seconds=self._clock() - started,
            )
        timeout_s = (policy or {}).get("timeout_s") or 0.0
        if timeout_s > 0:
            return self._run_step_agent_timed(mission, step, started,
                                              timeout_s)
        self._advise_resources(mission)
        from ..agents.roles import build_agent

        prompt = _step_prompt(mission, step)
        try:
            agent = build_agent(role, name=f"{mission.id[:8]}-{step.name}", context=self.context)
            # Agents that execute from the step itself (not just its
            # prompt) opt in via bind_step — the coding bridge uses it
            # to carry the step's payload (accept command, budget
            # overrides) into the real CodingAgent loop (pass #61).
            bind_step = getattr(agent, "bind_step", None)
            if callable(bind_step):
                bind_step(step)
            result = agent.run(prompt)
        except Exception as exc:  # noqa: BLE001 - a step failure is a result
            return StepOutcome(
                step=step.name,
                ok=False,
                detail=f"{type(exc).__name__}: {exc}",
                seconds=self._clock() - started,
            )
        output = result.output if isinstance(result.output, dict) else {"text": result.output}
        ok = bool(result.ok)
        detail = result.error or ""
        if ok and isinstance(result.output, dict):
            # Agents report "nothing was done / the required input was
            # absent" as a top-level "error" dict (MemoryAgent's
            # long-standing shape). Agent.run treats any normal return
            # as ok, so without this classification a hollow outcome
            # settles as a completed step — settle it as the failure
            # it declares itself to be.
            error = result.output.get("error")
            if error:
                ok = False
                detail = str(error)
        return StepOutcome(
            step=step.name,
            ok=ok,
            detail=detail,
            seconds=self._clock() - started,
            tokens=int(result.tokens or 0),
            payload={k: v for k, v in list(output.items())[:20]},
        )

    def _run_step_agent_timed(self, mission: Mission, step: Any,
                              started: float, timeout_s: float) -> StepOutcome:
        """Run one step under a hard deadline.

        The agent runs on a daemon thread; ``join(timeout_s)`` decides.
        An overrun is recorded as a *failed* outcome (retryable, honest
        about what happened) so the mission and the retry policy move on.
        The abandoned thread keeps running as a daemon — Python cannot
        safely kill a thread, and the outcome says so instead of hiding it.
        """
        box: dict[str, Any] = {}

        def _target() -> None:
            try:
                box["outcome"] = self._run_step_agent(
                    mission, step, started, {"timeout_s": 0.0})
            except BaseException as exc:  # noqa: BLE001 - never lose the thread
                box["error"] = exc

        thread = threading.Thread(
            target=_target, daemon=True,
            name=f"mission-step-{mission.id[:8]}-{step.name[:24]}")
        thread.start()
        thread.join(timeout_s)
        if thread.is_alive():
            _log.warning("mission %s step %s timed out after %.0fs "
                         "(agent thread abandoned)",
                         mission.id, step.name, timeout_s)
            return StepOutcome(
                step=step.name, ok=False,
                detail=(f"step timed out after {timeout_s:.0f}s — the agent "
                        "thread was abandoned and keeps running as a daemon; "
                        "the mission moves on"),
                seconds=self._clock() - started,
            )
        if "error" in box:
            exc = box["error"]
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise exc
            return StepOutcome(
                step=step.name, ok=False,
                detail=f"{type(exc).__name__}: {exc}",
                seconds=self._clock() - started,
            )
        outcome = box.get("outcome")
        if outcome is None:
            return StepOutcome(
                step=step.name, ok=False,
                detail="step thread ended with no outcome",
                seconds=self._clock() - started,
            )
        return outcome

    # ── saga compensation ──────────────────────────────────────────────
    #
    # When a multi-step mission fails partway, stopping is not enough —
    # the completed steps' side effects dangle. The orchestrated-saga
    # pattern runs each completed step's compensating action in reverse
    # order (refund, release, cancel). Rules, mined from the best saga
    # implementations:
    # - forward recovery (retry/replan) comes first; compensation is the
    #   last resort, on terminal failure only — never on cancel;
    # - compensations must be idempotent: they run under idempotency keys
    #   when a store is attached, and already-compensated steps are
    #   skipped via ``state["compensations"]``;
    # - a failed compensation is recorded and reported, never fatal to
    #   teardown.

    def compensate(self, mission_id: str) -> list[dict[str, Any]]:
        """Manually trigger compensation for a mission's completed steps.

        Operator re-run of the saga undo path (e.g. after fixing a broken
        compensation). Already-compensated steps are skipped.
        """
        mission = self.store.get(mission_id)  # raises NotFound when unknown
        steps = [StepOutcome(step=name, ok=True)
                 for name in (mission.state.get("completed_steps") or [])]
        return self._compensate(mission, steps)

    def _compensate(self, mission: Mission,
                    steps: list[StepOutcome]) -> list[dict[str, Any]]:
        """Run compensations for completed steps, newest first.

        Returns the full ``state["compensations"]`` log. Steps without a
        ``compensate`` policy are skipped silently — compensation is
        opt-in per step, declared where the side effect is defined.
        """
        plan = {s.name: s for s in
                _rehydrate_plan(mission.goal, mission.state.get("plan") or [])}
        seen = {s.step for s in steps}
        completed = [s.step for s in steps if s.ok]
        # steps completed in an earlier run (resume-then-fail) are not in
        # this run's outcomes — undo them too, after this run's steps.
        for name in (mission.state.get("completed_steps") or []):
            if name not in seen:
                completed.append(name)
        already = {c.get("step") for c in
                   (mission.state.get("compensations") or [])}
        log = list(mission.state.get("compensations") or [])
        for name in reversed(completed):
            if name in already:
                continue
            step = plan.get(name)
            instruction = _step_policy(step).get("compensate") if step is not None else ""
            if not instruction:
                continue
            entry = self._run_compensation(mission, name, step, instruction)
            log.append(entry)
            already.add(name)
            mission.state["compensations"] = log
            self.store.save(mission)
        return log

    def _run_compensation(self, mission: Mission, step_name: str,
                          step: Any, instruction: str) -> dict[str, Any]:
        """Execute one step's compensation. Never raises."""
        started = self._clock()
        outputs = (mission.state.get("outputs") or {}).get(step_name) or {}
        prompt = (
            "You are undoing a completed mission step (saga compensation).\n"
            f"Mission: {mission.name} — {mission.goal[:200]}\n"
            f"Step {step_name!r} did: {str(getattr(step, 'goal', '') or '')[:300]}\n"
            "Its recorded outputs: "
            f"{json.dumps(outputs, ensure_ascii=False, default=str)[:1000]}\n"
            f"Compensation instruction: {instruction}\n"
            "Undo the step's effects as completely as possible. Be careful "
            "and idempotent: if the effects are already undone, do nothing "
            "and say so.")

        def _run() -> dict[str, Any]:
            from ..agents.roles import build_agent

            agent = build_agent(
                "execution",
                name=f"{mission.id[:8]}-undo-{step_name[:16]}",
                context=self.context)
            result = agent.run(prompt)
            output = result.output
            text = (json.dumps(output, ensure_ascii=False, default=str)
                    if isinstance(output, dict) else str(output or ""))
            ok = bool(result.ok)
            detail = result.error or ""
            if ok and isinstance(output, dict) and output.get("error"):
                # Same classification as step outcomes: an agent that
                # reports a top-level "error" did not do the work —
                # the compensation is recorded as failed, not as a
                # successful undo that never happened.
                ok = False
                detail = str(output["error"])
            return {"ok": ok,
                    "detail": detail or text[:300]}

        outcome: dict[str, Any] = {"ok": False, "detail": "not run"}
        try:
            if self.idempotency is not None:
                key = idempotency_key(
                    "mission_compensation",
                    {"step": step_name, "instruction": instruction},
                    scope=mission.id)
                res = dedupe(self.idempotency, key, _run,
                             owner=f"mission:{mission.id}",
                             label="compensation")
                if isinstance(res.value, dict):
                    outcome = res.value
                else:
                    outcome = {"ok": False,
                               "detail": "compensation record unreadable"}
            else:
                outcome = _run()
        except Exception as exc:  # noqa: BLE001 - a failed undo is a record
            outcome = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
        entry = {
            "step": step_name,
            "ok": bool(outcome.get("ok")),
            "detail": str(outcome.get("detail") or "")[:500],
            "at": time.time(),
            "seconds": round(max(0.0, self._clock() - started), 3),
        }
        self._ledger(
            "compensated", mission,
            f"compensation for step {step_name}: "
            f"{'ok' if entry['ok'] else 'FAILED'} — {entry['detail'][:120]}",
            cost_seconds=entry["seconds"], ok=entry["ok"],
            metadata={"step": step_name})
        self._emit_bus("mission.step.compensated", {
            "mission_id": mission.id, "mission_name": mission.name,
            "step": step_name, "ok": entry["ok"]})
        _log.info("mission %s compensated step %s: %s",
                  mission.id, step_name, "ok" if entry["ok"] else "FAILED")
        return entry

    def _finish(
        self,
        mission: Mission,
        status: str,
        steps: list[StepOutcome],
        started: float,
        resumed_from: str,
        *,
        error: str = "",
        reflect: bool = True,
    ) -> MissionResult:
        lessons: list[str] = []
        if status != MissionStatus.CANCELLED:
            # An external cancel that landed while the final step (or
            # teardown itself) was in flight wins over the computed
            # verdict — the owner's cancel is never overwritten by a
            # "done"/"failed" the run was about to write.
            try:
                persisted_status = self.store.get(mission.id).status
            except Exception:  # noqa: BLE001 - guard is best-effort
                persisted_status = ""
            if (persisted_status == MissionStatus.CANCELLED
                    or mission.status == MissionStatus.CANCELLED):
                status = MissionStatus.CANCELLED
                error = error or "cancelled"
        if status == MissionStatus.DONE:
            # Acceptance gate: a mission that finished its steps but carries
            # acceptance criteria must pass VERIFYING before it may COMPLETE.
            # A failed verification becomes a real FAILED — never a silent
            # success.
            mission, status, error = self._verify_acceptance(mission, error)
        if status == MissionStatus.DONE:
            # Delegation gate: a mission whose delegated work is still
            # under open work contracts has not finished — accountable
            # delegation (agents.delegation) refuses the DONE verdict
            # the same way the acceptance gate does.
            mission, status, error = self._verify_delegation(mission, error)
        mission.status = status
        # Terminal verdict truth (wave 17): status + failure label
        # land in state beside the legacy plan projection.
        try:
            verdict = getattr(self, "_run_verdict", None)
            if verdict is None:
                verdict = mission.plan_verdict()
            verdict.status = {
                MissionStatus.DONE: "done",
                MissionStatus.FAILED: "failed",
                MissionStatus.CANCELLED: "cancelled",
            }.get(status, verdict.status)
            if error and status != MissionStatus.DONE:
                from ..planning.verdict import FailureLabel, \
                    classify_failure
                label = classify_failure(error)
                if not any(f.label == label and f.detail == error[:500]
                           for f in verdict.failure_labels):
                    verdict.failure_labels.append(FailureLabel(
                        label, error[:500], source="missions"))
            _persist_verdict(mission, verdict)
        except Exception:  # noqa: BLE001 - verdict never breaks finish
            _log.debug("mission terminal verdict failed", exc_info=True)
        final_state = {
            MissionStatus.DONE: "COMPLETED",
            MissionStatus.FAILED: "FAILED",
            MissionStatus.CANCELLED: "CANCELLED",
        }.get(status)
        if final_state is not None:
            updated = self._os_transition(mission.id, final_state,
                                          f"finished: {status}")
            if updated is not None:
                mission = updated

        if status == MissionStatus.FAILED:
            # Orchestrated saga: undo completed steps in reverse order.
            # Runs before reflection so the reflection can note what was
            # compensated. Never on CANCELLED — a cancel is operator
            # intent, not a failure to clean up after.
            self._compensate(mission, steps)

        if reflect and status in {MissionStatus.DONE, MissionStatus.FAILED}:
            score, lessons = self._reflect(mission, steps, status)
            mission.success = score
            # Reflect lessons → FailureKB (agents+cognition round):
            # a failed mission's lessons land as a KB note on its
            # cluster so /cognition lessons + the failure loop see
            # them. Best-effort; knob mission_reflect_kb_note
            # (default on).
            if lessons and status == MissionStatus.FAILED:
                try:
                    from ..cognition.failure_kb import FailureKB
                    from ..cognition.surfaces import knob
                    if str(knob(getattr(self.context, "settings", None),
                                "mission_reflect_kb_note", "on")).lower() \
                            not in ("0", "off", "false", "no"):
                        FailureKB(db=self.store.db).note_for_error(
                            "mission", error or mission.goal,
                            f"mission reflect [{mission.name}]: "
                            + "; ".join(lessons)[:500])
                except Exception:  # noqa: BLE001 — never break finish
                    _log.debug("mission reflect KB note failed",
                               exc_info=True)
            self.store.record_reflection(
                mission.id, score=score,
                summary=f"{status} after {mission.iterations} iterations",
                lessons=lessons,
                weights=self.context.memory.stats_snapshot()["weights"]
                if getattr(self.context, "memory", None) is not None else {},
            )

        self.store.save(mission)
        self.store.checkpoint(mission, label=f"final:{status}")
        # Department learning, true label (wave-9): done=success,
        # failed=failure, owner-cancelled=denied access-path (never
        # incompetence, never success). Fail-open.
        try:
            from .department import record_mission_outcome, terminal_label
            _success, _label = terminal_label(status)
            record_mission_outcome(
                "mission_terminal", _success, status=_label,
                detail=f"mission {status}: {(error or mission.name)[:160]}",
                latency_ms=max(0.0, (self._clock() - started) * 1000))
        except Exception:  # noqa: BLE001 - learning never breaks finish
            _log.debug("mission terminal learning failed", exc_info=True)
        self._post_terminal_learning(mission, status, steps, lessons)
        self._report("on_terminal", mission, status, error=error)
        self._ledger(
            "terminal", mission,
            f"mission {status}: {mission.name} "
            f"({mission.iterations} iterations)",
            cost_seconds=self._clock() - started,
            cost_tokens=mission.spent_tokens,
            ok=(status == MissionStatus.DONE),
            learned="; ".join(lessons)[:500],
            metadata={"status": status, "iterations": mission.iterations,
                      "success": mission.success})
        self._emit_bus("mission.terminal", {
            "mission_id": mission.id, "mission_name": mission.name,
            "status": status, "success": mission.success,
            "iterations": mission.iterations,
            "spent_wall": round(mission.spent_wall, 1),
            "spent_tokens": mission.spent_tokens,
        })
        if status == MissionStatus.FAILED:
            self._escalate(mission, error)
        # M-15: surface per-kind counts + process fallbacks in the
        # terminal summary. Kinds come from the persisted plan; a step
        # with no plan kind counts under "unknown".
        _kind_by_name: dict[str, str] = {}
        try:
            for _entry in (mission.state or {}).get("plan") or []:
                if isinstance(_entry, dict) and _entry.get("name"):
                    _kind_by_name[str(_entry.get("name"))] = str(
                        _entry.get("kind") or "unknown")
        except Exception:  # noqa: BLE001 - summary telemetry never breaks finish
            _kind_by_name = {}
        _per_kind: dict[str, int] = {}
        for _outcome in steps:
            _kind = _kind_by_name.get(_outcome.step, "unknown")
            _per_kind[_kind] = _per_kind.get(_kind, 0) + 1
        _log.info("mission %s finished: %s (success=%s)", mission.id, status, mission.success)
        return MissionResult(
            mission_id=mission.id,
            status=status,
            success=mission.success,
            iterations=mission.iterations,
            steps=steps,
            resumed_from=resumed_from,
            lessons=lessons,
            seconds=self._clock() - started,
            error=error,
            process_fallbacks=int(getattr(self, "_process_fallbacks", 0) or 0),
            per_kind=_per_kind,
        )

    def _verify_delegation(
        self, mission: Mission, error: str
    ) -> tuple[Mission, str, str]:
        """Delegation gate beside the acceptance gate.

        When the mission carries work contracts (agents.delegation),
        every contract must be terminal — completed, waived or refused
        by the governing roles — before the mission may finish DONE.
        Missions without contracts keep the historical direct path.
        A broken delegation store never fails a mission by itself: the
        gate is best-effort, like the other terminal organs.
        """
        try:
            from ..agents.delegation import DelegationStore

            db = getattr(self.context, "db", None)
            if db is None:
                return mission, MissionStatus.DONE, error
            store = DelegationStore(db)
            open_contracts = store.open_contracts(mission.id)
        except Exception as exc:  # noqa: BLE001 - best-effort gate
            _log.warning("mission %s delegation gate skipped: %s",
                         mission.id, exc)
            return mission, MissionStatus.DONE, error
        if not open_contracts:
            return mission, MissionStatus.DONE, error
        ids = ", ".join(c.id for c in open_contracts[:5])
        return mission, MissionStatus.FAILED, (
            f"delegation incomplete: {len(open_contracts)} work "
            f"contract(s) not completed ({ids}) — delegated work must "
            "carry its evidence and verifier sign-off before the "
            "mission can finish")

    def _post_terminal_learning(
        self, mission: Mission, status: str, steps: list[StepOutcome],
        lessons: list[str],
    ) -> None:
        """Settle skill usage + distill a draft skill from the mission.

        Best-effort throughout: learning never breaks teardown.  The
        skillbook settle records this mission's outcome against every
        skill it loaded (drafts auto-promote after two distinct
        successful missions), and a mission with something to teach
        leaves a distilled draft skill behind.
        """
        try:
            from ..skills.distill_files import distill_task, should_distill
            from ..skills.filebook import default_library

            library = default_library()
            library.settle_mission(mission.id,
                                   success=status == MissionStatus.DONE)
            plan = mission.state.get("plan") or {}
            raw_steps = plan.get("steps") if isinstance(plan, dict) \
                else plan
            step_records = []
            for raw in raw_steps or []:
                if isinstance(raw, dict):
                    step_records.append({
                        "name": raw.get("name") or "step",
                        "role": raw.get("role") or "",
                        "tools": raw.get("tools") or []})
            task = {
                "goal": mission.goal, "mission_id": mission.id,
                "outcome": "done" if status == MissionStatus.DONE
                else "failed",
                "summary": f"{status} after {mission.iterations} "
                           "iterations",
                "steps": step_records, "lessons": list(lessons or []),
            }
            if should_distill(task):
                # The draft write is journaled in the skill usage log
                # (the distill entry) — deliberately NOT in the
                # autonomy ledger, whose terminal vocabulary is pinned
                # by the finish-guard tests.
                distill_task(library, task)
        except Exception as exc:  # noqa: BLE001 - learning is best-effort
            _log.debug("mission %s post-terminal learning skipped: %s",
                       mission.id, exc)

    def _escalate(self, mission: Mission, error: str) -> None:
        """Owner escalation on terminal failure: what failed, what was
        done, what it cost, and how to resume.  Best-effort — a broken
        notifier must not break mission teardown."""
        try:
            from ..agents.notifier import Notifier

            completed = mission.state.get("completed_steps") or []
            body = (
                f"Mission {mission.name!r} failed.\n"
                f"Goal: {mission.goal[:300]}\n"
                f"Steps done ({len(completed)}): "
                f"{', '.join(completed[:8]) or 'none'}\n"
                f"Cost: {mission.iterations} iterations, "
                f"{mission.spent_wall:.0f}s wall, {mission.spent_tokens} tokens\n"
                f"Error: {(error or '')[:500]}\n"
                f"Resume with: nm mission redrive {mission.id}"
            )
            _notifier = Notifier(self.context)
            _title = f"\u274c mission failed: {mission.name}"
            try:
                _notifier.publish(
                    "mission", _title, body,
                    output_meta={"mission_id": mission.id,
                                 "mission_name": mission.name,
                                 "status": "failed"},
                    alert_hints={"failed": True,
                                 "subject": f"mission {mission.name}"})
            except TypeError:
                # A notifier whose publish predates the alert_policy
                # kwargs (the module-level Notifier is a known test
                # seam): the escalation still lands, un-tiered.
                _notifier.publish("mission", _title, body)
            self._ledger("escalated", mission,
                         f"escalated failure to owner: {(error or '')[:120]}",
                         ok=False)
            _log.warning("mission %s escalated to owner", mission.id)
        except Exception:  # noqa: BLE001
            _log.debug("mission escalation failed", exc_info=True)

    def _verify_acceptance(
        self, mission: Mission, error: str
    ) -> tuple[Mission, str, str]:
        """VERIFYING gate before a mission may COMPLETE.

        When the mission carries acceptance criteria
        (``state["acceptance"]``), transition RUNNING -> VERIFYING and run
        ``nomorals.os.mission_state.evaluate_acceptance`` against the
        mission's artifacts + persisted evidence. Returns
        ``(mission, status, error)``: DONE when verification passes, FAILED
        with a concrete reason when it does not — a failed verification is
        never a silent success. Missions without criteria keep the
        historical direct path (no VERIFYING detour, nothing blocks
        completion), but the completion is honestly recorded as
        ``not_verified`` in ``state["verification"]`` — a DONE earned on
        step completion alone must never be indistinguishable from a
        DONE that passed acceptance verification (or from a mission
        that never reached the gate at all).

        The os import is lazy and dynamic (``importlib``): missions (L5)
        must not import os (L6) statically — see
        ``nomorals.missions.wiring`` for the sanctioned pattern.
        """
        acceptance = mission.acceptance
        if not acceptance:
            mission.state["verification"] = {
                "passed": None,
                "status": "not_verified",
                "reason": ("no acceptance criteria supplied — completion "
                           "rests on step completion alone"),
                "criteria": [],
                "required_criteria_failed": [],
                "artifact_types": {"required": [], "present": [],
                                   "missing": []},
            }
            self.store.save(mission)
            return mission, MissionStatus.DONE, error
        updated = self._os_transition(mission.id, "VERIFYING",
                                      "acceptance verification")
        if updated is not None:
            mission = updated
        try:
            mission_state = importlib.import_module("nomorals.os.mission_state")
            acceptance_obj = mission_state.MissionAcceptance.from_dict(acceptance)
            passed, details = mission_state.evaluate_acceptance(
                mission, self._artifact_store(), acceptance_obj)
        except Exception as exc:  # noqa: BLE001 - a broken verifier fails the mission, never the runner
            passed = False
            details = {"passed": False,
                       "error": f"{type(exc).__name__}: {exc}",
                       "criteria": [],
                       "required_criteria_failed": [],
                       "artifact_types": {"required": [], "present": [],
                                          "missing": []}}
            _log.warning("mission %s acceptance evaluation failed: %s",
                         mission.id, exc)
        mission.state["verification"] = details
        self.store.save(mission)
        if passed:
            _log.info("mission %s acceptance verified", mission.id)
            return mission, MissionStatus.DONE, error
        parts: list[str] = []
        failed = details.get("required_criteria_failed") or []
        if failed:
            parts.append("failed criteria: " + ", ".join(str(n) for n in failed))
        missing = (details.get("artifact_types") or {}).get("missing") or []
        if missing:
            parts.append("missing artifact types: " + ", ".join(str(t) for t in missing))
        detail = "; ".join(parts) or "acceptance criteria not met"
        if details.get("error"):
            detail += f" ({details['error']})"
        verr = f"acceptance verification failed — {detail}"
        _log.warning("mission %s %s", mission.id, verr)
        return mission, MissionStatus.FAILED, verr

    def _artifact_store(self) -> Any:
        """ArtifactStore for acceptance evaluation.

        Injected via the constructor in tests; otherwise built lazily from
        the context db (same layout ``nm mission redrive`` uses) and
        memoized, so constructing a runner never touches the filesystem.
        """
        if self.artifact_store is not None:
            return self.artifact_store
        from pathlib import Path

        from ..storage.artifacts import ArtifactStore
        from ..storage.blob import BlobStore

        db = getattr(self.context, "db", None)
        if db is None:
            raise ValidationError(
                "acceptance verification needs a context with a db")
        db_path = getattr(db, "path", None)
        blob_dir = Path(db_path).parent / "blobs" if db_path else Path("data/blobs")
        self.artifact_store = ArtifactStore(db, BlobStore(db, blob_dir))
        return self.artifact_store

    def _reflect(
        self, mission: Mission, steps: list[StepOutcome], status: str
    ) -> tuple[float, list[str]]:
        """Score the outcome mostly mechanically.

        A purely model-judged score is not trustworthy enough to drive promotion,
        so the base score is arithmetic and the model only adjusts it.
        """
        total = max(1, len(steps))
        done = sum(1 for s in steps if s.ok)
        score = done / total
        if status == MissionStatus.FAILED:
            score *= 0.5
        lessons = [
            f"step {s.step} failed: {s.detail[:120]}" for s in steps if not s.ok
        ][:5]
        if status == MissionStatus.DONE and not lessons:
            lessons.append(f"completed {done}/{total} steps in {mission.iterations} iterations")

        # Retune recall weights from the outcome: a mission that failed should
        # make future recall lean harder on lexical matching.
        memory = getattr(self.context, "memory", None)
        if memory is not None and status == MissionStatus.FAILED:
            weights = memory.stats_snapshot()["weights"]
            bumped = dict(weights)
            bumped["lexical"] = min(0.4, bumped.get("lexical", 0.15) + 0.05)
            memory.tune_weights(bumped, actor="reflector",
                                reason=f"mission failed: {mission.id}")
        return round(score, 4), lessons


def _step_prompt(mission: Mission, step: Any) -> str:
    """Build the prompt for one step, including what earlier steps produced.

    Compatibility wrapper: assembly now runs through
    :class:`nomorals.context.ContextEngine` (legacy-compatible mode), so
    existing callers see byte-identical output.  New callers can ask the
    engine for the full token-budgeted assembly via
    ``ContextEngine().build_step_prompt(mission, step, rich=True)``.
    """
    from ..context import ContextEngine

    return ContextEngine().build_step_prompt(mission, step)


def _serialize_plan(plan: Any, *, plan_error: str = "") -> list[dict[str, Any]]:
    entries = []
    for s in plan.steps:
        payload = getattr(s, "payload", None)
        entry = {
            "name": s.name,
            "goal": s.goal,
            "role": s.role,
            "kind": s.kind.value,
            "depends_on": list(s.depends_on),
        }
        # step execution policies ride along in the payload so a resumed
        # mission honors the same degraded/continue/fail-fast/retry/timeout
        # behavior it was planned with
        if isinstance(payload, dict):
            policy = {k: payload[k] for k in (
                "optional", "on_failure", "retries", "retry_backoff_s",
                "retry_on", "timeout_s", "schedule_timeout_s",
                "needs_approval", "compensate", "accept",
                "max_tokens") if k in payload}
            if policy:
                entry["policy"] = policy
        entries.append(entry)
    # The degradation marker rides along with the persisted plan so a
    # resumed mission stays honest about how it was planned.
    if plan_error:
        entries.append({"__plan_error__": plan_error})
    return entries


def _rehydrate_plan(goal: str, raw: Iterable[dict[str, Any]]) -> list[Any]:
    """Rebuild OrchestratorPlanStep objects from their persisted form."""
    from ..agents.orchestrator import OrchestratorPlanStep

    steps = []
    for entry in raw:
        if "__plan_error__" in entry:
            # Degradation marker (see _serialize_plan): not a step.
            continue
        try:
            kind = TaskKind(entry.get("kind", "io"))
        except ValueError:
            kind = TaskKind.IO
        payload = dict(entry.get("policy") or {})
        steps.append(
            OrchestratorPlanStep(
                name=str(entry.get("name") or "step"),
                goal=str(entry.get("goal") or ""),
                # No default: a legacy entry without a role stays
                # role-less, and the runner settles that step as FAILED
                # ("no role recorded for step") instead of silently
                # resurrecting it as an execution step.
                role=str(entry.get("role") or "").strip().lower(),
                kind=kind,
                depends_on=list(entry.get("depends_on") or []),
                payload=payload,
            )
        )
    return steps
