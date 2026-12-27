"""Wave 36 builder D: anticipation / self-evolution.

1. Scenario curriculum *generation* (adaptive, tiered, train/eval
   split by construction) replacing the static hand-written set as
   the teaching instrument.
2. Self-proposed change eval gate with rollback *simulation* under
   failure injection at every step boundary.
3. Evolution velocity as a vector (difficulty-adjusted slope,
   acceleration, foresight, decay signals, forecasts) in tech radar,
   fed by plain samples or capability-ladder ledger entries.

No network, no sends, no credentials; all state is in-memory dicts.
"""
from __future__ import annotations

import pytest

from nomorals.anticipation import (
    AnticipationDepartment,
    AnticipationEngine,
    SelfProposedChange,
    canary_plan,
    curriculum_cycle,
    evaluate_change,
    evaluate_generated,
    generate_curriculum,
    simulate_rollback,
    teach_generated,
    weaknesses_from_foresight,
)
from nomorals.anticipation.scenarios import MECHANISMS
from nomorals.tech_radar import (
    TechRadarDepartment,
    VelocitySample,
    evolution_velocity_report,
    velocity_from_ladder_entries,
)

DAY = 86400.0
T0 = 1_700_000_000.0


# ------------------------------------------------ curriculum generation

def test_curriculum_covers_every_mechanism_and_tier():
    plan = generate_curriculum(seed=36, count=108)
    cov = plan.coverage()
    assert cov["mechanisms"] == len(MECHANISMS) == 27
    assert cov["mechanisms_missing"] == []
    assert set(cov["tiers"].values()) == {27}  # 4 tiers x 27
    assert cov["counterfactuals"] == 27
    assert cov["compositions"] == 81
    assert cov["splits_disjoint"] is True
    assert cov["train"] + cov["eval"] == 108
    # Easy -> hard progression.
    diffs = [c.difficulty for c in plan.cases]
    assert diffs == sorted(diffs)


def test_curriculum_deterministic_per_seed_novel_across_seeds():
    a = generate_curriculum(seed=36, count=54)
    b = generate_curriculum(seed=36, count=54)
    c = generate_curriculum(seed=37, count=54)
    assert [x.signature for x in a.cases] == \
        [x.signature for x in b.cases]
    assert {x.signature for x in a.cases} != \
        {x.signature for x in c.cases}
    # No generated phrasing is a wave-17 held-out phrasing.
    from nomorals.anticipation import HELD_OUT
    taught = {h.action.description for h in HELD_OUT}
    assert not ({x.action.description for x in a.cases} & taught)


def test_curriculum_allocates_toward_weaknesses_with_floor():
    plan = generate_curriculum(
        seed=36, count=108, weaknesses={"retry_storm": 1.0})
    counts = {}
    for case in plan.cases:
        counts[case.mechanism] = counts.get(case.mechanism, 0) + 1
    assert min(counts.values()) >= 1          # coverage floor holds
    assert counts["retry_storm"] == max(counts.values())
    assert counts["retry_storm"] > 4          # above uniform 108/27
    with pytest.raises(ValueError):
        generate_curriculum(weaknesses={"not_a_mechanism": 1.0})
    with pytest.raises(ValueError):
        generate_curriculum(count=0)
    with pytest.raises(ValueError):
        generate_curriculum(focus=["nope"])


def test_curriculum_focus_and_small_count_name_missing():
    plan = generate_curriculum(seed=1, count=8,
                               focus=["retry_storm", "silent_drop"])
    assert {c.mechanism for c in plan.cases} == \
        {"retry_storm", "silent_drop"}
    small = generate_curriculum(seed=1, count=5)
    assert len(small.coverage()["mechanisms_missing"]) == 22


def test_teach_generated_withholds_eval_and_caps_boost():
    plan = generate_curriculum(seed=36, count=108)
    engine = AnticipationEngine()
    result = teach_generated(engine, plan,
                             only_mechanisms=["retry_storm"])
    assert result["eval_cases_withheld"] == len(plan.eval_cases)
    assert set(result["mechanisms"]) == {"retry_storm"}
    assert all(v <= 0.12 + 1e-9
               for v in result["prior_boosts"].values())
    assert engine.priors()["retry_storm"] <= 0.12 + 1e-9


def test_curriculum_cycle_improves_heldout_top10():
    result = curriculum_cycle(seed=36, count=108)
    assert result["coverage"]["splits_disjoint"] is True
    assert result["before"]["cases"] == result["after"]["cases"] == 29
    assert result["after"]["top10_recall"] >= \
        result["before"]["top10_recall"]
    assert result["top10_delta"] > 0
    assert result["taught"]["eval_cases_withheld"] == 29
    # Next weaknesses are derived from the after-score, by name.
    assert isinstance(result["next_weaknesses"], dict)


def test_weaknesses_from_foresight_weights_misses():
    score = {"per_case": [
        {"true_mechanism": "a", "rehearsed": False, "in_top10": False},
        {"true_mechanism": "b", "rehearsed": True, "in_top10": False},
        {"true_mechanism": "c", "rehearsed": True, "in_top10": True}]}
    assert weaknesses_from_foresight(score) == \
        {"a": 1.0, "b": 0.5, "c": 0.0}


def test_evaluate_generated_requires_eval_split():
    plan = generate_curriculum(seed=1, count=5)
    with pytest.raises(ValueError):
        evaluate_generated(AnticipationEngine(), plan)


# ------------------------------------------- rollback simulation + gate

def _change(**kw):
    base = dict(
        title="route broadcasts through idempotent sender",
        rationale="duplicate delivery rehearsed in curriculum; "
                  "idempotency key per surface",
        department="anticipation",
        state_patch={"sender.route": "idempotent",
                     "sender.dedupe_window_s": 3600,
                     "sender.new_flag": True},
        guards=("duplicate_delivery", "cross_tenant_leak",
                "privacy_scope_widening"),
        surfaces=("tg_group", "wa_group"),
        tenants_affected=3,
        evidence={"heldout_delta": 0.04, "train_delta": 0.06},
        invariants_touched=("exactly_once_visible",),
        invariant_probes={"exactly_once_visible":
                          "count visible effects per idempotency key"})
    base.update(kw)
    return SelfProposedChange(**base)


_STATE = {"sender.route": "direct", "sender.dedupe_window_s": 60,
          "unrelated": {"keep": [1, 2]}}


def test_rollback_restores_exactly_at_every_failure_point():
    sim = simulate_rollback(_change(), _STATE)
    assert sim.ok is True
    assert sim.idempotent is True
    assert sim.residual_diffs == []
    # fail before step 0..3 (incl. after full apply), transient
    # rollback failure injected where a step was applied.
    assert len(sim.scenarios) == 4
    assert all(s["restored_exactly"] for s in sim.scenarios)
    assert any(s["rollback_fail_once_injected"]
               for s in sim.scenarios)
    # Original snapshot untouched (simulation works on a copy).
    assert _STATE["sender.route"] == "direct"
    assert "sender.new_flag" not in _STATE


def test_rollback_permanent_failure_names_residual():
    sim = simulate_rollback(
        _change(), _STATE,
        permanent_rollback_failures=["sender.route"])
    assert sim.ok is False
    assert sim.residual_diffs == ["sender.route"]


def test_gate_approves_proven_change():
    verdict = evaluate_change(
        _change(), state=_STATE,
        baseline_metrics={"error_rate": 0.02, "top10_recall": 0.86},
        candidate_metrics={"error_rate": 0.015, "top10_recall": 0.90},
        lower_is_better=["error_rate"])
    assert verdict.verdict == "approve", verdict.to_dict()
    assert verdict.failures == []
    assert verdict.rollback["ok"] is True


def test_gate_holds_train_only_evidence_by_name():
    verdict = evaluate_change(
        _change(evidence={"train_delta": 0.20}), state=_STATE)
    assert verdict.verdict == "hold"
    failure = {c.name: c for c in verdict.failures}["heldout_evidence"]
    assert "overfitting" in failure.detail
    assert failure.remediation


def test_gate_holds_metric_regression_and_unproven_rollback():
    verdict = evaluate_change(
        _change(), state=None,
        baseline_metrics={"error_rate": 0.02},
        candidate_metrics={"error_rate": 0.09},
        lower_is_better=["error_rate"])
    names = {c.name for c in verdict.failures}
    assert verdict.verdict == "hold"
    assert {"metric_regressions", "rollback_simulated"} <= names


def test_gate_wide_blast_needs_canary_staging():
    wide = _change(tenants_affected=50)
    verdict = evaluate_change(wide, state=_STATE)
    assert verdict.verdict == "approve_canary"
    assert [s["fraction"] for s in verdict.canary] == \
        [0.01, 0.05, 0.25, 1.0]
    assert all(s["abort_if"] for s in verdict.canary)
    # Explicitly flipping every tenant at once is held by name.
    flip = _change(tenants_affected=50, canary_stages=(1.0,))
    verdict = evaluate_change(flip, state=_STATE)
    assert verdict.verdict == "hold"
    assert "blast_radius_canary" in {c.name for c in verdict.failures}
    assert canary_plan(_change(tenants_affected=1))[0]["fraction"] == 1.0


def test_gate_irreversible_needs_journal_guard_and_probes():
    change = _change(reversible=False, state_patch={},
                     guards=(), invariant_probes={})
    verdict = evaluate_change(change, state=_STATE)
    names = {c.name for c in verdict.failures}
    assert {"rollback_simulated", "invariant_probes"} <= names
    guarded = _change(
        reversible=False, state_patch={},
        guards=("irreversible_without_journal",))
    verdict = evaluate_change(guarded, state=_STATE)
    assert "rollback_simulated" not in \
        {c.name for c in verdict.failures}


def test_gate_owner_override_records_failures_not_fakes_pass():
    verdict = evaluate_change(
        _change(evidence={}), state=_STATE, owner_override=True)
    assert verdict.verdict == "approve_owner_override"
    assert "heldout_evidence" in {c.name for c in verdict.failures}


def test_department_facade_self_evolution():
    dept = AnticipationDepartment()
    plan = dept.generate_curriculum(seed=36, count=54)
    assert plan.coverage()["mechanisms"] == 27
    sim = dept.simulate_rollback(_change(), _STATE)
    assert sim.ok
    verdict = dept.evaluate_change(_change(), state=_STATE)
    assert verdict.verdict in ("approve", "approve_canary")


# -------------------------------------------------- evolution velocity

def _samples(scores, *, start=T0, step_days=2.0, **series):
    out = []
    for i, score in enumerate(scores):
        kw = {k: v[i] for k, v in series.items()}
        out.append(VelocitySample(at=start + i * step_days * DAY,
                                  capability=score, **kw))
    return out


def test_velocity_evolving_with_forecast():
    samples = _samples([0.5, 0.55, 0.6, 0.65, 0.7],
                       foresight=[0.6, 0.65, 0.7, 0.75, 0.8])
    report = evolution_velocity_report(
        samples, now=T0 + 8 * DAY, target=0.9,
        deadline=T0 + 28 * DAY)
    assert report["verdict"] == "evolving"
    assert report["adjusted_slope_per_day"] > 0
    assert report["foresight_slope_per_day"] > 0
    assert report["days_to_target"] is not None
    assert report["required_slope_per_day"] > 0
    assert report["legacy_velocity"]["verdict"] == "evolving"


def test_velocity_static_is_named_regression():
    samples = _samples([0.6, 0.6, 0.6, 0.6])
    report = evolution_velocity_report(samples, now=T0 + 40 * DAY)
    assert report["verdict"] == "static_regression"
    assert report["static_days"] >= 40
    assert report["static_regression_at"] is not None
    assert any("static" in r for r in report["reasons"])


def test_velocity_regressing_and_insufficient():
    report = evolution_velocity_report(
        _samples([0.8, 0.7, 0.6, 0.5]), now=T0 + 6 * DAY)
    assert report["verdict"] == "regressing"
    report = evolution_velocity_report(_samples([0.5]), now=T0)
    assert report["verdict"] == "insufficient_history"
    report = evolution_velocity_report([], now=T0)
    assert report["verdict"] == "insufficient_history"


def test_velocity_instrument_eased_discounted_hardened_credited():
    eased = _samples([0.5, 0.6, 0.7],
                     difficulty=[1.0, 0.8, 0.6])
    report = evolution_velocity_report(eased, now=T0 + 4 * DAY)
    assert report["instrument_eased"] is True
    assert report["adjusted_slope_per_day"] < \
        report["capability_slope_per_day"]
    assert any("instrument_eased" in r for r in report["reasons"])
    # Flat raw score, harder instrument: adjusted growth.
    hardened = _samples([0.6, 0.6, 0.6], difficulty=[1.0, 1.1, 1.2])
    report = evolution_velocity_report(hardened, now=T0 + 4 * DAY)
    assert report["adjusted_slope_per_day"] > 0
    assert report["verdict"] == "evolving"


def test_velocity_evolving_but_decaying_named():
    samples = _samples(
        [0.5, 0.55, 0.6, 0.65],
        stale_assumptions=[1, 3, 5, 8],
        adoption_lag_days=[3.0, 9.0, 15.0, 21.0],
        rollback_success_rate=[1.0, 1.0, 0.9, 0.8])
    report = evolution_velocity_report(samples, now=T0 + 6 * DAY)
    assert report["verdict"] == "evolving_but_decaying"
    joined = " ".join(report["reasons"])
    assert "stale assumptions rising" in joined
    assert "rollback" in joined
    assert report["next_actions"]


def test_velocity_acceleration_and_departments():
    samples = []
    for dept, scores in (("arena", [0.5, 0.51, 0.55, 0.65]),
                         ("home", [0.6, 0.6, 0.6, 0.6])):
        for i, score in enumerate(scores):
            samples.append(VelocitySample(
                at=T0 + i * 2 * DAY, capability=score,
                department=dept))
    report = evolution_velocity_report(samples, now=T0 + 30 * DAY)
    assert report["departments"]["arena"]["verdict"] in (
        "evolving", "static_regression")
    assert report["departments"]["home"]["verdict"] == \
        "static_regression"
    accel = evolution_velocity_report(
        _samples([0.5, 0.51, 0.52, 0.6, 0.75]), now=T0 + 8 * DAY)
    assert accel["acceleration_per_day2"] > 0


def test_velocity_from_ladder_entries_adapter():
    entries = [
        {"recorded_at": T0 + i * 3 * DAY, "capability_score": 0.6,
         "missions_total": 10 + i * 2, "stale_assumptions": 2,
         "adoption_lag_days_mean": 4.0,
         "claim_level": "local_slice_only"}
        for i in range(4)]
    report = velocity_from_ladder_entries(entries, now=T0 + 9 * DAY)
    assert report["source"] == "capability_ladder_ledger"
    assert report["claim_level"] == "local_slice_only"
    # Flat mean, growing mission set -> adjusted evolution.
    assert report["difficulty_latest"] > report["difficulty_first"]
    assert report["verdict"] == "evolving"
    dept = TechRadarDepartment()
    assert dept.velocity_from_ladder(entries, now=T0 + 9 * DAY)[
        "verdict"] == "evolving"
    assert dept.evolution_velocity(
        _samples([0.5, 0.6]), now=T0 + 2 * DAY)["samples"] == 2
