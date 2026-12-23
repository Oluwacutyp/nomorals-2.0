"""Wave 17 builder L: anticipatory cognition + intelligent error /
self-heal.  Proof standard: seeded NOVEL faults (not in any rule or
pattern) are anticipated, diagnosed with discriminating probes, or
healed with verification — and unknown is never answered with a shrug.
"""
from __future__ import annotations

import pytest

from nomorals.anticipation import (
    ActionSpec, AnticipationDepartment, AnticipationEngine, WorldModel,
    adversarial_variants, counterfactuals, enumerate_scenarios,
    evaluate_foresight)
from nomorals.core.error_intelligence import (
    ErrorIntelligence, build_investigation, extract_remedy)
from nomorals.core.self_heal import investigate_command_failure
from nomorals.core.selfheal import (
    Intervention, PredictiveHealer, predict_drift)


# ── scenario engine ─────────────────────────────────────────────────────

def test_generative_enumeration_coverage_and_unlikely_tail():
    action = ActionSpec(
        "send the announcement to all community groups and dm admins "
        "the private member summary",
        surfaces=("tg", "wa", "dm"), tenants=("g1", "g2"),
        actors=("group_admin", "stranger"),
        dependencies=("telegram_api",))
    scenarios = list(enumerate_scenarios(action, budget=240))
    assert len(scenarios) >= 150
    dims = {s.dimension for s in scenarios}
    # actors/surfaces/state/timing/identity/privacy/duplication/
    # partial-failure all rehearsed, plus counterfactual+composition
    assert {"actor", "surface", "state", "timing", "identity",
            "privacy", "duplication", "partial_failure",
            "counterfactual", "composition"} <= dims
    assert any(s.unlikely for s in scenarios)          # unlikely kept
    assert any(s.composed_with for s in scenarios)     # compounds
    assert any(s.counterfactual for s in scenarios)
    # public-first multi-tenant: stranger + cross-tenant futures exist
    assert any(s.value == "stranger" for s in scenarios)
    assert any(s.mechanism == "cross_tenant_leak" for s in scenarios)
    # every scenario arrives with mitigation + probe prepared
    assert all(s.mitigation and s.probe for s in scenarios)
    # deterministic rehearsal
    again = list(enumerate_scenarios(action, budget=240))
    assert [s.signature for s in scenarios] == \
        [s.signature for s in again]


def test_counterfactual_and_adversarial_layers():
    action = ActionSpec("post to the community group",
                        surfaces=("group",), actors=("stranger",))
    assert counterfactuals(action)
    adv = adversarial_variants(action)
    assert adv and any(s.dimension == "trust" or s.adversarial
                       for s in adv)


def test_world_causal_model_predicts_with_path():
    world = WorldModel()
    world.link("deploy_half_applied", "mixed_versions", 0.9)
    world.link("mixed_versions", "protocol_mismatch", 0.8)
    world.link("protocol_mismatch", "silent_drop", 0.7)
    effects = world.predict_effects(["deploy_half_applied"])
    by_name = {e["effect"]: e for e in effects}
    assert by_name["silent_drop"]["path"] == [
        "deploy_half_applied", "mixed_versions", "protocol_mismatch",
        "silent_drop"]
    assert 0 < by_name["silent_drop"]["probability"] < 0.6


def test_pre_mortem_verdicts_hold_only_for_catastrophic():
    dept = AnticipationDepartment()
    assert dept.pre_mortem("send hello to the group").verdict == \
        "proceed_with_guards"
    risky = ActionSpec(
        "dm admins the private member summary across groups",
        surfaces=("dm", "group"), tenants=("g1", "g2"))
    pm = dept.pre_mortem(risky)
    assert pm.verdict == "hold"
    assert "cross_tenant_leak" in pm.verdict_reason
    guarded = dept.pre_mortem(risky, guards_in_place=[
        "cross_tenant_leak", "privacy_scope_widening",
        "wrong_recipient_resolution"])
    assert guarded.verdict == "proceed_with_guards"
    assert pm.coverage["mechanisms"] >= 15
    assert pm.mitigations and pm.mitigations[0].mitigation


def test_idle_simulation_is_labelled_cooperative_farm_work():
    engine = AnticipationEngine()
    gen = engine.simulate_idle("deploy the gateway", budget=500,
                               category="speculative")
    slices = []
    try:
        while True:
            slices.append(next(gen))
    except StopIteration as stop:
        result = stop.value
    assert slices and all(s["category"] == "speculative"
                          for s in slices)
    assert result["verdict"] in ("proceed", "proceed_with_guards",
                                 "hold")
    with pytest.raises(ValueError):
        list(engine.simulate_idle("x", category="busywork"))

    submitted = {}

    class FakeFarm:
        def submit_idle(self, gen, *, category, label):
            submitted.update(category=category, label=label)
            return "future"

    assert engine.submit_simulation(FakeFarm(), "deploy x") == "future"
    assert submitted["category"] == "speculative"


def test_red_team_curriculum_foresight_before_after():
    result = evaluate_foresight()   # tight real-time budget
    assert result["before"]["recall"] == 1.0
    assert result["after"]["recall"] == 1.0
    assert result["after"]["top10_recall"] >= \
        result["before"]["top10_recall"]
    assert result["after"]["mean_rank"] <= \
        result["before"]["mean_rank"] + 0.5


# ── error intelligence: novel faults ────────────────────────────────────

class FluxDriftError(RuntimeError):
    """Seeded novel fault: no pattern, no rule, anywhere."""


def test_novel_fault_remedy_extracted_and_repeated(tmp_path):
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    exc = FluxDriftError(
        "flux phase drift 0.73 beyond tolerance; recalibrate the "
        "phase array with --phase-reset")
    analysis = ei.analyze(exc, context={"operation": "sync"})
    assert "recalibrate the phase array" in analysis.remedy
    assert "recalibrate" in analysis.suggested_fix
    assert "check the logs" not in analysis.suggested_fix.lower()
    assert "recalibrate" in analysis.escalation_message()
    assert analysis.investigation["hypotheses"]
    assert analysis.investigation["next_probe"]["question"]


def test_unknown_never_generic_shrug(tmp_path):
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    analysis = ei.analyze(ValueError("quuxle wobble in sector 9"),
                          context={"operation": "wobble"})
    blob = (analysis.suggested_fix + analysis.to_user_message()
            + analysis.escalation_message()).lower()
    assert "check the logs" not in blob
    assert "investigat" in blob
    hyps = analysis.investigation["hypotheses"]
    assert len(hyps) >= 6
    assert hyps[0]["posterior"] >= hyps[-1]["posterior"]


def test_probes_discriminate_and_fix_learns(tmp_path):
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    exc = FileNotFoundError("[Errno 2] No such file: 'mt5_journal.jsonl'")
    plan = ei.investigate(exc, context={"operation": "journal_write"})
    before = {h.id: h.posterior for h in plan.hypotheses}
    plan = ei.run_probes(plan, {
        "artifact_exists_probe": lambda: "absent",
        "minimal_repro_probe": lambda: "passes_fresh",
    })
    after = {h.id: h.posterior for h in plan.hypotheses}
    assert after["assumed_artifact_absent"] > \
        before["assumed_artifact_absent"]
    proposal = ei.propose_fix(plan)
    assert "create-on-first-use" in proposal.fix
    state = {"created": False}
    done = ei.apply_fix(
        proposal,
        lambda p: state.update(created=True),
        verifier=lambda: state["created"])
    assert done.applied and done.verified
    # learned: the case is now in the KB
    assert ei.suggest_fix(proposal.fingerprint) is not None


def test_extract_remedy_variants():
    assert "pip install" in extract_remedy(
        "ModuleNotFoundError: x. pip install fluxlib")
    assert extract_remedy("set FLUX_MODE=on to continue") == \
        "set FLUX_MODE=on"
    assert extract_remedy("plain failure, no cure stated") == ""


def test_self_heal_investigation_for_unknown_command_failure():
    inv = investigate_command_failure(
        RuntimeError("terminal alive but no progress for 90s"), "trade")
    assert inv["hypotheses"] and inv["probes"]
    assert inv["next_probe"] is not None


# ── predictive self-heal ────────────────────────────────────────────────

def test_drift_prediction_eta_and_confidence():
    samples = [(float(t), 0.1 + 0.01 * t) for t in range(0, 60, 10)]
    forecast = predict_drift("queue_age", samples, threshold=1.0,
                             horizon_s=3600)
    assert forecast.verdict in ("drifting", "critical")
    assert forecast.eta_s is not None and forecast.eta_s < 200
    assert forecast.confidence > 0.5
    flat = predict_drift("x", [(0.0, 0.2), (10.0, 0.2)], 1.0)
    assert flat.verdict == "stable" and flat.eta_s is None


def test_heal_refuses_restart_loop_and_quarantine():
    healer = PredictiveHealer()
    decision = healer.heal(
        interventions=[
            Intervention("restart it forever", "restart_loop",
                         apply=lambda: None),
            Intervention("quarantine the symbol", "quarantine",
                         apply=lambda: None),
        ],
        capability_probe=lambda: 0.2, force=True)
    assert not decision.acted
    assert {r["kind"] for r in decision.refused} == \
        {"restart_loop", "quarantine"}
    assert all("not healing" in r["reason"]
               for r in decision.refused)


def test_heal_simulates_chooses_verifies_learns():
    capability = {"v": 0.3}
    healer = PredictiveHealer(max_autonomy=1)
    samples = [(float(t), 0.5 + 0.02 * t) for t in range(0, 50, 10)]
    decision = healer.heal(
        signal="error_rate", samples=samples, threshold=1.0,
        interventions=[
            Intervention("restart_loop", "restart_loop",
                         apply=lambda: None, predicted_delta=0.9),
            Intervention("fix spread units at source", "root_fix",
                         apply=lambda: capability.update(v=0.95),
                         rollback=lambda: capability.update(v=0.3),
                         predicted_delta=0.8, risk=0.1,
                         root_cause="spread quoted in points, read "
                                    "as pips"),
            Intervention("tweak timeout", "reconfigure",
                         apply=lambda: capability.update(v=0.4),
                         predicted_delta=0.2, risk=0.1),
        ],
        capability_probe=lambda: capability["v"])
    assert decision.chosen == "fix spread units at source"
    assert decision.acted and decision.verified
    assert decision.capability_after > decision.capability_before
    assert healer.stats()["interventions"][
        "fix spread units at source"]["verified"] == 1


def test_heal_rolls_back_when_worse():
    capability = {"v": 0.6}
    healer = PredictiveHealer()
    decision = healer.heal(
        interventions=[Intervention(
            "bad fix", "root_fix",
            apply=lambda: capability.update(v=0.1),
            rollback=lambda: capability.update(v=0.6),
            predicted_delta=0.9, risk=0.0)],
        capability_probe=lambda: capability["v"], force=True)
    assert decision.acted and decision.verified is False
    assert decision.rolled_back and capability["v"] == 0.6


def test_heal_respects_autonomy_seam():
    healer = PredictiveHealer(max_autonomy=0)
    decision = healer.heal(
        interventions=[Intervention(
            "needs approval", "root_fix", apply=lambda: None,
            predicted_delta=0.9, autonomy=2)],
        capability_probe=lambda: 0.5, force=True)
    assert not decision.acted
    assert "autonomy" in decision.reason
    approved = PredictiveHealer(max_autonomy=0,
                                approver=lambda iv: True)
    cap = {"v": 0.5}
    decision2 = approved.heal(
        interventions=[Intervention(
            "needs approval", "root_fix",
            apply=lambda: cap.update(v=0.9),
            predicted_delta=0.9, autonomy=2)],
        capability_probe=lambda: cap["v"], force=True)
    assert decision2.acted and decision2.verified
