"""The tech-radar organ.

Pipeline: injected sources (no live network baked in — fetchers are
supplied by the integrator, synthetic feeds in tests) -> dedupe against
the durable ledger -> score against every department (relevance x
novelty, discounted by risk) -> prototype in the sandbox seam ->
before/after eval gates -> self-provisioning proposal applied through
an injected applier, with owner override/veto always available.

Be-first pipeline: benchmark the best existing thing, name the gap,
invent a route (precedent optional), prototype it, prove it on
held-out cases, and only call it surpassed when the metric beats the
benchmark by the margin.  Idle farm time feeds all of this with
labelled research/eval work — never busywork.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from nomorals.core.lanes import IDLE_CATEGORIES

from .assumptions import AssumptionRegistry, seed_assumptions
from .ledger import Ledger
from .models import (Assumption, BeFirstMission, Benchmark,
                     DepartmentProfile, Evaluation, GateResult, Maturity,
                     Proposal, Prototype, Signal, SignalKind, Verdict,
                     clamp01, token_set)
from .sandbox import Sandbox

Fetcher = Callable[[], Iterable[Signal | dict[str, Any]]]
PrototypeFn = Callable[[Signal, Evaluation], Any]
Applier = Callable[[Proposal], dict[str, Any]]


@dataclass(frozen=True)
class Source:
    """An injected feed: changelog, MTProto layer tracker, provider
    release page, package index…  ``fetch`` is supplied by the
    integrator; the radar itself never opens a socket."""

    name: str
    fetch: Fetcher
    trust: float = 0.6


@dataclass(frozen=True)
class GateSpec:
    name: str
    metric: str
    baseline: float
    threshold: float
    higher_is_better: bool = True


@dataclass
class IdleJob:
    kind: str                # scan|evaluate|prototype|assumption_audit|benchmark
    category: str            # must be a core IDLE_CATEGORIES label
    label: str
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {self.category!r} not in {IDLE_CATEGORIES}; "
                "idle work must be labelled useful work")

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "category": self.category,
                "label": self.label, "payload": self.payload}


def default_departments() -> list[DepartmentProfile]:
    return [
        DepartmentProfile(
            "community", wants=("list members", "enumerate participants",
                                "group moderation", "member census"),
            keywords=("telegram", "whatsapp", "mtproto", "group", "channel"),
            pain_points=("cannot enumerate group members via Bot API",)),
        DepartmentProfile(
            "social", wants=("status playback speed", "status viewing",
                             "status posting controls", "chat surface ux"),
            keywords=("whatsapp", "telegram", "status", "playback",
                      "long-press", "ux"),
            pain_points=("small platform UX changes missed",)),
        DepartmentProfile(
            "llm", wants=("better reasoning", "cheaper inference",
                          "longer context", "tool use"),
            keywords=("model", "provider", "inference", "embedding"),
            pain_points=("provider rankings decay weekly",)),
        DepartmentProfile(
            "browser", wants=("stealth browsing", "faster rendering"),
            keywords=("browser", "chromium", "automation", "scraping")),
        DepartmentProfile(
            "voice", wants=("natural tts", "fast transcription"),
            keywords=("voice", "tts", "speech", "audio")),
        DepartmentProfile(
            "memory", wants=("semantic recall", "long-term memory"),
            keywords=("memory", "vector", "retrieval", "embedding")),
        DepartmentProfile(
            "core", wants=("faster concurrency", "self provisioning",
                           "sandboxing"),
            keywords=("runtime", "scheduler", "sandbox", "library")),
    ]


class TechRadar:
    def __init__(self, *, ledger_path: str | Path | None = None,
                 departments: Iterable[DepartmentProfile] | None = None,
                 sandbox: Sandbox | None = None,
                 applier: Applier | None = None,
                 prototype_fn: PrototypeFn | None = None,
                 gate_specs: Iterable[GateSpec] | None = None,
                 clock: Callable[[], float] = time.time,
                 seed: bool = True) -> None:
        self._clock = clock
        self.ledger = Ledger(ledger_path, clock=clock)
        self.departments = {d.name: d for d in
                            (departments or default_departments())}
        self.sandbox = sandbox or Sandbox()
        self._applier = applier
        self._prototype_fn = prototype_fn
        self._gate_specs = list(gate_specs) if gate_specs is not None else [
            GateSpec("capability_proven", "score", baseline=0.0,
                     threshold=0.5)]
        self.assumptions = AssumptionRegistry(clock=clock)
        if seed:
            seed_assumptions(self.assumptions, now=clock())
        self._sources: dict[str, Source] = {}
        self.signals: dict[str, Signal] = {}
        self.evaluations: dict[str, Evaluation] = {}
        self.prototypes: dict[str, Prototype] = {}
        self.proposals: dict[str, Proposal] = {}
        self.missions: dict[str, BeFirstMission] = {}
        self._seen: set[str] = self.ledger.seen_signal_keys()
        self._known_caps: set[str] = self.ledger.known_capabilities()
        self._counter = len(self.ledger)

    # ── sources & scanning ──────────────────────────────────────────
    def add_source(self, source: Source) -> Source:
        self._sources[source.name] = source
        return source

    def add_fetcher(self, name: str, fetch: Fetcher,
                    *, trust: float = 0.6) -> Source:
        return self.add_source(Source(name, fetch, trust))

    def scan(self, *, auto_prototype: bool = True) -> dict[str, Any]:
        """Pull every injected source; dedupe; evaluate; audit
        assumptions; auto-prototype whatever clears the bar (when a
        prototype function is wired).  A failing source is surfaced in
        the report and ledger — the scan continues, the error is never
        silently swallowed."""
        report: dict[str, Any] = {"new": [], "duplicates": 0,
                                  "errors": [], "prototypes": [],
                                  "flagged_assumptions": []}
        for source in list(self._sources.values()):
            try:
                items = list(source.fetch())
            except Exception as exc:  # surfaced, not swallowed
                report["errors"].append(
                    {"source": source.name, "error": repr(exc)})
                self.ledger.append("source_error",
                                   {"source": source.name,
                                    "error": repr(exc)})
                continue
            for item in items:
                outcome = self.ingest(item, source=source.name,
                                      auto_prototype=auto_prototype)
                if outcome["duplicate"]:
                    report["duplicates"] += 1
                else:
                    report["new"].append(outcome["signal"].id)
                    if outcome.get("prototype") is not None:
                        report["prototypes"].append(outcome["prototype"].id)
                    report["flagged_assumptions"].extend(
                        a.id for a in outcome["flagged"])
        self.ledger.append("scan", {"new": report["new"],
                                    "duplicates": report["duplicates"],
                                    "errors": report["errors"]})
        return report

    def ingest(self, item: Signal | dict[str, Any], *, source: str = "",
               auto_prototype: bool = True) -> dict[str, Any]:
        signal = item if isinstance(item, Signal) else Signal.from_dict(
            item, source=source, now=self._clock())
        if signal.dedupe_key in self._seen:
            return {"signal": signal, "duplicate": True, "evaluation": None,
                    "prototype": None, "flagged": []}
        self._seen.add(signal.dedupe_key)
        self.signals[signal.id] = signal
        self.ledger.append("signal_seen", signal.to_dict())
        evaluation = self.evaluate(signal)
        flagged = self.assumptions.audit([signal], now=self._clock())
        for assumption in flagged:
            self.ledger.append("assumption_flagged", assumption.to_dict())
        prototype = None
        if (auto_prototype and self._prototype_fn is not None
                and evaluation.verdict in (Verdict.PROTOTYPE,
                                           Verdict.ADOPT_CANDIDATE)):
            prototype = self.run_prototype(
                signal.id,
                lambda: self._prototype_fn(signal, evaluation))
        self._known_caps.update(c.lower() for c in signal.capabilities)
        return {"signal": signal, "duplicate": False,
                "evaluation": evaluation, "prototype": prototype,
                "flagged": flagged}

    # ── scoring ─────────────────────────────────────────────────────
    def evaluate(self, signal: Signal) -> Evaluation:
        scores: dict[str, float] = {}
        reasons: list[str] = []
        signal_tokens = token_set(signal.name, signal.summary,
                                  signal.capabilities, signal.kind.value)
        for dept in self.departments.values():
            score = 0.0
            if dept.name in signal.departments:
                score += 0.45
                reasons.append(f"hinted for {dept.name}")
            wants = token_set(dept.wants)
            if wants:
                overlap = len(wants & signal_tokens) / len(wants)
                score += 0.45 * overlap
                if overlap:
                    reasons.append(
                        f"{dept.name} wants overlap {overlap:.0%}")
            keywords = token_set(dept.keywords)
            if keywords:
                score += 0.25 * len(keywords & signal_tokens) / len(keywords)
            scores[dept.name] = round(clamp01(score * dept.weight), 4)
        best = max(scores, key=scores.get) if scores else ""
        relevance = scores.get(best, 0.0)
        novelty = self._novelty(signal)
        risk = self._risk(signal)
        opportunity = clamp01(relevance * (0.55 + 0.45 * novelty)
                              * (1.0 - 0.5 * risk) * 1.35)
        if opportunity >= 0.35:
            verdict = Verdict.PROTOTYPE
        elif opportunity >= 0.15:
            verdict = Verdict.WATCH
        else:
            verdict = Verdict.IGNORE
        reasons.append(f"novelty={novelty:.2f} risk={risk:.2f} "
                       f"relevance[{best}]={relevance:.2f}")
        evaluation = Evaluation(
            signal_id=signal.id, department_scores=scores,
            relevance=relevance, novelty=novelty, risk=risk,
            opportunity=round(opportunity, 4), verdict=verdict,
            reasons=tuple(reasons), best_department=best,
            evaluated_at=self._clock())
        self.evaluations[signal.id] = evaluation
        self.ledger.append("evaluation", evaluation.to_dict())
        return evaluation

    def _novelty(self, signal: Signal) -> float:
        if signal.kind is SignalKind.INVENTION:
            return 1.0
        if not signal.capabilities:
            return 0.3
        unseen = [c for c in signal.capabilities
                  if c.lower() not in self._known_caps]
        return clamp01(0.15 + 0.85 * len(unseen) / len(signal.capabilities))

    @staticmethod
    def _risk(signal: Signal) -> float:
        risk = (0.45 * signal.maturity.risk
                + 0.30 * (1.0 - clamp01(signal.trust))
                + (0.15 if signal.breaking else 0.0)
                + 0.20 * clamp01(signal.cost)
                - 0.05 * min(len(signal.evidence), 3))
        return round(clamp01(risk), 4)

    # ── prototype + gates ───────────────────────────────────────────
    def _next_id(self, prefix: str, basis: str) -> str:
        self._counter += 1
        digest = hashlib.sha256(
            f"{basis}|{self._counter}".encode()).hexdigest()[:10]
        return f"{prefix}-{digest}"

    def run_prototype(self, signal_id: str,
                      fn: Callable[[], Any] | None = None, *,
                      route: str = "adopt",
                      gate_specs: Iterable[GateSpec] | None = None,
                      hypothesis: str = "") -> Prototype:
        signal = self.signals[signal_id]
        evaluation = self.evaluations.get(signal_id) or self.evaluate(signal)
        specs = list(gate_specs) if gate_specs is not None else self._gate_specs
        prototype = Prototype(
            id=self._next_id("proto", signal_id), signal_id=signal_id,
            route=route, department=evaluation.best_department,
            hypothesis=hypothesis or
            f"{signal.name} improves {evaluation.best_department}",
            status="running", created_at=self._clock())
        # Before gates: baseline recorded before anything runs.
        for spec in specs:
            before = GateResult(spec.name, "before", spec.metric,
                                spec.baseline, spec.threshold,
                                higher_is_better=spec.higher_is_better)
            before.judge(spec.baseline)
            prototype.gates.append(before)
        self.ledger.append("prototype_started", prototype.to_dict())
        result = self.sandbox.run(
            prototype.id, fn,
            context={"signal": signal.to_dict(),
                     "department": prototype.department})
        prototype.sandbox_result = result
        metrics = result.get("metrics", {})
        for spec in specs:
            after = GateResult(spec.name, "after", spec.metric,
                               spec.baseline, spec.threshold,
                               higher_is_better=spec.higher_is_better)
            if spec.metric in metrics:
                after.judge(float(metrics[spec.metric]))
            else:
                after.passed = False
                after.detail = (f"metric {spec.metric!r} missing from "
                                "sandbox result; gate cannot pass")
            prototype.gates.append(after)
        if not result.get("ok"):
            prototype.status = "error"
        elif prototype.gates_passed:
            prototype.status = "passed"
        else:
            prototype.status = "failed"
        self.prototypes[prototype.id] = prototype
        self.ledger.append("prototype_finished", prototype.to_dict())
        if prototype.status == "passed":
            evaluation.verdict = Verdict.ADOPT_CANDIDATE
            self._propose(signal, evaluation, prototype)
        else:
            # Failed eval is not adopted.  No proposal is created; the
            # route is recorded so it can be fixed, not fossilised.
            evaluation.verdict = Verdict.REJECTED_BY_GATE
            self.ledger.append("adoption_blocked",
                               {"signal_id": signal_id,
                                "prototype_id": prototype.id,
                                "status": prototype.status})
        return prototype

    # ── proposals / self-provisioning ───────────────────────────────
    def _propose(self, signal: Signal, evaluation: Evaluation,
                 prototype: Prototype) -> Proposal:
        action = {"adopt": "adopt", "invent": "invent",
                  "adapt": "replace"}.get(prototype.route, "adopt")
        proposal = Proposal(
            id=self._next_id("prop", signal.id), signal_id=signal.id,
            department=prototype.department, action=action,
            summary=f"{action} {signal.name} {signal.version} for "
                    f"{prototype.department}".strip(),
            prototype_id=prototype.id, risk=evaluation.risk,
            opportunity=evaluation.opportunity,
            rollback=f"disable {signal.name} route; restore previous "
                     f"{prototype.department} stack",
            created_at=self._clock())
        self.proposals[proposal.id] = proposal
        self.ledger.append("proposal_created", proposal.to_dict())
        return proposal

    def apply_proposal(self, proposal_id: str, *,
                       owner_override: bool = False,
                       reason: str = "") -> Proposal:
        """Apply through the injected applier seam.  Gates are the
        default guardrail; the owner can always override (sovereignty)
        and the override is recorded, never hidden."""
        proposal = self.proposals[proposal_id]
        if proposal.status in ("applied", "owner_override_applied"):
            return proposal
        prototype = self.prototypes.get(proposal.prototype_id)
        gates_ok = bool(prototype and prototype.gates_passed)
        if not gates_ok and not owner_override:
            raise PermissionError(
                f"proposal {proposal_id} has no passing eval gates; "
                "pass owner_override=True to apply anyway")
        if self._applier is not None:
            receipt = dict(self._applier(proposal))
        else:
            receipt = {"mode": "recorded_seam",
                       "note": "no applier injected; integrator wires "
                               "self-provisioning (install/config/route)"}
        proposal.receipt = receipt
        proposal.status = ("owner_override_applied"
                           if owner_override and not gates_ok else "applied")
        if reason:
            proposal.receipt["reason"] = reason
        self.ledger.append("proposal_applied", proposal.to_dict())
        signal_eval = self.evaluations.get(proposal.signal_id)
        if signal_eval is not None:
            signal_eval.verdict = Verdict.ADOPTED
        return proposal

    def veto_proposal(self, proposal_id: str, *, reason: str = "") -> Proposal:
        proposal = self.proposals[proposal_id]
        proposal.status = "vetoed"
        proposal.receipt = {"veto_reason": reason}
        self.ledger.append("proposal_vetoed", proposal.to_dict())
        return proposal

    # ── assumptions ─────────────────────────────────────────────────
    def register_assumption(self, statement: str, **kw) -> Assumption:
        assumption = self.assumptions.register(statement, **kw)
        self.ledger.append("assumption_registered", assumption.to_dict())
        return assumption

    def audit_assumptions(self, *, now: float | None = None
                          ) -> list[Assumption]:
        flagged = self.assumptions.audit(self.signals.values(),
                                         now=self._clock() if now is None
                                         else now)
        for assumption in flagged:
            self.ledger.append("assumption_flagged", assumption.to_dict())
        return flagged

    # ── be-first pipeline ───────────────────────────────────────────
    def start_mission(self, goal: str, *, department: str = "",
                      benchmark: Benchmark | None = None, gap: str = "",
                      invented_route: str = "", margin: float = 0.05,
                      held_out: Iterable[Any] = ()) -> BeFirstMission:
        mission = BeFirstMission(
            id=self._next_id("first", goal), goal=goal,
            department=department, benchmark=benchmark,
            gap=gap or self._gap_text(benchmark),
            invented_route=invented_route, margin=margin,
            held_out=tuple(held_out), created_at=self._clock())
        mission.surpass_target = mission.target()
        self.missions[mission.id] = mission
        self.ledger.append("mission_started", mission.to_dict())
        return mission

    @staticmethod
    def _gap_text(benchmark: Benchmark | None) -> str:
        if benchmark is None:
            return ("no precedent exists; the gap is the whole capability "
                    "— invent the route and set the first benchmark")
        return (f"best existing is {benchmark.name} at "
                f"{benchmark.metric}={benchmark.value:g}; gap is whatever "
                "it cannot do for Devon")

    def invent_signal(self, mission_id: str, *,
                      capabilities: Iterable[str] = ()) -> dict[str, Any]:
        """Turn a mission's invented route into a first-class signal so
        it flows through the same prototype/gate/proposal pipeline."""
        mission = self.missions[mission_id]
        signal = Signal(
            name=f"invented: {mission.goal}", kind=SignalKind.INVENTION,
            source="tech_radar.be_first", external_id=mission.id,
            summary=mission.invented_route or mission.goal,
            capabilities=tuple(capabilities) or (mission.goal,),
            departments=(mission.department,) if mission.department else (),
            maturity=Maturity.EXPERIMENTAL, trust=0.9,
            discovered_at=self._clock())
        mission.status = "prototyping"
        return self.ingest(signal, auto_prototype=False)

    def prove_mission(self, mission_id: str,
                      candidate: Callable[[tuple[Any, ...]], Any]
                      ) -> BeFirstMission:
        """Prove on held-out cases.  ``candidate`` receives the held-out
        set (never used to build the route) and returns a score or a
        metrics dict with ``score``.  Surpassed only past the margin."""
        mission = self.missions[mission_id]
        mission.attempts += 1
        mission.status = "prototyping"
        produced = candidate(mission.held_out)
        score = float(produced["score"] if isinstance(produced, dict)
                      else produced)
        mission.held_out_score = score
        target = mission.target()
        mission.surpass_target = target
        higher = (mission.benchmark is None
                  or mission.benchmark.higher_is_better)
        surpassed = score > target if higher else score < target
        mission.status = "surpassed" if surpassed else "not_yet"
        mission.history.append(
            {"attempt": mission.attempts, "score": score,
             "target": target, "surpassed": surpassed,
             "at": self._clock()})
        self.ledger.append("mission_proved", mission.to_dict())
        return mission

    # ── idle farm work ──────────────────────────────────────────────
    def idle_jobs(self) -> list[IdleJob]:
        """Labelled research/eval work for idle farm slices.  Every job
        carries a core idle category; nothing here is busywork — each
        job either scans, evaluates, prototypes, audits or benchmarks."""
        jobs: list[IdleJob] = []
        for name in self._sources:
            jobs.append(IdleJob("scan", "prefetch",
                                f"idle:prefetch:tech_radar:scan:{name}",
                                {"source": name}))
        for signal in self.signals.values():
            evaluation = self.evaluations.get(signal.id)
            if evaluation and evaluation.verdict is Verdict.WATCH:
                jobs.append(IdleJob(
                    "evaluate", "evals",
                    f"idle:evals:tech_radar:reevaluate:{signal.id}",
                    {"signal_id": signal.id}))
            if evaluation and evaluation.verdict is Verdict.PROTOTYPE:
                jobs.append(IdleJob(
                    "prototype", "speculative",
                    f"idle:speculative:tech_radar:prototype:{signal.id}",
                    {"signal_id": signal.id}))
        jobs.append(IdleJob("assumption_audit", "learning",
                            "idle:learning:tech_radar:assumption_audit",
                            {}))
        for mission in self.missions.values():
            if mission.status in ("scouting", "not_yet"):
                jobs.append(IdleJob(
                    "benchmark", "evals",
                    f"idle:evals:tech_radar:benchmark:{mission.id}",
                    {"mission_id": mission.id}))
        return jobs

    def run_idle_job(self, job: IdleJob) -> Iterator[dict[str, Any]]:
        """Cooperative generator: yields progress so the farm can
        preempt instantly for owner work."""
        yield {"job": job.label, "stage": "start"}
        if job.kind == "scan":
            source = self._sources.get(job.payload.get("source", ""))
            if source is not None:
                for item in source.fetch():
                    self.ingest(item, source=source.name)
                    yield {"job": job.label, "stage": "ingested"}
        elif job.kind == "assumption_audit":
            flagged = self.audit_assumptions()
            yield {"job": job.label, "stage": "audited",
                   "flagged": [a.id for a in flagged]}
        elif job.kind == "evaluate":
            signal = self.signals.get(job.payload.get("signal_id", ""))
            if signal is not None:
                self.evaluate(signal)
            yield {"job": job.label, "stage": "evaluated"}
        else:  # prototype / benchmark need an injected callable; the
            # job itself is the labelled reservation of idle capacity.
            yield {"job": job.label, "stage": "awaiting_callable"}
        yield {"job": job.label, "stage": "done"}

    def submit_idle(self, farm: Any) -> list[Any]:
        """Hand labelled jobs to a VirtualCPUFarm / lane executor seam
        (anything with ``submit_idle(work, category=, label=)``)."""
        futures = []
        for job in self.idle_jobs():
            futures.append(farm.submit_idle(
                lambda job=job: self.run_idle_job(job),
                category=job.category, label=job.label))
        return futures

    # ── idle scheduling (wave 19) ───────────────────────────────────
    def idle_schedule(self) -> list[Any]:
        """Labelled preemptible idle specs for farm/scheduler."""
        from .idle import tech_radar_idle_schedule
        return tech_radar_idle_schedule(self)

    def submit_idle_cycle(self, farm: Any) -> list[dict[str, Any]]:
        from .idle import submit_idle_cycle
        return submit_idle_cycle(farm, self)

    # ── health ──────────────────────────────────────────────────────
    def health(self) -> dict[str, Any]:
        return {
            "signals": len(self.signals),
            "prototypes": len(self.prototypes),
            "proposals": len(self.proposals),
            "missions": len(self.missions),
            "assumptions": {a.status: sum(
                1 for x in self.assumptions.all() if x.status == a.status)
                for a in self.assumptions.all()},
            "ledger_events": len(self.ledger),
            "sources": sorted(self._sources),
        }
