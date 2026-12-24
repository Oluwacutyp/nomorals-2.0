"""The takeover loop: perceive → decide → act → verify, on any
host, for any goal — with recovery, stuck detection, checkpoint/
resume, per-device lanes and owner-lane priority.

The brain is injected (a planner callable); this department owns
everything around it: grounding, gate checks, stop preemption
between steps, verification by frame diff, alternate-rung retry,
and honest failure with causes. Parallelism: different devices
run in parallel lanes sized by profile; the same device is
serialised (one pair of hands per screen); owner-interactive work
never queues behind background lanes.
"""
from __future__ import annotations

import re
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from .apps import AppAutomator
from .devices import Device, Sizing, sizing_for
from .errors import StoppedError, TakeoverError
from .sovereignty import OwnerGate, Scope
from .vision import describe_frame, diff_frames

__all__ = [
    "TaskSpec", "StepRecord", "TaskResult", "TakeoverLoop",
    "ScriptedPlanner", "run_parallel",
]


@dataclass
class TaskSpec:
    goal: str
    device_id: str
    max_steps: int = 40
    scope: Scope = Scope.APPS
    owner_interactive: bool = False
    verify_text: str = ""        # text that must appear to succeed


@dataclass
class StepRecord:
    index: int
    decision: dict[str, Any]
    outcome: dict[str, Any]
    fingerprint_before: str
    fingerprint_after: str
    diff: dict[str, Any]
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class TaskResult:
    goal: str
    device_id: str
    success: bool
    reason: str
    steps: list[StepRecord] = field(default_factory=list)
    checkpoint: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"goal": self.goal, "device_id": self.device_id,
                "success": self.success, "reason": self.reason,
                "steps": [s.to_dict() for s in self.steps],
                "checkpoint": self.checkpoint}


class ScriptedPlanner:
    """Deterministic planner for tests/fake brains: a queue of
    decisions. Decision shapes:
    {"act": desc, "action":…, "value":…} / {"launch": app} /
    {"type_into": desc, "text":…} / {"key": chord} / {"done": True}
    / {"fail": "reason"}"""

    def __init__(self, decisions: Sequence[dict[str, Any]]) -> None:
        self.decisions = list(decisions)
        self.seen: list[str] = []

    def __call__(self, goal: str, screen: str,
                 history: list[dict[str, Any]]) -> dict[str, Any]:
        self.seen.append(screen)
        if not self.decisions:
            return {"done": True}
        return self.decisions.pop(0)


Planner = Callable[[str, str, list], dict[str, Any]]


class TakeoverLoop:
    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 *, host: Any = None,
                 stuck_limit: int = 3) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.apps = AppAutomator(device, driver, gate, host=host)
        self.stuck_limit = stuck_limit

    def run(self, spec: TaskSpec, planner: Planner, *,
            resume_from: Optional[dict[str, Any]] = None) -> TaskResult:
        generation = self.gate.generation
        steps: list[StepRecord] = []
        history: list[dict[str, Any]] = []
        start = 0
        if resume_from:
            start = int(resume_from.get("next_step", 0))
            history = list(resume_from.get("history", []))
        unchanged = 0
        last_fp = ""
        for index in range(start, spec.max_steps):
            # owner stop preempts between steps, always
            try:
                self.gate.assert_live(generation)
                self.gate.check(self.device.id, spec.scope)
            except StoppedError as exc:
                return TaskResult(spec.goal, spec.device_id, False,
                                  f"owner stop: {exc.message}", steps,
                                  {"next_step": index,
                                   "history": history})
            frame = self.apps.capture()
            screen = describe_frame(frame)
            if spec.verify_text and any(
                    re.search(r"\b" + re.escape(spec.verify_text)
                              + r"\b", el.name, re.I)
                    or re.search(r"\b" + re.escape(spec.verify_text)
                                 + r"\b", el.value, re.I)
                    for el in frame.elements):
                return TaskResult(spec.goal, spec.device_id, True,
                                  f"verified: {spec.verify_text!r} "
                                  f"on screen", steps)
            t0 = time.perf_counter()
            decision = planner(spec.goal, screen, history)
            if decision.get("done"):
                ok = not spec.verify_text
                return TaskResult(
                    spec.goal, spec.device_id, ok,
                    "planner done" + ("" if ok else
                                      "; verify_text never appeared"),
                    steps)
            if decision.get("fail"):
                return TaskResult(spec.goal, spec.device_id, False,
                                  f"planner failed: "
                                  f"{decision['fail']}", steps,
                                  {"next_step": index,
                                   "history": history})
            try:
                outcome = self._execute(decision)
            except TakeoverError as exc:
                outcome = {"ok": False, "error": exc.to_dict()}
            after = self.apps.capture()
            diff = diff_frames(frame, after)
            record = StepRecord(
                index=index, decision=dict(decision), outcome=outcome,
                fingerprint_before=frame.fingerprint,
                fingerprint_after=after.fingerprint,
                diff=diff.to_dict(),
                latency_ms=round((time.perf_counter() - t0) * 1000, 3))
            steps.append(record)
            history.append({"step": index, "decision": dict(decision),
                            "ok": outcome.get("ok", True),
                            "diff": diff.to_dict()})
            if after.fingerprint == last_fp or diff.stable:
                unchanged += 1
            else:
                unchanged = 0
            last_fp = after.fingerprint
            if unchanged >= self.stuck_limit:
                return TaskResult(
                    spec.goal, spec.device_id, False,
                    f"stuck: screen unchanged for {unchanged} steps; "
                    f"escalating with checkpoint instead of looping",
                    steps, {"next_step": index + 1,
                            "history": history,
                            "screen": describe_frame(after)})
        return TaskResult(spec.goal, spec.device_id, False,
                          f"step budget {spec.max_steps} exhausted",
                          steps, {"next_step": spec.max_steps,
                                  "history": history})

    def _execute(self, decision: dict[str, Any]) -> dict[str, Any]:
        if "launch" in decision:
            return {"ok": True, **self.apps.launch(decision["launch"])}
        if "act" in decision:
            return {"ok": True, **self.apps.act_on(
                decision["act"],
                action=decision.get("action", "invoke"),
                value=decision.get("value", ""))}
        if "type_into" in decision:
            return {"ok": True, **self.apps.type_into(
                decision["type_into"], decision.get("text", ""),
                submit=bool(decision.get("submit")))}
        if "key" in decision:
            from .inputs import KeyPress
            return {"ok": True, **self.apps.executor.execute(
                self.device, self.driver, KeyPress(decision["key"]),
                scope=Scope.APPS)}
        raise TakeoverError(f"unknown decision {decision!r}")


def run_parallel(jobs: Sequence[dict[str, Any]], *,
                 profile: str = "pc") -> dict[str, Any]:
    """Run takeover jobs across devices in parallel lanes.

    Job: {device, driver, gate, spec, planner, host?}.
    Same-device jobs serialise on a per-device lock; owner-
    interactive jobs are submitted first (owner lane); lane count
    comes from profile sizing, never a hardcoded pool."""
    if not jobs:
        return {"results": [], "lanes": 0, "wall_ms": 0}
    sizing: Sizing = sizing_for(jobs[0]["device"].kind, profile)
    lanes = max(2, min(sizing.lanes + sizing.owner_reserve_lanes,
                       len(jobs)))
    locks: dict[str, threading.Lock] = {}
    for job in jobs:
        locks.setdefault(job["device"].id, threading.Lock())
    ordered = sorted(jobs, key=lambda j: not j["spec"]
                     .owner_interactive)

    def one(job: dict[str, Any]) -> TaskResult:
        with locks[job["device"].id]:
            loop = TakeoverLoop(job["device"], job["driver"],
                                job["gate"], host=job.get("host"))
            return loop.run(job["spec"], job["planner"])

    t0 = time.perf_counter()
    # Generic job door: planner/spec physics unknowable here.
    with FarmThreadPoolExecutor(max_workers=lanes,
                                department="device_takeover",
                                work_kind="unknown") as pool:
        results = list(pool.map(one, ordered))
    return {"results": [r.to_dict() for r in results],
            "lanes": lanes,
            "wall_ms": round((time.perf_counter() - t0) * 1000, 3),
            "succeeded": sum(1 for r in results if r.success)}
