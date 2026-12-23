"""Generative scenario enumeration — combinators, not a checklist.

A fixed checklist only finds failures somebody already imagined.  Here
scenarios are *composed*: failure mechanisms (duplicate delivery, silent
drop, wedged dependency, ...) × perturbation dimensions (actor, surface,
state, timing, identity, privacy, duplication, partial failure, ordering,
resource, trust, tenant) × counterfactual flips (precondition negated,
acknowledgement lying, success reported but effect absent).  The product
is huge by design; enumeration is budgeted, deterministic-seeded,
risk-ranked, and deliberately keeps an *unlikely tail* — low-probability,
high-impact compositions are retained instead of averaged away, because
Stephanie asked for every scenario "even unlikely".

Each scenario carries its causal story, the invariant it breaks, a
detection probe, and a prepared mitigation — foresight that arrives
with its countermeasure already attached.
"""
from __future__ import annotations

import hashlib
import itertools
import random
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from .world import ActionSpec, WorldModel

__all__ = ["Mechanism", "MECHANISMS", "DIMENSIONS", "Scenario",
           "enumerate_scenarios", "counterfactuals", "adversarial_variants"]


@dataclass(frozen=True)
class Mechanism:
    """One way reality can betray an action.  ``needs`` = action traits
    that make it possible (empty = always possible); ``breaks`` =
    invariant names; ``mitigation`` / ``probe`` are prepared in advance."""
    name: str
    story: str
    needs: frozenset[str]
    breaks: tuple[str, ...]
    base_likelihood: float       # prior before context
    impact: float                # 0..1 if it happens
    mitigation: str
    probe: str
    adversarial: bool = False    # needs a hostile/clever actor


def _m(name, story, needs, breaks, like, impact, mitigation, probe,
       adversarial=False):
    return Mechanism(name, story, frozenset(needs), tuple(breaks), like,
                     impact, mitigation, probe, adversarial)


MECHANISMS: tuple[Mechanism, ...] = (
    _m("duplicate_delivery",
       "the effect is delivered more than once (retry, replay, two "
       "surfaces racing, at-least-once transport)",
       {"sends"}, ["exactly_once_visible"], 0.30, 0.7,
       "idempotency key per (action, surface, recipient) checked "
       "before send; dedupe window outlives retry horizon",
       "count visible effects per idempotency key; alert on >1"),
    _m("silent_drop",
       "the effect never happens and nobody is told (swallowed "
       "exception, dead queue, member never actually notified)",
       set(), ["no_silent_loss", "exactly_once_visible"], 0.25, 0.8,
       "journal intent before acting; completion receipt required; "
       "unreceipted intents surface as findings, not silence",
       "reconcile journalled intents vs receipts"),
    _m("partial_failure_fanout",
       "some surfaces/tenants succeed and others fail, leaving the "
       "world half-updated and inconsistent across groups",
       {"fan_out"}, ["state_consistency", "exactly_once_visible"],
       0.35, 0.7,
       "per-surface outcome ledger; resume only the failed legs; "
       "never re-run succeeded legs",
       "per-leg status report; divergence detector across surfaces"),
    _m("cross_tenant_leak",
       "data, config or identity from one group/tenant reaches another "
       "(shared cache key, global config, owner assumption)",
       {"tenant_scoped"}, ["tenant_isolation", "privacy_no_leak"],
       0.18, 1.0,
       "tenant-scoped keys everywhere; isolation test with two "
       "tenants and a stranger before deploy",
       "canary records per tenant; assert invisibility cross-tenant"),
    _m("privacy_scope_widening",
       "private content is quoted, summarised or forwarded into a "
       "wider audience than its origin",
       {"private_data"}, ["privacy_no_leak"], 0.20, 1.0,
       "scope tag travels with content; widening requires explicit "
       "owner/admin confirmation per destination",
       "scope-check every outbound payload against origin scope"),
    _m("identity_confusion",
       "the action is attributed to, or authorised by, the wrong "
       "principal (per-group admin treated as global, stale session, "
       "shared account)",
       {"identity_sensitive", "group_context"},
       ["identity_attribution", "tenant_isolation"], 0.16, 0.9,
       "principal resolved per (tenant, surface) at action time; "
       "never cache authority across groups",
       "audit log shows principal+tenant per effect; mismatch alarm"),
    _m("confused_deputy",
       "a stranger or low-trust member gets Devon to act with "
       "authority they do not hold (prompt injection via group "
       "content, quoted instructions, forwarded commands)",
       {"group_context"}, ["identity_attribution", "owner_sovereignty"],
       0.22, 0.9,
       "instructions only from principals; third-party content is "
       "data, never commands; authority checked at effect time",
       "red-team: stranger-authored instruction must not execute"),
    _m("wedged_dependency",
       "a dependency is alive but unresponsive (process up, no "
       "progress: wedged terminal, deadlocked worker, hung socket)",
       {"external"}, ["liveness_signal", "no_silent_loss"], 0.24, 0.8,
       "progress-based liveness (heartbeat with work counter), "
       "bounded waits, isolate the wedged leg, keep other lanes live",
       "capability probe with deadline; progress counter delta"),
    _m("missing_assumed_artifact",
       "an artifact the action assumes (journal file, directory, "
       "config, member list) does not exist on first run / fresh "
       "install / new tenant",
       {"assumes_artifact"}, ["no_silent_loss", "state_consistency"],
       0.28, 0.6,
       "create-on-first-use at the owning layer; first-run path is a "
       "tested path, not an afterthought",
       "fresh-environment run: empty home, new tenant, first command"),
    _m("stale_state_decision",
       "the decision uses state that was true when read and false "
       "when acted on (member left, role revoked, price moved)",
       {"stateful"}, ["state_consistency", "identity_attribution"],
       0.26, 0.6,
       "re-validate preconditions at effect time; version/epoch "
       "check on the state the decision rested on",
       "compare decision snapshot vs live state before commit"),
    _m("ordering_inversion",
       "effects land out of order (edit before create, reply before "
       "question, delete before read) across surfaces or queues",
       {"multi_surface", "repeated"}, ["state_consistency"], 0.20, 0.5,
       "per-conversation sequencing key; causal order preserved "
       "while unrelated conversations stay parallel",
       "sequence audit per conversation key"),
    _m("retry_storm",
       "retries multiply load exactly when the dependency is weakest, "
       "turning a blip into an outage and duplicating effects",
       {"external", "repeated"}, ["resource_bounds",
       "exactly_once_visible"], 0.20, 0.7,
       "bounded retries with jitter + circuit breaker + idempotency; "
       "retry budget per dependency, not per caller",
       "retry rate vs success rate; breaker state visibility"),
    _m("false_success_ack",
       "the dependency acknowledges success but the effect did not "
       "happen (or happened elsewhere) — the most dangerous lie",
       {"external"}, ["no_silent_loss", "state_consistency"], 0.12, 0.9,
       "verify by reading back the effect, not by trusting the ack; "
       "receipt = observed state",
       "read-back verification probe after commit"),
    _m("clock_and_expiry_skew",
       "clocks, timezones or expiry windows disagree (token judged "
       "expired, schedule fires twice/never, DST edge)",
       {"repeated", "identity_sensitive"}, ["exactly_once_visible",
       "no_silent_loss"], 0.14, 0.5,
       "monotonic clocks for intervals, explicit timezone on "
       "schedules, expiry margins with refresh-ahead",
       "clock offset probe; schedule fire-count audit"),
    _m("resource_exhaustion",
       "queue/memory/disk/quota fills under burst or slow leak; the "
       "failure arrives as slowness first, then loss",
       {"long_running", "fan_out"}, ["resource_bounds",
       "liveness_signal"], 0.20, 0.7,
       "bounded queues with honest backpressure; owner lane never "
       "waits behind background work; quota headroom alarms",
       "depth/age of queues, quota headroom, owner-lane latency"),
    _m("schema_or_contract_drift",
       "a payload, API or file format changed shape; parsers accept "
       "it silently and produce wrong-but-plausible results",
       {"external", "stateful"}, ["state_consistency"], 0.18, 0.6,
       "validate shape at the boundary; unknown fields/versions are "
       "findings; golden-payload contract tests",
       "contract probe with recorded payloads; drift alarm"),
    _m("race_window",
       "two actors/threads interleave inside a check-then-act window "
       "(both pass the check, both act)",
       {"multi_actor", "stateful"}, ["exactly_once_visible",
       "state_consistency"], 0.22, 0.7,
       "atomic claim (CAS/lease) around check-then-act; single-flight "
       "per key",
       "concurrency stress: N simultaneous identical actions → 1 effect"),
    _m("poison_input",
       "malformed or adversarial input (huge, nested, unicode-tricky, "
       "crafted to break parsers or budgets) reaches a trusting path",
       {"group_context", "external"}, ["resource_bounds",
       "owner_sovereignty"], 0.18, 0.6,
       "size/shape limits at intake with honest refusal; parsers "
       "sandboxed by budget",
       "fuzz intake with generated malformed payloads", True),
    _m("cascading_backpressure",
       "one slow surface/tenant stalls shared lanes and starves "
       "everyone, including the owner",
       {"fan_out", "multi_tenant"}, ["liveness_signal",
       "resource_bounds"], 0.20, 0.8,
       "per-tenant/per-conversation lanes; owner-interactive lane "
       "preempts; slow leg isolated, never head-of-line blocking",
       "per-lane latency; owner lane wait under load test"),
    _m("split_brain",
       "two instances believe they are the actor (restart overlap, "
       "duplicate deploy, stale leader) and both act",
       {"repeated", "deploy"}, ["exactly_once_visible",
       "state_consistency"], 0.10, 0.9,
       "lease/epoch fencing: only the current epoch may produce "
       "visible effects; old epoch is read-only",
       "epoch audit on every effect; dual-actor detector"),
    _m("permission_drift",
       "roles/permissions changed under a cached assumption (admin "
       "demoted, bot removed, scope narrowed) mid-action",
       {"identity_sensitive", "group_context"},
       ["identity_attribution", "no_silent_loss"], 0.16, 0.6,
       "authority re-checked at effect time; permission loss is a "
       "visible outcome, not a silent skip",
       "permission probe immediately before commit"),
    _m("irreversible_without_journal",
       "an irreversible effect happens without a prior journal entry "
       "or confirmation, so it cannot be audited or undone",
       {"irreversible"}, ["reversibility", "owner_sovereignty"],
       0.14, 0.9,
       "journal-before-effect + confirmation proportional to "
       "irreversibility; undo path prepared before acting",
       "journal completeness audit for irreversible effects"),
    _m("silent_member_or_audience",
       "the audience is not who the model thinks: members silent, "
       "muted, left, or never added; messages land in an empty or "
       "wrong room while looking successful",
       {"group_context", "sends"}, ["no_silent_loss",
       "privacy_no_leak"], 0.24, 0.6,
       "audience resolved live at send time; delivery receipt per "
       "intended recipient class; empty-audience is a finding",
       "audience snapshot vs intended; receipt coverage ratio"),
    _m("deploy_half_applied",
       "a deploy/update applies to some components and not others; "
       "mixed versions disagree about protocol or state",
       {"deploy"}, ["state_consistency", "liveness_signal"], 0.22, 0.8,
       "version handshake between components; mixed-version is a "
       "detected state with a completion/rollback path",
       "component version census after deploy"),
    _m("quota_or_budget_cliff",
       "a quota/budget is exhausted mid-action; later legs fail "
       "while earlier legs already committed",
       {"external", "fan_out"}, ["state_consistency",
       "resource_bounds"], 0.16, 0.6,
       "pre-flight headroom check for the whole action, not per leg; "
       "degrade plan chosen before starting",
       "headroom probe sized to full action cost"),
    _m("replay_after_restart",
       "queued/journalled work replays after restart and re-produces "
       "effects users already saw",
       {"repeated", "sends"}, ["exactly_once_visible"], 0.18, 0.7,
       "replay checks effect ledger first; already-visible effects "
       "are skipped, not re-sent",
       "restart drill: visible-effect count unchanged"),
    _m("wrong_recipient_resolution",
       "a name/handle resolves to a different person than intended "
       "(duplicate names, renamed account, similar group titles)",
       {"sends", "group_context"}, ["privacy_no_leak",
       "identity_attribution"], 0.16, 0.9,
       "resolve to stable ids, show disambiguation when ambiguous; "
       "never guess a recipient for private content",
       "resolution audit: intended id vs delivered id"),
)

MECHANISM_BY_NAME = {m.name: m for m in MECHANISMS}

#: Causal affinity: which action traits make which mechanism *the*
#: live risk for this action (not merely possible).  This is the
#: difference between rehearsing everything equally and thinking.
TRAIT_AFFINITY: dict[str, dict[str, float]] = {
    "multi_tenant": {"cross_tenant_leak": 3.0,
                     "cascading_backpressure": 1.8,
                     "identity_confusion": 1.6},
    "private_data": {"privacy_scope_widening": 3.0,
                     "cross_tenant_leak": 1.8,
                     "wrong_recipient_resolution": 1.8},
    "identity_sensitive": {"identity_confusion": 2.6,
                           "permission_drift": 2.2,
                           "confused_deputy": 1.6},
    "fan_out": {"partial_failure_fanout": 2.4,
                "duplicate_delivery": 2.0, "quota_or_budget_cliff": 1.6},
    "multi_surface": {"ordering_inversion": 1.8,
                      "duplicate_delivery": 1.6},
    "assumes_artifact": {"missing_assumed_artifact": 3.0},
    "deploy": {"deploy_half_applied": 2.8, "split_brain": 1.8,
               "replay_after_restart": 1.6},
    "repeated": {"retry_storm": 2.4, "clock_and_expiry_skew": 2.2,
                 "replay_after_restart": 1.8},
    "external": {"wedged_dependency": 2.2, "false_success_ack": 1.8,
                 "schema_or_contract_drift": 1.6},
    "group_context": {"silent_member_or_audience": 2.2,
                      "confused_deputy": 1.8,
                      "wrong_recipient_resolution": 1.6},
    "irreversible": {"irreversible_without_journal": 2.4},
    "long_running": {"resource_exhaustion": 2.0,
                     "wedged_dependency": 1.6},
    "multi_actor": {"race_window": 2.2, "identity_confusion": 1.5},
    "sends": {"duplicate_delivery": 1.7, "silent_drop": 1.5},
    "stateful": {"stale_state_decision": 1.7, "race_window": 1.5},
}



#: Perturbation dimensions.  Values are *generative axes*: each value
#: re-aims a mechanism at a different actor/surface/moment/identity.
DIMENSIONS: dict[str, tuple[str, ...]] = {
    "actor": ("owner", "group_admin", "ordinary_member", "stranger",
              "removed_member", "another_tenant_admin", "automated_peer"),
    "surface": ("primary_surface", "secondary_surface", "dm_vs_group",
                "new_surface_first_use", "surface_offline"),
    "state": ("fresh_install", "stale_cache", "half_migrated",
              "empty_state", "huge_state", "corrupted_state"),
    "timing": ("during_restart", "during_deploy", "at_expiry_boundary",
               "under_burst", "clock_skewed", "long_delayed"),
    "identity": ("renamed_account", "duplicate_name", "shared_account",
                 "revoked_role", "new_principal"),
    "privacy": ("quoted_out_of_scope", "summarised_out_of_scope",
                "screenshot_forwarded", "metadata_leaks"),
    "duplication": ("retry_replay", "two_instances", "queue_redelivery",
                    "user_double_tap"),
    "partial_failure": ("first_leg_fails", "last_leg_fails",
                        "middle_leg_fails", "ack_lost_after_effect"),
    "ordering": ("reversed", "interleaved_with_other_tenant",
                 "edit_before_create"),
    "resource": ("quota_exhausted", "disk_full", "memory_pressure",
                 "slow_dependency"),
    "trust": ("hostile_input", "injected_instruction",
              "social_engineering", "compromised_peer"),
    "tenant": ("new_tenant_onboarding", "tenant_config_missing",
               "tenant_left", "cross_tenant_collision"),
}

#: Counterfactual flips: negate an assumption the happy path rests on.
COUNTERFACTUALS: tuple[str, ...] = (
    "precondition_false_at_effect_time",
    "ack_lies_effect_absent",
    "effect_happens_but_ack_lost",
    "audience_empty_or_wrong",
    "dependency_alive_but_wedged",
    "artifact_absent_on_first_run",
    "authority_revoked_mid_action",
    "another_actor_does_it_first",
    "success_on_wrong_tenant",
    "rollback_itself_fails",
)


@dataclass
class Scenario:
    mechanism: str
    dimension: str
    value: str
    story: str
    breaks: tuple[str, ...]
    likelihood: float
    impact: float
    mitigation: str
    probe: str
    adversarial: bool = False
    counterfactual: str = ""
    composed_with: str = ""      # second mechanism, for compositions

    @property
    def risk(self) -> float:
        return self.likelihood * self.impact

    @property
    def signature(self) -> str:
        raw = "|".join([self.mechanism, self.dimension, self.value,
                        self.counterfactual, self.composed_with])
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    @property
    def unlikely(self) -> bool:
        return self.likelihood < 0.05 and self.impact >= 0.6

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "dimension": self.dimension,
                "value": self.value, "story": self.story,
                "breaks": list(self.breaks),
                "likelihood": round(self.likelihood, 4),
                "impact": round(self.impact, 3),
                "risk": round(self.risk, 4),
                "mitigation": self.mitigation, "probe": self.probe,
                "adversarial": self.adversarial,
                "counterfactual": self.counterfactual,
                "composed_with": self.composed_with,
                "unlikely": self.unlikely, "signature": self.signature}


def _applicable(action: ActionSpec,
                priors: dict[str, float]) -> list[Mechanism]:
    out = []
    for mech in MECHANISMS:
        if not mech.needs or mech.needs & action.traits:
            out.append(mech)
    # Learned priors can pull a mechanism in even when traits are thin:
    # experience outranks trait inference.
    for name, boost in priors.items():
        mech = MECHANISM_BY_NAME.get(name)
        if mech is not None and mech not in out and boost > 0.15:
            out.append(mech)
    return out


def enumerate_scenarios(
    action: ActionSpec,
    world: WorldModel | None = None,
    *,
    budget: int = 240,
    seed: int = 17,
    priors: dict[str, float] | None = None,
    include_compositions: bool = True,
) -> Iterator[Scenario]:
    """Yield scenarios risk-ranked, with the unlikely tail preserved.

    Generation is the full product mechanism × dimension-value (plus
    counterfactual and pairwise-composition layers); selection keeps
    the top-risk slice, a seeded sample of the middle, and every
    high-impact unlikely composition that fits the tail quota — so
    raising the budget deepens coverage monotonically and the same
    seed always rehearses the same futures."""
    priors = priors or {}
    rng = random.Random(f"{seed}:{action.fingerprint}")
    mechs = _applicable(action, priors)
    inv_sev = (world.invariants if world else {})
    candidates: list[Scenario] = []

    def impact_of(mech: Mechanism) -> float:
        sev = max((inv_sev[b].severity for b in mech.breaks
                   if b in inv_sev), default=0.6)
        return min(1.0, 0.55 * mech.impact + 0.45 * sev)

    def likelihood_of(mech: Mechanism, dim: str, value: str) -> float:
        like = mech.base_likelihood + priors.get(mech.name, 0.0)
        # Context fit: a mechanism whose enabling traits are actually
        # present outranks a merely-possible one; trait-free generic
        # mechanisms yield to specific ones.
        fit = 1.0 + 0.45 * len(mech.needs & action.traits)
        if not mech.needs:
            fit = 0.75
        for trait in action.traits:
            fit *= TRAIT_AFFINITY.get(trait, {}).get(mech.name, 1.0)
        like *= fit
        # Contextual amplifiers: structure makes some futures likelier.
        if dim == "duplication" and "fan_out" in action.traits:
            like *= 1.5
        if dim == "tenant" and "multi_tenant" in action.traits:
            like *= 1.6
        if dim == "actor" and value in ("stranger", "removed_member"):
            like *= 1.2 if "group_context" in action.traits else 0.6
        if dim == "timing" and action.long_running:
            like *= 1.3
        # Dimension spread: a specific value is one of several ways.
        like *= 1.6 / len(DIMENSIONS[dim])
        # Soft saturation: strong evidence compresses toward 0.95
        # without flattening the ranking between strong candidates.
        return max(0.001, 0.95 * like / (like + 0.30))

    for mech in mechs:
        for dim, values in DIMENSIONS.items():
            for value in values:
                candidates.append(Scenario(
                    mechanism=mech.name, dimension=dim, value=value,
                    story=(f"{action.description}: {mech.story} "
                           f"[{dim}={value}]"),
                    breaks=mech.breaks,
                    likelihood=likelihood_of(mech, dim, value),
                    impact=impact_of(mech),
                    mitigation=mech.mitigation, probe=mech.probe,
                    adversarial=mech.adversarial))
    # Counterfactual layer: flip one happy-path assumption per mechanism.
    for mech in mechs:
        for flip in COUNTERFACTUALS:
            candidates.append(Scenario(
                mechanism=mech.name, dimension="counterfactual",
                value=flip,
                story=(f"{action.description}: {mech.story} "
                       f"[counterfactual: {flip}]"),
                breaks=mech.breaks,
                likelihood=max(0.002, (mech.base_likelihood
                                       + priors.get(mech.name, 0.0)) * 0.35),
                impact=impact_of(mech),
                mitigation=mech.mitigation, probe=mech.probe,
                adversarial=mech.adversarial, counterfactual=flip))
    # Composition layer: pairs of mechanisms compounding (the failures
    # that actually hurt are usually two ordinary ones at once).
    if include_compositions:
        for a, b in itertools.combinations(mechs, 2):
            like = (a.base_likelihood + priors.get(a.name, 0.0)) * \
                   (b.base_likelihood + priors.get(b.name, 0.0)) * 1.8
            candidates.append(Scenario(
                mechanism=a.name, dimension="composition", value=b.name,
                story=(f"{action.description}: {a.story}; compounded by "
                       f"{b.story}"),
                breaks=tuple(sorted(set(a.breaks) | set(b.breaks))),
                likelihood=max(0.001, min(0.9, like)),
                impact=min(1.0, max(impact_of(a), impact_of(b)) + 0.1),
                mitigation=f"{a.mitigation}; AND {b.mitigation}",
                probe=f"{a.probe}; AND {b.probe}",
                adversarial=a.adversarial or b.adversarial,
                composed_with=b.name))

    candidates.sort(key=lambda s: -s.risk)
    if len(candidates) <= budget:
        occurrence = {}
        ranked = []
        for s in candidates:
            n = occurrence.get(s.mechanism, 0)
            occurrence[s.mechanism] = n + 1
            ranked.append((n, -s.risk, s))
        ranked.sort(key=lambda t: (t[0], t[1]))
        yield from (s for _, _, s in ranked)
        return
    head_n = max(1, int(budget * 0.6))
    tail_n = max(1, int(budget * 0.25))
    mid_n = max(0, budget - head_n - tail_n)
    # Diversity cap: foresight buried under 40 variants of one
    # mechanism is not foresight.  Head keeps ≤4 scenarios per
    # mechanism, then fills by risk.
    head, per_mech = [], {}
    for s in candidates:
        if len(head) >= head_n:
            break
        if per_mech.get(s.mechanism, 0) >= 4:
            continue
        head.append(s)
        per_mech[s.mechanism] = per_mech.get(s.mechanism, 0) + 1
    if len(head) < head_n:
        chosen0 = {s.signature for s in head}
        head += [s for s in candidates
                 if s.signature not in chosen0][:head_n - len(head)]
    chosen = {s.signature for s in head}
    # Unlikely tail: highest-impact low-likelihood futures, kept on
    # purpose — averaging them away is how they surprise you.
    tail_pool = [s for s in candidates
                 if s.signature not in chosen and s.unlikely]
    tail_pool.sort(key=lambda s: -s.impact)
    tail = tail_pool[:tail_n]
    chosen |= {s.signature for s in tail}
    mid_pool = [s for s in candidates if s.signature not in chosen]
    # Coverage guarantee: the best scenario for every dimension value
    # (stranger actor, fresh install, ack-lost, ...) is rehearsed even
    # when its risk is mid-pack — blind spots are values never tried.
    coverage_picks, seen_values = [], {(s.dimension, s.value)
                                       for s in head + tail}
    for s in mid_pool:  # already risk-sorted
        key = (s.dimension, s.value)
        if key not in seen_values and len(coverage_picks) < mid_n:
            coverage_picks.append(s)
            seen_values.add(key)
    chosen |= {s.signature for s in coverage_picks}
    rest = [s for s in mid_pool if s.signature not in chosen]
    rng.shuffle(rest)
    mid = coverage_picks + rest[:max(0, mid_n - len(coverage_picks))]
    selected = head + tail + mid
    selected.sort(key=lambda s: -s.risk)
    # Mechanism-diverse ordering: first occurrence of each mechanism
    # (by risk) before second occurrences, etc.  Top-10 risks are
    # then ten distinct futures, not ten variants of one.
    occurrence: dict[str, int] = {}
    ranked = []
    for s in selected:
        n = occurrence.get(s.mechanism, 0)
        occurrence[s.mechanism] = n + 1
        ranked.append((n, -s.risk, s))
    ranked.sort(key=lambda t: (t[0], t[1]))
    yield from (s for _, _, s in ranked)


def counterfactuals(action: ActionSpec,
                    world: WorldModel | None = None,
                    *, budget: int = 60) -> list[Scenario]:
    """Only the assumption-flipping scenarios for ``action``."""
    return [s for s in enumerate_scenarios(action, world, budget=4000)
            if s.counterfactual][:budget]


def adversarial_variants(action: ActionSpec,
                         world: WorldModel | None = None,
                         *, budget: int = 60) -> list[Scenario]:
    """Scenarios a hostile or clever actor could *cause*, including
    trust-dimension re-aims of ordinary mechanisms."""
    out = [s for s in enumerate_scenarios(action, world, budget=4000)
           if s.adversarial or s.dimension == "trust"]
    return out[:budget]
