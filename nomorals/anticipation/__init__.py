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
from .engine import AnticipationEngine, PreMortem, PreparedMitigation
from .scenarios import (COUNTERFACTUALS, DIMENSIONS, MECHANISMS,
                        Mechanism, Scenario, adversarial_variants,
                        counterfactuals, enumerate_scenarios)
from .world import (ActionSpec, CausalEdge, Entity, Invariant,
                    WorldModel, derive_traits)

__all__ = [
    "ActionSpec", "AnticipationEngine", "AnticipationDepartment",
    "CURRICULUM", "COUNTERFACTUALS", "CausalEdge", "DIMENSIONS",
    "Entity", "HELD_OUT", "IncidentClass", "Invariant", "MECHANISMS",
    "Mechanism", "PreMortem", "PreparedMitigation", "Scenario",
    "WorldModel", "adversarial_variants", "counterfactuals",
    "derive_traits", "enumerate_scenarios", "evaluate_foresight",
    "foresight_score", "teach_curriculum",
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

    def health(self) -> dict[str, Any]:
        status = self.engine.status()
        return {"department": self.name, "ok": True, **status}

    def status(self) -> dict[str, Any]:
        return self.health()
