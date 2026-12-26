"""AnticipationEngine — pre-mortem before actions/deploys, prepared
mitigations, and labelled idle-farm simulation.

The engine rehearses futures (see :mod:`.scenarios`), ranks them by
risk, prepares the mitigations the top futures demand, and returns a
verdict.  It never cages Devon: a ``hold`` verdict names the specific
unmitigated catastrophic scenario that forces it, and ``proceed`` is
the default whenever guards cover the rehearsed risks.  Learning is
prior adjustment from lived incidents — mechanisms that bit before get
rehearsed harder next time.

Simulation is labelled idle work for the vCPU farm: cooperative
generator slices under the ``speculative`` / ``evals`` categories, so
foresight deepens in otherwise-idle slices and yields instantly to
owner work (wave-15/17 idle contract: labelled, useful, preemptible).
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from ..core.lanes import IDLE_CATEGORIES
from .scenarios import (DIMENSIONS, MECHANISMS, Scenario,
                        enumerate_scenarios)
from .world import ActionSpec, WorldModel

__all__ = ["PreMortem", "PreparedMitigation", "AnticipationEngine"]


@dataclass
class PreparedMitigation:
    mechanism: str
    mitigation: str
    probe: str
    covers_scenarios: int
    max_risk: float
    breaks: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism,
                "mitigation": self.mitigation, "probe": self.probe,
                "covers_scenarios": self.covers_scenarios,
                "max_risk": round(self.max_risk, 4),
                "breaks": list(self.breaks)}


@dataclass
class PreMortem:
    """The rehearsal result for one action, before it happens."""
    action: ActionSpec
    scenarios: list[Scenario]
    mitigations: list[PreparedMitigation]
    verdict: str                 # proceed | proceed_with_guards | hold
    verdict_reason: str
    coverage: dict[str, Any]
    generated_at: float = field(default_factory=time.time)

    @property
    def top_risks(self) -> list[Scenario]:
        return self.scenarios[:10]

    @property
    def unlikely_tail(self) -> list[Scenario]:
        return [s for s in self.scenarios if s.unlikely]

    def mechanisms_rehearsed(self) -> set[str]:
        out = {s.mechanism for s in self.scenarios}
        out |= {s.composed_with for s in self.scenarios if s.composed_with}
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action.to_dict(),
                "verdict": self.verdict,
                "verdict_reason": self.verdict_reason,
                "coverage": self.coverage,
                "mitigations": [m.to_dict() for m in self.mitigations],
                "top_risks": [s.to_dict() for s in self.top_risks],
                "unlikely_tail": [s.to_dict()
                                  for s in self.unlikely_tail[:10]],
                "generated_at": self.generated_at}

    def summary(self) -> str:
        lines = [f"pre-mortem: {self.action.description}",
                 f"verdict: {self.verdict} — {self.verdict_reason}",
                 f"rehearsed {self.coverage['scenarios']} scenarios "
                 f"({self.coverage['mechanisms']} mechanisms × "
                 f"{self.coverage['dimensions']} dimensions, "
                 f"{self.coverage['unlikely_tail']} unlikely-but-severe)"]
        for s in self.top_risks[:5]:
            lines.append(f"  risk {s.risk:.3f} {s.mechanism}"
                         f"[{s.dimension}={s.value}] → {s.mitigation}")
        return "\n".join(lines)


class AnticipationEngine:
    """Standalone anticipatory cognition department core.

    Thread-safe; priors learned from incidents persist in-engine and
    can be exported/imported as plain dicts for the integrator's
    storage of choice."""

    def __init__(self, world: WorldModel | None = None) -> None:
        self.world = world or WorldModel()
        self._priors: dict[str, float] = {}
        self._lock = threading.RLock()
        self._pre_mortems = 0
        self._incidents_learned = 0
        self._history: list[dict[str, Any]] = []

    # -- learning -------------------------------------------------------
    def learn_incident(self, mechanism: str, *, weight: float = 0.12,
                       detail: str = "") -> float:
        """An incident happened (or nearly): rehearse its mechanism
        harder forever after, and record the causal edge in the world
        model so predictions can cite it."""
        if not isinstance(mechanism, str) or not mechanism.strip():
            raise TypeError("mechanism must be a non-empty string")
        if isinstance(weight, bool) or not isinstance(
                weight, (int, float)) or not math.isfinite(
                float(weight)) or float(weight) < 0:
            raise TypeError("weight must be a number at least 0")
        with self._lock:
            self._priors[mechanism] = min(
                0.6, self._priors.get(mechanism, 0.0) + weight)
            self._incidents_learned += 1
            self.world.link("incident:" + mechanism,
                            "risk:" + mechanism,
                            strength=min(1.0, 0.4 + weight))
            self._history.append({"mechanism": mechanism,
                                  "detail": detail, "at": time.time()})
            return self._priors[mechanism]

    def priors(self) -> dict[str, float]:
        with self._lock:
            return dict(self._priors)

    def import_priors(self, priors: dict[str, float]) -> None:
        with self._lock:
            for k, v in priors.items():
                self._priors[k] = max(self._priors.get(k, 0.0),
                                      min(0.6, float(v)))

    # -- pre-mortem -------------------------------------------------------
    def pre_mortem(self, action: ActionSpec | str, *,
                   budget: int = 240, seed: int = 17,
                   guards_in_place: Iterable[str] = ()) -> PreMortem:
        """Rehearse ``action`` before it happens.

        ``guards_in_place`` names mechanisms already mitigated by the
        caller (idempotency keys live, tenant isolation tested, ...);
        a catastrophic scenario (impact ≥ 0.95, likelihood ≥ 0.40)
        with no guard forces ``hold`` and names itself.  Everything
        else proceeds — with the prepared mitigations attached."""
        if isinstance(budget, bool) or not isinstance(budget, int) \
                or budget < 1:
            raise TypeError("budget must be an integer at least 1")
        if isinstance(guards_in_place, (str, bytes)):
            raise TypeError(
                "guards_in_place must be an iterable of mechanism "
                "names, not a bare string")
        if isinstance(action, str):
            action = ActionSpec(action)
        guards = set(guards_in_place)
        with self._lock:
            priors = dict(self._priors)
            self._pre_mortems += 1
        scenarios = list(enumerate_scenarios(
            action, self.world, budget=budget, seed=seed, priors=priors))

        by_mech: dict[str, PreparedMitigation] = {}
        for s in scenarios:
            cur = by_mech.get(s.mechanism)
            if cur is None:
                by_mech[s.mechanism] = PreparedMitigation(
                    s.mechanism, s.mitigation, s.probe, 1, s.risk,
                    s.breaks)
            else:
                cur.covers_scenarios += 1
                cur.max_risk = max(cur.max_risk, s.risk)
        mitigations = sorted(by_mech.values(),
                             key=lambda m: -m.max_risk)

        catastrophic = [s for s in scenarios
                        if s.impact >= 0.95 and s.likelihood >= 0.40
                        and s.mechanism not in guards]
        if catastrophic:
            worst = max(catastrophic, key=lambda s: s.risk)
            verdict = "hold"
            reason = (f"unmitigated catastrophic scenario: "
                      f"{worst.mechanism}[{worst.dimension}="
                      f"{worst.value}] impact {worst.impact:.2f} "
                      f"likelihood {worst.likelihood:.2f}; prepare: "
                      f"{worst.mitigation}")
        elif mitigations and mitigations[0].max_risk >= 0.08:
            verdict = "proceed_with_guards"
            reason = (f"top rehearsed risk {mitigations[0].mechanism} "
                      f"({mitigations[0].max_risk:.3f}) is covered by "
                      f"its prepared mitigation/probe")
        else:
            verdict = "proceed"
            reason = "no rehearsed scenario exceeds guard threshold"

        coverage = {
            "scenarios": len(scenarios),
            "mechanisms": len({s.mechanism for s in scenarios}),
            "mechanisms_total": len(MECHANISMS),
            "dimensions": len({s.dimension for s in scenarios}),
            "dimensions_total": len(DIMENSIONS) + 2,
            "counterfactuals": sum(1 for s in scenarios
                                   if s.counterfactual),
            "compositions": sum(1 for s in scenarios if s.composed_with),
            "adversarial": sum(1 for s in scenarios if s.adversarial),
            "unlikely_tail": sum(1 for s in scenarios if s.unlikely),
            "invariants_at_risk": sorted(
                {b for s in scenarios for b in s.breaks}),
            "budget": budget,
        }
        return PreMortem(action, scenarios, mitigations, verdict,
                         reason, coverage)

    def deploy_pre_mortem(self, description: str, *,
                          components: Iterable[str] = (),
                          budget: int = 320) -> PreMortem:
        """Pre-mortem specialised for deploys/updates: components are
        dependencies, half-applied and replay futures get rehearsed."""
        action = ActionSpec(
            f"deploy {description}",
            dependencies=tuple(components),
            assumes=tuple(components), long_running=True)
        return self.pre_mortem(action, budget=budget)

    # -- idle-farm simulation ----------------------------------------------
    def simulate_idle(self, action: ActionSpec | str, *,
                      budget: int = 2000, slice_size: int = 100,
                      category: str = "speculative",
                      ) -> Iterator[dict[str, Any]]:
        """Cooperative generator for the farm's ``submit_idle``.

        Labelled (``speculative`` foresight / ``evals`` scoring),
        yields progress slices so owner work preempts instantly, and
        returns the full pre-mortem dict as the generator's value.
        Unlabelled or mislabelled idle work is refused, per the farm
        contract — foresight is useful work or it does not run."""
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}; "
                "simulation must be labelled useful work")
        if isinstance(action, str):
            action = ActionSpec(action)
        scenarios = list(enumerate_scenarios(
            action, self.world, budget=budget, priors=self.priors()))
        done = 0
        for i in range(0, len(scenarios), slice_size):
            chunk = scenarios[i:i + slice_size]
            done += len(chunk)
            yield {"category": category, "label": "anticipation:simulate",
                   "done": done, "total": len(scenarios),
                   "top_risk": max((s.risk for s in chunk), default=0.0)}
        pm = self.pre_mortem(action, budget=budget)
        return pm.to_dict()

    def submit_simulation(self, farm: Any, action: ActionSpec | str, *,
                          budget: int = 2000,
                          category: str = "speculative") -> Any:
        """Submit simulation to anything honouring the farm idle API
        (``submit_idle(gen, category=..., label=...)`` — VirtualCPUFarm
        and PriorityLaneExecutor both do).  Duck-typed so anticipation
        stays core-only; the integrator passes the real farm."""
        gen = self.simulate_idle(action, budget=budget, category=category)
        return farm.submit_idle(
            gen, category=category,
            label=f"anticipation:simulate:{category}")

    # -- idle scheduling (wave 19) --------------------------------------
    def idle_schedule(self, **kw: Any) -> list[Any]:
        """Labelled preemptible idle specs for farm/scheduler."""
        from .idle import anticipation_idle_schedule
        return anticipation_idle_schedule(self, **kw)

    def submit_idle_cycle(self, farm: Any, **kw: Any) -> list[dict[str, Any]]:
        from .idle import submit_idle_cycle
        return submit_idle_cycle(farm, self, **kw)

    # -- status -------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"pre_mortems": self._pre_mortems,
                    "incidents_learned": self._incidents_learned,
                    "priors": dict(self._priors),
                    "mechanisms": len(MECHANISMS),
                    "dimensions": len(DIMENSIONS),
                    "world_entities": len(self.world.entities),
                    "causal_edges": len(self.world.edges)}
