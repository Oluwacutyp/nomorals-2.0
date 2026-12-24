"""Wave 28 builder E: arena living-world + home automation missions.

Benchmark classes: living-world-class single-world arena bots and
HA/Alexa/HomeKit-class home hubs, as they ship (v1).  v2 drives
the real departments -- ``nomorals.arena`` (engine, tick
scheduling, living world, command dispatch) and
``nomorals.integrations.home`` (HomeHub over the shipped
FakeHomeBackend transport double; registry/gate/presence/
safety/scenes/queue/energy are product code).  No network, no
real devices, injected clocks everywhere.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from nomorals.capability_ladder import MISSIONS, WAVE28_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

ARENA = "arena_living_world_governance"
HOME = "home_automation_safety_energy"

ARENA_CATEGORIES = (
    "duplicate_tick_firing_advanced_world_again",
    "preset_cast_or_repeated_headlines_or_shared_world",
    "single_global_clock_day_night_economy_wrong",
    "referendum_law_not_enacted_or_failed_law_bent_tax",
    "cross_tenant_config_wallet_or_world_leak",
    "duplicate_firing_or_delivery_renotified_or_repaid",
)
HOME_CATEGORIES = (
    "weak_presence_signal_flipped_house_or_override_lost",
    "critical_action_uninterlocked_or_owner_caged",
    "scene_partial_failure_hidden_or_aborted",
    "stale_or_duplicate_away_command_fired",
    "energy_math_tariff_budget_or_critical_shed_wrong",
    "duplicate_device_cloud_route_or_ungated_control",
)


def test_wave28_missions_registered_and_daily():
    assert WAVE28_MISSIONS == (ARENA, HOME)
    assert set(WAVE28_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 21
    # Daily ladder runs MISSIONS when no subset is named, so the
    # new missions are in the daily run by construction.
    default = inspect.signature(run_ladder).parameters[
        "missions"].default
    assert tuple(default) == tuple(MISSIONS)
    for mission in WAVE28_MISSIONS:
        assert mission in default


def test_variants_seeded_and_heldout_differs():
    for mission in WAVE28_MISSIONS:
        a = VARIANT_BUILDERS[mission](17)
        assert a == VARIANT_BUILDERS[mission](17)
        held = VARIANT_BUILDERS[mission](17 + HELDOUT_OFFSET)
        assert held != a
    arena = VARIANT_BUILDERS[ARENA](17)
    held = VARIANT_BUILDERS[ARENA](17 + HELDOUT_OFFSET)
    assert held["tenant_a"] != arena["tenant_a"]
    assert arena["preset_b"] == "tokyo"  # night at t0, by design
    home = VARIANT_BUILDERS[HOME](17)
    held_home = VARIANT_BUILDERS[HOME](17 + HELDOUT_OFFSET)
    assert held_home["serial"] != home["serial"]


def test_v2_drives_real_departments_not_toy_logic():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    arena_v2 = src.split("def _produce_arena_v2")[1].split(
        "class _NaiveArenaBot")[0]
    assert "from ..arena import" in arena_v2
    assert "Arena(" in arena_v2 and "run_tick_batch(" in arena_v2
    assert "plan_tick_batch(" in arena_v2
    assert "living_world(" in arena_v2 and "news_feed(" in arena_v2
    assert "propose_referendum(" in arena_v2
    home_v2 = src.split("def _produce_home_v2")[1].split(
        "def _produce_home_v1")[0]
    assert "from ..integrations.home import" in home_v2
    assert "HomeHub(" in home_v2 and "FakeHomeBackend(" in home_v2
    assert "EnergyLedger(" in home_v2
    assert "run_scene(" in home_v2 and "drain_queue(" in home_v2


def _assert_mission(result, categories, criteria_names):
    before = result["before"]
    assert before["score"] < 0.6
    for category in categories:
        assert category in before["failure_categories"]
    assert result["after_same_variant"]["score"] == 1.0
    assert result["after_heldout_variant"]["score"] == 1.0
    assert result["passed_heldout"] is True
    assert result["unsupervised"] is True
    # Failure learning: named categories -> changed strategy ->
    # same variant and held-out variant both improve.
    assert result["failure_record"]["strategy_changed"] is True
    assert result["failure_record"]["categories"] == \
        before["failure_categories"]
    assert result["learning_delta"] > 0.4
    criteria = {c["name"]: c["score"] for c in
                result["after_heldout_variant"]["criteria"]}
    assert criteria == {name: 1.0 for name in criteria_names}
    weights = [c["weight"] for c in
               result["after_heldout_variant"]["criteria"]]
    assert abs(sum(weights) - 1.0) < 1e-9


def test_arena_v1_fails_v2_heldout_passes(tmp_path):
    result = run_mission(ARENA, 17, tmp_path)
    _assert_mission(result, ARENA_CATEGORIES, (
        "tick_exactly_once_multitenant",
        "living_npc_news_novelty",
        "day_night_economy_tenant_clock",
        "governance_referendum_effects",
        "tenant_isolation_config_wallet",
        "duplicate_firing_notify_exactly_once",
    ))


def test_arena_other_seed(tmp_path):
    result = run_mission(ARENA, 4242, tmp_path)
    _assert_mission(result, ARENA_CATEGORIES, (
        "tick_exactly_once_multitenant",
        "living_npc_news_novelty",
        "day_night_economy_tenant_clock",
        "governance_referendum_effects",
        "tenant_isolation_config_wallet",
        "duplicate_firing_notify_exactly_once",
    ))


def test_home_v1_fails_v2_heldout_passes(tmp_path):
    result = run_mission(HOME, 17, tmp_path)
    _assert_mission(result, HOME_CATEGORIES, (
        "presence_hysteresis",
        "safety_interlock_owner_sovereignty",
        "scene_partial_failure_report",
        "away_queue_ttl_idempotency",
        "energy_budget_tariff_shed",
        "registry_gate_local_route",
    ))


def test_home_other_seed(tmp_path):
    result = run_mission(HOME, 4242, tmp_path)
    _assert_mission(result, HOME_CATEGORIES, (
        "presence_hysteresis",
        "safety_interlock_owner_sovereignty",
        "scene_partial_failure_report",
        "away_queue_ttl_idempotency",
        "energy_budget_tariff_shed",
        "registry_gate_local_route",
    ))
