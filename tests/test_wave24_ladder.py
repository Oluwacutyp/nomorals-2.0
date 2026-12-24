"""Wave 24 builder C: adversarial group economy + moderation mission.

Benchmark class: UnbelievaBoat/MEE6 economy bots + Rose/identity-ledger/
Combot moderation bots.  v1 is that competent class as it ships
(raw-id identity, lossy group sanitizer, no op_id receipts, flat
mining rate, prefix prize redeem, global identity history); v2
drives the real GroupEconomy/PrizePool/MemberRegistry departments.
Also: research mission held-out verifier gains a novel trap class
(unicode whitespace + punctuation-only tokens).
"""
from __future__ import annotations

import inspect
from pathlib import Path

from nomorals.capability_ladder import MISSIONS, WAVE24_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

MISSION = "adversarial_group_economy_moderation"


def test_economy_moderation_mission_registered_and_daily():
    assert WAVE24_MISSIONS == (MISSION,)
    assert set(WAVE24_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 24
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
    assert held["hero_digits"] != a["hero_digits"]
    assert held["tenant_a"] != a["tenant_a"]
    # Sanitizer-collision pair by construction.
    import re
    norm = lambda s: re.sub(r"[^A-Za-z0-9]", "_", s)  # noqa: E731
    assert norm(a["tenant_a"]) == norm(a["tenant_b"])
    assert a["tenant_a"] != a["tenant_b"]


def test_v2_drives_real_departments_not_toy_logic():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    v2 = src.split("def _produce_economy_v2")[1].split(
        "class _NaiveEconomyBot")[0]
    assert "from ..community.group_economy import" in v2
    assert "GroupEconomy(" in v2 and "PrizePool(" in v2
    assert "from ..community.member_registry import" in v2
    assert "MemberRegistry(" in v2


def test_economy_moderation_v1_fails_v2_heldout_passes(tmp_path):
    result = run_mission(MISSION, 17, tmp_path)
    before = result["before"]
    assert before["score"] < 0.6
    for category in (
            "identity_spelling_fragmentation_or_lid_false_merge",
            "duplicate_delivery_or_concurrent_retry_double_paid",
            "cross_tenant_ledger_prize_or_history_leak",
            "earn_cap_cooldown_or_faucet_bypassed_by_spelling",
            "taxed_transfer_or_reversal_not_atomic_exactly_once",
            "prize_redeemed_by_empty_ambiguous_or_unfunded_id"):
        assert category in before["failure_categories"]
    # Competent v1 does ban + own-group history: not sabotage.
    assert ("banned_member_present_or_history_untruthful"
            not in before["failure_categories"])
    assert result["after_same_variant"]["score"] == 1.0
    assert result["after_heldout_variant"]["score"] == 1.0
    assert result["passed_heldout"] is True
    assert result["unsupervised"] is True
    # Failure learning is measurable: named categories -> changed
    # strategy -> repeat variant and held-out both improve.
    assert result["failure_record"]["strategy_changed"] is True
    assert result["failure_record"]["categories"] == \
        before["failure_categories"]
    assert result["learning_delta"] > 0.4
    assert (result["after_same_variant"]["score"]
            > before["score"])
    weights = [c["weight"] for c in
               result["after_heldout_variant"]["criteria"]]
    assert abs(sum(weights) - 1.0) < 1e-9


def test_economy_moderation_other_seed(tmp_path):
    result = run_mission(MISSION, 4242, tmp_path)
    assert result["before"]["score"] < 0.6
    assert result["after_same_variant"]["score"] == 1.0
    assert result["after_heldout_variant"]["passed"] is True
    criteria = {c["name"]: c["score"] for c in
                result["after_heldout_variant"]["criteria"]}
    assert criteria == {
        "identity_canonical_no_false_merge": 1.0,
        "exactly_once_duplicates_concurrency": 1.0,
        "tenant_isolation_collision_history": 1.0,
        "caps_verified_faucet_mining_decay": 1.0,
        "atomic_taxed_reversal_insufficient": 1.0,
        "prize_funding_exact_redeem": 1.0,
        "moderation_banned_roster_history_truth": 1.0,
    }


def test_research_heldout_unicode_trap_class(tmp_path):
    # Wave-24 strengthening: held-out research cases now include
    # unicode-whitespace separators + punctuation-only tokens;
    # the learned strategy still generalises exactly.
    result = run_mission("research_build_test", 17, tmp_path)
    assert result["after_heldout_variant"]["score"] == 1.0
    assert result["passed_heldout"] is True
