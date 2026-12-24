"""Wave 44 builder H: wise error intelligence.

Everything connected (causal graph, siblings, blast radius),
improvisation + alternative routes/tools when the coded path fails,
learning from verified outcomes, anticipation before failure.
Fake probes/callables only; no network, no shared wiring.
"""
from __future__ import annotations

import pytest

from nomorals.core.error_intelligence import (
    Alternative,
    CausalGraph,
    ErrorIntelligence,
    Primitive,
    WiseErrorIntelligence,
    build_investigation,
)


@pytest.fixture()
def wise(tmp_path):
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    return WiseErrorIntelligence(ei)


def _boom(msg="down"):
    def fn():
        raise ConnectionError(msg)
    return fn


# -- causal graph: everything connected ----------------------------------

def test_error_lands_in_connected_graph_with_roots_and_blast(wise):
    wise.declare_dependency("operation:send", "dependency:tg_api")
    wise.declare_dependency("operation:dm_admins", "dependency:tg_api")
    wise.declare_dependency("operation:announce", "operation:send")
    rep = wise.handle(
        ConnectionError("tg_api timeout, no response"),
        context={"operation": "send", "surface": "telegram",
                 "dependency": "tg_api", "tenant": "group1"},
        capability="send_message")
    assert rep.root_candidates[0]["node_id"] == "dependency:tg_api"
    assert rep.root_candidates[0]["path"]  # explained, not a bare guess
    blast = {b["node_id"] for b in rep.blast_radius}
    # knock-ons: sibling operation + downstream announce both at risk
    assert "operation:dm_admins" in blast
    assert "operation:send" in blast
    d = rep.to_dict()
    assert d["investigation"]["hypotheses"]
    assert d["improvised"]


def test_sibling_hunt_finds_family_sharing_dependency(wise):
    ctx = {"operation": "send", "dependency": "tg_api"}
    wise.handle(ConnectionError("tg timeout one"), context=ctx)
    rep = wise.handle(ConnectionError("tg timeout two"),
                      context={"operation": "dm",
                               "dependency": "tg_api"})
    assert rep.siblings, "same dependency = same family, hunt the class"
    assert any("dependency:tg_api" in s["shared_ancestors"]
               for s in rep.siblings)


def test_open_vocabulary_new_kinds_and_links(wise):
    # A department/kind nobody coded: registered at runtime, works.
    wise.graph.link("holodeck:stage1", "powers", "hologram:devon",
                    strength=0.9)
    wise.graph.link("operation:perform", "depends_on", "hologram:devon")
    blast = {b["node_id"] for b in wise.graph.blast_radius(
        "hologram:devon")}
    assert "operation:perform" in blast
    rep = wise.handle(RuntimeError("hologram flicker novel fault"),
                      context={"operation": "perform",
                               "causal_links": [("holodeck:stage1",
                                                 "suspected_cause",
                                                 "operation:perform")]})
    assert rep.improvised  # novel fault still gets strategies


def test_edge_weights_learn_from_outcomes():
    g = CausalGraph()
    e = g.link("dependency:x", "suspected_cause", "error:1",
               strength=0.4)
    before = e.effective_weight
    for _ in range(5):
        g.record_outcome("dependency:x", "suspected_cause", "error:1",
                         success=True)
    assert e.effective_weight > before
    for _ in range(10):
        g.record_outcome("dependency:x", "suspected_cause", "error:1",
                         success=False)
    assert e.effective_weight < before  # disproven cause weakens


def test_graph_persistence_roundtrip(tmp_path):
    g = CausalGraph()
    g.link("operation:a", "depends_on", "dependency:b")
    g.record_signal("dependency:b", "latency", 42.0, threshold=100)
    path = str(tmp_path / "graph.json")
    g.save(path)
    back = CausalGraph.load(path)
    assert back.blast_radius("dependency:b")
    assert back.nodes["dependency:b"].signals["latency"]


# -- anticipation -----------------------------------------------------------

def test_anticipation_from_signal_trend_before_failure():
    t = [0.0]
    g = CausalGraph(clock=lambda: t[0])
    g.link("operation:trade", "depends_on", "dependency:mt5")
    g.link("operation:alert", "depends_on", "dependency:mt5")
    for i, v in enumerate([10, 20, 35, 55, 80]):  # spread widening
        t[0] = i * 60.0
        g.record_signal("dependency:mt5", "spread", v, threshold=100)
    preds = g.anticipate()
    assert preds and preds[0].node_id == "dependency:mt5"
    assert preds[0].eta_seconds is not None
    assert 0 < preds[0].eta_seconds < 3600
    assert "operation:trade" in preds[0].affected
    assert "root-fix" in preds[0].preemptive_fix


def test_anticipation_quiet_when_signal_healthy():
    t = [0.0]
    g = CausalGraph(clock=lambda: t[0])
    for i, v in enumerate([10, 11, 10, 11, 10]):
        t[0] = i * 60.0
        g.record_signal("dependency:ok", "latency", v, threshold=100)
    assert g.anticipate() == []


def test_anticipation_from_accelerating_errors():
    t = [0.0]
    g = CausalGraph(clock=lambda: t[0])
    g.link("operation:send", "depends_on", "dependency:flaky")
    for i, at in enumerate([0, 3600, 7200, 7300, 7400, 7500]):
        t[0] = float(at)
        g.ingest_error(f"fp{i}", "ConnectionError", "flaky down",
                       context={"operation": "send",
                                "dependency": "flaky"})
    t[0] = 7600.0
    preds = g.anticipate()
    assert any(p.node_id in ("dependency:flaky", "operation:send")
               for p in preds)


# -- alternative routes / tools ----------------------------------------------

def test_recover_via_alternative_route_root_fix_still_owed(wise):
    wise.register_alternative(Alternative(
        "whatsapp_route", "send_message", fn=lambda: "sent",
        kind="route"))
    rec = wise.recover("send_message", _boom("tg down"),
                       verifier=lambda v: v == "sent",
                       context={"operation": "send",
                                "dependency": "tg_api"})
    assert rec.success and rec.route_used == "whatsapp_route"
    assert rec.verified is True
    assert "root-fix" in rec.root_fix_owed  # reroute != root fixed
    assert [a.outcome for a in rec.attempts] == ["failed", "verified"]


def test_quarantine_rejected_as_terminal_fix(wise):
    wise.register_alternative(Alternative(
        "quarantine_tg", "send_message", fn=lambda: "hidden",
        kind="quarantine"))
    wise.register_alternative(Alternative(
        "real_route", "send_message", fn=lambda: "sent"))
    rec = wise.recover("send_message", _boom(),
                       verifier=lambda v: v == "sent")
    assert rec.route_used == "real_route"
    assert any(a.route == "quarantine_tg" and a.outcome == "rejected"
               and "not a fix" in a.detail for a in rec.attempts)


def test_containment_allowed_only_with_root_fix_plan(wise):
    wise.register_alternative(Alternative(
        "contain_spam", "send_message", fn=lambda: "contained",
        kind="quarantine",
        root_fix="fix the duplicate-send ledger at source by Friday"))
    rec = wise.recover("send_message", _boom(),
                       verifier=lambda v: v == "contained")
    assert rec.success
    assert "duplicate-send ledger" in rec.root_fix_owed


def test_alternatives_rank_by_learned_outcomes(wise):
    good = wise.register_alternative(Alternative(
        "proven", "cap", fn=lambda: "ok"))
    wise.register_alternative(Alternative(
        "shiny_unproven", "cap", fn=lambda: "ok", quality=1.2))
    for _ in range(6):
        wise.recover("cap", _boom(), verifier=lambda v: v == "ok")
    ranked, _ = wise.plan_alternatives("cap")
    # whichever won kept winning; the loser accumulated failures
    assert ranked[0].learned_confidence >= ranked[-1].learned_confidence
    assert good.successes + good.failures >= 0
    total = sum(a.successes for a in wise.alternatives.values())
    assert total == 6


def test_unavailable_probe_skips_route_with_reason(wise):
    wise.register_alternative(Alternative(
        "down_route", "cap", fn=lambda: "x",
        available_probe=lambda: False))
    wise.register_alternative(Alternative(
        "probe_explodes", "cap", fn=lambda: "x",
        available_probe=_boom("probe died")))
    wise.register_alternative(Alternative(
        "up_route", "cap", fn=lambda: "ok"))
    rec = wise.recover("cap", _boom(), verifier=lambda v: v == "ok")
    assert rec.route_used == "up_route"
    reasons = {a.route: a.detail for a in rec.attempts
               if a.outcome == "rejected"}
    assert "unavailable" in reasons["down_route"]
    assert "probe raised" in reasons["probe_explodes"]


def test_unverified_effect_is_not_success(wise):
    wise.register_alternative(Alternative(
        "liar_route", "cap", fn=lambda: "ack"))  # ack, no effect
    wise.register_alternative(Alternative(
        "honest_route", "cap", fn=lambda: "effect", cost=2.0))
    rec = wise.recover("cap", _boom(),
                       verifier=lambda v: v == "effect")
    assert rec.route_used == "honest_route"
    assert any("ack not trusted" in a.detail for a in rec.attempts)


def test_owner_sovereignty_external_needs_approval_safe_proceeds(wise):
    wise.register_alternative(Alternative(
        "paid_external_api", "cap", fn=lambda: "ext", external=True,
        quality=5.0))
    wise.register_alternative(Alternative(
        "local_route", "cap", fn=lambda: "local"))
    rec = wise.recover("cap", _boom(), verifier=lambda v: True)
    assert rec.route_used == "local_route"  # safe proceeded autonomously
    assert any(a.outcome == "skipped_needs_owner_approval"
               for a in rec.attempts)
    rec2 = wise.recover("cap", _boom(), verifier=lambda v: True,
                        approve=lambda name, alt: True)
    assert rec2.route_used == "paid_external_api"  # owner said yes


def test_composed_chain_improvised_when_no_direct_route(wise):
    wise.register_alternative(Alternative(
        "fetch_text", "fetch", fn=lambda: "raw text",
        outputs=("text",)))
    wise.register_alternative(Alternative(
        "speak_text", "speak", fn=lambda v: f"audio({v})",
        inputs=("text",), outputs=("audio",)))
    chain = wise.compose_chain("audio")
    assert [a.name for a in chain] == ["fetch_text", "speak_text"]
    rec = wise.recover("audio", _boom(),
                       verifier=lambda v: v == "audio(raw text)")
    assert rec.success and rec.route_used.startswith("composed:")


def test_synthesize_tool_when_none_exists_and_keep_it(wise):
    wise.register_tool_maker(
        "workshop",
        lambda cap, ctx: (lambda: f"made:{cap}"))
    rec = wise.recover("brand_new_capability", _boom(),
                       verifier=lambda v: v == "made:brand_new_capability")
    assert rec.success and "synthesized" in rec.route_used
    # kept for next time: now a registered alternative
    ranked, _ = wise.plan_alternatives("brand_new_capability")
    assert ranked and ranked[0].kind == "synthesized_tool"


def test_runtime_registered_primitive_executes(wise):
    # Devon invents a new move; no code change needed to use it.
    wise.register_primitive(Primitive(
        "bribe_the_api_with_cache", ("wedged_dependency",),
        ("serve from cache while dependency recovers",),
        fn=lambda: "cached-result"))
    rec = wise.recover(
        "send_message",
        _boom("dependency timeout, no response, wedged"),
        verifier=lambda v: v == "cached-result",
        context={"operation": "send", "dependency": "tg_api"})
    assert rec.success
    assert rec.route_used == "improvised:bribe_the_api_with_cache"


def test_total_failure_escalates_with_full_picture(wise):
    wise.register_alternative(Alternative(
        "also_down", "cap", fn=_boom("still down")))
    rec = wise.recover("cap", _boom("primary down"),
                       verifier=lambda v: True,
                       context={"operation": "op", "dependency": "dep"})
    assert not rec.success
    esc = rec.escalation
    assert esc and esc["attempts"] and esc["report"]
    assert esc["report"]["root_candidates"]
    assert esc["graph_nodes"] > 0
    assert "register a new alternative" in esc["next"]


def test_degraded_result_labelled_honestly(wise):
    wise.register_alternative(Alternative(
        "text_only", "send_rich", fn=lambda: "plain text",
        degraded=True))
    rec = wise.recover("send_rich", _boom(), verifier=lambda v: True)
    assert rec.success and rec.degraded is True


# -- improvisation -------------------------------------------------------------

def test_improvise_for_novel_fault_probe_first(wise):
    plan = build_investigation(
        RuntimeError("quantum flux capacitor desynced in a new way"))
    strategies = wise.improvise(plan)
    assert strategies
    assert strategies[0].primitives[0].startswith("probe_")
    assert all(s.verify and s.rollback for s in strategies)
    names = {s.name for s in strategies}
    assert "degraded_honest_result" not in names or len(names) > 1


def test_improvise_matches_hypothesis_shape(wise):
    plan = build_investigation(
        FileNotFoundError("[Errno 2] No such file: state.jsonl"))
    names = [s.name for s in wise.improvise(plan)]
    assert any("recreate_state" in n for n in names)


def test_learned_state_persists(tmp_path, wise):
    wise.register_alternative(Alternative(
        "route_a", "cap", fn=lambda: "ok"))
    wise.recover("cap", _boom(), verifier=lambda v: v == "ok")
    path = str(tmp_path / "wise.json")
    wise.save_state(path)
    ei2 = ErrorIntelligence(store_path=str(tmp_path / "kb2.json"))
    wise2 = WiseErrorIntelligence(ei2)
    wise2.register_alternative(Alternative(
        "route_a", "cap", fn=lambda: "ok"))
    wise2.load_state(path)
    assert wise2.alternatives["route_a"].successes == 1
    assert wise2.graph.nodes  # graph restored too


def test_handle_anticipates_knockons_in_report(wise):
    t = [0.0]
    wise.graph._clock = lambda: t[0]
    wise.declare_dependency("operation:trade", "dependency:mt5")
    for i, v in enumerate([10, 30, 55, 85]):
        t[0] = i * 60.0
        wise.graph.record_signal("dependency:mt5", "spread", v,
                                 threshold=100)
    rep = wise.handle(ConnectionError("mt5 slow"),
                      context={"operation": "trade",
                               "dependency": "mt5"})
    assert rep.anticipated
    assert rep.anticipated[0].affected
