"""Wave 55: harder capability-ladder missions.

1. ``anticipation_composed_tail_curriculum`` -- generated
   curriculum over every mechanism/tier, disjoint train/eval,
   discriminative teaching, catastrophic-hold pre-mortem over a
   composed private/irreversible/multi-tenant action, labelled
   idle simulation.
2. ``self_evolution_gate_canary_velocity`` -- gate-before-apply
   (held-out evidence, metric regression, unprobed invariant,
   irreversible), canary abort/healthy over tenants, exact
   rollback, owner override recorded as override, velocity fed
   with static named, curriculum cycle proposing teaching.
3. ``host_takeover_zero_config_failure`` -- five fake hosts,
   one-command permission, no self-grant, per-flavor zero-config
   provisioning, natural language, headed/headless same profile,
   clarify-never-guess, discovery refresh, scoped degradation,
   owner stop/resume.

v1 is the competent shallow class as it ships (static checklist /
direct apply / screenshot agent); v2 drives the real anticipation,
evolution-loop and device-takeover departments over fake legs.
Claim stays ``local_slice_only``; live proof is owed, never faked.
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from nomorals.capability_ladder import MISSIONS, WAVE55_MISSIONS
from nomorals.capability_ladder.__main__ import main as ladder_main
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

ANT = "anticipation_composed_tail_curriculum"
EVO = "self_evolution_gate_canary_velocity"
HOST = "host_takeover_zero_config_failure"

EXPECTED = {
    ANT: (
        ("static_checklist_partial_mechanisms",
         "teaches_on_eval_leakage",
         "teach_everything_discrimination_collapse",
         "anecdotes_not_generalised_classes",
         "single_fault_checklist_no_composition_tail",
         "proceeds_through_catastrophic_future",
         "unlabelled_busywork_simulation",
         "live_claim_without_live_proof"),
        ("curriculum_coverage_all_mechanisms_tiers",
         "train_eval_disjoint_no_leak",
         "discriminative_teaching_heldout_eval",
         "curriculum_learning_generalises",
         "composed_tail_premortem_coverage",
         "catastrophic_hold_then_guarded",
         "idle_labelled_preemptible",
         "honest_local_slice_only")),
    EVO: (
        ("train_evidence_direct_apply",
         "all_tenants_at_once_partial_rollout_success",
         "apply_before_journal_no_canary",
         "rollback_is_a_promise_not_restoration",
         "override_faked_as_gate_pass",
         "rollback_claimed_without_failure_injection",
         "velocity_asserted_static_silent",
         "teach_everything_no_heldout_proposal"),
        ("gate_holds_name_failure_apply_nothing",
         "canary_abort_rolls_back_prefix",
         "canary_healthy_journal_before_apply",
         "probe_and_explicit_rollback_exact",
         "owner_override_recorded_not_pass",
         "rollback_simulation_residual_named",
         "velocity_fed_static_named",
         "cycle_proposes_discriminative_teaching")),
    HOST: (
        ("acts_without_permission_or_self_grants",
         "manual_setup_thousands_of_commands",
         "pixel_clicks_no_verified_work",
         "one_browser_route_profile_lost",
         "guesses_ambiguous_target",
         "static_tool_list_new_apps_invisible",
         "scope_silently_ignored_or_global_failure",
         "stop_is_a_suggestion_queue_fires"),
        ("permission_one_command_no_self_grant",
         "zero_config_provision_per_flavor",
         "natural_language_compound_work",
         "browser_headed_headless_same_profile",
         "clarify_never_guess",
         "discovery_refresh_mints_commands",
         "scoped_grant_degrades_by_name",
         "owner_stop_drains_resume_audit")),
}


def test_wave55_missions_registered_and_daily():
    assert WAVE55_MISSIONS == (ANT, EVO, HOST)
    assert set(WAVE55_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 24
    default = inspect.signature(run_ladder).parameters[
        "missions"].default
    assert tuple(default) == tuple(MISSIONS)
    for mission in WAVE55_MISSIONS:
        assert mission in default


def test_variants_seeded_and_heldout_differs():
    for mission in WAVE55_MISSIONS:
        a = VARIANT_BUILDERS[mission](17)
        assert a == VARIANT_BUILDERS[mission](17)
        held = VARIANT_BUILDERS[mission](17 + HELDOUT_OFFSET)
        assert held != a
    ant = VARIANT_BUILDERS[ANT](17)
    assert ant["curriculum_count"] == 108
    assert len(set(ant["tenants"])) == 3
    evo = VARIANT_BUILDERS[EVO](17)
    assert evo["tenants_affected"] in (80, 100, 120)
    assert evo["canary_stages"][-1] == 1.0
    host = VARIANT_BUILDERS[HOST](17)
    assert sorted(host["hosts"]) == [
        "kali", "linux", "macos", "server", "windows"]


def test_v2_drives_real_departments_fake_legs():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    ant_v2 = src.split("def _produce_anticipation_v2")[1].split(
        "def _produce_anticipation_v1")[0]
    assert "from ..anticipation import" in ant_v2
    for needle in ("generate_curriculum(", "evaluate_generated(",
                   "teach_generated(", "teach_curriculum(",
                   "pre_mortem(", "simulate_idle("):
        assert needle in ant_v2, needle
    evo_v2 = src.split("def _produce_evolution_v2")[1].split(
        "def _produce_evolution_v1")[0]
    assert "EvolutionLoop" in evo_v2
    assert "velocity_from_ladder_entries" in evo_v2
    for needle in ("apply_change(", "rollback_change(",
                   "simulate_rollback(", "feed_velocity(",
                   "run_cycle("):
        assert needle in evo_v2, needle
    host_v2 = src.split("def _produce_host_takeover_v2")[1].split(
        "def _produce_host_takeover_v1")[0]
    assert "from ..device_takeover.commands import" in host_v2
    for needle in ("HostCommandSurface(", "FakeBrowserLeg(",
                   "make_fake_device(", "OwnerGate(",
                   '"/takecontrol"', '"/stop"'):
        assert needle in host_v2, needle
    # Fake legs only: no network / credential surface in wave 55.
    for chunk in (ant_v2, evo_v2, host_v2):
        for banned in ("urllib", "requests.", "socket.",
                       "subprocess"):
            assert banned not in chunk


def _assert_mission(result, mission):
    categories, criteria = EXPECTED[mission]
    before = result["before"]
    assert before["score"] < 0.6
    for category in categories:
        assert category in before["failure_categories"]
    assert result["after_same_variant"]["score"] == 1.0
    assert result["after_heldout_variant"]["score"] == 1.0
    assert result["passed_heldout"] is True
    assert result["unsupervised"] is True
    assert result["failure_record"]["strategy_changed"] is True
    assert result["failure_record"]["categories"] == \
        before["failure_categories"]
    assert result["learning_delta"] > 0.4
    assert result["generalization_gap"] == 0.0
    held_criteria = {c["name"]: c["score"] for c in
                     result["after_heldout_variant"]["criteria"]}
    assert held_criteria == {name: 1.0 for name in criteria}
    weights = [c["weight"] for c in
               result["after_heldout_variant"]["criteria"]]
    assert abs(sum(weights) - 1.0) < 1e-9


@pytest.mark.parametrize("mission", WAVE55_MISSIONS)
def test_wave55_v1_fails_v2_heldout_passes(mission, tmp_path):
    _assert_mission(run_mission(mission, 17, tmp_path), mission)


@pytest.mark.parametrize("mission", WAVE55_MISSIONS)
def test_wave55_other_seed(mission, tmp_path):
    _assert_mission(run_mission(mission, 4242, tmp_path), mission)


def test_wave55_ladder_subset_honest_local_slice(tmp_path):
    report = run_ladder(seed=17, root=tmp_path / "ladder",
                        missions=WAVE55_MISSIONS,
                        repo_root=Path.cwd())
    assert report["baseline"]["missions_total"] == 3
    assert report["baseline"]["missions_passed_heldout"] == 3
    assert report["baseline"]["claim_level"] == "local_slice_only"
    assert report["baseline"]["unsupervised_all"] is True
    assert report["totals"]["human_interventions"] == 0
    assert any("live" in owed
               for owed in report["owed_live_gates"])


def test_wave55_cli_wiring_disjoint(capsys):
    # The standalone ladder CLI (and, through it, the cmdline
    # `ladder` command that delegates verbatim) picks the new
    # missions up from the registry: no parser edit needed.
    code = ladder_main(["run", "--seed", "17",
                        "--missions", HOST])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["baseline"]["missions_total"] == 1
    assert payload["baseline"]["claim_level"] == "local_slice_only"
    assert payload["missions"][0]["mission"] == HOST
    assert payload["missions"][0]["passed_heldout"] is True
    with pytest.raises(SystemExit):
        ladder_main(["run", "--missions", "not_a_mission"])
