"""Wave 21 builder D: harder ladder missions + schedule readiness.

Three combination missions beyond wave 20's ten: stranger onboarding
+ graduated moderation + silent-roster truth + duplicate delivery;
deployment crash mid-promotion + rollback + root-cause fix + honest
velocity; suite-failure causal clustering + root-cause heal that
generalises (quarantine is not a fix).  Plus live-schedule readiness
code-side: daily job spec / dry-run installer / daily-run with
velocity alert exit 2, feeding tech-radar stale/lag inputs when
present.  No real schedule is installed, no traffic; claim ceiling
stays local_slice_only throughout.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from nomorals.capability_ladder import (
    MISSIONS,
    WAVE21_MISSIONS,
    build_daily_job_spec,
    daily_run,
    install_schedule,
    load_history,
    load_tech_radar_inputs,
    record_run,
    run_ladder,
)
from nomorals.capability_ladder.variants import VARIANT_BUILDERS

REPO = Path(__file__).resolve().parents[1]
DAY = 86400.0
T0 = 1_800_000_000.0


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    root = tmp_path_factory.mktemp("ladder21")
    return run_ladder(seed=17, root=root, repo_root=REPO, keep_root=True)


# ------------------------------------------------------- harder missions

def test_thirteen_missions_wave21_three_included(report):
    assert [m["mission"] for m in report["missions"]] == list(MISSIONS)
    assert len(MISSIONS) == 24
    assert set(WAVE21_MISSIONS) <= set(MISSIONS)
    assert report["baseline"]["missions_passed_heldout"] == 24
    assert report["baseline"]["missions_total"] == 24
    assert report["baseline"]["claim_level"] == "local_slice_only"
    assert report["baseline"]["after_heldout_mean_score"] == 1.0
    assert report["baseline"]["before_mean_score"] < 0.5
    assert report["totals"]["human_interventions"] == 0


def test_wave21_missions_shallow_fails_learned_passes(report):
    by_name = {m["mission"]: m for m in report["missions"]}
    for name in WAVE21_MISSIONS:
        mission = by_name[name]
        assert mission["before"]["score"] < 0.5, name
        assert mission["before"]["failure_categories"], name
        assert mission["after_same_variant"]["score"] == 1.0, name
        assert mission["after_heldout_variant"]["score"] == 1.0, name
        assert mission["learning_delta"] > 0.5, name
        assert mission["generalization_gap"] == 0.0, name
        assert mission["failure_record"]["strategy_changed"], name
        assert mission["unsupervised"], name


def test_wave21_variants_seeded_and_heldout_differs():
    for name in WAVE21_MISSIONS:
        build = VARIANT_BUILDERS[name]
        assert build(17) == build(17), name
        assert build(17) != build(17 + 100_003), name
    # Combinations rotate with the seed, not fixed.
    crashes = {VARIANT_BUILDERS["deployment_crash_rollback_velocity"](
        seed)["crash_at_step"] for seed in range(20)}
    assert len(crashes) > 1
    family_sets = {tuple(VARIANT_BUILDERS[
        "suite_failure_causal_heal_generalization"](seed)["families"])
        for seed in range(20)}
    assert len(family_sets) > 2
    thresholds = {tuple(t["spam_threshold"] for t in VARIANT_BUILDERS[
        "stranger_roster_moderation_parity"](seed)["tenants"])
        for seed in range(20)}
    assert len(thresholds) > 2


def test_wave21_missions_generalise_to_fresh_seed(tmp_path):
    other = run_ladder(seed=4242, root=tmp_path / "s4242",
                       missions=WAVE21_MISSIONS, repo_root=REPO)
    assert other["baseline"]["missions_passed_heldout"] == 3
    assert all(m["learning_delta"] > 0.5 for m in other["missions"])
    assert all(m["generalization_gap"] == 0.0 for m in other["missions"])
    assert other["baseline"]["claim_level"] == "local_slice_only"


def test_wave21_artifacts_are_real(report):
    root = Path(report["work_root"])
    roster_dir = (root / "stranger_roster_moderation_parity"
                  / "after_heldout_variant")
    roster = json.loads((roster_dir / "roster.json").read_text())
    spec = VARIANT_BUILDERS["stranger_roster_moderation_parity"](
        17 + 100_003)
    for tenant in spec["tenants"]:
        members = roster[tenant["tenant_id"]]["members"]
        # Silent members are in the roster despite never speaking.
        assert set(tenant["silent_members"]) <= set(members)
    decisions = [json.loads(line) for line in
                 (roster_dir / "decisions.jsonl").read_text().splitlines()]
    assert any(d["action"] == "duplicate_ignored" for d in decisions)
    assert any(d["moderation"] == "warn" for d in decisions)
    assert any(d["moderation"] == "mute" for d in decisions)

    deploy_dir = (root / "deployment_crash_rollback_velocity"
                  / "after_heldout_variant")
    assert (deploy_dir / "deploy_journal.crash.jsonl").exists()
    deploy_log = json.loads((deploy_dir / "deploy_log.json").read_text())
    assert "rollback_proven" in deploy_log["steps"]
    assert deploy_log["velocity_verdict"] == "evolving"
    history = load_history(deploy_dir / "state")
    assert len(history["entries"]) == 3 and not history["corrupt"]

    suite_dir = (root / "suite_failure_causal_heal_generalization"
                 / "after_heldout_variant")
    heal_log = json.loads((suite_dir / "heal_log.json").read_text())
    assert heal_log["suite_before"]["exit"] != 0
    assert heal_log["suite_after"]["exit"] == 0
    assert len(heal_log["clusters"]) == 3
    assert all(c["root_cause"] for c in heal_log["clusters"])


# ----------------------------------------------------- schedule readiness

def test_daily_job_spec_is_data_not_installation(tmp_path):
    spec = build_daily_job_spec(state_dir=tmp_path / "state",
                                repo_root=REPO)
    assert spec["schedule"]["cron"] == "17 3 * * *"
    assert spec["schedule"]["systemd_on_calendar"] == "*-*-* 03:17:00"
    assert "daily-run" in spec["argv"]
    assert "--state-dir" in spec["argv"]
    assert spec["installed"] is False
    assert spec["claim_level"] == "local_slice_only"
    assert "2" in spec["exit_codes"]
    assert not (tmp_path / "state").exists()  # building writes nothing
    with pytest.raises(ValueError):
        build_daily_job_spec(hour=24)


def test_installer_dry_run_default_writes_nothing(tmp_path):
    spec = build_daily_job_spec(state_dir=tmp_path / "state")
    target = tmp_path / "units"
    plan = install_schedule(spec, target_dir=target)
    assert plan["dry_run"] is True
    assert plan["installed"] is False
    assert plan["written"] == []
    assert not target.exists()
    assert "daily-run" in plan["crontab_line"]
    assert any("OnCalendar" in text
               for text in plan["systemd_units"].values())
    # Apply without an explicit target is refused, never guessed.
    with pytest.raises(ValueError):
        install_schedule(spec, apply=True)
    # Apply writes only files into the given dir; still not installed.
    applied = install_schedule(spec, target_dir=target, apply=True)
    assert applied["dry_run"] is False
    assert applied["installed"] is False
    assert len(applied["written"]) == 3
    assert all(Path(p).exists() for p in applied["written"])
    assert "systemctl" in " ".join(applied["operator_steps"])


def test_tech_radar_inputs_both_shapes_and_absence(tmp_path):
    absent = load_tech_radar_inputs(state_dir=tmp_path / "state",
                                    nm_home=tmp_path / "nm")
    assert absent["present"] is False
    assert absent["stale_assumptions"] is None  # never invented
    assert absent["adoption_lags_days"] is None

    direct = tmp_path / "inputs.json"
    direct.write_text(json.dumps(
        {"stale_assumptions": 3, "adoption_lags_days": [5, 15]}))
    loaded = load_tech_radar_inputs(direct)
    assert loaded["present"] is True
    assert loaded["stale_assumptions"] == 3
    assert loaded["adoption_lags_days"] == [5.0, 15.0]

    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps({
        "assumptions": [{"status": "stale"}, {"status": "active"},
                        {"status": "contradicted"},
                        {"status": "retired"}],
        "signals": [
            {"maturity": "stable", "available_days_ago": 10},
            {"maturity": "stable", "available_days_ago": 4,
             "adopted": True},
            {"maturity": "beta", "available_days_ago": 2},
            {"maturity": "experimental", "available_days_ago": 1}],
    }))
    loaded = load_tech_radar_inputs(raw)
    assert loaded["stale_assumptions"] == 2
    assert loaded["adoption_lags_days"] == [10.0]

    # State-dir convention is found without an explicit path.
    state = tmp_path / "state2"
    state.mkdir()
    (state / "tech_radar_inputs.json").write_text(json.dumps(
        {"stale_assumptions": 1, "adoption_lags_days": [7]}))
    loaded = load_tech_radar_inputs(state_dir=state,
                                    nm_home=tmp_path / "nm2")
    assert loaded["present"] is True
    assert loaded["stale_assumptions"] == 1


def _fake_report(scores):
    mean = round(sum(scores.values()) / len(scores), 4)
    return {
        "seed": 17, "generated_at": T0,
        "baseline": {"claim_level": "local_slice_only",
                     "after_heldout_mean_score": mean,
                     "before_mean_score": 0.4,
                     "learning_delta_mean": round(mean - 0.4, 4)},
        "missions": [{"mission": name, "passed_heldout": True,
                      "after_heldout_variant": {"score": score}}
                     for name, score in scores.items()],
        "totals": {"human_interventions": 0},
    }


def test_daily_run_alerts_exit2_then_evolving_exit0(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "tech_radar_inputs.json").write_text(json.dumps(
        {"stale_assumptions": 2, "adoption_lags_days": [6, 12]}))

    # First ever run: history too thin to claim evolution -> alert.
    payload, code = daily_run(
        seed=17, state_dir=state, repo_root=REPO,
        missions=["research_build_test"], recorded_at=T0)
    assert code == 2
    assert payload["alert"] is True
    assert payload["velocity"]["verdict"] == "insufficient_history"
    assert payload["tech_radar_inputs"]["present"] is True
    assert payload["velocity"]["stale_assumptions"] == 2
    assert payload["velocity"]["adoption_lag_days_mean"] == 9.0
    assert (state / "velocity_alert.json").exists()
    assert payload["claim_level"] == "local_slice_only"
    assert len(load_history(state)["entries"]) == 1

    # A harder mission added and passed on a later run is evolution:
    # exit 0 and the stale alert file is cleared, not left paging.
    payload, code = daily_run(
        seed=17, state_dir=state, repo_root=REPO,
        missions=["research_build_test", "multi_group_ops"],
        recorded_at=T0 + DAY)
    assert code == 0
    assert payload["alert"] is False
    assert payload["velocity"]["verdict"] == "evolving"
    assert not (state / "velocity_alert.json").exists()
    assert len(load_history(state)["entries"]) == 2


def test_daily_run_static_history_alerts(tmp_path):
    state = tmp_path / "state"
    # Flat history older than the window, then another flat run.
    record_run(_fake_report({"research_build_test": 1.0}),
               state_dir=state, recorded_at=T0 - 20 * DAY)
    payload, code = daily_run(
        seed=17, state_dir=state, repo_root=REPO,
        missions=["research_build_test"], recorded_at=T0)
    assert code == 2
    assert payload["velocity"]["verdict"] == "static_regression"
    assert (state / "velocity_alert.json").exists()


def test_cli_schedule_and_daily_run(tmp_path):
    def cli(*args):
        return subprocess.run(
            [sys.executable, "-m", "nomorals.capability_ladder", *args],
            cwd=REPO, capture_output=True, text=True, timeout=300)

    spec = cli("schedule-spec", "--state-dir", str(tmp_path / "s"))
    assert spec.returncode == 0
    assert json.loads(spec.stdout)["installed"] is False
    assert not (tmp_path / "s").exists()

    plan = cli("schedule-install", "--state-dir", str(tmp_path / "s"),
               "--target-dir", str(tmp_path / "units"))
    assert plan.returncode == 0
    assert json.loads(plan.stdout)["dry_run"] is True
    assert not (tmp_path / "units").exists()

    daily = cli("daily-run", "--state-dir", str(tmp_path / "s"),
                "--missions", "research_build_test")
    assert daily.returncode == 2  # insufficient history alerts
    payload = json.loads(daily.stdout)
    assert payload["alert"] is True
    assert payload["baseline"]["missions_total"] == 1
    assert (tmp_path / "s" / "velocity_alert.json").exists()
