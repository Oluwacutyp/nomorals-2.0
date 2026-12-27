"""The general agent — brain-directed, not scoped to one job.

Owner shape (2026-12-02, reaffirmed since): the brain is the
directing layer, NEVER an agent; a general AGENT is wanted — the
same :class:`~nomorals.agents.base.Agent` shape as the fixed
specialists (cipher, decoder, db), not scoped to one job, directed
by the brain.

What existed before this module: ``DevonAgent``
(``agents/devon.py``) is a scoped dev/investigation agent — not an
``Agent`` subclass, a static ~70-tool catalog, read-mostly.  The
partner brain ran the tool loop itself on owner DMs, so the brain
was both director and worker.  This module is the missing worker:

* **Same Agent shape.**  :class:`GeneralAgent` subclasses ``Agent``:
  identity, capability intersection with its parent, budget,
  cancellation, spawn/lineage, result accounting — identical
  contract to every specialist.
* **Brain-directed.**  Every run starts from a directive: an
  explicit directive from the brain when it supplies one
  (``brain.direct_general_agent(goal)``), else a directive composed
  from the living-learning digest + the agent's own graded policy
  weight.  The brain directs; this agent does.
* **Full tool harness.**  Inline runs go through the real
  ``ToolCallingLoop`` over the live registry (the whole census,
  capability-gated at call time, ranked listing for the prompt —
  any registered tool remains callable by name).  No static
  catalog to rot.
* **Missions.**  Long/multi-step goals (or ``mode="mission"``) run
  as durable missions through the wired mission runner —
  checkpointed, acceptance-verifiable, resumable.
* **Specialists.**  ``delegate(role, task)`` spawns a fixed
  specialist (role-spec agents via the registry bridge) as a child
  with narrowed budget/capabilities.
* **Living-learning wired.**  Before a run it reads its graded
  slice + lesson digest; after a run it journals the outcome
  (``kind="agent"``, ``name="general"`` / ``"general:<mode>"``) so
  grading, lessons and dispatch policy learn from it like every
  other action population.
* **No-model honesty.**  With no real model up and no injected llm,
  it returns the deterministic part (directive, inventory, mission
  availability) plus an honest note — never a faked answer.

Surfaces: the ``general_agent`` tool (so NL owner DM reaches it
through the brain's tool loop), ``/general <goal>`` in chat, and
the partner brain's owner-DM path, which now delegates the work
to this agent under its direction
(``partner.general_agent_nl``, default on).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from ..core.logging_setup import get_logger
from ..core.policy import Capability, CapabilitySet
from .base import Agent, Budget

__all__ = ["GeneralAgent", "register", "MODES"]

_log = get_logger(__name__)

MODES = ("auto", "inline", "mission")

#: Goal shapes that read as long/multi-step work — a mission's
#: durable checkpointing earns its keep there.  Evidence inputs to
#: the mode decision, never a hard routing table: an explicit mode
#: always wins, and the decision is reported in the result.
_MISSION_MARKERS = (
    "mission", "in the background", "background", "overnight",
    "keep working", "until done", "multi-step", "multistep",
    "step by step plan", "long-running", "long running",
)
_MISSION_MIN_WORDS = 60


class GeneralAgent(Agent):
    """The unscoped worker the brain directs.

    ``context`` is the dependency container (``context.tools`` the
    live registry, ``context.db``, ``context.capabilities``,
    ``context.router``).  ``brain`` is the directing layer
    (PartnerBrain or anything with ``direct_general_agent``);
    ``llm``/``loop_factory``/``mission_runner_factory`` are
    injection seams for tests and alternate profiles.
    """

    role = "general"
    #: No narrowing of its own: the general agent carries the full
    #: grant it is given, intersected with its parent's — privilege
    #: still narrows down the tree, exactly like specialists.
    required_capabilities: tuple[str, ...] = ()

    def __init__(
        self,
        context: Any = None,
        *,
        brain: Any = None,
        gateway: Any = None,
        llm: Any = None,
        loop_factory: Callable[..., Any] | None = None,
        mission_runner_factory: Callable[..., Any] | None = None,
        listing_limit: int = 80,
        name: str = "",
        budget: Budget | None = None,
        parent: Agent | None = None,
    ) -> None:
        super().__init__(name=name, context=context, budget=budget,
                         parent=parent)
        self.brain = brain
        self.gateway = gateway
        self._llm = llm
        self._loop_factory = loop_factory
        self._mission_runner_factory = mission_runner_factory
        self.listing_limit = max(0, int(listing_limit))

    # ── brain direction ──────────────────────────────────────────
    def directive(self, goal: str, *, explicit: str = "") -> dict[str, Any]:
        """The brain's direction for one goal.

        Explicit brain direction wins; otherwise the directive is
        composed from the living-learning digest and this agent's
        own graded policy weight — direction from evidence, not a
        pasted prompt.
        """
        text = (explicit or "").strip()
        source = "explicit" if text else ""
        if not text and self.brain is not None:
            direct = getattr(self.brain, "direct_general_agent", None)
            if callable(direct):
                try:
                    given = direct(goal)
                    if isinstance(given, dict):
                        text = str(given.get("directive") or "").strip()
                    else:
                        text = str(given or "").strip()
                    if text:
                        source = "brain"
                except Exception as exc:  # noqa: BLE001 - direction degrades
                    _log.debug("brain direction failed: %s", exc)
        digest = ""
        weight = 1.0
        grade: dict[str, Any] = {}
        try:
            from ..cognition.living_learning import digest_for_brain, grade_slices, policy_weight
            digest = digest_for_brain(self.context)
            weight = policy_weight(self.context, kind="agent",
                                   name="general")
            for g in grade_slices(self.context, kind="agent"):
                if g["name"] == "general":
                    grade = g
                    break
        except Exception as exc:  # noqa: BLE001 - learning degrades open
            _log.debug("living-learning directive read failed: %s", exc)
        if not text:
            source = "living-learning"
            text = (
                "Work the goal end to end with the full tool "
                "harness. Digest what tools return — never dump raw "
                "output as the answer. Prefer the strongest real "
                "path; name walls honestly instead of faking "
                "success.")
            if grade.get("verdict") in ("weak", "failing"):
                text += (
                    f" Your own graded record is {grade['verdict']} "
                    f"({round(grade['rate'] * 100)}% over "
                    f"{grade['n']} runs) — verify each step's "
                    "result before building on it.")
        return {
            "goal": goal,
            "directive": text,
            "source": source,
            "lessons_digest": digest,
            "policy_weight": weight,
            "grade": grade,
        }

    def decide_mode(self, goal: str, mode: str = "auto") -> str:
        mode = (mode or "auto").strip().lower()
        if mode in ("inline", "mission"):
            return mode
        low = f" {goal.lower()} "
        if any(m in low for m in _MISSION_MARKERS):
            return "mission"
        if len(goal.split()) >= _MISSION_MIN_WORDS:
            return "mission"
        return "inline"

    # ── work ─────────────────────────────────────────────────────
    def work(self, task_input: Any) -> Any:
        spec = self._normalize(task_input)
        goal = spec["goal"]
        if not goal:
            raise ValueError("general agent needs a goal")
        started = time.perf_counter()
        # Recursion fence: the general_agent tool is itself in the
        # harness this agent drives, so a model can ask the general
        # agent to ask the general agent.  Depth is bounded on the
        # shared context; past it the run refuses honestly instead
        # of spawning a loop of directors.
        extras = getattr(self.context, "extras", None)
        depth = 0
        if isinstance(extras, dict):
            depth = int(extras.get("_general_agent_depth") or 0)
            if depth >= 2:
                return {"ok": False, "mode": "refused",
                        "error": "general agent recursion depth "
                                 "reached — work the goal directly "
                                 "with tools instead of delegating "
                                 "to another general agent",
                        "inventory": self._inventory()}
            extras["_general_agent_depth"] = depth + 1
        directive = self.directive(goal, explicit=spec["directive"])
        mode = self.decide_mode(goal, spec["mode"])
        try:
            if mode == "mission":
                result = self._run_mission(goal, directive, spec)
            else:
                result = self._run_inline(goal, directive, spec)
        except Exception as exc:
            self._record(False, mode, time.perf_counter() - started,
                         detail=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if isinstance(extras, dict):
                extras["_general_agent_depth"] = depth
        result["directive"] = directive
        result["mode"] = mode
        result["agent"] = {"id": self.id, "name": self.name,
                           "role": self.role,
                           "lineage": self.lineage()}
        ok = bool(result.get("ok", True))
        self._record(ok, mode, time.perf_counter() - started,
                     detail=str(result.get("error") or ""))
        return result

    def _normalize(self, task_input: Any) -> dict[str, Any]:
        spec = (dict(task_input) if isinstance(task_input, dict)
                else {"goal": str(task_input or "")})
        return {
            "goal": str(spec.get("goal") or spec.get("task") or "").strip(),
            "mode": str(spec.get("mode") or "auto"),
            "directive": str(spec.get("directive") or ""),
            "actor": str(spec.get("actor") or "owner"),
            "capabilities": spec.get("capabilities"),
            "route": dict(spec.get("route") or {}),
            "context_lines": list(spec.get("context_lines") or ()),
            "history": list(spec.get("history") or ()),
            "loop_ctx": dict(spec.get("loop_ctx") or {}),
            "persona_extra": str(spec.get("persona_extra") or ""),
            "name": str(spec.get("name") or ""),
            "acceptance": spec.get("acceptance"),
        }

    def _registry(self) -> Any:
        return getattr(self.context, "tools", None)

    def _inventory(self) -> dict[str, Any]:
        registry = self._registry()
        names: list[str] = []
        if registry is not None:
            try:
                names = list(registry.names())
            except Exception:  # noqa: BLE001 - inventory is a report
                names = []
        return {"tools": len(names)}

    def _model_available(self) -> bool:
        if self._llm is not None or self._loop_factory is not None:
            return True
        try:
            from .partner.brain_dispatch import brain_available
            return bool(brain_available(self.context))
        except Exception:  # noqa: BLE001 - unknown reads as available;
            return True   # the loop itself reports model failure

    def _run_inline(self, goal: str, directive: dict[str, Any],
                    spec: dict[str, Any]) -> dict[str, Any]:
        registry = self._registry()
        if registry is None:
            return {"ok": False, "mode": "inline",
                    "error": "no tool registry on context — the "
                             "general agent has no harness to work "
                             "with",
                    "inventory": self._inventory()}
        if not self._model_available():
            # No-model rule: deterministic part + honest note.
            return {
                "ok": False, "mode": "inline", "degraded": True,
                "error": "no model up — the general agent cannot "
                         "plan tool work without the brain's model",
                "answer": (
                    "No model is up, so I can't work this goal yet. "
                    f"What is solid: the directive is recorded, "
                    f"{self._inventory()['tools']} tools are in the "
                    "harness, and a durable mission can hold the "
                    "goal until a model returns (mode='mission' "
                    "still needs a model to plan its steps)."),
                "inventory": self._inventory(),
            }
        loop = self._make_loop(registry)
        context_lines = list(spec["context_lines"])
        context_lines.append(
            f"Brain directive ({directive['source']}): "
            f"{directive['directive']}")
        if directive["lessons_digest"]:
            context_lines.append(directive["lessons_digest"])
        capabilities = spec["capabilities"]
        if capabilities is None:
            # Fail closed (profile-runtime Track B): a spec that
            # names no capabilities runs with the safe read-only
            # preset (fs.read, mem.read, db.read, sched.read) —
            # never the full owner grant the context happens to
            # carry. Callers that need more pass it explicitly:
            # the brain passes its turn grant, /general passes the
            # owner grant, the general_agent tool passes the
            # context grant. An explicit empty set stays empty.
            try:
                capabilities = CapabilitySet.role("readonly")
            except Exception:  # noqa: BLE001 - preset must never break a run
                capabilities = CapabilitySet.of(
                    Capability.FS_READ, Capability.MEM_READ,
                    Capability.DB_READ, Capability.SCHED_READ)
        # Embodiment: the general agent works inside the body —
        # identity/catalog/tools/organs/state ride every run,
        # caller persona notes append, never replace.
        _body = ""
        try:
            from .embodiment import body_block
            _body = body_block(self.context, registry,
                               actor=spec["actor"])
        except Exception:  # noqa: BLE001 — body never breaks work
            _body = ""
        result = loop.run(
            goal,
            context_lines=context_lines,
            history=spec["history"],
            actor=spec["actor"],
            capabilities=capabilities,
            route=spec["route"] or None,
            persona_extra="\n\n".join(
                part for part in (_body, spec["persona_extra"])
                if part),
            loop_ctx=spec["loop_ctx"] or None,
        )
        self.check_cancelled()
        return {
            "ok": bool(getattr(result, "ok", True)),
            "answer": str(getattr(result, "answer", "") or ""),
            "tools_used": list(getattr(result, "tools_used", []) or []),
            "iterations": int(getattr(result, "iterations", 0) or 0),
            "degraded": bool(getattr(result, "degraded", False)),
            "degrade_note": str(getattr(result, "degrade_note", "") or ""),
            "model": str(getattr(result, "model", "") or ""),
            "error": str(getattr(result, "error", "") or ""),
            "inventory": self._inventory(),
            # The raw loop result rides along for callers that
            # convert it themselves (partner brain NL path).
            "loop_result": result,
        }

    def _make_loop(self, registry: Any) -> Any:
        if self._loop_factory is not None:
            return self._loop_factory(registry)
        from .partner.tool_loop import ToolCallingLoop
        llm = self._llm
        if llm is None and self.brain is not None:
            responder = getattr(self.brain, "responder", None)
            make = getattr(responder, "_brain_for_reply", None)
            if callable(make):
                llm = make()
        if llm is None:
            from ..llm.brain import brain_for
            llm = brain_for(self.context)
        cfg = getattr(getattr(self.context, "settings", None),
                      "partner", None)

        def _knob(name: str, default: Any) -> Any:
            value = getattr(cfg, name, default)
            return default if value is None else value

        return ToolCallingLoop(
            llm, registry,
            max_iterations=_knob("tool_loop_max_iterations", 0),
            max_tool_calls_per_turn=_knob(
                "tool_loop_max_calls_per_turn", 0),
            tool_timeout_s=_knob("tool_loop_tool_timeout_s", 90.0),
            total_timeout_s=_knob("tool_loop_total_timeout_s", 300.0),
            model_timeout_s=_knob("tool_loop_model_timeout_s", 120.0),
            park_after_s=_knob("tool_loop_park_after_s", 5.0),
            listing_limit=self.listing_limit,
            observation_chars=_knob("tool_loop_observation_chars", 4000),
            stall_repeats=_knob("tool_loop_stall_repeats", 3),
            parallel_per_turn=bool(_knob(
                "tool_loop_parallel_per_turn", False)),
        )

    def _run_mission(self, goal: str, directive: dict[str, Any],
                     spec: dict[str, Any]) -> dict[str, Any]:
        runner = self._make_mission_runner()
        if runner is None:
            return {"ok": False, "mode": "mission",
                    "error": "no mission runner available (context "
                             "has no db) — goal not started",
                    "inventory": self._inventory()}
        framed = goal
        if directive["directive"]:
            framed = (f"{goal}\n\nBrain directive "
                      f"({directive['source']}): "
                      f"{directive['directive']}")
        result = runner.start(
            framed,
            name=spec["name"],
            budget_wall=self.budget.remaining_wall(),
            budget_tokens=max(0, self.budget.tokens
                              - self.budget.spent_tokens),
            acceptance=spec["acceptance"],
            metadata={"general_agent": self.id,
                      "directive_source": directive["source"]},
        )
        card = ""
        summary_card = getattr(result, "summary_card", None)
        if callable(summary_card):
            try:
                card = str(summary_card() or "")
            except Exception:  # noqa: BLE001 - card is presentation
                card = ""
        return {
            "ok": bool(getattr(result, "ok", False)),
            "answer": card or str(getattr(result, "summary", "") or ""),
            "mission_id": str(getattr(result, "mission_id", "") or ""),
            "mission_status": str(getattr(result, "status", "") or ""),
            "error": str(getattr(result, "error", "") or ""),
            "inventory": self._inventory(),
            "mission_result": result,
        }

    def _make_mission_runner(self) -> Any:
        if self._mission_runner_factory is not None:
            return self._mission_runner_factory(self.context)
        if getattr(self.context, "db", None) is None:
            return None
        from ..missions.wiring import wired_runner
        return wired_runner(self.context)

    # ── specialists ──────────────────────────────────────────────
    def delegate(self, role: str, task: Any) -> dict[str, Any]:
        """Spawn a fixed specialist as a child and run it.

        Same spawn contract as every Agent: narrowed budget and
        capabilities, lineage recorded.  Unknown roles fail
        honestly — never a silent general fallback wearing a
        specialist's name.
        """
        registry = self._registry()
        specialist = None
        if registry is not None:
            try:
                specialist = registry.agent_for(role)
            except Exception as exc:  # noqa: BLE001
                _log.debug("agent_for(%r) failed: %s", role, exc)
        if specialist is None:
            return {"ok": False, "role": role,
                    "error": f"no specialist answers role {role!r}"}
        if isinstance(specialist, Agent):
            self.spawn(specialist)
            result = specialist.run(task)
            out = result.to_dict()
            out["output"] = result.output
            return out
        # RoleAgent bridge shape (tools.agents): run(payload).
        started = time.perf_counter()
        try:
            run = getattr(specialist, "run", None)
            output = run(task) if callable(run) else specialist(task)
            if hasattr(output, "to_dict") and hasattr(output, "ok"):
                out = output.to_dict()
                out["output"] = getattr(output, "output", None)
                out.setdefault("role", role)
                self._record(bool(out.get("ok")), f"delegate:{role}",
                             time.perf_counter() - started,
                             detail=str(out.get("error") or ""))
                return out
            ok = not (isinstance(output, dict)
                      and output.get("ok") is False)
            error = "" if ok else str(output.get("error") or "")
        except Exception as exc:  # noqa: BLE001 - delegation is a result
            output, ok = None, False
            error = f"{type(exc).__name__}: {exc}"
        self._record(ok, f"delegate:{role}",
                     time.perf_counter() - started, detail=error)
        return {"ok": ok, "role": role, "output": output,
                "error": error}

    # ── living-learning journal ──────────────────────────────────
    def _record(self, ok: bool, mode: str, latency_s: float,
                *, detail: str = "") -> None:
        try:
            from ..cognition.living_learning import record_action
            record_action(self.context, kind="agent", name="general",
                          success=ok, latency_s=latency_s,
                          surface=mode, detail=detail)
            record_action(self.context, kind="agent",
                          name=f"general:{mode}", success=ok,
                          latency_s=latency_s, surface=mode,
                          detail=detail)
        except Exception as exc:  # noqa: BLE001 - journal never breaks work
            _log.debug("general agent journal failed: %s", exc)


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "general_agent",
        description=(
            "The general agent: brain-directed, not scoped to one "
            "job. Hand it any goal in plain language — it works it "
            "end to end with the full tool harness (inline tool "
            "loop), or as a durable checkpointed mission for long "
            "work (mode=mission; mode=auto decides). It can spawn "
            "fixed specialists and is graded by living-learning. "
            "Use for open-ended work no single tool or specialist "
            "owns. Args: goal, mode (auto|inline|mission), "
            "directive (optional brain direction)."
        ),
        capability=Capability.AGENT_SPAWN,
        needs_brain=True,
        parameters={
            "goal": "str — the goal in plain language",
            "mode": "str — auto|inline|mission (default auto)",
            "directive": "str — optional explicit brain direction",
        },
        result_protocol="dict_ok",
    )
    def general_agent(goal: str = "", mode: str = "auto",
                      directive: str = "") -> dict[str, Any]:
        if not (goal or "").strip():
            return {"ok": False,
                    "error": "general_agent needs a goal"}
        agent = GeneralAgent(context)
        result = agent.run({"goal": goal, "mode": mode,
                            "directive": directive,
                            # Explicit grant: a capability-less spec
                            # defaults to read-only (fail closed), and
                            # this tool is registry-gated to
                            # AGENT_SPAWN holders, so it states the
                            # context grant it runs under.
                            "capabilities": getattr(
                                context, "capabilities", None)})
        if not result.ok:
            return {"ok": False, "error": result.error,
                    "agent": agent.to_dict()}
        out = dict(result.output or {})
        # Raw loop/mission objects are for in-process callers; the
        # tool surface returns serializable facts.
        out.pop("loop_result", None)
        out.pop("mission_result", None)
        out.setdefault("ok", True)
        return out
