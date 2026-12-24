"""Wave 35 builder B: two harder capability-ladder missions.

1. ``multi_tenant_living_world_adversarial`` -- four tenants
   (incl. a sanitizer-collision pair) under config/citizen
   attacks, concurrent exactly-once money, fair tick, restart.
2. ``home_away_automation_failure`` -- cascading home failure:
   dead backend, jammed route behind the owner gate, adversarial
   geofence fixes, away-plan partial verify, hazard egress,
   offline queue vs gate revocation, sync/share/optimizer.

v1 is the competent benchmark class as it ships (one global
world / last-fix hub); v2 drives the real arena and home
departments.  Fake transport only; no network, no credentials.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from nomorals.capability_ladder import MISSIONS, WAVE35_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

MULTI = "multi_tenant_living_world_adversarial"
HOME = "home_away_automation_failure"

MULTI_CATEGORIES = (
    "collision_pair_merged_one_world",
    "any_principal_configures_any_tenant",
    "global_op_registry_or_concurrent_double_pay",
    "one_utc_clock_for_every_tenant",
    "cross_tenant_vote_or_global_law",
    "tick_starves_deferred_or_refires",
    "preset_cast_headlines_shared_world",
    "restart_forgets_tenants_slots",
)
MULTI_CRITERIA = (
    "tenant_collision_isolation",
    "principal_sovereignty_config",
    "exactly_once_money_concurrent",
    "tenant_local_phases_economy",
    "governance_cross_tenant_denied",
    "tick_fairness_exactly_once",
    "living_world_generated_isolated",
    "restart_durability",
)
HOME_CATEGORIES = (
    "dead_backend_or_silent_cloud_fallback",
    "last_fix_wins_presence_flips",
    "away_boolean_abort_or_critical_shed",
    "hazard_no_egress_unlock",
    "fifo_queue_stale_unlock_gate_ignored",
    "silent_sync_overwrite",
    "share_code_replays_forever",
    "peak_load_run_critical_shed",
)
HOME_CRITERIA = (
    "discovery_route_failure_honest",
    "geofence_adversarial_presence",
    "away_plan_partial_verify",
    "hazard_egress",
    "offline_queue_gate_revocation",
    "state_sync_conflict",
    "share_expiry_revoke",
    "energy_optimizer_demand_response",
)


def test_wave35_missions_registered_and_daily():
    assert WAVE35_MISSIONS == (MULTI, HOME)
    assert set(WAVE35_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 24
    default = inspect.signature(run_ladder).parameters[
        "missions"].default
    assert tuple(default) == tuple(MISSIONS)
    for mission in WAVE35_MISSIONS:
        assert mission in default


def test_variants_seeded_and_heldout_differs():
    for mission in WAVE35_MISSIONS:
        a = VARIANT_BUILDERS[mission](17)
        assert a == VARIANT_BUILDERS[mission](17)
        held = VARIANT_BUILDERS[mission](17 + HELDOUT_OFFSET)
        assert held != a
    multi = VARIANT_BUILDERS[MULTI](17)
    # Sanitizer-collision pair: '.' vs '_' on the same number.
    assert multi["tenant_c"].replace(".", "_") == \
        multi["tenant_d"].replace(".", "_")
    assert multi["tenant_c"] != multi["tenant_d"]
    funds = {multi[f"fund_{tag}"] for tag in "abcd"}
    assert len(funds) == 4
    home = VARIANT_BUILDERS[HOME](17)
    assert home["radius_m"] in (150, 200, 250)
    assert home["washer_w"] in (1500, 2000, 2500)


def test_v2_drives_real_departments_not_toy_logic():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    multi_v2 = src.split("def _produce_multi_tenant_v2")[1].split(
        "def _produce_multi_tenant_v1")[0]
    assert "from ..arena import" in multi_v2
    for needle in ("Arena(", "run_tick_batch(", "tick_slot(",
                   "register_citizen(", "propose_referendum(",
                   "referendum_vote(", "close_referendum(",
                   "known_tenants(", "living_world(", "news_feed("):
        assert needle in multi_v2, needle
    home_v2 = src.split("def _produce_home_failure_v2")[1].split(
        "def _produce_home_failure_v1")[0]
    assert "from ..integrations.home import" in home_v2
    for needle in ("HomeHub(", "discover_all(", "ingest_location(",
                   "away_plan(", "apply_away_plan(", "return_plan(",
                   "hazard(", "drain_queue(", "sync.merge(",
                   "multi_admin.share(", "multi_admin.redeem(",
                   "optimize_load(", "demand_response("):
        assert needle in home_v2, needle


def _assert_mission(result, categories, criteria):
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


def test_multi_tenant_v1_global_fails_v2_heldout_passes(tmp_path):
    _assert_mission(run_mission(MULTI, 17, tmp_path),
                    MULTI_CATEGORIES, MULTI_CRITERIA)


def test_multi_tenant_other_seed(tmp_path):
    _assert_mission(run_mission(MULTI, 4242, tmp_path),
                    MULTI_CATEGORIES, MULTI_CRITERIA)


def test_home_failure_v1_hub_fails_v2_heldout_passes(tmp_path):
    _assert_mission(run_mission(HOME, 17, tmp_path),
                    HOME_CATEGORIES, HOME_CRITERIA)


def test_home_failure_other_seed(tmp_path):
    _assert_mission(run_mission(HOME, 4242, tmp_path),
                    HOME_CATEGORIES, HOME_CRITERIA)
