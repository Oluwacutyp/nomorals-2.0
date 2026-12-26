"""Anticipatory cognition department (wave 17, builder L).

Devon rehearses futures before acting: a world/causal model, generative
scenario enumeration (mechanism × dimension × counterfactual ×
composition, unlikely tail preserved), pre-mortems before actions and
deploys with prepared mitigations, labelled idle-farm simulation, and a
red-team curriculum that generalises lived incidents into classes with
held-out foresight scoring.

Layering: this package imports ``nomorals.core`` only (the integrator
adds it to LAYERS).  Nothing here cages Devon — a hold verdict names the
specific unmitigated catastrophic scenario; everything else proceeds
with its guards prepared.
"""
from __future__ import annotations

from typing import Any

from .curriculum import (CURRICULUM, HELD_OUT, IncidentClass,
                         evaluate_foresight, foresight_score,
                         teach_curriculum)
from .deep_foresight import (AlternativePlanner, CausalHypothesis,
                             DeepForesight, DeepRehearsal, EtaModel,
                             HypothesisBoard, IncidentSeed, RouteLeg,
                             SystemMap, sibling_hunt)
from .drill_wiring import (GUARD_CLAIMS, GuardClaim, LiveDrillWiring,
                           ProofStore, probe_live_guard)
from .drills import (DRILL_MECHANISMS, DrillContext, DrillOutcome,
                     DrillRange, DrillReport, FakeWorld, GuardSet,
                     HeldOutReport, reference_guards, weakened_guards)
from .engine import AnticipationEngine, PreMortem, PreparedMitigation
from .idle import (IdleScheduleSpec, anticipation_idle_schedule,
                   register_idle_schedule, run_idle_cycle,
                   submit_idle_cycle)
from .self_evolution import (ChangeGateVerdict, CurriculumCase,
                             CurriculumPlan, GateCheck,
                             RollbackSimulation, SelfProposedChange,
                             canary_plan, curriculum_cycle,
                             evaluate_change, evaluate_generated,
                             generate_curriculum, simulate_rollback,
                             teach_generated,
                             weaknesses_from_foresight)
from .evolution_loop import (EvolutionLoop, JournalEntry,
                             bind_evolution_loop,
                             propose_teaching_change)
from .scenarios import (COUNTERFACTUALS, DIMENSIONS, MECHANISMS,
                        Mechanism, Scenario, adversarial_variants,
                        counterfactuals, enumerate_scenarios)
from .query import (anticipation_is_write, anticipation_query,
                    format_anticipation_query)
from .world import (ActionSpec, CausalEdge, Entity, Invariant,
                    WorldModel, derive_traits)

__all__ = [
    "ActionSpec", "AnticipationEngine", "AnticipationDepartment",
    "CURRICULUM", "COUNTERFACTUALS", "CausalEdge", "DIMENSIONS",
    "Entity", "HELD_OUT", "IncidentClass", "Invariant", "MECHANISMS",
    "Mechanism", "PreMortem", "PreparedMitigation", "Scenario",
    "WorldModel", "IdleScheduleSpec", "adversarial_variants",
    "anticipation_idle_schedule", "counterfactuals",
    "derive_traits", "enumerate_scenarios", "evaluate_foresight",
    "foresight_score", "register_idle_schedule", "run_idle_cycle",
    "submit_idle_cycle", "teach_curriculum",
    # wave 36 self-evolution
    "ChangeGateVerdict", "CurriculumCase", "CurriculumPlan",
    "GateCheck", "RollbackSimulation", "SelfProposedChange",
    "canary_plan", "curriculum_cycle", "evaluate_change",
    "evaluate_generated", "generate_curriculum", "simulate_rollback",
    "teach_generated", "weaknesses_from_foresight",
    # wave 37 evolution-loop wiring
    "EvolutionLoop", "JournalEntry", "bind_evolution_loop",
    # wave 55 deep foresight
    "AlternativePlanner", "CausalHypothesis", "DeepForesight",
    "DeepRehearsal", "EtaModel", "HypothesisBoard", "IncidentSeed",
    "RouteLeg", "SystemMap", "sibling_hunt",
    "propose_teaching_change",
    # wave 60 rehearsal drills: guards proven by execution
    "DRILL_MECHANISMS", "DrillContext", "DrillOutcome", "DrillRange",
    "DrillReport", "FakeWorld", "GuardSet", "HeldOutReport",
    "reference_guards", "weakened_guards",
    # wave 61 live drill wiring: claims against real guards
    "GUARD_CLAIMS", "GuardClaim", "LiveDrillWiring", "ProofStore",
    "probe_live_guard",
    # wave 265 parity query
    "anticipation_is_write", "anticipation_query",
    "format_anticipation_query",
]


class AnticipationDepartment:
    """Standalone department facade: operable on its own (pre-mortem,
    simulate, learn, evaluate, health) and composable into the whole
    via the engine/world it exposes."""

    name = "anticipation"

    def __init__(self, engine: AnticipationEngine | None = None,
                 *, teach: bool = True) -> None:
        self.engine = engine or AnticipationEngine()
        if teach:
            teach_curriculum(self.engine)

    def pre_mortem(self, action: ActionSpec | str, **kw: Any) -> PreMortem:
        return self.engine.pre_mortem(action, **kw)

    def deploy_pre_mortem(self, description: str, **kw: Any) -> PreMortem:
        return self.engine.deploy_pre_mortem(description, **kw)

    def learn_incident(self, mechanism: str, **kw: Any) -> float:
        return self.engine.learn_incident(mechanism, **kw)

    def evaluate(self, **kw: Any) -> dict[str, Any]:
        return evaluate_foresight(**kw)

    # -- self-evolution (wave 36): generated curriculum + change gate --
    def generate_curriculum(self, **kw: Any) -> CurriculumPlan:
        return generate_curriculum(**kw)

    def curriculum_cycle(self, **kw: Any) -> dict[str, Any]:
        return curriculum_cycle(**kw)

    def evaluate_change(self, change: SelfProposedChange,
                        **kw: Any) -> ChangeGateVerdict:
        return evaluate_change(change, engine=self.engine, **kw)

    def simulate_rollback(self, change: SelfProposedChange,
                          state: Any, **kw: Any) -> RollbackSimulation:
        return simulate_rollback(change, state, **kw)

    # -- evolution loop (wave 37): gate-before-apply wiring --
    def evolution_loop(self, state=None, **kw):
        """Bind the wired loop over ``state`` (velocity reporter
        injected by the integrator; see evolution_loop)."""
        return bind_evolution_loop(state, engine=self.engine, **kw)

    # -- idle scheduling (wave 19): labelled, preemptible farm work --
    def idle_schedule(self, **kw: Any) -> list[IdleScheduleSpec]:
        kw.setdefault("drill_wiring", self.drill_wiring())
        return anticipation_idle_schedule(self.engine, **kw)

    def submit_idle_cycle(self, farm: Any, **kw: Any) -> list[dict[str, Any]]:
        return submit_idle_cycle(farm, self.engine, **kw)

    def register_idle(self, scheduler: Any, farm: Any,
                      **kw: Any) -> list[str]:
        return register_idle_schedule(scheduler, farm, self.engine, **kw)

    # -- rehearsal drills (wave 60): claimed guards proven by execution --
    def drill_range(self, **kw: Any) -> DrillRange:
        if getattr(self, "_drill_range", None) is None:
            self._drill_range = DrillRange(self.engine, **kw)
        return self._drill_range

    def drill(self, mechanisms=None, **kw: Any) -> DrillReport:
        return self.drill_range().drill(mechanisms, **kw)

    def drill_action(self, action: ActionSpec | str,
                     **kw: Any) -> DrillReport:
        return self.drill_range().drill_action(action, **kw)

    def held_out_missions(self, **kw: Any) -> HeldOutReport:
        return self.drill_range().held_out_missions(**kw)

    def audit_guard_proofs(self, claimed_guards, **kw: Any) -> dict:
        return self.drill_range().audit_guard_proofs(claimed_guards,
                                                     **kw)

    # -- live drill wiring (wave 61): proof against real guards --
    def drill_wiring(self, **kw: Any) -> LiveDrillWiring:
        if getattr(self, "_drill_wiring", None) is None:
            self._drill_wiring = LiveDrillWiring(self.engine, **kw)
        return self._drill_wiring

    def drill_tick(self, **kw: Any) -> dict[str, Any]:
        return self.drill_wiring().tick(**kw).to_dict()

    def guard_claims(self, **kw: Any) -> dict[str, Any]:
        return self.drill_wiring().audit_claims(**kw)

    def health(self) -> dict[str, Any]:
        status = self.engine.status()
        drills = self.drill_wiring().health()
        return {"department": self.name, "ok": drills["ok"],
                **status, "drills": drills}

    def status(self) -> dict[str, Any]:
        return self.health()
