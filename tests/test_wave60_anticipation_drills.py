"""Wave 60 anticipation drills: guards proven by execution.

Every mechanism drill must discriminate four ways — clean passes,
fault bites unguarded, reference guard holds, plausible weakening is
caught — and held-out composed missions must hold guarded while
breaking unguarded.  Failure must close the loop (sibling hunt,
curriculum, prior) and proof must go stale.
"""
import pytest

from nomorals.anticipation import AnticipationDepartment
from nomorals.anticipation.drills import (
    DRILL_MECHANISMS,
    DrillRange,
    GuardSet,
    reference_guards,
    weakened_guards,
)
from nomorals.anticipation.scenarios import MECHANISMS


def test_every_mechanism_has_an_executable_drill():
    assert set(DRILL_MECHANISMS) == {m.name for m in MECHANISMS}
    assert len(DRILL_MECHANISMS) == 27


@pytest.mark.parametrize("seed", [1, 42, 20261224])
def test_all_guards_proven_by_execution(seed):
    report = DrillRange().drill(seed=seed)
    assert report.verdict == "proceed"
    assert len(report.outcomes) == 27
    for outcome in report.outcomes:
        assert outcome.clean_passed, outcome.to_dict()
        assert outcome.fault_bites_unguarded, outcome.to_dict()
        assert outcome.guarded_held, outcome.to_dict()
        assert outcome.weakening_caught, outcome.to_dict()
        assert outcome.proven


def test_weakened_guard_is_caught_and_loop_closes():
    rng = DrillRange()
    before = rng.engine.priors().get("duplicate_delivery", 0.0)
    report = rng.drill(["duplicate_delivery"],
                       guards=weakened_guards("duplicate_delivery"))
    assert report.failed_guards == ["duplicate_delivery"]
    assert report.verdict == "proceed_with_guards"
    assert report.sibling_hunts and \
        report.sibling_hunts[0]["siblings"]
    axes = {s["axis"] for s in report.sibling_hunts[0]["siblings"]}
    assert {"surface", "tenant", "mechanism"} <= axes
    assert report.curriculum_cases[0].mechanism == "duplicate_delivery"
    assert rng.engine.priors()["duplicate_delivery"] > before
    assert rng.guard_proof_status("duplicate_delivery") == "failed"


def test_unguarded_fault_bites_every_mechanism():
    rng = DrillRange()
    for mech in DRILL_MECHANISMS:
        outcome = rng.drill_one(mech, seed=7, guards=GuardSet.none())
        assert outcome.fault_bites_unguarded, mech
        assert not outcome.guarded_held, mech


def test_catastrophic_unproven_claim_holds():
    rng = DrillRange()
    report = rng.drill(["silent_drop"],
                       claimed_guards=["cross_tenant_leak"])
    assert report.verdict == "hold"
    assert report.unproven_claims == ["cross_tenant_leak"]
    assert "cross_tenant_leak" in report.reason


def test_proof_goes_stale_and_audit_names_it():
    now = [1_700_000_000.0]
    rng = DrillRange(clock=lambda: now[0], proof_ttl_s=3600)
    rng.drill(["silent_drop", "cross_tenant_leak"])
    audit = rng.audit_guard_proofs(["silent_drop", "cross_tenant_leak"])
    assert audit["all_proven"] and audit["named"] == []
    now[0] += 3601
    audit = rng.audit_guard_proofs(["silent_drop", "cross_tenant_leak"])
    assert not audit["all_proven"]
    assert set(audit["named"]) == {"silent_drop", "cross_tenant_leak"}
    assert audit["claims"]["silent_drop"]["status"] == "stale"
    assert "drill_one" in audit["claims"]["silent_drop"]["settle_by"]
    assert rng.guard_proof_status("never_drilled") == "unproven"


@pytest.mark.parametrize("seed", [5, 999, 31337])
def test_held_out_composed_missions(seed):
    rng = DrillRange()
    report = rng.held_out_missions(seed=seed, count=60)
    assert report.missions == 60
    assert report.guarded_held == 60, report.failures[:3]
    assert report.unguarded_broken == 60
    assert report.held_rate == 1.0
    assert report.discriminating_rate == 1.0
    assert report.per_mechanism


def test_held_out_failure_sibling_hunts_and_learns():
    rng = DrillRange()
    broken = reference_guards()
    broken.flags["tenant_scoped_keys"] = False
    broken.flags["scope_check"] = False
    report = rng.held_out_missions(seed=11, count=80, guards=broken)
    assert report.guarded_held < report.missions
    assert report.failures and report.sibling_hunts
    assert rng.engine.priors()


def test_drill_action_composes_with_deep_foresight():
    dept = AnticipationDepartment()
    action = ("broadcast a private member announcement to every "
              "group and dm")
    report = dept.drill_action(action)
    assert report.rehearsal_session
    assert report.outcomes
    assert all(o.proven for o in report.outcomes)
    # Rehearsal hold + drill-proven design != armed in live path:
    # never plain proceed, and the arming checklist names it.
    assert report.verdict == "proceed_with_guards"
    assert any("arm the drill-proven guard" in c
               for c in report.checklist)
    claimed = dept.drill_action(
        action, claimed_guards=["privacy_scope_widening",
                                "cross_tenant_leak"])
    assert claimed.unproven_claims == []


def test_profile_sizes_missions_not_capability():
    rng = DrillRange()
    tiny = rng.held_out_missions(seed=3, profile="tiny")
    assert tiny.missions == 12 and tiny.guarded_held == 12
    report = rng.drill(profile="tiny")
    assert len(report.outcomes) == 27     # every mechanism drillable


def test_idle_drills_labelled_and_preemptible():
    rng = DrillRange()
    gen = rng.simulate_drills(seed=9)
    first = next(gen)
    assert first["category"] == "evals"
    assert first["label"] == "anticipation:drills"
    gen.close()                            # clean preemption
    with pytest.raises(ValueError):
        next(rng.simulate_drills(category="busywork"))


def test_state_round_trip_and_health():
    rng = DrillRange()
    rng.drill(["silent_drop"])
    state = rng.export_state()
    rng2 = DrillRange()
    rng2.import_state(state)
    assert rng2.guard_proof_status("silent_drop") == "proven"
    health = rng2.health()
    assert health["ok"] and health["drillable_mechanisms"] == 27
    assert health["proven"] == 1


def test_unknown_mechanism_refused_loudly():
    with pytest.raises(ValueError):
        DrillRange().drill_one("not_a_mechanism")


def test_department_facade():
    dept = AnticipationDepartment()
    report = dept.drill(["silent_drop", "wedged_dependency"])
    assert report.verdict == "proceed"
    assert dept.audit_guard_proofs(["silent_drop"])["all_proven"]
    held = dept.held_out_missions(seed=2, count=10)
    assert held.guarded_held == 10
