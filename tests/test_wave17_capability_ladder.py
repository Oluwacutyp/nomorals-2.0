"""Wave 17 capability ladder: vertical proof, not score theatre.

Runs the real ladder (files, subprocess test runs, concurrent rooms,
patch+rollback, crash/resume) in isolated tmp roots and checks the
honesty gates: mock is unverified, department scores carry weight 0,
unsupervised means zero interventions, learning requires a changed
strategy.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from nomorals.capability_ladder import (MISSIONS, ClaimError, provider_gate,
                                        run_ladder, validate_claims)
from nomorals.capability_ladder.variants import VARIANT_BUILDERS

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    root = tmp_path_factory.mktemp("ladder")
    return run_ladder(seed=17, root=root, department_score=0.99,
                      repo_root=REPO, keep_root=True)


def test_all_four_missions_run_end_to_end(report):
    assert [m["mission"] for m in report["missions"]] == list(MISSIONS)
    for mission in report["missions"]:
        for key in ("before", "after_same_variant", "after_heldout_variant"):
            attempt = mission[key]
            assert attempt["criteria"], mission["mission"]
            assert attempt["ledger"]["wall_s"] >= 0
            assert attempt["ledger"]["subprocess_calls"] >= 0
        # Real artifacts on disk, not just numbers.
        root = Path(report["work_root"]) / mission["mission"]
        assert any(root.rglob("*.*"))


def test_baseline_scores_and_learning_delta_are_measured(report):
    for mission in report["missions"]:
        assert mission["before"]["score"] < 1.0, mission["mission"]
        assert mission["before"]["failure_categories"], mission["mission"]
        assert mission["after_heldout_variant"]["score"] == 1.0
        assert mission["learning_delta"] > 0
        failure = mission["failure_record"]
        assert failure["strategy_changed"]
        assert failure["categories"] == mission["before"]["failure_categories"]
    baseline = report["baseline"]
    assert baseline["missions_passed_heldout"] == 24
    assert baseline["learning_delta_mean"] > 0


def test_unsupervised_means_zero_interventions(report):
    assert report["totals"]["human_interventions"] == 0
    assert report["baseline"]["unsupervised_all"] is True
    assert all(m["unsupervised"] for m in report["missions"])


def test_mock_provider_is_unverified_and_caps_claim(report):
    assert report["gates"]["provider"]["status"] == "unverified"
    assert report["baseline"]["claim_level"] == "local_slice_only"
    assert report["owed_live_gates"]


def test_department_score_never_counts_toward_capability(report):
    assert report["substrate_context"] == {
        "department_score": 0.99, "weight_in_capability": 0}
    assert report["allocation_policy"]["vertical_capability_slices"] == 0.70
    assert report["allocation_policy"]["substrate"] == 0.30
    inflated = copy.deepcopy(report)
    inflated["substrate_context"]["weight_in_capability"] = 0.5
    with pytest.raises(ClaimError):
        validate_claims(inflated)


def test_claim_guard_rejects_live_claim_from_mock(report):
    inflated = copy.deepcopy(report)
    inflated["baseline"]["claim_level"] = "live_capability"
    with pytest.raises(ClaimError):
        validate_claims(inflated)


def test_claim_guard_rejects_pass_with_intervention(report):
    inflated = copy.deepcopy(report)
    inflated["missions"][0]["after_heldout_variant"]["ledger"][
        "human_interventions"] = 1
    with pytest.raises(ClaimError):
        validate_claims(inflated)


def test_claim_guard_rejects_delta_without_strategy_change(report):
    inflated = copy.deepcopy(report)
    inflated["missions"][0]["failure_record"]["strategy_changed"] = False
    with pytest.raises(ClaimError):
        validate_claims(inflated)


def test_provider_gate_requires_fresh_live_probe():
    env = {"OPENAI_API_KEY": "present-but-never-read"}
    assert provider_gate(env=env)["status"] == "unverified"
    stale = {"provider": "x", "model": "y", "ok": True,
             "checked_at": time.time() - 7200}
    assert provider_gate(stale, env=env)["status"] == "unverified"
    fresh = {"provider": "x", "model": "y", "ok": True,
             "checked_at": time.time()}
    gate = provider_gate(fresh, env=env)
    assert gate["status"] == "verified_live"
    assert gate["claim_ceiling"] == "live_capability"


def test_variants_are_seeded_and_heldout_differs():
    for mission, build in VARIANT_BUILDERS.items():
        assert build(17) == build(17), mission  # deterministic
        assert build(17) != build(17 + 100_003), mission  # held-out differs


def test_different_seed_still_passes_heldout(tmp_path):
    other = run_ladder(seed=4242, root=tmp_path / "s4242", repo_root=REPO)
    assert other["baseline"]["missions_passed_heldout"] == 24
    assert other["baseline"]["learning_delta_mean"] > 0


def test_deployment_smoke_gate_passes(report):
    smoke = report["gates"]["deployment_smoke"]
    assert smoke["status"] == "pass", smoke


def test_report_is_json_able(report):
    json.dumps(report)


def test_cli_standalone(tmp_path):
    out = tmp_path / "baseline.json"
    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder", "run",
         "--seed", "17", "--out", str(out),
         "--missions", "multi_group_ops,long_horizon_recovery"],
        cwd=REPO, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["baseline"]["claim_level"] == "local_slice_only"
    assert payload["baseline"]["missions_passed_heldout"] == 2
    gates = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder", "gates", "--json"],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert gates.returncode == 0, gates.stderr
    assert json.loads(gates.stdout)["provider"]["status"] == "unverified"
