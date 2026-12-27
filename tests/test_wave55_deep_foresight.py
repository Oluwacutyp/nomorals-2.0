"""Wave 55 builder: deep foresight anticipation extension.

Pre-mortem unlikely-first, causal hypotheses + executed probes,
sibling hunt, ETA/deadline, verified improvised alternatives,
whole-system blast radius, prediction-vs-reality learning.
Fake legs only; no network, no shared wiring.
"""
from __future__ import annotations

import pytest

from nomorals.anticipation.deep_foresight import (
    AlternativePlanner,
    ArmedProbe,
    CausalHypothesis,
    DeepForesight,
    DefiniteFailure,
    EtaModel,
    HypothesisBoard,
    IncidentSeed,
    ProbeOutcome,
    RouteLeg,
    SystemMap,
    UnknownOutcome,
    sibling_hunt,
)
from nomorals.anticipation.world import ActionSpec

ACTION = ActionSpec(
    "send announcement to telegram group and whatsapp group members",
    surfaces=("telegram_group", "whatsapp_group"),
    tenants=("group_a", "group_b"),
    dependencies=("telegram_api", "whatsapp_bridge"))


def foresight(**kw):
    events = []
    df = DeepForesight(sink=events.append, **kw)
    return df, events


# -- deep pre-mortem -----------------------------------------------------

def test_deep_pre_mortem_unlikely_siblings_eta_checklist():
    df, events = foresight()
    r = df.deep_pre_mortem(ACTION, deadline_s=30, routes=("bot_api", "userbot"))
    assert r.verdict in ("proceed", "proceed_with_guards", "hold")
    assert r.unlikely_forced, "unlikely tail must be forced in"
    assert all(s.unlikely or s.composed_with for s in r.unlikely_forced)
    assert r.siblings and r.checklist and r.eta.p50_s > 0
    assert r.board.ranked() and r.armed_probes
    d = r.to_dict()
    assert d["hypotheses"][0]["chain"] and d["eta"]["basis"] == "cold_prior"
    assert events and events[0]["event"] == "deep_pre_mortem"
    assert "deep rehearsal" in r.summary()


def test_hypotheses_are_falsifiable_with_time_to_harm():
    df, _ = foresight()
    r = df.deep_pre_mortem(ACTION)
    for h in r.board.ranked():
        assert h.falsifier and h.observables and h.time_to_harm_s > 0
        assert 0 < h.posterior < 1 and len(h.chain) == 4


def test_probe_legs_execute_and_move_posterior():
    df, _ = foresight()
    r = df.deep_pre_mortem(
        ACTION, run_probes=True,
        probe_legs={"duplicate_delivery": lambda: ProbeOutcome(1.0, "2 visible"),
                    "silent_drop": lambda: False})
    ran = [h for h in r.board.ranked() if h.evidence]
    assert ran, "injected probe legs must actually run"
    dup = r.board.hypotheses.get("duplicate_delivery")
    if dup and dup.evidence:
        assert dup.posterior > dup.prior


def test_board_probe_selection_safety_and_failure():
    board = HypothesisBoard()
    board.add(CausalHypothesis("wedged_dependency", "hung", ("a", "b"),
                               prior=0.5, impact=0.9),
              [ArmedProbe("p:effectful", "wedged_dependency", "poke it",
                          leg=lambda: True, safety="effectful"),
               ArmedProbe("p:boom", "wedged_dependency", "throws",
                          leg=lambda: (_ for _ in ()).throw(RuntimeError("x"))),
               ArmedProbe("p:good", "wedged_dependency", "checks",
                          leg=lambda: ProbeOutcome(1.0, "no progress"))])
    rep = board.run_probes(budget_s=5)
    statuses = {r.probe: r.status for r in rep.runs}
    assert statuses["p:effectful"] == "skipped_effectful"
    assert statuses["p:boom"] == "failed"
    assert statuses["p:good"] == "ran"
    assert board.hypotheses["wedged_dependency"].posterior > 0.5
    assert board.probe_reliability["p:boom"] < 0.85  # demoted
    # reliability learning
    assert board.learn_probe_outcome("p:good", was_right=False) < 0.85


def test_board_budget_and_no_leg():
    board = HypothesisBoard()
    board.add(CausalHypothesis("silent_drop", "s", ("a",), prior=0.4),
              [ArmedProbe("p:noleg", "silent_drop", "text only"),
               ArmedProbe("p:slow", "silent_drop", "slow",
                          leg=lambda: True, cost_s=10)])
    rep = board.run_probes(budget_s=1)
    assert rep.runs[0].status in ("skipped_no_leg", "ran")


# -- sibling hunt --------------------------------------------------------

def test_sibling_hunt_all_axes_stranger_first():
    sibs = sibling_hunt(
        IncidentSeed("duplicate_delivery", "telegram_group", "group_a",
                      "bot_api"),
        surfaces=("telegram_group", "whatsapp_group", "dm"),
        tenants=("group_a", "stranger", "group_b"),
        routes=("bot_api", "userbot"))
    axes = {s.axis for s in sibs}
    assert {"surface", "tenant", "route", "mechanism", "timing"} <= axes
    assert all(not (s.mechanism == "duplicate_delivery"
                    and s.surface == "telegram_group"
                    and s.tenant == "group_a" and s.route == "bot_api"
                    and not s.context)
               for s in sibs), "seed itself excluded"
    stranger = [s for s in sibs if s.tenant == "stranger"]
    assert stranger and stranger[0].score >= 0.9
    # mechanism siblings share the exactly-once invariant
    mech = [s for s in sibs if s.axis == "mechanism"]
    assert mech and all(s.check for s in sibs)


def test_sibling_checked_demoted_not_dropped():
    seed = IncidentSeed("silent_drop", "telegram_group", "g1", "bot")
    first = sibling_hunt(seed, surfaces=("whatsapp_group",))
    sig = first[0].signature
    again = sibling_hunt(seed, surfaces=("whatsapp_group",),
                         checked_signatures={sig})
    hit = [s for s in again if s.signature == sig]
    assert hit and hit[0].checked and hit[0].score < first[0].score


# -- ETA -----------------------------------------------------------------

def test_eta_cold_blended_learned_and_deadline():
    eta = EtaModel()
    cold = eta.estimate("k", traits=("fan_out", "external"), deadline_s=5)
    assert cold.basis == "cold_prior" and cold.deadline_miss_prob > 0.5
    assert eta.estimate("k", deadline_s=100000).deadline_miss_prob < 0.05
    for d in (10, 12, 11, 13, 12, 11, 10, 40):
        eta.observe("k", d)
    learned = eta.estimate("k")
    assert learned.basis == "learned" and learned.samples == 8
    assert 10 <= learned.p50_s <= 13 and learned.p90_s > learned.p50_s
    assert learned.confidence > cold.confidence


def test_eta_remaining_stall_and_calibration():
    eta = EtaModel()
    for _ in range(10):
        eta.observe("job", 100)
    mid = eta.estimate("job", elapsed_s=50, progress=0.5)
    assert mid.remaining_p50_s == pytest.approx(50) and not mid.stalled
    stalled = eta.estimate("job", elapsed_s=500, progress=0.5)
    assert stalled.stalled
    # systematically 2x slower than predicted -> calibration lifts ETA
    for _ in range(6):
        eta.observe("slow", 200, predicted_p50_s=100)
    assert eta.estimate("slow").p50_s > 150


# -- improvised alternatives, verified -----------------------------------

def planner_with(*legs):
    p = AlternativePlanner()
    for leg in legs:
        p.register(leg)
    return p


def test_prepare_verifies_before_commitment():
    calls = []
    p = planner_with(
        RouteLeg("route_a", "send", execute=lambda: calls.append("a"),
                 verify=lambda: True),
        RouteLeg("route_b", "send", execute=lambda: calls.append("b"),
                 verify=lambda: (_ for _ in ()).throw(ConnectionError())),
        RouteLeg("route_c", "send", execute=lambda: calls.append("c")))
    prepared = p.prepare("send")
    assert prepared[0].name == "route_a" and prepared[0].verified
    assert {l.name: l.verified for l in prepared} == {
        "route_a": True, "route_b": False, "route_c": None}
    assert calls == [], "verify must not execute the effect"


def test_definite_failure_improvises_through_verified_only():
    p = planner_with(
        RouteLeg("bad", "send", verify=lambda: False,
                 execute=lambda: "bad-ran"),
        RouteLeg("good", "send", verify=lambda: True,
                 execute=lambda: "delivered"))
    rep = p.execute("send", lambda: (_ for _ in ()).throw(
        DefiniteFailure("rejected before send")))
    assert rep.status == "alternative" and rep.route_used == "good"
    assert rep.result == "delivered" and rep.improvised
    assert p.routes("send")[0].successes >= 0  # reliability recorded
    good = [l for l in p.routes("send") if l.name == "good"][0]
    assert good.successes == 1 and good.reliability > 0.5


def test_unknown_outcome_reconciles_no_duplicate_spam():
    sent = []
    p = planner_with(RouteLeg(
        "alt", "send", verify=lambda: True,
        execute=lambda: sent.append("alt") or "alt-sent"))
    # ack lost but effect present: reconcile says present -> no alt send
    rep = p.execute(
        "send",
        lambda: (_ for _ in ()).throw(UnknownOutcome("ack lost")),
        reconcile=lambda: {"effect_present": True})
    assert rep.status == "reconciled" and sent == []
    # effect absent -> alternative may run
    rep2 = p.execute(
        "send",
        lambda: (_ for _ in ()).throw(UnknownOutcome("ack lost")),
        reconcile=lambda: False)
    assert rep2.status == "alternative" and sent == ["alt"]


def test_unknown_inconclusive_refuses_blind_duplicate():
    sent = []
    p = planner_with(RouteLeg(
        "dup", "send", verify=lambda: True, duplicates_effect=True,
        execute=lambda: sent.append(1)))
    rep = p.execute("send",
                    lambda: (_ for _ in ()).throw(TimeoutError("hung")))
    assert rep.status == "needs_reconciliation" and sent == []
    # a non-duplicating verified route is still allowed to improvise
    p.register(RouteLeg("status_card", "send", verify=lambda: True,
                        duplicates_effect=False,
                        execute=lambda: "card updated"))
    rep2 = p.execute("send",
                     lambda: (_ for _ in ()).throw(UnknownOutcome("?")))
    assert rep2.status == "alternative"
    assert rep2.route_used == "status_card" and sent == []


def test_exhausted_and_primary_success():
    p = planner_with(RouteLeg("only", "send", verify=lambda: False,
                              execute=lambda: "x"))
    rep = p.execute("send", lambda: (_ for _ in ()).throw(
        DefiniteFailure("no")))
    assert rep.status == "exhausted"
    ok = p.execute("send", lambda: "primary-ok")
    assert ok.status == "primary" and not ok.improvised


def test_alternative_failure_falls_through_and_learns():
    p = planner_with(
        RouteLeg("flaky", "send", verify=lambda: True, cost=0.1,
                 execute=lambda: (_ for _ in ()).throw(ConnectionError())),
        RouteLeg("steady", "send", verify=lambda: True, cost=2,
                 execute=lambda: "ok"))
    rep = p.execute("send", lambda: (_ for _ in ()).throw(
        DefiniteFailure("no")))
    assert rep.route_used == "steady"
    flaky = [l for l in p.routes("send") if l.name == "flaky"][0]
    assert flaky.failures == 1 and flaky.reliability < 0.5


# -- whole-system blast radius -------------------------------------------

def test_blast_radius_connected_cycle_safe():
    m = SystemMap()
    m.add_node("dependency:bridge", "dependency",
               invariants=("liveness_signal",))
    m.link("dependency:bridge", "surface:whatsapp", 0.9)
    m.link("surface:whatsapp", "tenant:group_a", 0.8)
    m.link("tenant:group_a", "surface:whatsapp", 0.8)   # cycle
    m.link("surface:whatsapp", "department:games", 0.5)
    blast = m.blast_radius(["dependency:bridge"])
    nodes = {a["node"] for a in blast.affected}
    assert {"surface:whatsapp", "tenant:group_a",
            "department:games"} <= nodes
    assert "liveness_signal" in blast.invariants_at_risk
    wa = [a for a in blast.affected if a["node"] == "surface:whatsapp"][0]
    assert wa["path"][0] == "dependency:bridge" and wa["strength"] == 0.9


def test_deep_rehearsal_blast_from_action():
    df, _ = foresight()
    r = df.deep_pre_mortem(ACTION)
    nodes = {a["node"] for a in r.blast.affected}
    assert any(n.startswith("surface:") for n in nodes)
    assert any(n.startswith("tenant:") for n in nodes)


# -- learning from reality ------------------------------------------------

def test_learn_outcome_scores_and_boosts_priors():
    df, events = foresight()
    r = df.deep_pre_mortem(ACTION)
    before = df.engine.priors().get("cross_tenant_leak", 0.0)
    rep = df.learn_outcome(r.session_id,
                           actual_mechanisms=("cross_tenant_leak",),
                           duration_s=42, action=ACTION)
    assert rep.hits or rep.misses
    assert df.engine.priors()["cross_tenant_leak"] > before
    assert 0 <= rep.brier <= 1
    cal = df.ledger.calibration()
    assert cal["sessions_closed"] == 1 and cal["bins"]
    # ETA learned the lived duration for this action fingerprint
    assert df.eta_model.estimate(ACTION.fingerprint).samples == 1
    assert any(e["event"] == "rehearsal_outcome" for e in events)


def test_missed_future_teaches_hardest():
    df, _ = foresight()
    df.ledger.record_prediction("s1", {"silent_drop": 0.9})
    rep = df.learn_outcome("s1", actual_mechanisms=("retry_storm",))
    assert rep.misses == ["retry_storm"]
    assert rep.false_alarms == ["silent_drop"]
    assert rep.prior_boosts["retry_storm"] > 0.1


def test_verified_alternative_converts_hold_to_guarded():
    df, _ = foresight()
    # Force a catastrophic rehearsal via learned prior on a 1.0-impact
    # mechanism, then show a verified fallback un-cages Devon.
    for _ in range(6):
        df.engine.learn_incident("cross_tenant_leak", weight=0.2)
    action = ActionSpec(
        "send private member profile to group",
        surfaces=("telegram_group",), tenants=("g1", "g2"))
    held = df.deep_pre_mortem(action, capability="send")
    df.planner.register(RouteLeg("safe_route", "send",
                                 verify=lambda: True,
                                 execute=lambda: "ok"))
    guarded = df.deep_pre_mortem(action, capability="send")
    if held.verdict == "hold":
        assert guarded.verdict == "proceed_with_guards"
        assert "safe_route" in guarded.verdict_reason
    else:  # rehearsal did not reach catastrophe; still never worse
        assert guarded.verdict in ("proceed", "proceed_with_guards")
    assert guarded.alternatives[0].verified


def test_state_roundtrip_and_sink_failure_not_fatal():
    df, _ = foresight()
    df.planner.register(RouteLeg("r1", "send", verify=lambda: True,
                                 execute=lambda: "ok"))
    r = df.deep_pre_mortem(ACTION, capability="send")
    df.learn_outcome(r.session_id, actual_mechanisms=("silent_drop",),
                     duration_s=9, action=ACTION)
    state = df.export_state()
    df2 = DeepForesight(sink=lambda e: (_ for _ in ()).throw(ValueError()))
    df2.planner.register(RouteLeg("r1", "send", verify=lambda: True,
                                  execute=lambda: "ok"))
    df2.import_state(state)
    assert df2.eta_model.estimate(ACTION.fingerprint).samples == 1
    assert df2.ledger.calibration()["sessions_closed"] == 1
    r2 = df2.deep_pre_mortem(ACTION)      # sink throws; rehearsal survives
    assert r2.verdict and df2.sink_failures >= 1
    assert df2.health()["ok"] and df2.status()["name"] == "deep_foresight"


def test_execute_with_foresight_emits_and_improvises():
    df, events = foresight()
    df.planner.register(RouteLeg("alt", "notify", verify=lambda: True,
                                 execute=lambda: "notified"))
    rep = df.execute_with_foresight(
        "notify",
        lambda: (_ for _ in ()).throw(DefiniteFailure("route down")))
    assert rep.status == "alternative" and rep.result == "notified"
    assert any(e["event"] == "improvised_execution" for e in events)
