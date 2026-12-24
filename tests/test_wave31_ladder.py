"""Wave 31 builder: arena full-season living-world mission.

Benchmark class: living-world-class arena bots with every department
verb present but shallow (v1: one global world/season/cast,
departments over separate purses, redeliveries pay again, boss
bounty to the killing blow, jail/land/portfolio shared across
groups, flat prices + rotating news, global referendum law, tick
advances/re-notifies per firing).  v2 drives the real arena +
wave-29/30 departments (build_departments canonical-economy
binding, run_tick_batch, DepartmentHub) through one seeded
season in two tenants: season lifecycle/rewards/archive/reset,
quests, land, combat, justice, markets, governance, generated
living events.  No network, injected clocks/rng only.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from nomorals.capability_ladder import MISSIONS, WAVE31_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

MISSION = "arena_full_season_living_world"

CATEGORIES = (
    "season_rewards_reset_or_archive_wrong_or_double_paid",
    "quest_claim_replayed_or_cross_tenant_progress",
    "land_shared_registry_rent_or_stamp_wrong",
    "boss_bounty_last_hitter_or_replay_repaid",
    "jail_global_bail_or_audit_wrong",
    "market_flat_price_duplicate_mint_or_no_news",
    "referendum_global_law_or_preset_living_world",
    "duplicate_tick_advanced_or_renotified_season",
)
CRITERIA = (
    "season_lifecycle_rewards_reset",
    "quests_progression_exactly_once",
    "land_ownership_rent_isolation",
    "combat_boss_bounty_split",
    "justice_sentence_bail_audit",
    "markets_trade_news_shock",
    "governance_events_living_novelty",
    "tick_isolation_command_hub",
)


def test_wave31_mission_registered_and_daily():
    assert WAVE31_MISSIONS == (MISSION,)
    assert set(WAVE31_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 21
    # Daily ladder runs MISSIONS when no subset is named, so the
    # new mission is in the daily run by construction.
    default = inspect.signature(run_ladder).parameters[
        "missions"].default
    assert tuple(default) == tuple(MISSIONS)
    assert MISSION in default


def test_variant_seeded_and_heldout_differs():
    a = VARIANT_BUILDERS[MISSION](17)
    assert a == VARIANT_BUILDERS[MISSION](17)
    held = VARIANT_BUILDERS[MISSION](17 + HELDOUT_OFFSET)
    assert held != a
    assert held["tenant_a"] != a["tenant_a"]
    assert a["preset_b"] == "tokyo"  # night at t0, by design
    assert a["season_name_a"] != a["season_name_b"]
    assert 9 <= a["season_days"] <= 12


def test_v2_drives_real_departments_not_toy_logic():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    v2 = src.split("def _produce_season_v2")[1].split(
        "def _produce_season_v1")[0]
    assert "from ..arena import" in v2
    for needle in ("Arena(", "build_departments(",
                   "DepartmentHub(", "run_tick_batch(",
                   "start_season(", "dept.quests.claim_step(",
                   "dept.land.buy_plot(", "dept.land.collect_rent(",
                   "dept.combat.strike_boss(",
                   "dept.justice.post_bail(",
                   "dept.justice.verify_audit(",
                   "dept.markets.buy(", "dept.markets.sell(",
                   "apply_election_event(",
                   "propose_referendum(", "living_world(",
                   "hub.dispatch("):
        assert needle in v2, needle


def _assert_mission(result):
    before = result["before"]
    assert before["score"] < 0.6
    for category in CATEGORIES:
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
    assert result["generalization_gap"] == 0.0
    criteria = {c["name"]: c["score"] for c in
                result["after_heldout_variant"]["criteria"]}
    assert criteria == {name: 1.0 for name in CRITERIA}
    weights = [c["weight"] for c in
               result["after_heldout_variant"]["criteria"]]
    assert abs(sum(weights) - 1.0) < 1e-9


def test_season_v1_fails_v2_heldout_passes(tmp_path):
    _assert_mission(run_mission(MISSION, 17, tmp_path))


def test_season_other_seed(tmp_path):
    _assert_mission(run_mission(MISSION, 4242, tmp_path))
