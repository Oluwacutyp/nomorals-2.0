"""Intent planner: natural-language intent → perceive/act/verify loop.

Real browsing, not code steps: the planner perceives the live page
(DOM/accessibility tree), finds the control a human would use, acts,
then *verifies* the world changed as expected. When a leg fails it
recovers with alternatives — another selector leg (learned order),
re-perception after navigation, a labelled failure with the true reason
when nothing works. It never claims success it did not observe.

Intents come in two shapes:
* structured steps (``Step`` list) — precise, for repeatable flows;
* natural language — a small, honest grammar (``go to <url>``,
  ``click "Sign in"``, ``fill "Email" with secret://…``,
  ``check that "Welcome" appears``, ``read "Balance"``) compiled to
  steps. No moral intent screening: the owner's task is the owner's.
  Anything outside
  the grammar is a labelled refusal, not a guess; an LLM planner can sit
  above this seam later and emit the same steps.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

from .drivers import BrowserDriver, DriverError, host_of
from .metrics import StrategyLearner
from .perception import Node, PageSnapshot
from .policy import PolicyError, is_secret_ref, redact

STEP_KINDS = ("goto", "click", "fill", "select", "assert_text",
              "assert_absent", "extract", "wait_text")


@dataclass
class Step:
    kind: str
    target: str = ""          # accessible name / label / text / url
    role: str | None = None   # expected role for click/fill
    value: str = ""           # literal, or secret://… for credentials
    verify_text: str = ""     # text that must appear after the action

    def __post_init__(self):
        if self.kind not in STEP_KINDS:
            raise ValueError(f"unknown step kind {self.kind!r}")
        if self.kind in ("fill", "select") and not self.target:
            raise ValueError(f"{self.kind} step needs a target field")

    def describe(self) -> str:
        # Values are never described: they may be resolved secrets.
        bits = [self.kind]
        if self.target:
            bits.append(repr(self.target))
        if self.role:
            bits.append(f"role={self.role}")
        return " ".join(bits)


@dataclass
class StepResult:
    step: Step
    ok: bool
    label: str = ""            # true failure label when not ok
    detail: str = ""
    leg_used: str = ""
    attempts: int = 0
    extracted: str = ""


@dataclass
class PlanResult:
    ok: bool
    label: str = ""
    steps: list = field(default_factory=list)
    extracted: dict = field(default_factory=dict)
    final_url: str = ""

    def summary(self) -> str:
        done = sum(1 for s in self.steps if s.ok)
        return (f"{'ok' if self.ok else 'failed:' + self.label} "
                f"{done}/{len(self.steps)} steps, final={self.final_url}")


# ------------------------------------------------------------ NL grammar

_QUOTED = r'"([^"]+)"|\'([^\']+)\''
_NL_RULES = [
    (re.compile(rf"^(?:go to|open|visit|navigate to)\s+(\S+)$", re.I),
     lambda m: Step("goto", target=m.group(1))),
    (re.compile(rf"^(?:click|tap|press)\s+(?:the\s+)?(?:{_QUOTED})(?:\s+(button|link))?$", re.I),
     lambda m: Step("click", target=m.group(1) or m.group(2),
                    role=m.group(3).lower() if m.group(3) else None)),
    (re.compile(rf"^(?:fill|type into|enter into)\s+(?:{_QUOTED})\s+with\s+(\S+)$", re.I),
     lambda m: Step("fill", target=m.group(1) or m.group(2), value=m.group(3))),
    (re.compile(rf"^(?:check|verify|assert)(?:\s+that)?\s+(?:{_QUOTED})\s+(?:appears|is visible|is shown)$", re.I),
     lambda m: Step("assert_text", target=m.group(1) or m.group(2))),
    (re.compile(rf"^(?:check|verify|assert)(?:\s+that)?\s+(?:{_QUOTED})\s+is (?:absent|gone|not visible)$", re.I),
     lambda m: Step("assert_absent", target=m.group(1) or m.group(2))),
    (re.compile(rf"^(?:read|extract|get)\s+(?:the\s+)?(?:{_QUOTED})$", re.I),
     lambda m: Step("extract", target=m.group(1) or m.group(2))),
]


def compile_intent(text: str) -> list:
    """Compile NL intent (``;``- or newline-separated clauses) to steps."""
    if not text or not text.strip():
        raise PolicyError("empty_intent", "intent text is empty")
    steps = []
    for clause in re.split(r"[;\n]+", text):
        clause = clause.strip().rstrip(".")
        if not clause:
            continue
        for rx, build in _NL_RULES:
            m = rx.match(clause)
            if m:
                steps.append(build(m))
                break
        else:
            raise PolicyError(
                "intent_not_understood",
                f"clause not in the fleet grammar: {clause!r} "
                "(use structured steps or a planner above this seam)")
    if not steps:
        raise PolicyError("empty_intent", "no steps compiled from intent")
    return steps


# ---------------------------------------------------------------- planner

@dataclass
class Planner:
    driver: BrowserDriver
    secret_resolver: object = None      # callable(ref) -> str, or None
    learner: StrategyLearner = field(default_factory=StrategyLearner)
    rate_limiter: object = None         # DomainRateLimiter | None
    max_attempts_per_step: int = 3
    _resolved: list = field(default_factory=list, repr=False)

    def _resolve(self, value: str) -> str:
        if is_secret_ref(value):
            if self.secret_resolver is None:
                raise PolicyError(
                    "secret_resolver_missing",
                    f"step needs {value} but no secret resolver is wired")
            resolved = self.secret_resolver(value)
            self._resolved.append(resolved)
            return resolved
        return value

    def _find(self, snap: PageSnapshot, step: Step) -> tuple:
        """Try selector legs in learned order. Returns (node, leg) or
        (None, last_leg_tried)."""
        role = step.role or ("textbox" if step.kind in ("fill", "select") else None)
        legs = self.learner.order(host_of(snap.url), role or "any")
        for leg in legs:
            node = None
            if leg == "role_name":
                node = snap.find_one(role=role, name=step.target) if role \
                    else snap.find_one(name=step.target)
                if node is None and role is None:
                    for candidate_role in ("button", "link", "tab", "menuitem"):
                        node = snap.find_one(role=candidate_role, name=step.target)
                        if node is not None:
                            break
            elif leg == "label":
                for candidate in snap.nodes():
                    if candidate.role in ("textbox", "searchbox", "combobox") \
                            and step.target.lower() in candidate.name.lower():
                        node = candidate
                        break
            elif leg == "text":
                hits = [n for n in snap.interactive()
                        if step.target.lower() in (n.text or n.name).lower()]
                node = hits[0] if hits else None
            if node is not None:
                return node, leg
        return None, legs[-1] if legs else ""

    def run(self, session_id: str, steps: list, *,
            stop_event: threading.Event | None = None,
            budget_steps: int | None = None,
            deadline: float | None = None,
            on_step=None) -> PlanResult:
        result = PlanResult(ok=True)
        if budget_steps is not None and len(steps) > budget_steps:
            return PlanResult(ok=False, label="budget_exceeded",
                              steps=[], final_url="")
        snap = self.driver.snapshot(session_id)
        for step in steps:
            if stop_event is not None and stop_event.is_set():
                result.ok, result.label = False, "stopped"
                break
            if deadline is not None and time.monotonic() > deadline:
                result.ok, result.label = False, "deadline_exceeded"
                break
            step_result, snap = self._run_step(session_id, step, snap, stop_event)
            result.steps.append(step_result)
            if on_step is not None:
                on_step(step_result)
            if step_result.extracted:
                result.extracted[step.target] = step_result.extracted
            if not step_result.ok:
                result.ok, result.label = False, step_result.label
                break
        result.final_url = snap.url if snap else ""
        return result

    def _run_step(self, session_id, step, snap, stop_event):
        attempts = 0
        last_label, last_detail = "", ""
        while attempts < self.max_attempts_per_step:
            attempts += 1
            try:
                new_snap, leg, extracted = self._attempt(session_id, step, snap,
                                                         stop_event)
                return (StepResult(step=step, ok=True, leg_used=leg,
                                   attempts=attempts, extracted=extracted),
                        new_snap)
            except (DriverError, PolicyError) as exc:
                last_label, last_detail = exc.label, str(exc)
                if exc.label in ("stopped", "plaintext_secret_refused",
                                 "secret_resolver_missing",
                                 "password_plaintext_refused",
                                 "verification_failed"):
                    # Not recoverable by re-acting: the action already
                    # happened (page may have navigated); re-clicking
                    # would be a different, unrequested action.
                    break
                # Recovery: re-perceive the live page before next attempt.
                try:
                    snap = self.driver.snapshot(session_id)
                except DriverError:
                    break
        return (StepResult(step=step, ok=False, label=last_label,
                           detail=redact(last_detail, self._resolved),
                           attempts=attempts), snap)

    def _attempt(self, session_id, step, snap, stop_event):
        if step.kind == "goto":
            if self.rate_limiter is not None:
                self.rate_limiter.wait_turn(step.target, stop_event)
            new_snap = self.driver.goto(session_id, step.target)
            self._verify(session_id, step, new_snap)
            return new_snap, "navigation", ""
        if step.kind in ("assert_text", "wait_text"):
            fresh = self.driver.snapshot(session_id)
            if not fresh.contains_text(step.target):
                raise DriverError("assertion_failed",
                                  f"text {step.target!r} not present on {fresh.url}")
            return fresh, "perception", ""
        if step.kind == "assert_absent":
            fresh = self.driver.snapshot(session_id)
            if fresh.contains_text(step.target):
                raise DriverError("assertion_failed",
                                  f"text {step.target!r} still present on {fresh.url}")
            return fresh, "perception", ""
        if step.kind == "extract":
            fresh = self.driver.snapshot(session_id)
            node = fresh.find_one(name=step.target)
            if node is None:
                raise DriverError("element_not_found",
                                  f"nothing named {step.target!r} on {fresh.url}")
            return fresh, "perception", node.value or node.text or node.name

        # click / fill / select: perceive → find → act → verify.
        fresh = self.driver.snapshot(session_id)
        node, leg = self._find(fresh, step)
        role = step.role or node.role if node else (step.role or "any")
        if node is None:
            self.learner.observe(host_of(fresh.url), role, leg, False,
                                 "element_not_found")
            raise DriverError(
                "element_not_found",
                f"no {step.role or 'control'} named {step.target!r} on "
                f"{fresh.url}; visible controls: "
                + ", ".join(n.describe() for n in fresh.interactive()[:8]))
        if step.kind == "click":
            new_snap = self.driver.click(session_id, node)
        else:
            if node.states.get("password") and not is_secret_ref(step.value):
                raise PolicyError(
                    "password_plaintext_refused",
                    "password fields accept secret references only")
            value = self._resolve(step.value)
            action = self.driver.fill if step.kind == "fill" else self.driver.select
            new_snap = action(session_id, node, value)
        self.learner.observe(host_of(fresh.url), node.role, leg, True)
        self._verify(session_id, step, new_snap)
        return new_snap, leg, ""

    def _verify(self, session_id, step: Step, snap: PageSnapshot) -> None:
        if not step.verify_text or snap.contains_text(step.verify_text):
            return
        # Re-perceive before declaring failure (page may still be
        # settling) — but never re-act.
        for _ in range(2):
            fresh = self.driver.snapshot(session_id)
            if fresh.contains_text(step.verify_text):
                return
        raise DriverError(
            "verification_failed",
            f"after {step.describe()}, expected text "
            f"{step.verify_text!r} not present on {snap.url}")
