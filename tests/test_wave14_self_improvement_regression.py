"""Wave-14 self_improvement: regression guard, canary, wiring."""

from __future__ import annotations

from nomorals.self_improvement import department as dept
from nomorals.self_improvement.experiments import regression
from nomorals.self_improvement.experiments.regression import (
    GoldenCase,
    RegressionSuite,
    canary_decision,
)


def _suite():
    return RegressionSuite([
        GoldenCase("reasoning", baseline=0.90, weight=2.0),
        GoldenCase("freedom", baseline=0.85, category="freedom"),
        GoldenCase("latency", baseline=100.0, tolerance=5.0,
                   maximize=False),
    ])


def test_pass_regress_unverified_are_distinct():
    suite = _suite()
    assert suite.evaluate(
        {"reasoning": 0.91, "freedom": 0.85,
         "latency": 98.0}).verdict == "pass"
    regressed = suite.evaluate(
        {"reasoning": 0.70, "freedom": 0.85, "latency": 100.0})
    assert regressed.verdict == "regress"
    assert regressed.regressed == ["reasoning"]
    assert regressed.forgetting_index > 0
    missing = suite.evaluate({"reasoning": 0.99})
    assert missing.verdict == "unverified" and not missing.ok
    assert set(missing.missing) == {"freedom", "latency"}
    assert RegressionSuite().evaluate({}).verdict == "unverified"


def test_baseline_ratchet_and_persistence(tmp_path):
    suite = _suite()
    changed = suite.update_baselines(
        {"reasoning": 0.95, "freedom": 0.80})
    assert changed == ["reasoning"]  # never ratchets down
    path = suite.save(tmp_path / "suite.json")
    loaded = RegressionSuite.load(path)
    assert loaded.stats()["cases"] == 3
    assert loaded.evaluate(
        {"reasoning": 0.95, "freedom": 0.85,
         "latency": 100.0}).verdict == "pass"
    path.write_text("{corrupt", encoding="utf-8")
    rebuilt = RegressionSuite.load(path)
    assert rebuilt.stats()["cases"] == 0
    assert rebuilt.evaluate({}).verdict == "unverified"
    assert any("quarantined" in item for item in rebuilt.recovery)
    assert regression.SUITE_SCHEMA == 1


def test_canary_decisions_and_owner_force():
    suite = _suite()
    passing = suite.evaluate(
        {"reasoning": 0.92, "freedom": 0.86, "latency": 99.0})
    assert canary_decision(passing, candidate_score=0.92,
                           champion_score=0.90).decision == "promote"
    assert canary_decision(passing, candidate_score=0.89,
                           champion_score=0.90).decision == "hold"
    regressed = suite.evaluate(
        {"reasoning": 0.60, "freedom": 0.85, "latency": 100.0})
    assert canary_decision(regressed, candidate_score=0.99,
                           champion_score=0.10).decision == "rollback"
    forced = canary_decision(regressed, owner_force=True)
    assert forced.decision == "promote" and forced.forced


def test_department_wiring_health_qa_tool():
    for name in ("experiments", "search", "regression"):
        assert dept.SPECIALISTS[name]["module"].startswith(
            "nomorals.self_improvement.experiments.")
    health = dept.health()
    assert health["experiments"]["specialists"] == [
        "experiments", "search", "regression"]
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"experiments-champion", "search-finds-optimum",
            "regression-forgetting-visible"} <= names
    assert "experiments" in dept.TOOL_SPEC["actions"]
