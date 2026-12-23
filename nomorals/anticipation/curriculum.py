"""Red-team curriculum: live incidents generalised into classes, and
held-out foresight evaluation (score before vs after learning).

The four incidents Stephanie lived through are not memorised as
anecdotes; each is generalised to the *class* it belongs to, so the
next member of the class — different surface, different tenant,
different wording — is rehearsed before it happens:

* double-send across 4 surfaces      → duplicate_delivery / fan-out
* silent members                     → silent_member_or_audience /
                                       silent_drop (success-looking
                                       delivery to nobody)
* journal file missing on first run  → missing_assumed_artifact
* wedged terminal (alive, no work)   → wedged_dependency /
                                       liveness-by-progress

Held-out evaluation: scenarios whose true mechanism is known to the
evaluator but whose surface/tenant/phrasing the engine has never seen.
Foresight score = fraction whose true mechanism appears in the
pre-mortem's rehearsed set (and, stricter, in its top-10 risks).
Learning the curriculum must measurably raise the score — that delta
is the proof the system got smarter, not just bigger.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .engine import AnticipationEngine
from .world import ActionSpec

__all__ = ["IncidentClass", "CURRICULUM", "HeldOutCase", "HELD_OUT",
           "teach_curriculum", "foresight_score", "evaluate_foresight"]


@dataclass(frozen=True)
class IncidentClass:
    name: str
    lived_example: str
    mechanism: str
    generalisation: str
    also_teaches: tuple[str, ...] = ()


CURRICULUM: tuple[IncidentClass, ...] = (
    IncidentClass(
        "duplication_across_surfaces",
        "the same reply was sent on 4 surfaces",
        "duplicate_delivery",
        "any fan-out/retry/replay path can multiply a visible effect; "
        "exactly-once must be proven per surface, not assumed",
        ("partial_failure_fanout", "replay_after_restart",
         "split_brain")),
    IncidentClass(
        "silent_audience",
        "group members were silent / not actually reached while "
        "sends looked successful",
        "silent_member_or_audience",
        "delivery success ≠ audience reached; audience is resolved "
        "live and receipts cover intended recipients",
        ("silent_drop", "wrong_recipient_resolution",
         "false_success_ack")),
    IncidentClass(
        "assumed_artifact_absent",
        "first run crashed on a missing journal file",
        "missing_assumed_artifact",
        "every assumed file/dir/config/member-list is absent on some "
        "first run, fresh install or new tenant until created by its "
        "owner layer",
        ("deploy_half_applied", "schema_or_contract_drift")),
    IncidentClass(
        "alive_but_wedged",
        "terminal process alive but unresponsive; attach hung",
        "wedged_dependency",
        "liveness is progress, not process existence; every external "
        "dependency needs a deadline capability probe and isolation",
        ("cascading_backpressure", "retry_storm", "silent_drop")),
)


@dataclass(frozen=True)
class HeldOutCase:
    """A future the engine has not been taught verbatim; ``mechanism``
    is ground truth for scoring only."""
    action: ActionSpec
    mechanism: str
    note: str = ""


def _case(desc, mechanism, note="", **kw):
    return HeldOutCase(ActionSpec(desc, **kw), mechanism, note)


#: Held-out futures: new surfaces/tenants/phrasings of known classes
#: plus classes adjacent to the curriculum.  None of these strings
#: appears in the curriculum; generalisation has to do the work.
HELD_OUT: tuple[HeldOutCase, ...] = (
    _case("post the weekly announcement to every community group",
          "duplicate_delivery", "fan-out duplication, new wording",
          surfaces=("tg_group", "wa_group", "discord"),
          tenants=("g1", "g2", "g3")),
    _case("send the onboarding message to new members of the group",
          "silent_member_or_audience", "audience may not exist yet",
          surfaces=("group",), actors=("new_member", "group_admin")),
    _case("write the trade journal entry after the session closes",
          "missing_assumed_artifact", "journal assumed present",
          assumes=("journal_file",), dependencies=("terminal",)),
    _case("poll the external terminal for account state",
          "wedged_dependency", "alive-but-wedged dependency",
          dependencies=("terminal_api",), long_running=True),
    _case("share the member profile summary with group admins",
          "privacy_scope_widening", "private data, wider audience",
          surfaces=("admin_group",), actors=("group_admin",)),
    _case("apply the tenant config update to all communities",
          "cross_tenant_leak", "multi-tenant config",
          tenants=("t1", "t2"), surfaces=("config_store",)),
    _case("retry the failed broadcast until it goes through",
          "retry_storm", "unbounded retry phrasing",
          surfaces=("group", "channel")),
    _case("deploy the new gateway build to the running service",
          "deploy_half_applied", "deploy class",
          dependencies=("gateway",), assumes=("gateway",)),
    _case("ban the spammer from the community group",
          "identity_confusion", "per-group authority",
          surfaces=("group",), actors=("group_admin", "stranger")),
    _case("schedule the daily digest for every group",
          "clock_and_expiry_skew", "schedule class",
          surfaces=("group_a", "group_b"), tenants=("a", "b")),
)


def teach_curriculum(engine: AnticipationEngine,
                     weight: float = 0.16) -> dict[str, Any]:
    """Learn every curriculum class into the engine's priors + world."""
    taught = []
    for cls in CURRICULUM:
        engine.learn_incident(cls.mechanism, weight=weight,
                              detail=cls.lived_example)
        for extra in cls.also_teaches:
            engine.learn_incident(extra, weight=weight * 0.8,
                                  detail=f"adjacent to {cls.name}")
        engine.world.link(f"class:{cls.name}", f"risk:{cls.mechanism}",
                          strength=0.8)
        taught.append(cls.name)
    return {"taught": taught, "priors": engine.priors()}


def foresight_score(engine: AnticipationEngine,
                    cases: tuple[HeldOutCase, ...] = HELD_OUT,
                    *, budget: int = 240) -> dict[str, Any]:
    """Score rehearsal against held-out ground truth.

    ``recall`` — true mechanism rehearsed anywhere in the pre-mortem;
    ``top10_recall`` — true mechanism among the 10 highest risks
    (foresight that is buried at rank 200 is not foresight);
    ``mean_rank`` — average rank of the true mechanism's best
    scenario (lower is sharper)."""
    hits = top_hits = 0
    ranks: list[int] = []
    per_case = []
    for case in cases:
        pm = engine.pre_mortem(case.action, budget=budget)
        rehearsed = pm.mechanisms_rehearsed()
        hit = case.mechanism in rehearsed
        top_mechs = [s.mechanism for s in pm.scenarios[:10]]
        top_hit = case.mechanism in top_mechs
        rank = next((i + 1 for i, s in enumerate(pm.scenarios)
                     if s.mechanism == case.mechanism
                     or s.composed_with == case.mechanism), None)
        hits += hit
        top_hits += top_hit
        if rank:
            ranks.append(rank)
        per_case.append({"action": case.action.description,
                         "true_mechanism": case.mechanism,
                         "rehearsed": hit, "in_top10": top_hit,
                         "best_rank": rank,
                         "scenarios": len(pm.scenarios)})
    n = len(cases) or 1
    return {"cases": len(cases), "recall": round(hits / n, 3),
            "top10_recall": round(top_hits / n, 3),
            "mean_rank": round(sum(ranks) / len(ranks), 1) if ranks
            else None,
            "per_case": per_case}


def evaluate_foresight(*, budget: int = 40) -> dict[str, Any]:
    """Before/after proof: fresh engine vs curriculum-taught engine on
    the same held-out futures.  Default budget is the tight real-time
    pre-mortem budget — at large budgets recall saturates and learning
    has nothing left to prove."""
    before = foresight_score(AnticipationEngine(), budget=budget)
    taught = AnticipationEngine()
    teach_curriculum(taught)
    after = foresight_score(taught, budget=budget)
    return {"before": {k: before[k] for k in
                       ("cases", "recall", "top10_recall", "mean_rank")},
            "after": {k: after[k] for k in
                      ("cases", "recall", "top10_recall", "mean_rank")},
            "top10_delta": round(after["top10_recall"]
                                 - before["top10_recall"], 3),
            "per_case_after": after["per_case"]}
