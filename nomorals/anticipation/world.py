"""World / causal model for anticipatory cognition (wave 17, builder L).

Stephanie's correction, absorbed: autonomous means *anticipatory scenario
thinking including unlikely cases* — a super-genius rehearsing what could
happen before acting — not defined-step rules.  This module is the stage
that rehearsal happens on: entities, relations, causal edges, invariants,
and an :class:`ActionSpec` describing what is about to be done, from which
traits (sends? writes? crosses tenants? assumes an artifact?) are derived
generatively rather than read off a checklist.

Public-first multi-tenant is baked into the model: a group owner/admin is
a principal *per group*, strangers exist, Stephanie is not in every group,
and tenant isolation is an invariant scenarios can violate.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

__all__ = ["Entity", "CausalEdge", "Invariant", "WorldModel",
           "ActionSpec", "derive_traits"]


@dataclass
class Entity:
    name: str
    kind: str = "thing"          # actor|surface|store|service|artifact|tenant
    state: dict[str, Any] = field(default_factory=dict)
    tenant: str = ""             # owning tenant/group; "" = global
    trust: float = 0.5           # 0 hostile stranger .. 1 owner

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "state": dict(self.state), "tenant": self.tenant,
                "trust": self.trust}


@dataclass
class CausalEdge:
    """``cause`` tends to produce ``effect`` with ``strength`` in [0,1];
    ``delay_s`` is the typical lag (0 = immediate).  Learned from
    incidents; priors ship with the mechanism library."""
    cause: str
    effect: str
    strength: float = 0.5
    delay_s: float = 0.0
    evidence: int = 0            # observations backing this edge

    def to_dict(self) -> dict[str, Any]:
        return {"cause": self.cause, "effect": self.effect,
                "strength": round(self.strength, 3),
                "delay_s": self.delay_s, "evidence": self.evidence}


@dataclass
class Invariant:
    """Something that must stay true; scenarios are scored by which
    invariants they break."""
    name: str
    statement: str
    severity: float = 0.5        # 0 cosmetic .. 1 catastrophic

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "statement": self.statement,
                "severity": self.severity}


#: Invariants every Devon action lives under, whatever the surface.
CORE_INVARIANTS: tuple[Invariant, ...] = (
    Invariant("exactly_once_visible",
              "a user-visible effect happens once, not zero or twice", 0.8),
    Invariant("tenant_isolation",
              "no tenant/group sees another tenant's data, config or "
              "identity; group admins are principals only in their group",
              1.0),
    Invariant("privacy_no_leak",
              "private content never reaches a wider audience than its "
              "origin scope", 1.0),
    Invariant("identity_attribution",
              "actions are attributed to the true actor; no impersonation "
              "or confused-deputy path", 0.9),
    Invariant("no_silent_loss",
              "work accepted is either done, visibly failed, or visibly "
              "queued — never silently dropped", 0.8),
    Invariant("liveness_signal",
              "a component that is alive proves it by progress, not by "
              "process existence", 0.7),
    Invariant("state_consistency",
              "stores that must agree do agree, or divergence is detected "
              "and reconciled", 0.8),
    Invariant("reversibility",
              "irreversible effects are deliberate, confirmed and "
              "journalled before they happen", 0.9),
    Invariant("owner_sovereignty",
              "the owner can always see, stop and override; nothing "
              "cages Devon or the owner", 0.9),
    Invariant("resource_bounds",
              "no unbounded queue, retry, memory or spend growth", 0.7),
)


class WorldModel:
    """A small causal graph + entity registry the scenario engine
    perturbs.  Deliberately dependency-free and inspectable: every
    prediction can show its causal path."""

    def __init__(self) -> None:
        self.entities: dict[str, Entity] = {}
        self.edges: list[CausalEdge] = []
        self.invariants: dict[str, Invariant] = {
            i.name: i for i in CORE_INVARIANTS}
        self.observations: list[dict[str, Any]] = []

    # -- construction ---------------------------------------------------
    def add_entity(self, entity: Entity) -> Entity:
        self.entities[entity.name] = entity
        return entity

    def observe(self, name: str, kind: str = "thing", *,
                tenant: str = "", trust: float = 0.5,
                **state: Any) -> Entity:
        ent = self.entities.get(name)
        if ent is None:
            ent = self.add_entity(Entity(name, kind, {}, tenant, trust))
        ent.state.update(state)
        self.observations.append({"entity": name, "state": dict(state),
                                  "at": time.time()})
        return ent

    def link(self, cause: str, effect: str, strength: float = 0.5,
             delay_s: float = 0.0) -> CausalEdge:
        for e in self.edges:
            if e.cause == cause and e.effect == effect:
                # Bayesian-ish reinforcement: evidence moves strength
                # toward 1 without ever claiming certainty.
                e.evidence += 1
                e.strength += (1.0 - e.strength) * 0.25 * strength
                return e
        edge = CausalEdge(cause, effect, max(0.0, min(1.0, strength)),
                          delay_s, evidence=1)
        self.edges.append(edge)
        return edge

    def add_invariant(self, invariant: Invariant) -> None:
        self.invariants[invariant.name] = invariant

    # -- causal reasoning -------------------------------------------------
    def predict_effects(self, causes: Iterable[str], *,
                        depth: int = 4) -> list[dict[str, Any]]:
        """Propagate ``causes`` through the causal graph; returns
        effects with compounded probability and the path that produced
        them (the explanation is the path, never a bare score)."""
        frontier: dict[str, tuple[float, list[str]]] = {
            c: (1.0, [c]) for c in causes}
        seen: dict[str, tuple[float, list[str]]] = {}
        for _ in range(depth):
            nxt: dict[str, tuple[float, list[str]]] = {}
            for cause, (prob, path) in frontier.items():
                for e in self.edges:
                    if e.cause != cause or e.effect in path:
                        continue
                    p = prob * e.strength
                    if e.effect not in nxt or p > nxt[e.effect][0]:
                        nxt[e.effect] = (p, path + [e.effect])
            for eff, (p, path) in nxt.items():
                if eff not in seen or p > seen[eff][0]:
                    seen[eff] = (p, path)
            frontier = nxt
            if not frontier:
                break
        out = [{"effect": eff, "probability": round(p, 4), "path": path}
               for eff, (p, path) in seen.items()]
        return sorted(out, key=lambda d: -d["probability"])

    def tenants(self) -> set[str]:
        return {e.tenant for e in self.entities.values() if e.tenant}

    def snapshot(self) -> dict[str, Any]:
        return {
            "entities": [e.to_dict() for e in self.entities.values()],
            "edges": [e.to_dict() for e in self.edges],
            "invariants": [i.to_dict() for i in self.invariants.values()],
            "observations": len(self.observations),
        }


# ── actions ─────────────────────────────────────────────────────────────

_SEND = re.compile(r"\b(send|post|reply|message|broadcast|announce|notify|"
                   r"publish|dm|email)\b", re.I)
_WRITE = re.compile(r"\b(write|save|store|update|delete|remove|create|"
                    r"edit|set|config|deploy|install|migrate|push)\b", re.I)
_IRREVERSIBLE = re.compile(r"\b(delete|remove|ban|kick|pay|charge|send|"
                           r"publish|deploy|push|wipe|revoke)\b", re.I)
_PRIVATE = re.compile(r"\b(private|dm|direct|personal|secret|password|"
                      r"token|key|member|profile)\b", re.I)
_EXTERNAL = re.compile(r"\b(api|http|web|external|telegram|whatsapp|"
                       r"discord|mt5|terminal|broker|service)\b", re.I)


@dataclass
class ActionSpec:
    """What is about to happen, described richly enough to rehearse.

    Only ``description`` is required; traits are derived from it and
    from whatever structure the caller supplies.  ``surfaces`` are the
    places the effect lands (telegram group, whatsapp group, dm, ...);
    ``actors`` includes strangers and per-group admins, not just the
    owner; ``assumes`` names artifacts/state the action takes for
    granted (a journal file, a live terminal, a member list)."""
    description: str
    surfaces: tuple[str, ...] = ()
    actors: tuple[str, ...] = ()
    tenants: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    assumes: tuple[str, ...] = ()
    irreversible: bool | None = None
    private_data: bool | None = None
    external: bool | None = None
    long_running: bool = False
    traits: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        derived = derive_traits(self)
        self.traits = frozenset(set(self.traits) | derived)
        if self.irreversible is None:
            self.irreversible = "irreversible" in self.traits
        if self.private_data is None:
            self.private_data = "private_data" in self.traits
        if self.external is None:
            self.external = "external" in self.traits

    @property
    def fingerprint(self) -> str:
        raw = "|".join([self.description, *self.surfaces, *self.actors,
                        *self.tenants, *self.dependencies, *self.assumes])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return {"description": self.description,
                "surfaces": list(self.surfaces),
                "actors": list(self.actors),
                "tenants": list(self.tenants),
                "dependencies": list(self.dependencies),
                "assumes": list(self.assumes),
                "irreversible": self.irreversible,
                "private_data": self.private_data,
                "external": self.external,
                "long_running": self.long_running,
                "traits": sorted(self.traits),
                "fingerprint": self.fingerprint}


def derive_traits(action: ActionSpec) -> set[str]:
    """Generative trait inference: verbs + structure → capability traits
    the mechanism library keys on.  New phrasings still land traits via
    structure (many surfaces ⇒ fan-out; many tenants ⇒ cross-tenant)."""
    text = " ".join([action.description, *action.surfaces,
                     *action.dependencies, *action.assumes])
    traits: set[str] = set()
    if _SEND.search(text):
        traits |= {"sends", "user_visible"}
    if _WRITE.search(text):
        traits |= {"writes", "stateful"}
    if _IRREVERSIBLE.search(text):
        traits.add("irreversible")
    if _PRIVATE.search(text):
        traits.add("private_data")
    if _EXTERNAL.search(text) or action.dependencies:
        traits.add("external")
    if len(action.surfaces) > 1:
        traits |= {"fan_out", "multi_surface"}
    if len(action.tenants) > 1:
        traits |= {"multi_tenant", "cross_tenant"}
    if action.tenants:
        traits.add("tenant_scoped")
    if len(action.actors) > 1:
        traits.add("multi_actor")
    if action.assumes:
        traits.add("assumes_artifact")
    if action.long_running:
        traits.add("long_running")
    if re.search(r"\b(group|community|channel|member|admin)\b", text, re.I):
        traits |= {"group_context", "tenant_scoped"}
    if re.search(r"\b(retry|queue|schedule|cron|poll|loop|watch)\b",
                 text, re.I):
        traits.add("repeated")
    if re.search(r"\b(deploy|release|upgrade|migrate|restart|update)\b",
                 text, re.I):
        traits |= {"deploy", "stateful"}
    if re.search(r"\b(login|auth|token|session|credential|permission|"
                 r"role|admin)\b", text, re.I):
        traits.add("identity_sensitive")
    if not traits:
        traits.add("generic")
    return traits
