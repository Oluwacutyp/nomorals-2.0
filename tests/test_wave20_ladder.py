"""Wave 20 builder C: evolution-velocity ledger + harder missions.

A static system is a named regression: the append-only run-history
ledger measures capability delta per elapsed time (like-for-like on
common missions), missions added, stale-assumption count and
tech-adoption lag, and refuses to call silence evolution.  The three
new missions combine wave-18/19 failure classes in seeded
combinations: multi-route parity exactly-once under route failure +
live-edit limits, polyglot/work-kind routing under GIL/blocking
wedge + owner latency, and tech-radar stale-assumption adoption with
canary/rollback.  Claim ceiling stays local_slice_only throughout.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from nomorals.capability_ladder import (MISSIONS, WAVE20_MISSIONS,
                                        EvolutionError, default_state_dir,
                                        ledger_path, load_history,
                                        record_run, run_ladder,
                                        velocity_report)
from nomorals.capability_ladder.variants import VARIANT_BUILDERS

REPO = Path(__file__).resolve().parents[1]
DAY = 86400.0
T0 = 1_800_000_000.0


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    root = tmp_path_factory.mktemp("ladder20")
    return run_ladder(seed=17, root=root, repo_root=REPO, keep_root=True)


def _fake_report(scores, *, seed=17, claim="local_slice_only"):
    missions = [{
        "mission": name,
        "passed_heldout": score >= 0.999,
        "after_heldout_variant": {"score": score},
    } for name, score in scores.items()]
    mean = round(sum(scores.values()) / len(scores), 4)
    return {
        "seed": seed, "generated_at": T0,
        "baseline": {"claim_level": claim,
                     "after_heldout_mean_score": mean,
                     "before_mean_score": 0.4,
                     "learning_delta_mean": round(mean - 0.4, 4)},
        "missions": missions,
        "totals": {"human_interventions": 0},
    }


# ------------------------------------------------------- harder missions

def test_ten_missions_wave20_three_included(report):
    assert [m["mission"] for m in report["missions"]] == list(MISSIONS)
    assert len(MISSIONS) == 21
    assert set(WAVE20_MISSIONS) <= set(MISSIONS)
    assert report["baseline"]["missions_passed_heldout"] == 21
    assert report["baseline"]["missions_total"] == 21
    assert report["baseline"]["claim_level"] == "local_slice_only"
    assert report["baseline"]["after_heldout_mean_score"] == 1.0
    assert report["baseline"]["before_mean_score"] < 0.5
    assert report["totals"]["human_interventions"] == 0


def test_wave20_missions_shallow_fails_learned_passes(report):
    by_name = {m["mission"]: m for m in report["missions"]}
    for name in WAVE20_MISSIONS:
        mission = by_name[name]
        assert mission["before"]["score"] < 0.5, name
        assert mission["before"]["failure_categories"], name
        assert mission["after_same_variant"]["score"] == 1.0, name
        assert mission["after_heldout_variant"]["score"] == 1.0, name
        assert mission["learning_delta"] > 0.5, name
        assert mission["generalization_gap"] == 0.0, name
        assert mission["failure_record"]["strategy_changed"], name
        assert mission["unsupervised"], name


def test_wave20_variants_seeded_and_heldout_differs():
    for name in WAVE20_MISSIONS:
        build = VARIANT_BUILDERS[name]
        assert build(17) == build(17), name
        assert build(17) != build(17 + 100_003), name
    # Failure combinations rotate with the seed, not fixed.
    plans = {tuple(sorted(VARIANT_BUILDERS[
        "multi_route_parity_exactly_once"](seed)["failure_plan"]))
        for seed in range(20)}
    assert len(plans) > 3
    wedges = {VARIANT_BUILDERS["polyglot_workkind_owner_latency"](
        seed)["wedged_job"] for seed in range(20)}
    assert len(wedges) > 1


def test_wave20_missions_generalise_to_fresh_seed(tmp_path):
    other = run_ladder(seed=4242, root=tmp_path / "s4242",
                       missions=WAVE20_MISSIONS, repo_root=REPO)
    assert other["baseline"]["missions_passed_heldout"] == 3
    assert all(m["learning_delta"] > 0.5 for m in other["missions"])
    assert all(m["generalization_gap"] == 0.0 for m in other["missions"])


def test_wave20_artifacts_are_real(report):
    root = Path(report["work_root"])
    route = root / "multi_route_parity_exactly_once" / \
        "after_heldout_variant"
    visible = [json.loads(line) for line in
               (route / "visible.jsonl").read_text(
                   encoding="utf-8").splitlines()]
    by_pair = {}
    for copy in visible:
        by_pair.setdefault((copy["surface"], copy["message_id"]),
                           []).append(copy["text"])
    assert all(len(texts) == 1 for texts in by_pair.values())
    for (_surface, mid), texts in by_pair.items():
        other = [t[0] for (s, m), t in by_pair.items() if m == mid]
        assert len(set(other)) == 1  # parity: same final text
    log = [json.loads(line) for line in
           (route / "delivery_log.jsonl").read_text(
               encoding="utf-8").splitlines()]
    assert any(r["outcome"] == "deduped" for r in log)
    assert all(r["idempotency_key"] for r in log)

    work = root / "polyglot_workkind_owner_latency" / \
        "after_heldout_variant"
    schedule = json.loads((work / "schedule.json").read_text(
        encoding="utf-8"))
    assert schedule["runtime"]["chosen_runtime"] in (
        "c-native", "python-process")
    assert schedule["runtime"]["probe"]
    assert all(j["finish"] is not None for j in schedule["jobs"])
    assert {j["lane"] for j in schedule["jobs"]} == {
        "owner_lane", "cpu_process_pool", "io_pool"}
    assert any(j["attempts"] == 2 for j in schedule["jobs"])

    adopt = root / "tech_radar_stale_adoption_rollback" / \
        "after_heldout_variant"
    adoption = json.loads((adopt / "adoption_log.json").read_text(
        encoding="utf-8"))
    assert "shiny-batch-v9" in adoption["rejected"]
    assert "shiny-batch-v9" not in adoption["adopted"]
    assert "beta-edit-streaming" in adoption["watchlist"]
    assert adoption["stale_remaining"] == 1  # single-route-enough
    assert adoption["adoption_lags_days"]
    assert (adopt / "rollback" / "config.json").exists()
    steps = adoption["steps"]
    assert steps.index("snapshot") < steps.index("adopt")
    assert "rollback_proven" in steps


# --------------------------------------------------- evolution velocity

def test_ledger_under_nm_home_state_dir(tmp_path):
    assert default_state_dir(tmp_path) == \
        tmp_path / "state" / "capability_ladder"
    assert ledger_path(nm_home=tmp_path).name == \
        "capability_ladder_history.jsonl"
    entry = record_run(_fake_report({"a": 1.0}), nm_home=tmp_path,
                       recorded_at=T0)
    assert Path(entry["ledger_path"]).exists()
    assert "state/capability_ladder" in entry["ledger_path"]


def test_record_append_only_hash_chained(tmp_path):
    state = tmp_path / "state"
    first = record_run(_fake_report({"a": 0.5, "b": 0.5}),
                       state_dir=state, recorded_at=T0)
    path = Path(first["ledger_path"])
    first_line = path.read_text(encoding="utf-8")
    second = record_run(_fake_report({"a": 1.0, "b": 1.0}),
                        state_dir=state, recorded_at=T0 + DAY)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0] == first_line.strip()  # never rewritten
    assert second["prev_sha256"] == first["entry_sha256"]
    history = load_history(state)
    assert len(history["entries"]) == 2 and not history["corrupt"]
    velocity = velocity_report(state, now=T0 + DAY)
    assert velocity["integrity"]["chain_ok"]
    assert velocity["integrity"]["trustworthy"]


def test_velocity_evolving_delta_per_day(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 0.5, "b": 0.5}), state_dir=state,
               recorded_at=T0, stale_assumptions=3,
               adoption_lags_days=[10.0, 20.0])
    record_run(_fake_report({"a": 1.0, "b": 1.0}), state_dir=state,
               recorded_at=T0 + 10 * DAY, stale_assumptions=1,
               adoption_lags_days=[4.0])
    velocity = velocity_report(state, now=T0 + 10 * DAY)
    assert velocity["verdict"] == "evolving"
    assert velocity["capability_delta"] == 0.5
    assert velocity["capability_delta_per_day"] == pytest.approx(0.05)
    assert velocity["elapsed_days"] == 10.0
    assert velocity["stale_assumptions"] == 1
    assert velocity["stale_assumption_delta"] == -2
    assert velocity["adoption_lag_days_mean"] == 4.0
    assert velocity["claim_level"] == "local_slice_only"


def test_velocity_missions_added_is_evolution_at_flat_mean(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 1.0, "b": 1.0}), state_dir=state,
               recorded_at=T0)
    # Harder instrument: new mission added and passed, mean flat.
    record_run(_fake_report({"a": 1.0, "b": 1.0, "harder": 1.0}),
               state_dir=state, recorded_at=T0 + 5 * DAY)
    velocity = velocity_report(state, now=T0 + 5 * DAY)
    assert velocity["verdict"] == "evolving"
    assert velocity["missions_added_total"] == 1
    assert velocity["new_missions"] == ["harder"]
    assert velocity["capability_delta"] == 0.0


def test_velocity_dropped_missions_cannot_fake_rise(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 1.0, "hard": 0.0}), state_dir=state,
               recorded_at=T0)
    record_run(_fake_report({"a": 1.0}), state_dir=state,
               recorded_at=T0 + DAY)
    velocity = velocity_report(state, now=T0 + 30 * DAY,
                               window_days=14)
    assert velocity["capability_delta"] == 0.0  # common missions only
    assert velocity["dropped_missions"] == ["hard"]
    assert velocity["verdict"] == "static_regression"


def test_velocity_static_is_named_regression(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 1.0}), state_dir=state, recorded_at=T0)
    record_run(_fake_report({"a": 1.0}), state_dir=state,
               recorded_at=T0 + 20 * DAY)
    velocity = velocity_report(state, now=T0 + 20 * DAY, window_days=14)
    assert velocity["verdict"] == "static_regression"
    assert velocity["static_days"] == 20.0
    assert velocity["static_regression_at"] == T0 + 14 * DAY
    assert any("static" in r for r in velocity["reasons"])
    assert velocity["next_actions"]


def test_velocity_no_improvement_yet_projects_trip_date(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 1.0}), state_dir=state, recorded_at=T0)
    record_run(_fake_report({"a": 1.0}), state_dir=state,
               recorded_at=T0 + 3 * DAY)
    velocity = velocity_report(state, now=T0 + 3 * DAY, window_days=14)
    assert velocity["verdict"] == "no_improvement_yet"
    assert velocity["static_regression_at"] == T0 + 14 * DAY


def test_velocity_regressing_and_insufficient(tmp_path):
    state = tmp_path / "state"
    empty = velocity_report(state, now=T0)
    assert empty["verdict"] == "insufficient_history"
    record_run(_fake_report({"a": 1.0}), state_dir=state, recorded_at=T0)
    assert velocity_report(state, now=T0)["verdict"] == \
        "insufficient_history"
    record_run(_fake_report({"a": 0.5}), state_dir=state,
               recorded_at=T0 + DAY)
    velocity = velocity_report(state, now=T0 + DAY)
    assert velocity["verdict"] == "regressing"
    assert velocity["capability_delta"] == -0.5


def test_velocity_stale_and_lag_inputs_named(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 0.5}), state_dir=state, recorded_at=T0,
               stale_assumptions=1, adoption_lags_days=[2.0])
    record_run(_fake_report({"a": 1.0}), state_dir=state,
               recorded_at=T0 + DAY, stale_assumptions=4,
               adoption_lags_days=[40.0])
    velocity = velocity_report(state, now=T0 + DAY, window_days=14)
    assert velocity["stale_assumption_delta"] == 3
    assert any("stale-assumption count rose" in r
               for r in velocity["reasons"])
    assert any("adoption lag" in r for r in velocity["reasons"])
    # Fresher caller inputs override recorded ones.
    fresh = velocity_report(state, now=T0 + DAY, stale_assumptions=0,
                            adoption_lags_days=[1.0])
    assert fresh["stale_assumptions"] == 0
    assert fresh["adoption_lag_days_mean"] == 1.0


def test_corrupt_ledger_named_and_append_refused(tmp_path):
    state = tmp_path / "state"
    entry = record_run(_fake_report({"a": 1.0}), state_dir=state,
                       recorded_at=T0)
    with Path(entry["ledger_path"]).open("a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    history = load_history(state)
    assert history["corrupt"] and history["corrupt"][0]["line"] == 2
    velocity = velocity_report(state, now=T0)
    assert not velocity["integrity"]["trustworthy"]
    with pytest.raises(EvolutionError):
        record_run(_fake_report({"a": 1.0}), state_dir=state,
                   recorded_at=T0 + DAY)


def test_tampered_history_breaks_chain(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 0.5}), state_dir=state, recorded_at=T0)
    entry = record_run(_fake_report({"a": 0.5}), state_dir=state,
                       recorded_at=T0 + DAY)
    path = Path(entry["ledger_path"])
    lines = path.read_text(encoding="utf-8").splitlines()
    forged = json.loads(lines[0])
    forged["capability_score"] = 1.0
    forged["mission_scores"] = {"a": 1.0}
    lines[0] = json.dumps(forged, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    velocity = velocity_report(state, now=T0 + DAY)
    assert not velocity["integrity"]["chain_ok"]
    assert not velocity["integrity"]["trustworthy"]


def test_record_rejects_fake_scores(tmp_path):
    with pytest.raises(EvolutionError):
        record_run(_fake_report({"a": 1.5}), state_dir=tmp_path,
                   recorded_at=T0)
    with pytest.raises(EvolutionError):
        record_run({"baseline": {}, "missions": []},
                   state_dir=tmp_path, recorded_at=T0)


def test_run_ladder_records_history_when_state_dir_passed(tmp_path):
    state = tmp_path / "nm" / "state" / "capability_ladder"
    first = run_ladder(seed=17, root=tmp_path / "r1",
                       missions=WAVE20_MISSIONS[:1], repo_root=REPO,
                       history_state_dir=state, recorded_at=T0,
                       stale_assumptions=1, adoption_lags_days=[6.0])
    assert first["evolution"]["recorded"]["missions_total"] == 1
    assert first["evolution"]["velocity"]["verdict"] == \
        "insufficient_history"
    assert first["baseline"]["claim_level"] == "local_slice_only"
    # Second run, harder instrument (all three wave-20 missions).
    second = run_ladder(seed=17, root=tmp_path / "r2",
                        missions=WAVE20_MISSIONS, repo_root=REPO,
                        history_state_dir=state,
                        recorded_at=T0 + 2 * DAY, stale_assumptions=1,
                        adoption_lags_days=[3.0])
    velocity = second["evolution"]["velocity"]
    assert velocity["verdict"] == "evolving"
    assert velocity["missions_added_total"] == 2
    assert len(load_history(state)["entries"]) == 2


def test_velocity_and_history_cli_exit_codes(tmp_path):
    state = tmp_path / "state"
    record_run(_fake_report({"a": 0.5}), state_dir=state, recorded_at=T0)
    record_run(_fake_report({"a": 1.0}), state_dir=state,
               recorded_at=T0 + DAY)
    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder", "velocity",
         "--state-dir", str(state), "--now", str(T0 + DAY)],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["verdict"] == "evolving"

    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder", "velocity",
         "--state-dir", str(state), "--now", str(T0 + 60 * DAY)],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["verdict"] == "static_regression"

    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder", "history",
         "--state-dir", str(state)],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert len(json.loads(proc.stdout)["entries"]) == 2
