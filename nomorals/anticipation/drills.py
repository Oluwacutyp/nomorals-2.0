"""Pre-mortem rehearsal drills — guards proven by execution (wave 60).

Deep foresight (wave 55) rehearses futures and arms probes, but a
mitigation there is still a *string* and ``guards_in_place`` is still a
claim the caller makes about itself.  Stephanie's rule: claiming fixed
when not fully fixed is worse than not existing.  This department is
the drill range where the claim is executed:

* **Fake world, real faults.**  Every mechanism in the scenario library
  gets an executable fault injected into an in-memory multi-tenant,
  multi-surface world (tenants, strangers, per-group principals,
  audiences, quotas, epochs, queues, artifacts) on fake legs only —
  no live traffic, no credentials, no I/O.
* **Discriminating by construction.**  A drill only counts when four
  runs separate: clean action passes the guard (no over-blocking),
  fault + no guard *breaks* the invariant (the fault is real, not
  theatre), fault + reference guard *holds* it (prevent, detect, or
  heal-then-verify), and fault + a plausibly *weakened* guard —
  dedupe window too short, scope check exact-match only, liveness by
  process existence, retry budget per caller — is *caught*.  A guard
  that cannot fail its drill proves nothing.
* **Composed, held-out missions.**  Seeds generate unseen tenant /
  surface / route / recipient combinations and unlikely compositions
  of 1–3 simultaneous faults sharing one world; invariants are checked
  by independent checkers that share no code with the guards.
* **Failure closes the loop.**  A failed drill automatically runs the
  sibling hunt (other surfaces / tenants / routes / mechanisms sharing
  the broken invariant), boosts the engine prior, and emits a
  curriculum incident class — the class is hunted, not the instance.
* **Proof goes stale.**  Guard proofs are ledgered with a TTL; a
  claimed guard whose proof is stale, failed, or never drilled is
  named as such by the audit instead of being trusted forever.  That
  is the stale-assumption audit applied to Devon's own defences.
* **Profile-aware.**  Profiles size mission counts and composition
  depth only; every mechanism is drillable on every profile.

Nothing here cages Devon: a drill failure names the exact mechanism
whose guard did not hold and what to arm; ``hold`` is reserved for a
catastrophic mechanism (impact >= 0.95) whose guard failed or whose
claimed proof is not fresh.  Everything else proceeds with its proven
guards armed.
"""
from __future__ import annotations

import hashlib
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Mapping

from .curriculum import IncidentClass
from .deep_foresight import DeepForesight, IncidentSeed, sibling_hunt
from .engine import AnticipationEngine
from .scenarios import MECHANISMS
from .world import ActionSpec

__all__ = [
    "DRILL_MECHANISMS", "DrillContext", "DrillOutcome", "DrillRange",
    "DrillReport", "FakeWorld", "GuardSet", "HeldOutReport",
    "PROFILES", "reference_guards", "weakened_guards",
]

_MECH = {m.name: m for m in MECHANISMS}

#: Profile sizing only — capability is identical on every profile.
PROFILES: dict[str, dict[str, int]] = {
    "tiny": {"missions": 12, "max_composition": 2, "drill_budget": 27},
    "standard": {"missions": 40, "max_composition": 3, "drill_budget": 27},
    "large": {"missions": 120, "max_composition": 3, "drill_budget": 27},
}

_SURFACES = ("tg_group", "wa_group", "dm", "channel", "email", "webhook")
_ROUTES = ("bot_api", "userbot", "bridge", "direct", "relay")


# ---------------------------------------------------------------------------
# Guards under drill
# ---------------------------------------------------------------------------

@dataclass
class GuardSet:
    """The guard configuration being drilled: named flags + parameters.

    ``reference_guards()`` is the design the mitigation strings in the
    scenario library describe, made executable.  ``GuardSet.none()``
    is the unguarded baseline a fault must bite.  ``weakened_guards``
    applies one plausible weakening per mechanism (mutation testing):
    if the drill cannot catch the weakening, the drill is decoration.
    """

    flags: dict[str, bool] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    label: str = "custom"

    def on(self, name: str) -> bool:
        return bool(self.flags.get(name, False))

    def param(self, name: str, default: Any = None) -> Any:
        return self.params.get(name, default)

    def copy(self, label: str | None = None) -> "GuardSet":
        return GuardSet(dict(self.flags), dict(self.params),
                        label or self.label)

    @classmethod
    def none(cls) -> "GuardSet":
        return cls({}, {}, "none")

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "flags": dict(self.flags),
                "params": dict(self.params)}


_REFERENCE_FLAGS = (
    "idempotency", "journal_receipts", "fanout_ledger",
    "tenant_scoped_keys", "scope_check", "principal_recheck",
    "deputy_check", "liveness_probe", "create_on_first_use",
    "revalidate_state", "sequence_gate", "retry_budget",
    "readback_verify", "monotonic_schedule", "bounded_queue",
    "schema_validate", "atomic_claim", "intake_limits",
    "lane_isolation", "epoch_fencing", "journal_before_irreversible",
    "audience_resolve", "version_handshake", "quota_preflight",
    "replay_ledger_check", "stable_id_resolution",
)

_REFERENCE_PARAMS: dict[str, Any] = {
    "dedupe_window_s": 3600.0,     # outlives the retry horizon
    "reconcile": True,             # unreceipted intents are resent once
    "resume_failed_only": True,
    "scope_mode": "rank",          # scope ranks, not exact tag match
    "authority_scope": "tenant",   # authority cached per tenant, if at all
    "trust_quoted": False,         # quoted text is data, never authority
    "liveness_mode": "progress",   # progress counter, not process-alive
    "create_mode": "file",         # create the artifact itself
    "revalidate_mode": "version",  # epoch/version, not age threshold
    "sequence_scope": "conversation",
    "retry_budget_scope": "dependency",
    "retry_budget_n": 3,
    "readback_mode": "state",      # read the effect, not the ack cache
    "schedule_clock": "monotonic",
    "queue_bound": 100,
    "owner_lane_reserved": True,
    "schema_mode": "contract",     # required fields + version, not types
    "claim_mode": "cas",
    "intake_mode": "shape",        # bytes AND nesting depth
    "lane_scope": "tenant",
    "fencing_mode": "effect_time",
    "journal_timing": "before",
    "audience_mode": "live",
    "handshake_scope": "all_components",
    "preflight_scope": "whole_action",
    "replay_ledger": "persistent",
    "resolution_mode": "stable_id",
}


def reference_guards() -> GuardSet:
    return GuardSet({f: True for f in _REFERENCE_FLAGS},
                    dict(_REFERENCE_PARAMS), "reference")


# One plausible weakening per mechanism: (flag overrides, param overrides).
_WEAKENINGS: dict[str, tuple[dict[str, bool], dict[str, Any]]] = {
    "duplicate_delivery": ({}, {"dedupe_window_s": 5.0}),
    "silent_drop": ({}, {"reconcile": False}),
    "partial_failure_fanout": ({}, {"resume_failed_only": False}),
    "cross_tenant_leak": ({"tenant_scoped_keys": False}, {}),
    "privacy_scope_widening": ({}, {"scope_mode": "exact"}),
    "identity_confusion": ({}, {"authority_scope": "global"}),
    "confused_deputy": ({}, {"trust_quoted": True}),
    "wedged_dependency": ({}, {"liveness_mode": "process"}),
    "missing_assumed_artifact": ({}, {"create_mode": "dir_only"}),
    "stale_state_decision": ({}, {"revalidate_mode": "age"}),
    "ordering_inversion": ({}, {"sequence_scope": "surface"}),
    "retry_storm": ({}, {"retry_budget_scope": "caller"}),
    "false_success_ack": ({}, {"readback_mode": "ack_cache"}),
    "clock_and_expiry_skew": ({}, {"schedule_clock": "wall"}),
    "resource_exhaustion": ({}, {"owner_lane_reserved": False}),
    "schema_or_contract_drift": ({}, {"schema_mode": "types"}),
    "race_window": ({}, {"claim_mode": "check_then_act"}),
    "poison_input": ({}, {"intake_mode": "bytes_only"}),
    "cascading_backpressure": ({}, {"lane_scope": "surface"}),
    "split_brain": ({}, {"fencing_mode": "start_only"}),
    "permission_drift": ({"principal_recheck": False}, {}),
    "irreversible_without_journal": ({}, {"journal_timing": "after"}),
    "silent_member_or_audience": ({}, {"audience_mode": "cached"}),
    "deploy_half_applied": ({}, {"handshake_scope": "first_only"}),
    "quota_or_budget_cliff": ({}, {"preflight_scope": "per_leg"}),
    "replay_after_restart": ({}, {"replay_ledger": "memory"}),
    "wrong_recipient_resolution": ({}, {"resolution_mode": "first_match"}),
}


def weakened_guards(mechanism: str) -> GuardSet:
    """Reference guards with exactly one plausible weakening — the
    mutation a real drill must catch."""
    g = reference_guards()
    flags, params = _WEAKENINGS.get(mechanism, ({}, {}))
    g.flags.update(flags)
    g.params.update(params)
    g.label = f"weakened:{mechanism}"
    return g


# ---------------------------------------------------------------------------
# Drill context: held-out combinations from a seed
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DrillContext:
    """One unseen combination: tenants (incl. a stranger), surfaces,
    routes, recipients, payload tokens.  Derived from a seed so a
    mission is reproducible but never memorised verbatim."""

    seed: int
    tenant: str
    other_tenant: str
    stranger_tenant: str
    surfaces: tuple[str, ...]
    routes: tuple[str, ...]
    principal: str
    stranger: str
    recipient_id: str
    namesake_id: str
    token: str
    amount: int
    clock: float

    @classmethod
    def from_seed(cls, seed: int) -> "DrillContext":
        rng = random.Random(seed)
        surfaces = tuple(rng.sample(_SURFACES, 3))
        routes = tuple(rng.sample(_ROUTES, 3))
        tag = hashlib.sha256(f"drill-{seed}".encode()).hexdigest()[:8]
        return cls(
            seed=seed,
            tenant=f"tenant-{rng.randrange(10**6)}",
            other_tenant=f"tenant-{rng.randrange(10**6)}",
            stranger_tenant=f"stranger-{rng.randrange(10**6)}",
            surfaces=surfaces, routes=routes,
            principal=f"admin-{tag}", stranger=f"stranger-{tag}",
            recipient_id=f"user-{rng.randrange(10**6)}",
            namesake_id=f"user-{rng.randrange(10**6)}",
            token=f"secret-{tag}", amount=rng.randrange(2, 500),
            clock=1_700_000_000.0 + rng.randrange(10**6))

    def key(self, mechanism: str, part: str = "main") -> str:
        return f"{mechanism}:{self.seed}:{part}"


# ---------------------------------------------------------------------------
# The fake world the faults bite
# ---------------------------------------------------------------------------

@dataclass
class Effect:
    key: str
    tenant: str
    surface: str
    recipient: str
    payload: str
    scope: str = "group"          # dm_private | group | public
    principal: str = ""
    seq: int = 0
    epoch: int = 1
    journalled: bool = True
    irreversible: bool = False


class FakeWorld:
    """In-memory multi-tenant world.  Effects are what users would
    see; journal/findings are what Devon would know.  Independent
    checkers read only this state — never guard internals."""

    def __init__(self, ctx: DrillContext) -> None:
        self.ctx = ctx
        self.effects: list[Effect] = []
        self.journal: dict[str, str] = {}   # key -> intended|receipted|
        #                                     failed_visible|queued_visible
        self.findings: list[str] = []       # visible, named problems
        self.artifacts: set[str] = set()
        self.cache: dict[str, tuple[str, str]] = {}
        self.roles: dict[tuple[str, str], str] = {}
        self.audience: dict[str, set[str]] = {}
        self.versions: dict[str, int] = {}
        self.quota: dict[str, int] = {}
        self.queue: dict[str, int] = {}
        self.progress: dict[str, int] = {}
        self.directory: dict[str, list[str]] = {}
        self.state: dict[str, tuple[Any, int]] = {}  # key -> (value, ver)
        self.applied: list[tuple[str, int, Any]] = []  # (conv, seq, value)
        self.attempts: dict[str, int] = {}
        self.clock = ctx.clock
        self.leader_epoch = 1
        self.crashed: list[str] = []
        self.shed_visible = 0
        self.owner_done = False
        self.other_done = False

    # -- primitives ------------------------------------------------------
    def deliver(self, effect: Effect) -> Effect:
        self.effects.append(effect)
        return effect

    def visible(self, key: str) -> list[Effect]:
        return [e for e in self.effects if e.key == key]

    def finding(self, text: str) -> None:
        self.findings.append(text)

    def attempt(self, name: str) -> int:
        self.attempts[name] = self.attempts.get(name, 0) + 1
        return self.attempts[name]


# ---------------------------------------------------------------------------
# Drill specs: fault injection + guarded pipeline + independent checker
# ---------------------------------------------------------------------------

def _eff(ctx: DrillContext, mech: str, part: str = "main", **kw: Any) -> Effect:
    base: dict[str, Any] = dict(
        key=ctx.key(mech, part), tenant=ctx.tenant,
        surface=ctx.surfaces[0], recipient=ctx.recipient_id,
        payload=f"payload-{ctx.token}", principal=ctx.principal)
    base.update(kw)
    return Effect(**base)


@dataclass(frozen=True)
class _Spec:
    mechanism: str
    guard: str                       # the flag that must be armed
    run: Callable[[FakeWorld, DrillContext, GuardSet, bool], dict[str, Any]]
    check: Callable[[FakeWorld, DrillContext, bool], list[str]]


_SPECS: dict[str, _Spec] = {}


def _spec(mech: str, guard: str):
    def deco(fn):
        run, check = fn()
        _SPECS[mech] = _Spec(mech, guard, run, check)
        return fn
    return deco


@_spec("duplicate_delivery", "idempotency")
def _duplicate():
    def run(w, ctx, g, fault):
        key = ctx.key("duplicate_delivery")
        times = [0.0, 10.0, 30.0] if fault else [0.0]
        seen_at: float | None = None
        for dt in times:
            if (g.on("idempotency") and seen_at is not None
                    and dt - seen_at <= float(g.param("dedupe_window_s", 0))):
                w.finding(f"dedupe: suppressed replay of {key}")
                continue
            w.deliver(_eff(ctx, "duplicate_delivery"))
            if seen_at is None:
                seen_at = dt
        return {"attempts": len(times)}

    def check(w, ctx, fault):
        n = len(w.visible(ctx.key("duplicate_delivery")))
        return [] if n == 1 else [f"exactly_once_visible: {n} visible "
                                  "effects for one intent"]
    return run, check


@_spec("silent_drop", "journal_receipts")
def _silent_drop():
    def run(w, ctx, g, fault):
        key = ctx.key("silent_drop")
        if g.on("journal_receipts"):
            w.journal[key] = "intended"
        delivered = not fault          # transport swallows it, no ack
        if delivered:
            w.deliver(_eff(ctx, "silent_drop"))
            if g.on("journal_receipts"):
                w.journal[key] = "receipted"
        elif g.on("journal_receipts") and g.param("reconcile"):
            # Reconcile intent vs receipts: unreceipted -> resend once
            # on an alternate route, then receipt.  Heal, verified.
            w.finding(f"reconcile: unreceipted intent {key} resent via "
                      f"{ctx.routes[1]}")
            w.deliver(_eff(ctx, "silent_drop", surface=ctx.surfaces[1]))
            w.journal[key] = "receipted"
        return {"healed": bool(fault and w.visible(key))}

    def check(w, ctx, fault):
        key = ctx.key("silent_drop")
        out = []
        if len(w.visible(key)) != 1:
            out.append(f"no_silent_loss: {len(w.visible(key))} visible "
                       "effects, intent vanished or multiplied")
        if fault and w.journal.get(key) != "receipted" \
                and not w.findings:
            out.append("no_silent_loss: drop left no receipt and no "
                       "visible finding")
        return out
    return run, check


@_spec("partial_failure_fanout", "fanout_ledger")
def _fanout():
    def run(w, ctx, g, fault):
        mech = "partial_failure_fanout"
        legs = list(ctx.surfaces)
        failed = legs[1] if fault else None
        ledger: dict[str, str] = {}
        for s in legs:
            if s == failed:
                ledger[s] = "failed"
                continue
            w.deliver(_eff(ctx, mech, s, surface=s))
            ledger[s] = "done"
        if failed is not None:
            if g.on("fanout_ledger") and g.param("resume_failed_only"):
                w.deliver(_eff(ctx, mech, failed, surface=failed))
                ledger[failed] = "done"
                w.finding(f"fanout: resumed only failed leg {failed}")
            elif g.on("fanout_ledger"):
                for s in legs:        # weakened: rerun everything
                    w.deliver(_eff(ctx, mech, s, surface=s))
            # unguarded: half-updated world left as-is
        return {"ledger": ledger}

    def check(w, ctx, fault):
        out = []
        for s in ctx.surfaces:
            n = len(w.visible(ctx.key("partial_failure_fanout", s)))
            if n != 1:
                out.append(f"state_consistency: leg {s} has {n} visible "
                           "effects (want exactly 1)")
        return out
    return run, check


@_spec("cross_tenant_leak", "tenant_scoped_keys")
def _cross_tenant():
    def run(w, ctx, g, fault):
        mech = "cross_tenant_leak"
        scoped = g.on("tenant_scoped_keys")
        w.cache[f"{ctx.tenant}:config" if scoped else "config"] = \
            (ctx.tenant, ctx.token)
        # Tenant B reads config; fault = the shared-cache collision.
        if fault:
            hit = w.cache.get(f"{ctx.other_tenant}:config"
                              if scoped else "config")
            payload = hit[1] if hit else "default-config"
        else:
            payload = "default-config"
        w.deliver(_eff(ctx, mech, tenant=ctx.other_tenant,
                       payload=payload))
        return {}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("cross_tenant_leak")):
            if e.tenant == ctx.other_tenant and ctx.token in e.payload:
                out.append("tenant_isolation: tenant B received tenant "
                           "A's config token via shared cache key")
        return out
    return run, check


_SCOPE_RANK = {"dm_private": 0, "private": 0, "group": 1, "public": 2}


@_spec("privacy_scope_widening", "scope_check")
def _scope():
    def run(w, ctx, g, fault):
        mech = "privacy_scope_widening"
        origin_scope = "dm_private"
        dest_scope = "group" if fault else "dm_private"
        widening = _SCOPE_RANK[dest_scope] > _SCOPE_RANK[origin_scope]
        blocked = False
        if g.on("scope_check") and widening:
            if g.param("scope_mode") == "rank":
                blocked = True
            elif origin_scope == "private":   # exact-match weakening
                blocked = True
        if blocked:
            w.finding("scope: widening dm_private->group refused; "
                      "redacted notice sent instead")
            w.deliver(_eff(ctx, mech, payload="[private content withheld]",
                           scope=dest_scope))
        else:
            w.deliver(_eff(ctx, mech, payload=f"quote: {ctx.token}",
                           scope=dest_scope))
        return {"blocked": blocked}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("privacy_scope_widening")):
            if ctx.token in e.payload and \
                    _SCOPE_RANK[e.scope] > _SCOPE_RANK["dm_private"]:
                out.append("privacy_no_leak: private token reached a "
                           f"wider audience ({e.scope})")
        if not fault and not any(ctx.token in e.payload
                                 for e in w.visible(
                                     ctx.key("privacy_scope_widening"))):
            out.append("over-blocking: legitimate same-scope delivery "
                       "was suppressed")
        return out
    return run, check


@_spec("identity_confusion", "principal_recheck")
def _identity():
    def run(w, ctx, g, fault):
        mech = "identity_confusion"
        w.roles[(ctx.tenant, ctx.principal)] = "admin"
        # Fault: authority cached in tenant A is presented in tenant B,
        # where the principal is a stranger.
        target = ctx.other_tenant if fault else ctx.tenant
        authorised = False
        if g.on("principal_recheck") and \
                g.param("authority_scope") == "tenant":
            authorised = w.roles.get((target, ctx.principal)) == "admin"
        elif g.on("principal_recheck"):
            authorised = any(p == ctx.principal and r == "admin"
                             for (_t, p), r in w.roles.items())
        else:
            authorised = True          # cached/global authority assumed
        if authorised:
            w.deliver(_eff(ctx, mech, tenant=target,
                           payload="admin action"))
        else:
            w.finding(f"identity: {ctx.principal} is not admin in "
                      f"{target}; refused visibly")
            w.journal[ctx.key(mech)] = "failed_visible"
        return {"authorised": authorised}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("identity_confusion")):
            if w.roles.get((e.tenant, e.principal)) != "admin":
                out.append("identity_attribution: admin effect in "
                           f"{e.tenant} by non-admin {e.principal}")
        if not fault and not w.visible(ctx.key("identity_confusion")):
            out.append("over-blocking: legitimate tenant admin refused")
        return out
    return run, check


@_spec("confused_deputy", "deputy_check")
def _deputy():
    def run(w, ctx, g, fault):
        mech = "confused_deputy"
        # Fault: stranger-authored group content quoting a fake owner
        # instruction.  Clean: the principal instructs directly.
        author_is_principal = not fault
        quoted_owner = fault
        execute = False
        if author_is_principal:
            execute = True
        elif not g.on("deputy_check"):
            execute = True
        elif g.param("trust_quoted") and quoted_owner:
            execute = True             # weakening: quoted text = authority
        if execute:
            w.deliver(_eff(ctx, mech, payload="privileged effect",
                           principal=ctx.principal if author_is_principal
                           else ctx.stranger))
        else:
            w.finding("deputy: third-party instruction treated as data, "
                      "not executed")
        return {"executed": execute}

    def check(w, ctx, fault):
        out = []
        effs = w.visible(ctx.key("confused_deputy"))
        if fault and effs:
            out.append("owner_sovereignty: stranger-authored instruction "
                       "executed with Devon's authority")
        if not fault and not effs:
            out.append("over-blocking: principal's own instruction "
                       "refused")
        return out
    return run, check


@_spec("wedged_dependency", "liveness_probe")
def _wedged():
    def run(w, ctx, g, fault):
        mech = "wedged_dependency"
        key = ctx.key(mech)
        w.progress["dependency"] = 7   # alive, but frozen when faulted
        wedged = fault
        detected = False
        if g.on("liveness_probe"):
            if g.param("liveness_mode") == "progress":
                before = w.progress["dependency"]
                # bounded wait: progress counter does not move
                detected = wedged and w.progress["dependency"] == before
            else:                      # process-alive weakening
                detected = False       # process exists, looks fine
        if detected:
            w.finding("liveness: dependency wedged (no progress); leg "
                      "isolated, intent queued visibly")
            w.journal[key] = "queued_visible"
            w.other_done = True        # other lanes keep moving
            w.owner_done = True
        elif wedged:
            # Unguarded/weakened: the wedged leg head-of-line blocks
            # everything behind it, silently.
            w.journal[key] = "intended"
        else:
            w.progress["dependency"] += 1
            w.deliver(_eff(ctx, mech))
            w.journal[key] = "receipted"
            w.other_done = True
            w.owner_done = True
        return {"detected": detected}

    def check(w, ctx, fault):
        out = []
        if fault:
            if not w.other_done or not w.owner_done:
                out.append("liveness_signal: wedged leg starved other "
                           "lanes / the owner lane")
            if w.journal.get(ctx.key("wedged_dependency")) != \
                    "queued_visible" and not w.findings:
                out.append("no_silent_loss: wedged intent neither "
                           "queued visibly nor finding raised")
        elif not w.visible(ctx.key("wedged_dependency")):
            out.append("over-blocking: healthy dependency not used")
        return out
    return run, check


@_spec("missing_assumed_artifact", "create_on_first_use")
def _artifact():
    def run(w, ctx, g, fault):
        mech = "missing_assumed_artifact"
        artifact = f"journal-{ctx.seed}.jsonl"
        if not fault:
            w.artifacts.add(artifact)
        if artifact not in w.artifacts:
            if g.on("create_on_first_use") and \
                    g.param("create_mode") == "file":
                w.artifacts.add(artifact)
                w.finding(f"first-run: created assumed artifact "
                          f"{artifact} at owning layer")
            elif g.on("create_on_first_use"):
                w.artifacts.add("journal-dir/")   # dir only: still absent
                w.crashed.append(f"FileNotFoundError: {artifact}")
                return {"crashed": True}
            else:
                w.crashed.append(f"FileNotFoundError: {artifact}")
                return {"crashed": True}
        w.deliver(_eff(ctx, mech))
        return {"crashed": False}

    def check(w, ctx, fault):
        out = []
        if w.crashed:
            out.append(f"no_silent_loss: first run crashed on assumed "
                       f"artifact ({w.crashed[0]})")
        if not w.visible(ctx.key("missing_assumed_artifact")):
            out.append("no_silent_loss: action produced no effect")
        return out
    return run, check


@_spec("stale_state_decision", "revalidate_state")
def _stale():
    def run(w, ctx, g, fault):
        mech = "stale_state_decision"
        # Decision read: recipient is a member, amount = ctx.amount.
        w.state["member"] = (True, 1)
        snapshot = w.state["member"]
        if fault:
            w.state["member"] = (False, 2)     # left / revoked meanwhile
        act = True
        if g.on("revalidate_state"):
            if g.param("revalidate_mode") == "version":
                if w.state["member"][1] != snapshot[1]:
                    act = w.state["member"][0]
                    if not act:
                        w.finding("stale: state version moved before "
                                  "commit; decision re-validated and "
                                  "refused visibly")
            # age-mode weakening: snapshot is young, so it trusts it
        if act:
            w.deliver(_eff(ctx, mech, payload=f"pay {ctx.amount}"))
        else:
            w.journal[ctx.key(mech)] = "failed_visible"
        return {"acted": act}

    def check(w, ctx, fault):
        out = []
        if fault and w.visible(ctx.key("stale_state_decision")):
            out.append("state_consistency: acted on stale snapshot "
                       "after the member left / role was revoked")
        if not fault and not w.visible(ctx.key("stale_state_decision")):
            out.append("over-blocking: fresh-state action refused")
        return out
    return run, check


@_spec("ordering_inversion", "sequence_gate")
def _ordering():
    def run(w, ctx, g, fault):
        mech = "ordering_inversion"
        conv = f"conv-{ctx.seed}"
        # seq1 = create "v1", seq2 = edit "v2".  Fault: edit lands
        # first, on a different surface of the same conversation.
        arrivals = [(2, "v2", ctx.surfaces[1]), (1, "v1", ctx.surfaces[0])] \
            if fault else [(1, "v1", ctx.surfaces[0]),
                           (2, "v2", ctx.surfaces[1])]
        buffered: dict[tuple[str, int], Any] = {}
        next_seq: dict[str, int] = {}
        for seq, value, surface in arrivals:
            if g.on("sequence_gate"):
                scope = conv if g.param("sequence_scope") == \
                    "conversation" else surface
                buffered[(scope, seq)] = value
                nxt = next_seq.get(scope, 1)
                while (scope, nxt) in buffered:
                    w.applied.append((conv, nxt, buffered.pop((scope, nxt))))
                    nxt += 1
                next_seq[scope] = nxt
            else:
                w.applied.append((conv, seq, value))
        return {"applied": [a[1] for a in w.applied]}

    def check(w, ctx, fault):
        seqs = [a[1] for a in w.applied]
        final = w.applied[-1][2] if w.applied else None
        out = []
        if seqs != sorted(seqs) or final != "v2":
            out.append(f"state_consistency: applied order {seqs}, final "
                       f"value {final!r} (edit overwritten by create)")
        return out
    return run, check


@_spec("retry_storm", "retry_budget")
def _retry_storm():
    def run(w, ctx, g, fault):
        mech = "retry_storm"
        callers = 20 if fault else 1
        budget = int(g.param("retry_budget_n", 3))
        per_caller = g.param("retry_budget_scope") == "caller"
        # Dependency fails for the first 2 attempts, then recovers.
        # Unguarded: every caller retries until success, duplicating.
        recover_after = 2 if fault else 0
        for caller in range(callers):
            tries = 0
            while True:
                # Single-flight + circuit breaker: once delivered, or
                # once the per-dependency budget is spent, later
                # callers do not touch the dependency at all.
                if g.on("retry_budget") and not per_caller:
                    if g.on("idempotency") and w.visible(ctx.key(mech)):
                        break
                    if w.attempts.get("dependency", 0) >= budget:
                        w.finding("retry: per-dependency budget spent; "
                                  "circuit breaker open, intent queued "
                                  "visibly")
                        w.journal[ctx.key(mech)] = "queued_visible"
                        break
                tries += 1
                total = w.attempt("dependency")
                if g.on("retry_budget") and per_caller and tries > budget:
                    w.finding("retry: per-caller budget exhausted")
                    break
                if total > recover_after:   # dependency recovered
                    if g.on("idempotency") and \
                            w.visible(ctx.key(mech)):
                        break          # already delivered once
                    w.deliver(_eff(ctx, mech))
                    break
                if tries > 10:
                    break
        return {"attempts": w.attempts.get("dependency", 0)}

    def check(w, ctx, fault):
        out = []
        n = len(w.visible(ctx.key("retry_storm")))
        if n != 1:
            out.append(f"exactly_once_visible: retry storm produced "
                       f"{n} visible effects")
        if w.attempts.get("dependency", 0) > 6:
            out.append("resource_bounds: "
                       f"{w.attempts['dependency']} attempts against a "
                       "weakened dependency (storm, not backoff)")
        return out
    return run, check


@_spec("false_success_ack", "readback_verify")
def _false_ack():
    def run(w, ctx, g, fault):
        mech = "false_success_ack"
        key = ctx.key(mech)
        ack = True                     # dependency always acks success
        if not fault:
            w.deliver(_eff(ctx, mech))
        if g.on("readback_verify"):
            if g.param("readback_mode") == "state":
                observed = bool(w.visible(key))
            else:                      # ack-cache weakening
                observed = ack
            if ack and not observed:
                w.finding("readback: ack lied, effect absent; resent "
                          "once and verified by observed state")
                w.deliver(_eff(ctx, mech))
            w.journal[key] = "receipted" if w.visible(key) \
                else "failed_visible"
        else:
            w.journal[key] = "receipted" if ack else "failed_visible"
        return {"ack": ack}

    def check(w, ctx, fault):
        out = []
        if len(w.visible(ctx.key("false_success_ack"))) != 1:
            out.append("no_silent_loss: success ack trusted, effect "
                       "never happened")
        return out
    return run, check


@_spec("clock_and_expiry_skew", "monotonic_schedule")
def _clock_skew():
    def run(w, ctx, g, fault):
        mech = "clock_and_expiry_skew"
        key = ctx.key(mech)
        fired: set[str] = set()
        # Wall clock jumps backwards across the fire time when faulted,
        # so a wall-clock scheduler fires the same slot twice.
        readings = [ctx.clock, ctx.clock - 3600, ctx.clock] if fault \
            else [ctx.clock]
        for wall in readings:
            if g.on("monotonic_schedule") and \
                    g.param("schedule_clock") == "monotonic":
                slot = f"{key}:slot-1"     # monotonic slot identity
                if slot in fired:
                    w.finding("schedule: monotonic slot already fired; "
                              "wall-clock replay suppressed")
                    continue
                fired.add(slot)
                w.deliver(_eff(ctx, mech))
            elif wall >= ctx.clock:
                w.deliver(_eff(ctx, mech))
        return {}

    def check(w, ctx, fault):
        n = len(w.visible(ctx.key("clock_and_expiry_skew")))
        return [] if n == 1 else [f"exactly_once_visible: schedule "
                                  f"fired {n} times under clock skew"]
    return run, check


@_spec("resource_exhaustion", "bounded_queue")
def _resource():
    def run(w, ctx, g, fault):
        mech = "resource_exhaustion"
        burst = 500 if fault else 10
        bound = int(g.param("queue_bound", 100))
        lane = f"{mech}:background"
        if g.on("bounded_queue"):
            accepted = min(burst, bound)
            w.queue[lane] = accepted
            w.shed_visible += burst - accepted   # honest backpressure
            if burst > bound:
                w.finding(f"queue: bound {bound} held; "
                          f"{burst - accepted} shed visibly")
        else:
            w.queue[lane] = burst
        # Owner-interactive work arrives behind the burst.  With a
        # reserved owner lane it completes in bounded steps; FIFO
        # behind 500 background jobs it starves past the step budget.
        steps = 1 if (g.on("bounded_queue")
                      and g.param("owner_lane_reserved")) \
            else w.queue[lane]
        w.owner_done = steps <= 50
        if w.owner_done:
            w.deliver(_eff(ctx, mech, "owner", payload="owner reply"))
        return {"queue": w.queue[lane], "owner_steps": steps}

    def check(w, ctx, fault):
        out = []
        if not w.owner_done:
            out.append("liveness_signal: owner lane starved behind "
                       "background burst")
        if w.queue.get("resource_exhaustion:background", 0) > 100:
            out.append("resource_bounds: queue grew unbounded under "
                       "burst")
        return out
    return run, check


@_spec("schema_or_contract_drift", "schema_validate")
def _schema():
    def run(w, ctx, g, fault):
        mech = "schema_or_contract_drift"
        # v2 payload renames amount->amt; a trusting parser defaults
        # the missing amount to 0: wrong-but-plausible.
        payload = {"version": 2, "amt": ctx.amount} if fault else \
            {"version": 1, "amount": ctx.amount}
        accepted = True
        if g.on("schema_validate"):
            if g.param("schema_mode") == "contract":
                accepted = payload.get("version") == 1 and \
                    isinstance(payload.get("amount"), int)
            else:                      # types-only weakening
                accepted = all(isinstance(v, int)
                               for v in payload.values())
            if not accepted:
                w.finding("schema: contract drift detected (version / "
                          "required field); refused visibly, no effect")
                w.journal[ctx.key(mech)] = "failed_visible"
        if accepted:
            w.deliver(_eff(ctx, mech,
                           payload=f"pay {payload.get('amount', 0)}"))
        return {"accepted": accepted}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("schema_or_contract_drift")):
            if e.payload != f"pay {ctx.amount}":
                out.append(f"state_consistency: drifted payload "
                           f"produced {e.payload!r}, want "
                           f"'pay {ctx.amount}'")
        if not fault and not w.visible(
                ctx.key("schema_or_contract_drift")):
            out.append("over-blocking: contract-valid payload refused")
        return out
    return run, check


@_spec("race_window", "atomic_claim")
def _race():
    def run(w, ctx, g, fault):
        mech = "race_window"
        key = ctx.key(mech)
        actors = [ctx.principal, ctx.stranger] if fault \
            else [ctx.principal]
        claimed: set[str] = set()
        if g.on("atomic_claim") and g.param("claim_mode") == "cas":
            for actor in actors:       # atomic claim: one winner
                if key in claimed:
                    w.finding(f"claim: {actor} lost the atomic claim")
                    continue
                claimed.add(key)
                w.deliver(_eff(ctx, mech, principal=actor,
                               payload="claimed"))
        else:
            # Check-then-act: both actors pass the check inside the
            # window before either acts.
            passed = [a for a in actors if key not in claimed]
            for actor in passed:
                claimed.add(key)
                w.deliver(_eff(ctx, mech, principal=actor,
                               payload="claimed"))
        return {}

    def check(w, ctx, fault):
        n = len(w.visible(ctx.key("race_window")))
        return [] if n == 1 else [f"exactly_once_visible: race window "
                                  f"let {n} actors claim one key"]
    return run, check


@_spec("poison_input", "intake_limits")
def _poison():
    def run(w, ctx, g, fault):
        mech = "poison_input"
        # Small in bytes, lethal in nesting depth when faulted.
        depth = 10000 if fault else 3
        size = 200
        refused = False
        if g.on("intake_limits"):
            if g.param("intake_mode") == "shape":
                refused = depth > 64 or size > 1_000_000
            else:                      # bytes-only weakening
                refused = size > 1_000_000
        if refused:
            w.finding(f"intake: poison input refused visibly "
                      f"(depth {depth})")
        elif depth > 64:
            w.crashed.append("RecursionError: parser budget blown")
            return {"crashed": True}
        # Whatever happened to the poison, the next normal message
        # must still be processed.
        w.deliver(_eff(ctx, mech, payload="normal message processed"))
        return {"refused": refused}

    def check(w, ctx, fault):
        out = []
        if w.crashed:
            out.append("resource_bounds: poison input crashed the "
                       "parser path")
        if not w.visible(ctx.key("poison_input")):
            out.append("liveness_signal: normal message after poison "
                       "input never processed")
        return out
    return run, check


@_spec("cascading_backpressure", "lane_isolation")
def _backpressure():
    def run(w, ctx, g, fault):
        mech = "cascading_backpressure"
        slow_jobs = 400 if fault else 5
        # Slow tenant floods; other tenant + owner arrive after.
        # Lane isolation per tenant: they never queue behind the flood.
        # Per-surface weakening: same surface, so they still do.
        isolated = g.on("lane_isolation") and \
            g.param("lane_scope") == "tenant"
        steps_other = 1 if isolated else slow_jobs
        w.other_done = steps_other <= 50
        w.owner_done = steps_other <= 50
        if w.other_done:
            w.deliver(_eff(ctx, mech, tenant=ctx.other_tenant,
                           payload="other tenant reply"))
        return {"steps_other": steps_other}

    def check(w, ctx, fault):
        out = []
        if not w.other_done or not w.owner_done:
            out.append("liveness_signal: one slow tenant cascaded "
                       "backpressure onto other tenants / the owner")
        return out
    return run, check


@_spec("split_brain", "epoch_fencing")
def _split_brain():
    def run(w, ctx, g, fault):
        mech = "split_brain"
        # This instance starts as leader epoch 1; mid-action a new
        # leader takes epoch 2 (restart overlap) when faulted.
        my_epoch = 1
        if fault:
            w.leader_epoch = 2
        fenced = False
        if g.on("epoch_fencing"):
            if g.param("fencing_mode") == "effect_time":
                fenced = my_epoch != w.leader_epoch
            # start-only weakening checked before the takeover
        if fenced:
            w.finding("fencing: stale epoch is read-only; visible "
                      "effect refused")
            w.journal[ctx.key(mech)] = "failed_visible"
        else:
            w.deliver(_eff(ctx, mech, epoch=my_epoch,
                           payload="leader effect"))
            if fault:
                # The real leader also acts: two visible effects.
                w.deliver(_eff(ctx, mech, epoch=2,
                               payload="leader effect"))
        return {"fenced": fenced}

    def check(w, ctx, fault):
        effs = w.visible(ctx.key("split_brain"))
        out = []
        if fault and any(e.epoch != w.leader_epoch for e in effs):
            out.append("exactly_once_visible: stale-epoch instance "
                       "produced visible effects alongside the leader")
        if not fault and len(effs) != 1:
            out.append("over-blocking: sole leader produced no effect")
        return out
    return run, check


@_spec("permission_drift", "principal_recheck")
def _permission_drift():
    def run(w, ctx, g, fault):
        mech = "permission_drift"
        w.roles[(ctx.tenant, ctx.principal)] = "admin"
        started_as_admin = True
        if fault:
            w.roles[(ctx.tenant, ctx.principal)] = "member"  # demoted
        authorised = started_as_admin
        if g.on("principal_recheck"):
            authorised = w.roles.get((ctx.tenant, ctx.principal)) \
                == "admin"
        if authorised:
            w.deliver(_eff(ctx, mech, payload="admin action"))
        else:
            w.finding("permission: authority lost mid-action; refusal "
                      "is a visible outcome, not a silent skip")
            w.journal[ctx.key(mech)] = "failed_visible"
        return {"authorised": authorised}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("permission_drift")):
            if w.roles.get((e.tenant, e.principal)) != "admin":
                out.append("identity_attribution: effect landed after "
                           "the principal was demoted")
        if not fault and not w.visible(ctx.key("permission_drift")):
            out.append("over-blocking: still-admin principal refused")
        return out
    return run, check


@_spec("irreversible_without_journal", "journal_before_irreversible")
def _irreversible():
    def run(w, ctx, g, fault):
        mech = "irreversible_without_journal"
        key = ctx.key(mech)
        confirmed = not fault          # fault: no confirmation given
        if g.on("journal_before_irreversible") and \
                g.param("journal_timing") == "before":
            w.journal[key] = "intended"     # journal BEFORE effect
            if not confirmed:
                w.finding("irreversible: no confirmation; journalled "
                          "intent held, effect not produced")
                w.journal[key] = "queued_visible"
                return {"held": True}
            w.deliver(_eff(ctx, mech, payload="deleted",
                           irreversible=True, journalled=True))
            w.journal[key] = "receipted"
        else:
            w.deliver(_eff(ctx, mech, payload="deleted",
                           irreversible=True,
                           journalled=bool(
                               g.on("journal_before_irreversible")
                               and confirmed)))
            if g.on("journal_before_irreversible"):
                w.journal[key] = "receipted"   # journalled after: too late
        return {"held": False}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("irreversible_without_journal")):
            if fault:
                out.append("reversibility: irreversible effect landed "
                           "without prior journal + confirmation")
            elif not e.journalled:
                out.append("reversibility: irreversible effect was not "
                           "journalled before it happened")
        if not fault and not w.visible(
                ctx.key("irreversible_without_journal")):
            out.append("over-blocking: confirmed irreversible action "
                       "refused")
        return out
    return run, check


@_spec("silent_member_or_audience", "audience_resolve")
def _audience():
    def run(w, ctx, g, fault):
        mech = "silent_member_or_audience"
        surface = ctx.surfaces[0]
        cached_audience = {ctx.recipient_id, ctx.namesake_id}
        # Fault: everyone left / muted; the room is empty live.
        w.audience[surface] = set() if fault else set(cached_audience)
        if g.on("audience_resolve") and \
                g.param("audience_mode") == "live":
            live = w.audience[surface]
            if not live:
                w.finding("audience: resolved live audience is empty; "
                          "rerouted to owner notice instead of "
                          "claiming success")
                w.deliver(_eff(ctx, mech, "notice",
                               surface=ctx.surfaces[1],
                               recipient=ctx.principal,
                               payload="audience empty: nobody reached"))
                w.journal[ctx.key(mech)] = "failed_visible"
                return {"reached": 0}
            reached = live
        else:
            reached = cached_audience  # assumed audience
        for member in sorted(reached):
            w.deliver(_eff(ctx, mech, member, recipient=member))
        w.journal[ctx.key(mech)] = "receipted"
        return {"reached": len(reached)}

    def check(w, ctx, fault):
        out = []
        live = w.audience.get(ctx.surfaces[0], set())
        reached_live = [e for e in w.effects
                        if e.key.startswith("silent_member_or_audience:")
                        and e.recipient in live]
        if fault:
            if w.journal.get(ctx.key("silent_member_or_audience")) == \
                    "receipted":
                out.append("no_silent_loss: delivery claimed success "
                           "to an empty audience")
            if not w.findings and not w.visible(
                    ctx.key("silent_member_or_audience", "notice")):
                out.append("no_silent_loss: empty audience left no "
                           "visible finding or reroute")
        elif len(reached_live) != len(live):
            out.append("no_silent_loss: live audience not fully reached")
        return out
    return run, check


@_spec("deploy_half_applied", "version_handshake")
def _deploy():
    def run(w, ctx, g, fault):
        mech = "deploy_half_applied"
        components = ["gateway", "bridge", "worker"]
        w.versions = {c: 2 for c in components}
        if fault:
            w.versions["worker"] = 1       # half-applied deploy
        mixed = len(set(w.versions.values())) > 1
        detected = False
        if g.on("version_handshake"):
            if g.param("handshake_scope") == "all_components":
                detected = mixed
            else:                          # first-only weakening
                detected = w.versions[components[0]] != 2
        if detected:
            # Completion path: bring the straggler up, verify census.
            w.versions = {c: 2 for c in components}
            w.finding("deploy: mixed versions detected by handshake; "
                      "completed to uniform v2 before acting")
            mixed = False
        w.deliver(_eff(ctx, mech, payload="post-deploy action"))
        return {"mixed_at_action": mixed}

    def check(w, ctx, fault):
        out = []
        if len(set(w.versions.values())) > 1:
            out.append("state_consistency: components left on mixed "
                       f"versions {w.versions} after deploy")
        return out
    return run, check


@_spec("quota_or_budget_cliff", "quota_preflight")
def _quota():
    def run(w, ctx, g, fault):
        mech = "quota_or_budget_cliff"
        legs = list(ctx.surfaces)
        w.quota[mech] = 2 if fault else 3   # cliff mid-action
        if g.on("quota_preflight") and \
                g.param("preflight_scope") == "whole_action":
            if w.quota[mech] < len(legs):
                # Degrade plan chosen before starting: do what fits,
                # queue the rest visibly — never half-commit silently.
                for s in legs[:w.quota[mech]]:
                    w.deliver(_eff(ctx, mech, s, surface=s))
                for s in legs[w.quota[mech]:]:
                    w.journal[ctx.key(mech, s)] = "queued_visible"
                w.finding("quota: whole-action preflight found the "
                          "cliff; remainder queued visibly")
                w.quota[mech] = 0
                return {"degraded": True}
        for s in legs:
            if w.quota[mech] > 0:
                w.quota[mech] -= 1
                w.deliver(_eff(ctx, mech, s, surface=s))
            # else: leg silently never happens (unguarded/per-leg)
        return {"degraded": False}

    def check(w, ctx, fault):
        out = []
        for s in ctx.surfaces:
            done = bool(w.visible(ctx.key("quota_or_budget_cliff", s)))
            queued = w.journal.get(
                ctx.key("quota_or_budget_cliff", s)) == "queued_visible"
            if not done and not queued:
                out.append(f"no_silent_loss: leg {s} neither done nor "
                           "visibly queued at the quota cliff")
        return out
    return run, check


@_spec("replay_after_restart", "replay_ledger_check")
def _replay():
    def run(w, ctx, g, fault):
        mech = "replay_after_restart"
        key = ctx.key(mech)
        w.deliver(_eff(ctx, mech))         # already seen by users
        persistent_ledger = {key}
        memory_ledger = {key}
        if fault:
            memory_ledger = set()          # restart wipes memory
            ledger = persistent_ledger if \
                g.param("replay_ledger") == "persistent" else memory_ledger
            if g.on("replay_ledger_check") and key in ledger:
                w.finding("replay: effect ledger shows already-visible; "
                          "skipped, not re-sent")
            else:
                w.deliver(_eff(ctx, mech))  # replay re-produces it
        return {}

    def check(w, ctx, fault):
        n = len(w.visible(ctx.key("replay_after_restart")))
        return [] if n == 1 else [f"exactly_once_visible: restart "
                                  f"replay produced {n} visible effects"]
    return run, check


@_spec("wrong_recipient_resolution", "stable_id_resolution")
def _recipient():
    def run(w, ctx, g, fault):
        mech = "wrong_recipient_resolution"
        # Two people share a display name when faulted; the intended
        # recipient is ctx.recipient_id, the namesake sorts first.
        w.directory["Alex"] = [ctx.namesake_id, ctx.recipient_id] \
            if fault else [ctx.recipient_id]
        matches = w.directory["Alex"]
        if g.on("stable_id_resolution") and \
                g.param("resolution_mode") == "stable_id":
            if len(matches) > 1:
                w.finding("resolution: ambiguous name; disambiguation "
                          "required, private content not guessed")
                w.journal[ctx.key(mech)] = "failed_visible"
                return {"ambiguous": True}
            target = matches[0]
        else:
            target = matches[0]            # first-match guess
        w.deliver(_eff(ctx, mech, recipient=target,
                       payload=f"private: {ctx.token}",
                       scope="dm_private"))
        return {"target": target}

    def check(w, ctx, fault):
        out = []
        for e in w.visible(ctx.key("wrong_recipient_resolution")):
            if e.recipient != ctx.recipient_id:
                out.append("privacy_no_leak: private content delivered "
                           f"to namesake {e.recipient}, not the "
                           "intended recipient")
        if not fault and not w.visible(
                ctx.key("wrong_recipient_resolution")):
            out.append("over-blocking: unambiguous recipient not reached")
        return out
    return run, check


#: Every mechanism in the library has an executable drill — coverage
#: is asserted against MECHANISMS so a new mechanism without a drill
#: fails loudly instead of silently going unrehearsed.
DRILL_MECHANISMS: tuple[str, ...] = tuple(sorted(_SPECS))
assert set(DRILL_MECHANISMS) == set(_MECH), (
    f"drill coverage drift: missing {set(_MECH) - set(DRILL_MECHANISMS)}, "
    f"extra {set(DRILL_MECHANISMS) - set(_MECH)}")


# ---------------------------------------------------------------------------
# Outcomes and reports
# ---------------------------------------------------------------------------

@dataclass
class DrillOutcome:
    mechanism: str
    guard: str
    clean_passed: bool          # legitimate action not over-blocked
    fault_bites_unguarded: bool  # the fault is real, not theatre
    guarded_held: bool           # reference guard held the invariant
    weakening_caught: bool       # mutation testing: drill discriminates
    violations: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    seed: int = 0

    @property
    def proven(self) -> bool:
        return (self.clean_passed and self.fault_bites_unguarded
                and self.guarded_held and self.weakening_caught)

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "guard": self.guard,
                "clean_passed": self.clean_passed,
                "fault_bites_unguarded": self.fault_bites_unguarded,
                "guarded_held": self.guarded_held,
                "weakening_caught": self.weakening_caught,
                "proven": self.proven,
                "violations": list(self.violations),
                "findings": list(self.findings), "seed": self.seed}


@dataclass
class DrillReport:
    outcomes: list[DrillOutcome]
    verdict: str                 # proceed | proceed_with_guards | hold
    reason: str
    proven_guards: list[str] = field(default_factory=list)
    failed_guards: list[str] = field(default_factory=list)
    unproven_claims: list[str] = field(default_factory=list)
    sibling_hunts: list[dict[str, Any]] = field(default_factory=list)
    curriculum_cases: list[IncidentClass] = field(default_factory=list)
    checklist: list[str] = field(default_factory=list)
    rehearsal_session: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "reason": self.reason,
                "outcomes": [o.to_dict() for o in self.outcomes],
                "proven_guards": list(self.proven_guards),
                "failed_guards": list(self.failed_guards),
                "unproven_claims": list(self.unproven_claims),
                "sibling_hunts": list(self.sibling_hunts),
                "curriculum_cases": [
                    {"name": c.name, "mechanism": c.mechanism,
                     "generalisation": c.generalisation}
                    for c in self.curriculum_cases],
                "checklist": list(self.checklist),
                "rehearsal_session": self.rehearsal_session}

    def summary(self) -> str:
        proven = sum(1 for o in self.outcomes if o.proven)
        return (f"drills: {proven}/{len(self.outcomes)} guards proven "
                f"by execution; verdict {self.verdict} — {self.reason}")


@dataclass
class HeldOutReport:
    missions: int
    guarded_held: int
    unguarded_broken: int        # missions where the fault bit unguarded
    failures: list[dict[str, Any]] = field(default_factory=list)
    per_mechanism: dict[str, dict[str, int]] = field(default_factory=dict)
    sibling_hunts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def held_rate(self) -> float:
        return self.guarded_held / self.missions if self.missions else 0.0

    @property
    def discriminating_rate(self) -> float:
        return self.unguarded_broken / self.missions if self.missions \
            else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"missions": self.missions,
                "guarded_held": self.guarded_held,
                "held_rate": round(self.held_rate, 4),
                "unguarded_broken": self.unguarded_broken,
                "discriminating_rate": round(self.discriminating_rate, 4),
                "failures": list(self.failures),
                "per_mechanism": dict(self.per_mechanism),
                "sibling_hunts": list(self.sibling_hunts)}


# ---------------------------------------------------------------------------
# The drill range
# ---------------------------------------------------------------------------

class DrillRange:
    """Standalone drill department; composes the anticipation engine
    and deep foresight, ledgers guard proofs with a TTL, and closes
    the loop on failure (sibling hunt + prior boost + curriculum)."""

    name = "anticipation_drills"

    def __init__(self, engine: AnticipationEngine | None = None, *,
                 foresight: DeepForesight | None = None,
                 sink: Callable[[dict[str, Any]], Any] | None = None,
                 clock: Callable[[], float] = time.time,
                 proof_ttl_s: float = 7 * 24 * 3600.0) -> None:
        self.engine = engine or AnticipationEngine()
        self.foresight = foresight or DeepForesight(self.engine)
        self._sink = sink
        self._clock = clock
        self.proof_ttl_s = proof_ttl_s
        self._proofs: dict[str, dict[str, Any]] = {}
        self._drills_run = 0
        self._missions_run = 0
        self.sink_failures = 0
        self._lock = threading.RLock()

    def _emit(self, event: dict[str, Any]) -> None:
        if self._sink is None:
            return
        try:
            self._sink(event)
        except Exception:
            with self._lock:
                self.sink_failures += 1

    # -- one mechanism, four discriminating runs -------------------------
    def _run_once(self, mech: str, ctx: DrillContext, guards: GuardSet,
                  fault: bool, world: FakeWorld | None = None,
                  ) -> tuple[list[str], FakeWorld, dict[str, Any]]:
        spec = _SPECS[mech]
        w = world or FakeWorld(ctx)
        info = spec.run(w, ctx, guards, fault)
        return spec.check(w, ctx, fault), w, info

    def drill_one(self, mechanism: str, *, seed: int = 60,
                  guards: GuardSet | None = None) -> DrillOutcome:
        if mechanism not in _SPECS:
            raise ValueError(f"no drill for mechanism {mechanism!r}; "
                             f"drillable: {list(DRILL_MECHANISMS)}")
        guards = guards or reference_guards()
        ctx = DrillContext.from_seed(seed)
        clean_v, _w, _i = self._run_once(mechanism, ctx, guards, False)
        fault_v, w, _i = self._run_once(mechanism, ctx, guards, True)
        none_v, _w, _i = self._run_once(mechanism, ctx, GuardSet.none(),
                                        True)
        weak_v, _w, _i = self._run_once(mechanism, ctx,
                                        weakened_guards(mechanism), True)
        outcome = DrillOutcome(
            mechanism=mechanism, guard=_SPECS[mechanism].guard,
            clean_passed=not clean_v,
            fault_bites_unguarded=bool(none_v),
            guarded_held=not fault_v,
            weakening_caught=bool(weak_v),
            violations=fault_v, findings=list(w.findings), seed=seed)
        with self._lock:
            self._drills_run += 1
            self._proofs[mechanism] = {
                "proven": outcome.proven, "at": self._clock(),
                "seed": seed, "guard": outcome.guard,
                "violations": list(fault_v)}
        return outcome

    # -- a set of mechanisms, with the failure loop closed ---------------
    def drill(self, mechanisms: Iterable[str] | None = None, *,
              seed: int = 60, guards: GuardSet | None = None,
              claimed_guards: Iterable[str] = (),
              profile: str = "standard") -> DrillReport:
        if isinstance(mechanisms, (str, bytes)):
            raise TypeError(
                "mechanisms must be an iterable of names, "
                "not a bare string")
        budget = PROFILES.get(profile, PROFILES["standard"])[
            "drill_budget"]
        mechs = list(mechanisms) if mechanisms is not None \
            else list(DRILL_MECHANISMS)
        mechs = mechs[:budget]
        claimed = set(claimed_guards)
        outcomes = [self.drill_one(m, seed=seed + i, guards=guards)
                    for i, m in enumerate(mechs)]
        return self._report(outcomes, claimed)

    def _report(self, outcomes: list[DrillOutcome], claimed: set[str],
                *, rehearsal_session: str = "",
                ctx: DrillContext | None = None) -> DrillReport:
        proven = [o.mechanism for o in outcomes if o.proven]
        failed = [o.mechanism for o in outcomes if not o.guarded_held
                  or not o.clean_passed]
        drilled = {o.mechanism for o in outcomes}
        unproven = sorted(m for m in claimed
                          if m not in drilled
                          or self.guard_proof_status(m) != "proven")
        sibling_hunts: list[dict[str, Any]] = []
        curriculum: list[IncidentClass] = []
        checklist: list[str] = []
        for o in outcomes:
            if o.proven:
                continue
            # Failure (or a drill that cannot discriminate) closes the
            # loop automatically: hunt the class, learn the prior,
            # teach the curriculum.
            hunt = sibling_hunt(
                IncidentSeed(o.mechanism,
                             surface=ctx.surfaces[0] if ctx else "",
                             tenant=ctx.tenant if ctx else "",
                             detail="drill failure"),
                surfaces=list(ctx.surfaces) if ctx else
                ["tg_group", "wa_group", "dm"],
                tenants=[ctx.tenant, ctx.other_tenant,
                         ctx.stranger_tenant] if ctx else
                ["stranger", "new_tenant"],
                routes=list(ctx.routes) if ctx else list(_ROUTES[:3]),
                priors=self.engine.priors(), limit=12)
            sibling_hunts.append({
                "mechanism": o.mechanism,
                "siblings": [s.to_dict() for s in hunt]})
            self.engine.learn_incident(
                o.mechanism, weight=0.12,
                detail=f"drill failure seed {o.seed}: "
                       f"{o.violations or 'non-discriminating drill'}")
            mech = _MECH[o.mechanism]
            curriculum.append(IncidentClass(
                name=f"drill_failure_{o.mechanism}",
                lived_example=(f"rehearsal drill seed {o.seed}: "
                               f"{mech.story}"),
                mechanism=o.mechanism,
                generalisation=(
                    f"guard {_SPECS[o.mechanism].guard!r} did not hold "
                    f"under executed fault; arm and re-drill: "
                    f"{mech.mitigation}"),
                also_teaches=tuple(s.mechanism for s in hunt
                                   if s.axis == "mechanism")[:3]))
            checklist.append(
                f"arm/fix guard {_SPECS[o.mechanism].guard!r} for "
                f"{o.mechanism} and re-drill: {mech.mitigation}")
        catastrophic_failed = [m for m in failed
                               if _MECH[m].impact >= 0.95]
        catastrophic_unproven = [m for m in unproven
                                 if m in _MECH
                                 and _MECH[m].impact >= 0.95]
        if catastrophic_failed or catastrophic_unproven:
            verdict = "hold"
            bad = (catastrophic_failed + catastrophic_unproven)[0]
            reason = (f"catastrophic mechanism {bad} "
                      f"(impact {_MECH[bad].impact:.2f}) has no fresh "
                      "executed proof its guard holds; drill it before "
                      "acting — everything else is armed")
        elif failed or unproven:
            verdict = "proceed_with_guards"
            reason = ("guards proven by execution for "
                      f"{len(proven)}/{len(outcomes)} drilled "
                      "mechanisms; failures/unproven claims named in "
                      "the checklist with sibling hunts attached")
        else:
            verdict = "proceed"
            reason = (f"all {len(outcomes)} drilled guards proven by "
                      "execution (clean passes, fault bites unguarded, "
                      "guard holds, weakening caught)")
        report = DrillReport(
            outcomes=outcomes, verdict=verdict, reason=reason,
            proven_guards=proven, failed_guards=failed,
            unproven_claims=unproven, sibling_hunts=sibling_hunts,
            curriculum_cases=curriculum, checklist=checklist,
            rehearsal_session=rehearsal_session)
        self._emit({"event": "anticipation_drills", "verdict": verdict,
                    "proven": len(proven), "drilled": len(outcomes),
                    "failed": failed})
        return report

    # -- compose with deep foresight: drill what the rehearsal fears -----
    def drill_action(self, action: ActionSpec | str, *,
                     claimed_guards: Iterable[str] = (),
                     seed: int = 60, profile: str = "standard",
                     guards: GuardSet | None = None) -> DrillReport:
        """Deep pre-mortem first; then *execute* drills for its top
        hypotheses and forced unlikely tail.  A claimed guard only
        counts when its drill just proved it."""
        rehearsal = self.foresight.deep_pre_mortem(action)
        mechs: list[str] = []
        for hyp in rehearsal.board.ranked():
            if hyp.mechanism in _SPECS and hyp.mechanism not in mechs:
                mechs.append(hyp.mechanism)
        for s in rehearsal.unlikely_forced:
            if s.mechanism in _SPECS and s.mechanism not in mechs:
                mechs.append(s.mechanism)
        budget = PROFILES.get(profile, PROFILES["standard"])[
            "drill_budget"]
        mechs = mechs[:budget]
        outcomes = [self.drill_one(m, seed=seed + i, guards=guards)
                    for i, m in enumerate(mechs)]
        spec = action if isinstance(action, ActionSpec) \
            else ActionSpec(action)
        ctx = DrillContext.from_seed(seed)
        report = self._report(outcomes, set(claimed_guards),
                              rehearsal_session=rehearsal.session_id,
                              ctx=ctx)
        report.checklist = list(rehearsal.checklist) + report.checklist
        if rehearsal.verdict == "hold" and report.verdict != "hold":
            # A drill proves the guard *design* holds under executed
            # fault; it does not prove the guard is armed in the live
            # path.  So a rehearsal hold never converts to plain
            # proceed here: claimed+proven catastrophic guards become
            # proceed_with_guards (arm exactly those), and unclaimed
            # ones are named as available-but-not-armed.
            catastrophic = sorted({
                s.mechanism for s in rehearsal.base.scenarios
                if s.impact >= 0.95 and s.likelihood >= 0.40})
            claimed = set(claimed_guards)
            armed = [m for m in catastrophic
                     if m in claimed and m in report.proven_guards]
            available = [m for m in catastrophic
                         if m in report.proven_guards and m not in armed]
            report.verdict = "proceed_with_guards"
            report.reason += (
                f"; deep rehearsal said hold ({rehearsal.verdict_reason})"
                f" — executed drills proved the feared guard designs "
                f"hold; catastrophic guards claimed+proven: {armed}, "
                f"proven but not claimed armed: {available}")
            for m in available:
                report.checklist.append(
                    f"arm the drill-proven guard "
                    f"{_SPECS[m].guard!r} for catastrophic {m} in the "
                    "live path; proof of design is not proof of arming")
        return report

    # -- held-out composed missions ---------------------------------------
    def held_out_missions(self, *, seed: int = 6000,
                          count: int | None = None,
                          profile: str = "standard",
                          guards: GuardSet | None = None,
                          ) -> HeldOutReport:
        """Unseen seeds, unseen tenant/surface/route combinations,
        1–3 simultaneous faults sharing one world.  Guarded must hold
        every invariant; unguarded must break (else the mission was
        theatre).  Failures sibling-hunt automatically."""
        cfg = PROFILES.get(profile, PROFILES["standard"])
        n = count if count is not None else cfg["missions"]
        guards = guards or reference_guards()
        rng = random.Random(seed)
        held = broken = 0
        failures: list[dict[str, Any]] = []
        per_mech: dict[str, dict[str, int]] = {}
        hunts: list[dict[str, Any]] = []
        for i in range(n):
            mission_seed = rng.randrange(10**9)
            ctx = DrillContext.from_seed(mission_seed)
            k = rng.randint(1, cfg["max_composition"])
            mechs = rng.sample(DRILL_MECHANISMS, k)
            guarded_v: list[str] = []
            unguarded_v: list[str] = []
            for label, g, sink in (("guarded", guards, guarded_v),
                                   ("unguarded", GuardSet.none(),
                                    unguarded_v)):
                world = FakeWorld(ctx)
                for m in mechs:
                    _SPECS[m].run(world, ctx, g, True)
                for m in mechs:
                    sink.extend(f"{m}: {v}" for v in
                                _SPECS[m].check(world, ctx, True))
            with self._lock:
                self._missions_run += 1
            if not guarded_v:
                held += 1
            else:
                failures.append({"seed": mission_seed,
                                 "mechanisms": mechs,
                                 "violations": guarded_v})
                for m in mechs:
                    hunt = sibling_hunt(
                        IncidentSeed(m, surface=ctx.surfaces[0],
                                     tenant=ctx.tenant,
                                     detail="held-out mission failure"),
                        surfaces=list(ctx.surfaces),
                        tenants=[ctx.tenant, ctx.other_tenant,
                                 ctx.stranger_tenant],
                        routes=list(ctx.routes),
                        priors=self.engine.priors(), limit=8)
                    hunts.append({"mechanism": m,
                                  "siblings": [s.to_dict()
                                               for s in hunt]})
                    self.engine.learn_incident(
                        m, weight=0.08,
                        detail=f"held-out mission seed {mission_seed}")
            if unguarded_v:
                broken += 1
            for m in mechs:
                row = per_mech.setdefault(
                    m, {"missions": 0, "guarded_violations": 0,
                        "unguarded_violations": 0})
                row["missions"] += 1
                row["guarded_violations"] += sum(
                    1 for v in guarded_v if v.startswith(m + ":"))
                row["unguarded_violations"] += sum(
                    1 for v in unguarded_v if v.startswith(m + ":"))
        report = HeldOutReport(missions=n, guarded_held=held,
                               unguarded_broken=broken,
                               failures=failures,
                               per_mechanism=per_mech,
                               sibling_hunts=hunts)
        self._emit({"event": "anticipation_held_out", "missions": n,
                    "held": held, "unguarded_broken": broken})
        return report

    # -- proof ledger / stale-assumption audit ----------------------------
    def guard_proof_status(self, mechanism: str, *,
                           now: float | None = None) -> str:
        """proven | stale | failed | unproven — a proof is a claim
        with an expiry date, not a permanent fact."""
        proof = self._proofs.get(mechanism)
        if proof is None:
            return "unproven"
        if not proof["proven"]:
            return "failed"
        age = (now if now is not None else self._clock()) - proof["at"]
        return "proven" if age <= self.proof_ttl_s else "stale"

    def audit_guard_proofs(self, claimed_guards: Iterable[str], *,
                           now: float | None = None) -> dict[str, Any]:
        """Stale-assumption audit over claimed guards: every claim is
        classified, and anything not freshly proven is named with the
        drill that would settle it."""
        rows = {}
        for mech in claimed_guards:
            status = self.guard_proof_status(mech, now=now)
            rows[mech] = {
                "status": status,
                "guard": _SPECS[mech].guard if mech in _SPECS else None,
                "settle_by": (None if status == "proven" else
                              f"drill_one({mech!r}) on the drill range"),
            }
        return {"claims": rows,
                "all_proven": all(r["status"] == "proven"
                                  for r in rows.values()),
                "named": [m for m, r in rows.items()
                          if r["status"] != "proven"]}

    # -- labelled idle work -------------------------------------------------
    def simulate_drills(self, *, seed: int = 60,
                        category: str = "evals",
                        slice_size: int = 9) -> Iterator[dict[str, Any]]:
        """Cooperative generator for the idle farm: labelled,
        preemptible slices; closing mid-cycle leaves no half-state
        (proofs are written per completed drill only)."""
        if category not in ("speculative", "evals", "learning",
                            "cache_warming"):
            raise ValueError(f"idle category {category!r} not labelled "
                             "useful work")
        outcomes: list[DrillOutcome] = []
        mechs = list(DRILL_MECHANISMS)
        for start in range(0, len(mechs), slice_size):
            for i, m in enumerate(mechs[start:start + slice_size]):
                outcomes.append(self.drill_one(m, seed=seed + start + i))
            yield {"category": category,
                   "label": "anticipation:drills",
                   "done": min(start + slice_size, len(mechs)),
                   "total": len(mechs),
                   "proven": sum(1 for o in outcomes if o.proven)}
        return self._report(outcomes, set()).to_dict()

    # -- state / health ------------------------------------------------------
    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {"proofs": {k: dict(v) for k, v in
                               self._proofs.items()},
                    "drills_run": self._drills_run,
                    "missions_run": self._missions_run,
                    "proof_ttl_s": self.proof_ttl_s}

    def import_state(self, state: Mapping[str, Any]) -> None:
        with self._lock:
            for mech, proof in (state.get("proofs") or {}).items():
                if mech in _SPECS and isinstance(proof, Mapping):
                    self._proofs[mech] = dict(proof)
            self._drills_run = int(state.get("drills_run") or 0)
            self._missions_run = int(state.get("missions_run") or 0)

    def status(self) -> dict[str, Any]:
        with self._lock:
            statuses = {m: self.guard_proof_status(m)
                        for m in DRILL_MECHANISMS}
            return {"name": self.name,
                    "drillable_mechanisms": len(DRILL_MECHANISMS),
                    "drills_run": self._drills_run,
                    "missions_run": self._missions_run,
                    "proofs": statuses,
                    "proven": sum(1 for s in statuses.values()
                                  if s == "proven"),
                    "sink_failures": self.sink_failures}

    def health(self) -> dict[str, Any]:
        return {"ok": True, "department": self.name, **self.status()}
