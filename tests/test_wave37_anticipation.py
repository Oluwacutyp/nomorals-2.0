"""Wave 37 anticipation/self-evolution wiring: gate-before-apply
with journal + exact rollback, canary execution, velocity feeding
(real tech-radar reporter bound through the port), curriculum
cycle proposing its own teaching change."""

from nomorals.anticipation import (
    AnticipationDepartment,
    EvolutionLoop,
    SelfProposedChange,
    bind_evolution_loop,
    propose_teaching_change,
)
from nomorals.tech_radar import velocity_from_ladder_entries

DAY = 86400.0


def good_change(**over):
    change = SelfProposedChange(
        title="raise prior for missed mechanism",
        rationale="held-out eval showed it buried",
        department="anticipation",
        state_patch={"prior_boost.cross_tenant_leak": 0.08,
                     "new_flag": True},
        guards=("cross_tenant_leak",),
        surfaces=("anticipation",),
        tenants_affected=1,
        reversible=True,
        rollback_steps=("restore journalled priors",),
        evidence={"heldout_delta": 0.05},
        invariants_touched=("foresight_discrimination",),
        invariant_probes={
            "foresight_discrimination": "held-out top10 probe"})
    for key, value in over.items():
        setattr(change, key, value)
    return change


def test_hold_applies_nothing_and_names_remediation():
    state = {"existing": 1}
    loop = EvolutionLoop(state)
    bad = good_change(evidence={"train_delta": 0.5})
    out = loop.apply_change(bad)
    assert out["ok"] is False and out["applied"] is False
    assert state == {"existing": 1}
    assert any("held-out" in r for r in out["remediation"])
    assert loop.journal[0].kind == "verdict"


def test_approve_applies_journal_first_and_rolls_back_exact():
    state = {"prior_boost.cross_tenant_leak": 0.01}
    loop = EvolutionLoop(state)
    change = good_change()
    out = loop.apply_change(change)
    assert out["ok"] and out["applied"]
    assert state["prior_boost.cross_tenant_leak"] == 0.08
    assert state["new_flag"] is True
    kinds = [e.kind for e in loop.journal]
    assert kinds.index("verdict") < kinds.index("apply")
    back = loop.rollback_change(change.change_id)
    assert back["ok"]
    assert state == {"prior_boost.cross_tenant_leak": 0.01}
    assert loop.rollback_change(change.change_id)["ok"] is False


def test_failing_probe_rolls_back():
    state = {"prior_boost.cross_tenant_leak": 0.01}
    loop = EvolutionLoop(state)
    out = loop.apply_change(
        good_change(),
        probes={"foresight_discrimination": lambda: False})
    assert out["ok"] is False and out["rolled_back"] is True
    assert state == {"prior_boost.cross_tenant_leak": 0.01}
    assert "new_flag" not in state


def test_owner_override_records_failures_not_passes():
    state = {}
    loop = EvolutionLoop(state)
    out = loop.apply_change(good_change(evidence={}),
                            owner_override=True)
    assert out["applied"]
    verdict = out["verdict"]
    assert verdict["verdict"] == "approve_owner_override"
    assert "heldout_evidence" in verdict["failures"]


def test_canary_abort_rolls_back_every_tenant():
    state = {"flag": "old"}
    loop = EvolutionLoop(state)
    change = good_change(
        state_patch={"flag": "new"}, tenants_affected=100,
        canary_stages=(0.01, 0.05, 0.25, 1.0))
    tenants = [f"t{i}" for i in range(100)]
    calls = []

    def health(tenant, fraction):
        calls.append((tenant, fraction))
        return fraction < 0.25      # abort at the 25% stage

    out = loop.apply_change(change, tenants=tenants,
                            canary_health=health)
    assert out["ok"] is False
    assert out["reason"] == "canary_abort"
    assert state == {"flag": "old"}
    assert out["tenants_rolled_back"]
    assert any(e.kind == "canary" for e in loop.journal)


def test_canary_healthy_applies():
    state = {}
    loop = EvolutionLoop(state)
    change = good_change(tenants_affected=100,
                         canary_stages=(0.01, 0.05, 0.25, 1.0))
    out = loop.apply_change(
        change, tenants=[f"t{i}" for i in range(100)],
        canary_health=lambda t, f: True)
    assert out["ok"] and out["applied"]
    assert len(out["canary_tenants"]) == 100


def test_velocity_unbound_refuses_by_name():
    loop = EvolutionLoop({})
    out = loop.feed_velocity([])
    assert out["ok"] is False
    assert out["reason"] == "velocity_unbound"


def test_velocity_fed_from_ladder_and_foresight():
    loop = bind_evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries,
        clock=lambda: 100 * DAY)
    entries = [
        {"recorded_at": i * 7 * DAY,
         "capability_score": 0.5 + 0.05 * i,
         "missions_total": 100 + 10 * i,
         "claim_level": "local_slice_only"}
        for i in range(5)]
    out = loop.feed_velocity(entries, now=28 * DAY)
    assert out["ok"]
    assert out["report"]["source"] == "capability_ladder_ledger"
    assert out["report"]["claim_level"] == "local_slice_only"
    assert loop.health()["velocity_bound"] is True
    assert loop.binding_fingerprint


def test_static_velocity_schedules_curriculum():
    loop = bind_evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries)
    entries = [
        {"recorded_at": i * 7 * DAY, "capability_score": 0.5,
         "missions_total": 100}
        for i in range(4)]
    out = loop.feed_velocity(entries, now=60 * DAY)
    assert out["report"]["verdict"] in (
        "static_regression", "no_improvement_yet", "regressing")
    assert out["action"] and "curriculum" in out["action"]


def test_propose_teaching_change_is_discriminative():
    change = propose_teaching_change(
        {"cross_tenant_leak": 0.2, "never_missed": 0.0},
        heldout_delta=0.03)
    assert set(change.state_patch) == {
        "prior_boost.cross_tenant_leak"}
    assert change.state_patch[
        "prior_boost.cross_tenant_leak"] <= 0.12
    assert change.evidence["heldout_delta"] == 0.03


def test_run_cycle_closes_the_loop():
    state = {}
    loop = bind_evolution_loop(
        state, velocity_reporter=velocity_from_ladder_entries,
        clock=lambda: 50 * DAY)
    entries = [
        {"recorded_at": i * 7 * DAY,
         "capability_score": 0.5 + 0.04 * i,
         "missions_total": 100}
        for i in range(4)]
    out = loop.run_cycle(seed=37, count=54,
                         ladder_entries=entries,
                         apply_teaching=True)
    assert out["ok"]
    assert out["sample"]["top10_recall"] >= 0
    assert out["velocity"]["ok"]
    assert out["velocity"]["foresight_points"] >= 1
    health = loop.health()
    assert health["foresight_samples"] == 1
    assert health["journal_entries"] >= 3
    # teaching either applied through the gate or named why not
    teaching = out["teaching_apply"]
    assert teaching["ok"] or teaching["verdict"]["verdict"] \
        == "hold"


def test_department_facade_binds_loop():
    dept = AnticipationDepartment()
    loop = dept.evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries)
    assert isinstance(loop, EvolutionLoop)
    assert loop.health()["ok"]
