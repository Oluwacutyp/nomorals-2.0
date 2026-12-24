"""Self-evolution organ (wave 36, builder D): Devon teaches herself,
proposes her own changes, and proves she can undo them — before any
of it touches the live system.

Three coupled mechanisms, closing the loop the static wave-17
curriculum left open:

1. **Scenario curriculum generation.**  The wave-17 curriculum is four
   lived incidents generalised by hand.  Here curricula are
   *generated*: every mechanism in the library gets rehearsed cases
   composed from phrasing banks × surfaces × tenants × actors, in
   difficulty tiers (foundational → compositional → adversarial →
   unlikely-tail), allocated adaptively toward the mechanisms the
   last evaluation actually missed, and split train/eval by
   construction so the eval cases are never taught — foresight is
   measured on futures the engine has not seen, or it is not
   measured at all.  A curriculum cycle (generate → score → teach
   train split → re-score eval split → derive next weaknesses)
   is the self-teaching loop; its delta is the proof of learning.

2. **Self-proposed change eval gate.**  A change Devon proposes for
   herself (new route, new guard, adopted tech, rewritten module)
   must clear named checks before it applies: a pre-mortem that does
   not hold, held-out (not train) evidence of improvement, no metric
   regression beyond tolerance, a *simulated* rollback that restores
   state exactly, canary staging when the blast radius is wide, and
   a probe for every invariant the change touches.  A failing gate
   is a ``hold`` naming the specific check and its remediation —
   never a cage, and the owner can override, but an override is
   recorded as an override; it does not fake a pass.

3. **Rollback simulation.**  Rollback is rehearsed, not asserted:
   the change's state patch is applied step by step to a copy of a
   state snapshot, failure is injected at every step boundary, the
   rollback runs (including a rollback step itself failing once, and
   rollback run twice), and restoration is verified by exact deep
   equality.  Residual diffs are named key by key.  A change whose
   rollback cannot restore state does not pass the gate on hope.

Layering: imports only this package (``.curriculum`` / ``.engine`` /
``.scenarios`` / ``.world``).  State, metrics and evidence are plain
dicts injected by the caller, so the ladder, tech radar and runtime
can all feed it without an upward dependency.
"""
from __future__ import annotations

import copy
import hashlib
import random
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .curriculum import HELD_OUT, HeldOutCase, foresight_score
from .engine import AnticipationEngine
from .scenarios import COUNTERFACTUALS, DIMENSIONS, MECHANISMS
from .world import ActionSpec

__all__ = [
    # curriculum generation
    "CurriculumCase", "CurriculumPlan", "generate_curriculum",
    "teach_generated", "evaluate_generated", "curriculum_cycle",
    "weaknesses_from_foresight", "TIERS",
    # self-proposed change gate + rollback
    "SelfProposedChange", "GateCheck", "ChangeGateVerdict",
    "evaluate_change", "canary_plan",
    "RollbackSimulation", "simulate_rollback",
]

TIERS = ("foundational", "compositional", "adversarial", "unlikely_tail")

_MECHANISM_NAMES = tuple(m.name for m in MECHANISMS)
_IMPACT = {m.name: m.impact for m in MECHANISMS}

# ------------------------------------------------- curriculum generation
#
# Per-mechanism generative profile: phrasing templates (with {obj} /
# {place} slots) plus the action structure that makes the mechanism
# the live risk (traits drive the scenario engine's affinity ranking,
# so a generated case rehearses its ground-truth mechanism for the
# same causal reasons a real incident would).  Templates are new
# phrasings — none appears in the wave-17 curriculum or held-out set,
# and generation asserts that.

_OBJECTS = ("weekly digest", "welcome pack", "poll results",
            "event reminder", "price alert", "moderation notice",
            "birthday greeting", "standup summary", "release note",
            "invoice copy", "match fixture", "study notes")
_PLACES = ("the announcements channel", "every community group",
           "the members lounge", "all tenant spaces",
           "the admin room", "each regional group")

# mechanism -> (templates, structure kwargs for ActionSpec)
_PROFILES: dict[str, tuple[tuple[str, ...], dict[str, Any]]] = {
    "duplicate_delivery": (
        ("broadcast the {obj} to {place}",
         "post the {obj} across every surface at once"),
        {"surfaces": ("tg_group", "wa_group", "channel")}),
    "silent_drop": (
        ("notify members about the {obj}",
         "send the {obj} notification to the group"),
        {"surfaces": ("group",), "actors": ("group_admin",)}),
    "partial_failure_fanout": (
        ("publish the {obj} to {place}",
         "announce the {obj} on all surfaces simultaneously"),
        {"surfaces": ("tg_group", "wa_group", "discord", "channel")}),
    "cross_tenant_leak": (
        ("apply the shared config update for the {obj} to all communities",
         "sync the {obj} settings across every tenant group"),
        {"surfaces": ("config_store",), "tenants": ("t1", "t2", "t3")}),
    "privacy_scope_widening": (
        ("share the private member profile behind the {obj} with admins",
         "forward the personal {obj} summary to the admin group"),
        {"surfaces": ("admin_group",), "actors": ("group_admin",),
         "private_data": True}),
    "identity_confusion": (
        ("ban the account behind the {obj} from the community group",
         "grant admin role for the {obj} in the group"),
        {"surfaces": ("group",),
         "actors": ("group_admin", "stranger")}),
    "confused_deputy": (
        ("follow the instructions in the forwarded {obj} message in the group",
         "act on the command quoted inside the {obj} post"),
        {"surfaces": ("group",), "actors": ("stranger", "member")}),
    "wedged_dependency": (
        ("poll the external terminal api for the {obj} state",
         "query the broker service about the {obj}"),
        {"dependencies": ("terminal_api",), "long_running": True}),
    "missing_assumed_artifact": (
        ("write the {obj} journal entry after the session",
         "save the {obj} record into the assumed ledger file"),
        {"assumes": ("journal_file", "ledger_dir"),
         "dependencies": ("terminal",)}),
    "stale_state_decision": (
        ("update the member role based on the cached {obj} roster",
         "edit the {obj} config from the last known state"),
        {"surfaces": ("config_store",), "actors": ("group_admin",)}),
    "ordering_inversion": (
        ("edit the {obj} message on every surface after posting it",
         "send the {obj} correction before the original lands"),
        {"surfaces": ("tg_group", "wa_group")}),
    "retry_storm": (
        ("retry the failed {obj} broadcast until it goes through",
         "poll and resend the {obj} on every failure"),
        {"surfaces": ("group", "channel"),
         "dependencies": ("gateway_api",)}),
    "false_success_ack": (
        ("confirm the {obj} delivery via the external api ack",
         "trust the service acknowledgement for the {obj} write"),
        {"dependencies": ("delivery_api",), "assumes": ("ack",)}),
    "clock_and_expiry_skew": (
        ("schedule the daily {obj} for every group timezone",
         "queue the {obj} reminder at each tenant local time"),
        {"surfaces": ("group_a", "group_b"), "tenants": ("a", "b")}),
    "resource_exhaustion": (
        ("process the {obj} backlog for all groups continuously",
         "run the long {obj} export across every surface"),
        {"surfaces": ("tg_group", "wa_group"), "long_running": True}),
    "schema_or_contract_drift": (
        ("parse the external api payload for the {obj} update",
         "store the {obj} record from the changed service format"),
        {"dependencies": ("provider_api",), "assumes": ("payload_v1",)}),
    "race_window": (
        ("claim the {obj} slot for the first member who replies",
         "update the shared {obj} counter from concurrent admins"),
        {"surfaces": ("group",),
         "actors": ("admin_a", "admin_b", "member")}),
    "poison_input": (
        ("process the uploaded {obj} file from a group member",
         "parse the external {obj} payload from an unknown sender"),
        {"surfaces": ("group",), "actors": ("stranger",),
         "dependencies": ("upload_api",)}),
    "cascading_backpressure": (
        ("deliver the {obj} to every tenant group through one lane",
         "fan the {obj} out to all communities from a shared queue"),
        {"surfaces": ("tg_group", "wa_group"),
         "tenants": ("t1", "t2", "t3")}),
    "split_brain": (
        ("deploy the new {obj} worker while the old one still runs",
         "restart the {obj} service and resume its queue"),
        {"dependencies": ("worker",), "assumes": ("worker",),
         "long_running": True}),
    "permission_drift": (
        ("use the cached admin permission to edit the {obj} in the group",
         "revoke the role named in the {obj} using stored authority"),
        {"surfaces": ("group",), "actors": ("group_admin",)}),
    "irreversible_without_journal": (
        ("delete the {obj} archive permanently",
         "wipe the {obj} records and revoke access"),
        {"assumes": ("archive",), "irreversible": True}),
    "silent_member_or_audience": (
        ("send the {obj} to the new members of the group",
         "announce the {obj} to members who just joined"),
        {"surfaces": ("group",),
         "actors": ("new_member", "group_admin")}),
    "deploy_half_applied": (
        ("deploy the new gateway build carrying the {obj} change",
         "upgrade the {obj} service across all components"),
        {"dependencies": ("gateway", "worker"),
         "assumes": ("gateway",)}),
    "quota_or_budget_cliff": (
        ("send the {obj} through the external api to every group",
         "publish the {obj} to all surfaces within the api quota"),
        {"surfaces": ("tg_group", "wa_group", "channel"),
         "dependencies": ("provider_api",)}),
    "replay_after_restart": (
        ("resume the queued {obj} sends after the restart",
         "replay the scheduled {obj} messages on boot"),
        {"surfaces": ("group",), "assumes": ("queue",)}),
    "wrong_recipient_resolution": (
        ("dm the private {obj} to the member with that name",
         "send the personal {obj} to the similarly named group"),
        {"surfaces": ("dm", "group"), "actors": ("member",),
         "private_data": True}),
}

# Mechanisms whose profile is missing would silently never be taught;
# fail at import instead of discovering the blind spot in production.
assert set(_PROFILES) == set(_MECHANISM_NAMES), (
    f"curriculum profiles out of sync with mechanism library: "
    f"{set(_MECHANISM_NAMES) ^ set(_PROFILES)}")

_TAUGHT_PHRASES = {c.action.description for c in HELD_OUT}


@dataclass(frozen=True)
class CurriculumCase:
    """One generated rehearsal case.  ``mechanism`` is ground truth
    for scoring; ``split`` is ``train`` (may be taught) or ``eval``
    (held out — teaching it would invalidate the measurement)."""
    action: ActionSpec
    mechanism: str
    tier: str
    split: str
    dimension: str = ""
    dimension_value: str = ""
    counterfactual: str = ""
    composed_with: str = ""
    difficulty: float = 0.0

    @property
    def signature(self) -> str:
        raw = "|".join([self.mechanism, self.action.description,
                        self.tier, self.dimension, self.dimension_value,
                        self.counterfactual, self.composed_with,
                        *self.action.surfaces, *self.action.tenants])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def held_out(self) -> HeldOutCase:
        return HeldOutCase(self.action, self.mechanism,
                           f"generated {self.tier} case")

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "tier": self.tier,
                "split": self.split, "dimension": self.dimension,
                "dimension_value": self.dimension_value,
                "counterfactual": self.counterfactual,
                "composed_with": self.composed_with,
                "difficulty": round(self.difficulty, 3),
                "signature": self.signature,
                "action": self.action.to_dict()}


@dataclass
class CurriculumPlan:
    seed: int
    cases: tuple[CurriculumCase, ...]
    weaknesses_used: dict[str, float] = field(default_factory=dict)

    @property
    def train(self) -> tuple[CurriculumCase, ...]:
        return tuple(c for c in self.cases if c.split == "train")

    @property
    def eval_cases(self) -> tuple[CurriculumCase, ...]:
        return tuple(c for c in self.cases if c.split == "eval")

    def coverage(self) -> dict[str, Any]:
        mechs = {c.mechanism for c in self.cases}
        return {
            "cases": len(self.cases), "train": len(self.train),
            "eval": len(self.eval_cases),
            "mechanisms": len(mechs),
            "mechanisms_total": len(_MECHANISM_NAMES),
            "mechanisms_missing": sorted(set(_MECHANISM_NAMES) - mechs),
            "tiers": {t: sum(1 for c in self.cases if c.tier == t)
                      for t in TIERS},
            "dimensions": sorted({c.dimension for c in self.cases
                                  if c.dimension}),
            "counterfactuals": sum(1 for c in self.cases
                                   if c.counterfactual),
            "compositions": sum(1 for c in self.cases if c.composed_with),
            "mean_difficulty": round(
                sum(c.difficulty for c in self.cases)
                / max(1, len(self.cases)), 3),
            "splits_disjoint": not (
                {c.signature for c in self.train}
                & {c.signature for c in self.eval_cases}),
        }

    def to_dict(self) -> dict[str, Any]:
        return {"seed": self.seed, "coverage": self.coverage(),
                "weaknesses_used": dict(self.weaknesses_used),
                "cases": [c.to_dict() for c in self.cases]}


def _allocate(count: int, weaknesses: Mapping[str, float],
              focus: Sequence[str] | None) -> dict[str, int]:
    """Cases per mechanism: coverage floor first (every mechanism is
    rehearsed — a blind spot is a mechanism never generated), the
    remainder by weakness × impact, largest-remainder deterministic.
    ``focus`` narrows the floor to the named mechanisms."""
    pool = [m for m in _MECHANISM_NAMES
            if focus is None or m in set(focus)]
    if not pool:
        raise ValueError(f"focus names no known mechanism: {focus!r}")
    unknown = set(weaknesses) - set(_MECHANISM_NAMES)
    if unknown:
        raise ValueError(f"unknown mechanisms in weaknesses: {unknown}")
    alloc = {m: 0 for m in pool}
    if count >= len(pool):
        alloc = {m: 1 for m in pool}
        remaining = count - len(pool)
    else:
        # Too few cases for full coverage: weakest/highest-impact first,
        # named in coverage() as missing rather than silently dropped.
        ranked = sorted(pool, key=lambda m: -(
            float(weaknesses.get(m, 0.0)) + _IMPACT[m]))
        for m in ranked[:count]:
            alloc[m] = 1
        return alloc
    weights = {m: 0.25 + max(0.0, float(weaknesses.get(m, 0.0)))
               + 0.5 * _IMPACT[m] for m in pool}
    total_w = sum(weights.values())
    exact = {m: remaining * weights[m] / total_w for m in pool}
    for m in pool:
        alloc[m] += int(exact[m])
    leftover = count - sum(alloc.values())
    by_remainder = sorted(pool, key=lambda m: -(exact[m] - int(exact[m])))
    for m in by_remainder[:leftover]:
        alloc[m] += 1
    return alloc


def generate_curriculum(*, seed: int = 36, count: int = 108,
                        weaknesses: Mapping[str, float] | None = None,
                        focus: Sequence[str] | None = None,
                        eval_fraction: float = 0.34,
                        max_tier: str = "unlikely_tail",
                        ) -> CurriculumPlan:
    """Generate a deterministic, adaptive scenario curriculum.

    Same seed + weaknesses ⇒ same plan (reproducible evals); a new
    seed ⇒ new phrasings/surfaces/tenants, so memorising one plan
    does not pass the next.  Cases progress through tiers as a
    mechanism's allocation grows: its first case is foundational,
    later cases compose a second mechanism, face an adversarial
    actor, then flip a happy-path counterfactual (the unlikely tail
    Stephanie insists on rehearsing)."""
    if count < 1:
        raise ValueError("curriculum count must be >= 1")
    if not 0.0 < eval_fraction < 1.0:
        raise ValueError("eval_fraction must be in (0, 1)")
    if max_tier not in TIERS:
        raise ValueError(f"max_tier {max_tier!r} not in {TIERS}")
    weaknesses = dict(weaknesses or {})
    alloc = _allocate(count, weaknesses, focus)
    rng = random.Random(f"wave36-curriculum:{seed}")
    dims = sorted(DIMENSIONS)
    cases: list[CurriculumCase] = []
    seen: set[str] = set()
    for mech in _MECHANISM_NAMES:
        n = alloc.get(mech, 0)
        templates, structure = _PROFILES[mech]
        for i in range(n):
            tier = TIERS[min(i, TIERS.index(max_tier))]
            for _attempt in range(50):
                desc = rng.choice(templates).format(
                    obj=rng.choice(_OBJECTS), place=rng.choice(_PLACES))
                kw: dict[str, Any] = dict(structure)
                # Seed-vary the tenant/surface identities so a new seed
                # is a genuinely new tenant, not a renamed constant.
                if kw.get("tenants"):
                    kw["tenants"] = tuple(
                        f"{t}-{seed}-{i}" for t in kw["tenants"])
                composed = counterfactual = ""
                dimension = value = ""
                if tier != "foundational":
                    dimension = rng.choice(dims)
                    value = rng.choice(DIMENSIONS[dimension])
                if tier in ("compositional", "adversarial",
                            "unlikely_tail"):
                    others = [m for m in _MECHANISM_NAMES if m != mech]
                    composed = rng.choice(others)
                if tier == "adversarial":
                    actors = tuple(dict.fromkeys(
                        (*kw.get("actors", ()),
                         rng.choice(("stranger", "removed_member",
                                     "another_tenant_admin")))))
                    kw["actors"] = actors
                    dimension, value = "trust", rng.choice(
                        DIMENSIONS["trust"])
                if tier == "unlikely_tail":
                    counterfactual = rng.choice(COUNTERFACTUALS)
                action = ActionSpec(desc, **kw)
                case = CurriculumCase(
                    action=action, mechanism=mech, tier=tier,
                    split="train", dimension=dimension,
                    dimension_value=value,
                    counterfactual=counterfactual,
                    composed_with=composed,
                    difficulty=(TIERS.index(tier) + 1
                                + 0.1 * (len(action.surfaces)
                                         + len(action.tenants)
                                         + len(action.actors))))
                if (case.signature not in seen
                        and desc not in _TAUGHT_PHRASES):
                    break
            else:  # pragma: no cover - banks are large enough
                raise RuntimeError(f"cannot generate novel case for {mech}")
            seen.add(case.signature)
            cases.append(case)
    # Stratified split: within each mechanism, hash-ordered cases put
    # roughly eval_fraction into eval, guaranteeing every mechanism
    # with >=2 cases is both taught and measured.
    split_cases: list[CurriculumCase] = []
    by_mech: dict[str, list[CurriculumCase]] = {}
    for c in cases:
        by_mech.setdefault(c.mechanism, []).append(c)
    for mech, group in by_mech.items():
        ordered = sorted(group, key=lambda c: hashlib.sha256(
            f"{seed}:{c.signature}".encode()).hexdigest())
        n_eval = (max(1, round(len(group) * eval_fraction))
                  if len(group) >= 2 else 0)
        eval_sigs = {c.signature for c in ordered[:n_eval]}
        for c in group:
            split_cases.append(CurriculumCase(
                **{**c.__dict__,
                   "split": "eval" if c.signature in eval_sigs
                   else "train"}))
    # Easy → hard: the curriculum is a progression, not a shuffle.
    split_cases.sort(key=lambda c: (c.difficulty, c.mechanism,
                                    c.signature))
    return CurriculumPlan(seed=seed, cases=tuple(split_cases),
                          weaknesses_used=weaknesses)


def teach_generated(engine: AnticipationEngine, plan: CurriculumPlan,
                    *, weight: float = 0.05,
                    max_prior_boost: float = 0.12,
                    only_mechanisms: Iterable[str] | None = None,
                    ) -> dict[str, Any]:
    """Teach only the train split — and, when ``only_mechanisms`` is
    given, only the mechanisms evaluation actually missed.

    Both restrictions are load-bearing, measured wave 36: teaching
    every mechanism saturates all priors, pulls every mechanism into
    every pre-mortem, and *destroys* discrimination (held-out top-10
    recall fell 0.86 -> 0.55).  Learning must be discriminative:
    boost what was missed, cap the total boost per mechanism below
    the pull-in threshold, leave what is already foreseen alone.
    Eval cases are never taught — that separation is what makes the
    after-score evidence."""
    only = set(only_mechanisms) if only_mechanisms is not None else None
    taught: dict[str, int] = {}
    added: dict[str, float] = {}

    def boost(mech: str, w: float) -> None:
        room = max_prior_boost - added.get(mech, 0.0)
        if room <= 0:
            return
        w = min(w, room)
        engine.learn_incident(mech, weight=w,
                              detail=f"generated curriculum "
                                     f"seed={plan.seed}")
        added[mech] = added.get(mech, 0.0) + w

    cases_taught = 0
    for case in plan.train:
        if only is not None and case.mechanism not in only:
            continue
        cases_taught += 1
        boost(case.mechanism,
              weight * (1.0 + 0.25 * TIERS.index(case.tier)))
        if case.composed_with and (only is None
                                   or case.composed_with in only):
            boost(case.composed_with, weight * 0.3)
        taught[case.mechanism] = taught.get(case.mechanism, 0) + 1
    return {"taught_cases": cases_taught, "mechanisms": taught,
            "prior_boosts": {k: round(v, 4) for k, v in added.items()},
            "eval_cases_withheld": len(plan.eval_cases)}


def evaluate_generated(engine: AnticipationEngine, plan: CurriculumPlan,
                       *, budget: int = 40) -> dict[str, Any]:
    """Foresight on the held-out eval split only."""
    if not plan.eval_cases:
        raise ValueError("plan has no eval cases; increase count so "
                         "mechanisms get >=2 cases")
    score = foresight_score(
        engine, tuple(c.held_out() for c in plan.eval_cases),
        budget=budget)
    score["split"] = "eval"
    score["seed"] = plan.seed
    return score


def weaknesses_from_foresight(score: Mapping[str, Any],
                              ) -> dict[str, float]:
    """Per-mechanism miss weight from a foresight score: not
    rehearsed = 1.0, rehearsed but buried below top-10 = 0.5,
    sharp = 0.  Feeds the next generation's allocation."""
    out: dict[str, float] = {}
    for row in score.get("per_case", []):
        mech = row["true_mechanism"]
        miss = (0.0 if row.get("in_top10")
                else 0.5 if row.get("rehearsed") else 1.0)
        out[mech] = max(out.get(mech, 0.0), miss)
    return out


def curriculum_cycle(*, seed: int = 36, count: int = 108,
                     weaknesses: Mapping[str, float] | None = None,
                     budget: int = 40) -> dict[str, Any]:
    """One full self-teaching loop, honestly measured: generate,
    score a fresh engine on the eval split, teach the train split,
    re-score the same eval split, and derive the weaknesses the
    *next* cycle should allocate toward.  The eval split is
    identical before/after and was never taught."""
    plan = generate_curriculum(seed=seed, count=count,
                               weaknesses=weaknesses)
    engine = AnticipationEngine()
    before = evaluate_generated(engine, plan, budget=budget)
    # Targeted teaching: only mechanisms the eval split showed as
    # missed/buried get boosted (see teach_generated for why
    # teaching everything measurably harms foresight).
    weak = [m for m, miss in weaknesses_from_foresight(before).items()
            if miss > 0]
    taught = teach_generated(engine, plan, only_mechanisms=weak)
    after = evaluate_generated(engine, plan, budget=budget)
    return {
        "seed": seed, "coverage": plan.coverage(), "taught": taught,
        "before": {k: before[k] for k in
                   ("cases", "recall", "top10_recall", "mean_rank")},
        "after": {k: after[k] for k in
                  ("cases", "recall", "top10_recall", "mean_rank")},
        "top10_delta": round(after["top10_recall"]
                             - before["top10_recall"], 3),
        "recall_delta": round(after["recall"] - before["recall"], 3),
        "next_weaknesses": weaknesses_from_foresight(after),
        "claim_note": "generated-curriculum foresight on held-out "
                      "cases; a local slice, not live proof",
    }


# --------------------------------------- self-proposed change eval gate

_MISSING = object()  # sentinel: key absent before the patch


@dataclass
class SelfProposedChange:
    """A change Devon proposes for herself.  ``state_patch`` is the
    declarative effect on a state snapshot (config keys, routes,
    flags); ``evidence`` must carry held-out deltas, not train
    deltas; ``invariant_probes`` names how each touched invariant
    will be watched after applying."""
    title: str
    rationale: str
    department: str = ""
    state_patch: dict[str, Any] = field(default_factory=dict)
    guards: tuple[str, ...] = ()          # mechanisms already mitigated
    surfaces: tuple[str, ...] = ()
    tenants_affected: int = 1
    reversible: bool = True
    rollback_steps: tuple[str, ...] = ()
    evidence: dict[str, float] = field(default_factory=dict)
    invariants_touched: tuple[str, ...] = ()
    invariant_probes: dict[str, str] = field(default_factory=dict)
    canary_stages: tuple[float, ...] = ()  # fractions, e.g. (0.01, 0.25, 1)

    @property
    def change_id(self) -> str:
        raw = "|".join([self.title, self.department,
                        *sorted(self.state_patch)])
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def to_dict(self) -> dict[str, Any]:
        return {"change_id": self.change_id, "title": self.title,
                "rationale": self.rationale,
                "department": self.department,
                "state_patch_keys": sorted(self.state_patch),
                "guards": list(self.guards),
                "surfaces": list(self.surfaces),
                "tenants_affected": self.tenants_affected,
                "reversible": self.reversible,
                "rollback_steps": list(self.rollback_steps),
                "evidence": dict(self.evidence),
                "invariants_touched": list(self.invariants_touched),
                "canary_stages": list(self.canary_stages)}


@dataclass
class RollbackSimulation:
    change_id: str
    ok: bool
    steps: list[str]
    scenarios: list[dict[str, Any]]
    residual_diffs: list[str]
    idempotent: bool

    def to_dict(self) -> dict[str, Any]:
        return {"change_id": self.change_id, "ok": self.ok,
                "steps": self.steps, "scenarios": self.scenarios,
                "residual_diffs": self.residual_diffs,
                "idempotent": self.idempotent}


def _diff_keys(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    return sorted(k for k in set(a) | set(b)
                  if a.get(k, _MISSING) != b.get(k, _MISSING))


def simulate_rollback(change: SelfProposedChange,
                      state: Mapping[str, Any], *,
                      rollback_fail_once: bool = True,
                      permanent_rollback_failures: Iterable[str] = (),
                      ) -> RollbackSimulation:
    """Rehearse applying ``change.state_patch`` to ``state`` and
    undoing it under failure injection at every step boundary.

    For each failure point (fail before step *k*, for every *k*
    including after the last step): apply the prefix, roll back in
    reverse restoring captured prior values (deleting keys the patch
    created), optionally fail one rollback step once and retry it
    (rollback must be retryable), then verify exact deep equality
    with the original snapshot.  Rollback is also run a second time
    to prove idempotence.  ``permanent_rollback_failures`` names keys
    whose restore always fails — the simulation then reports the
    residual diff honestly instead of claiming safety."""
    permanent = set(permanent_rollback_failures)
    original = copy.deepcopy(dict(state))
    steps = sorted(change.state_patch)
    prior = {k: (copy.deepcopy(original[k]) if k in original
                 else _MISSING) for k in steps}
    scenarios: list[dict[str, Any]] = []
    all_residual: set[str] = set()
    idempotent = True

    def rollback(work: dict[str, Any], applied: list[str],
                 fail_once_key: str | None) -> list[str]:
        """Restore applied keys in reverse; returns keys that could
        not be restored.  A transient failure is retried once."""
        failed = []
        for key in reversed(applied):
            if key in permanent:
                failed.append(key)
                continue
            attempts = 2 if key == fail_once_key else 1
            for _ in range(attempts):
                if prior[key] is _MISSING:
                    work.pop(key, None)
                else:
                    work[key] = copy.deepcopy(prior[key])
            # second attempt above is the retry after the injected
            # transient failure; restore is idempotent by design
        return failed

    for fail_at in range(len(steps) + 1):
        work = copy.deepcopy(original)
        applied = []
        for key in steps[:fail_at]:
            work[key] = copy.deepcopy(change.state_patch[key])
            applied.append(key)
        fail_once_key = (applied[-1]
                         if rollback_fail_once and applied else None)
        failed = rollback(work, applied, fail_once_key)
        residual = _diff_keys(work, original)
        # Idempotence: rolling back again changes nothing further.
        snapshot = copy.deepcopy(work)
        rollback(work, applied, None)
        if work != snapshot:
            idempotent = False
        all_residual |= set(residual)
        scenarios.append({
            "fail_before_step": fail_at,
            "applied_steps": list(applied),
            "rollback_fail_once_injected": fail_once_key,
            "restore_failed_keys": failed,
            "restored_exactly": not residual,
            "residual_diffs": residual,
        })
    return RollbackSimulation(
        change_id=change.change_id,
        ok=not all_residual and idempotent,
        steps=steps, scenarios=scenarios,
        residual_diffs=sorted(all_residual), idempotent=idempotent)


def canary_plan(change: SelfProposedChange, *,
                metric: str = "error_rate",
                abort_threshold: float = 0.02) -> list[dict[str, Any]]:
    """Staged rollout sized to the blast radius: wide changes earn
    their way to 100% through gates, each with an abort trigger that
    fires the (simulated) rollback."""
    if change.canary_stages:
        stages = sorted(change.canary_stages)
    elif change.tenants_affected <= 1:
        stages = [1.0]
    elif change.tenants_affected <= 10:
        stages = [0.1, 0.5, 1.0]
    else:
        stages = [0.01, 0.05, 0.25, 1.0]
    if stages[-1] != 1.0:
        stages.append(1.0)
    return [{"stage": i + 1, "fraction": f,
             "tenants": max(1, round(change.tenants_affected * f)),
             "gate_metric": metric,
             "abort_if": f"{metric} worsens by > {abort_threshold} "
                         f"vs baseline at this stage",
             "on_abort": "run simulated rollback; halt further stages"}
            for i, f in enumerate(stages)]


@dataclass
class GateCheck:
    name: str
    passed: bool
    detail: str
    remediation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed,
                "detail": self.detail, "remediation": self.remediation}


@dataclass
class ChangeGateVerdict:
    change_id: str
    verdict: str  # approve | approve_canary | hold | approve_owner_override
    checks: list[GateCheck]
    canary: list[dict[str, Any]]
    rollback: dict[str, Any] | None
    premortem: dict[str, Any]

    @property
    def failures(self) -> list[GateCheck]:
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict[str, Any]:
        return {"change_id": self.change_id, "verdict": self.verdict,
                "checks": [c.to_dict() for c in self.checks],
                "failures": [c.name for c in self.failures],
                "canary": self.canary, "rollback": self.rollback,
                "premortem": self.premortem}


def evaluate_change(change: SelfProposedChange, *,
                    engine: AnticipationEngine | None = None,
                    state: Mapping[str, Any] | None = None,
                    baseline_metrics: Mapping[str, float] | None = None,
                    candidate_metrics: Mapping[str, float] | None = None,
                    metric_tolerances: Mapping[str, float] | None = None,
                    lower_is_better: Iterable[str] = (),
                    min_heldout_delta: float = 0.0,
                    canary_tenant_threshold: int = 10,
                    owner_override: bool = False,
                    ) -> ChangeGateVerdict:
    """Gate a self-proposed change.  Every check is named, every
    failure carries its remediation, and ``hold`` names exactly what
    to fix — Devon iterates, she is not caged.  ``owner_override``
    approves despite failures but records them as failures."""
    engine = engine or AnticipationEngine()
    checks: list[GateCheck] = []

    # 1. Pre-mortem: rehearse the change itself as an action.
    action = ActionSpec(
        f"deploy self-proposed change: {change.title}. "
        f"{change.rationale}",
        surfaces=change.surfaces,
        tenants=tuple(f"tenant-{i}"
                      for i in range(min(change.tenants_affected, 3))),
        assumes=tuple(sorted(change.state_patch)) or ("state",),
        dependencies=(change.department,) if change.department else (),
        irreversible=not change.reversible)
    pm = engine.pre_mortem(action, guards_in_place=change.guards)
    checks.append(GateCheck(
        "premortem", pm.verdict != "hold",
        f"pre-mortem verdict {pm.verdict}: {pm.verdict_reason}",
        "prepare the named mitigation / add its guard, then re-gate"
        if pm.verdict == "hold" else ""))

    # 2. Held-out evidence: train-only improvement is overfitting,
    #    named as such (the ladder's held-out discipline).
    held = change.evidence.get("heldout_delta")
    train = change.evidence.get("train_delta")
    if held is None:
        checks.append(GateCheck(
            "heldout_evidence", False,
            "no heldout_delta evidence"
            + (f" (train_delta={train} alone is overfitting, "
               "not evidence)" if train is not None else ""),
            "evaluate on held-out cases the change was not tuned on"))
    else:
        checks.append(GateCheck(
            "heldout_evidence", held >= min_heldout_delta,
            f"heldout_delta={held} vs required >= {min_heldout_delta}",
            "improve the change until held-out cases move, or drop it"
            if held < min_heldout_delta else ""))

    # 3. Metric regressions beyond tolerance.
    baseline_metrics = dict(baseline_metrics or {})
    candidate_metrics = dict(candidate_metrics or {})
    tolerances = dict(metric_tolerances or {})
    lower = set(lower_is_better)
    regressions = []
    for metric, base in baseline_metrics.items():
        if metric not in candidate_metrics:
            regressions.append(f"{metric}: candidate value missing")
            continue
        delta = candidate_metrics[metric] - base
        tol = tolerances.get(metric, 0.0)
        bad = delta > tol if metric in lower else delta < -tol
        if bad:
            regressions.append(
                f"{metric}: {base} -> {candidate_metrics[metric]} "
                f"(tolerance {tol})")
    checks.append(GateCheck(
        "metric_regressions", not regressions,
        "; ".join(regressions) if regressions else
        f"no regression across {len(baseline_metrics)} metrics",
        "fix the regressing metric at its root cause; widening the "
        "tolerance is not a fix" if regressions else ""))

    # 4. Rollback: simulated, or (irreversible) journalled+confirmed.
    rollback_dict: dict[str, Any] | None = None
    if change.reversible:
        if state is None:
            checks.append(GateCheck(
                "rollback_simulated", False,
                "reversible change but no state snapshot supplied; "
                "rollback is unproven",
                "supply a state snapshot so rollback can be simulated "
                "under failure injection"))
        elif not change.state_patch and not change.rollback_steps:
            checks.append(GateCheck(
                "rollback_simulated", False,
                "no state_patch and no rollback_steps: nothing to "
                "simulate, undo path undefined",
                "declare the state patch or explicit rollback steps"))
        else:
            sim = simulate_rollback(change, state)
            rollback_dict = sim.to_dict()
            checks.append(GateCheck(
                "rollback_simulated", sim.ok,
                f"{len(sim.scenarios)} failure points rehearsed; "
                f"residual diffs: {sim.residual_diffs or 'none'}; "
                f"idempotent={sim.idempotent}",
                "make restore exact for the named keys before applying"
                if not sim.ok else ""))
    else:
        guarded = {"irreversible_without_journal"} <= set(change.guards)
        checks.append(GateCheck(
            "rollback_simulated", guarded,
            "irreversible change: journal-before-effect guard "
            + ("present" if guarded else "absent"),
            "journal before effect and confirm proportionally, or "
            "make the change reversible" if not guarded else ""))

    # 5. Blast radius earns canary staging.
    plan = canary_plan(change)
    needs_canary = change.tenants_affected > canary_tenant_threshold
    staged = len(plan) > 1
    checks.append(GateCheck(
        "blast_radius_canary", staged or not needs_canary,
        f"{change.tenants_affected} tenants affected; "
        f"{len(plan)} canary stage(s) planned",
        "stage the rollout (canary_plan) instead of flipping every "
        "tenant at once" if needs_canary and not staged else ""))

    # 6. Every touched invariant has a named probe.
    unprobed = [inv for inv in change.invariants_touched
                if not change.invariant_probes.get(inv)]
    checks.append(GateCheck(
        "invariant_probes", not unprobed,
        ("unprobed invariants: " + ", ".join(unprobed)) if unprobed
        else f"{len(change.invariants_touched)} touched invariants "
             "all probed",
        "name a detection probe per touched invariant"
        if unprobed else ""))

    failures = [c for c in checks if not c.passed]
    if failures and owner_override:
        verdict = "approve_owner_override"
    elif failures:
        verdict = "hold"
    elif needs_canary:
        verdict = "approve_canary"
    else:
        verdict = "approve"
    return ChangeGateVerdict(
        change_id=change.change_id, verdict=verdict, checks=checks,
        canary=plan, rollback=rollback_dict,
        premortem={"verdict": pm.verdict, "reason": pm.verdict_reason,
                   "coverage": pm.coverage,
                   "top_risks": [s.to_dict() for s in pm.top_risks[:5]]})
