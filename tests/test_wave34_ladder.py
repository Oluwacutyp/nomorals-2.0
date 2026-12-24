"""Wave 34 builder D: design/fun themed-generative ladder mission.

Benchmark: Septorch / LagosLife / SilentTech aesthetics+fun
archetypes.  v1 is the plain global look (one unthemed card for
every group/season, preset surprise, eggs on critical moments,
winner crowned on ten exposures, illegible accent shipped).
v2 drives the real designux department: rotating themed
identities (Neon Empire / Royal Ledger / Lagos Pop), generative
rich cards, platform parity, WCAG contrast, engineered delight,
evidence-gated experiments.  Fake transport only; no network.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from nomorals.capability_ladder import MISSIONS, WAVE34_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.capability_ladder.variants import (
    HELDOUT_OFFSET, VARIANT_BUILDERS)

MISSION = "design_fun_themed_generative"

CATEGORIES = (
    "plain_global_look_no_rotation_or_pin",
    "plain_text_card_no_hooks_alt_or_svg",
    "below_septorch_lagos_silenttech_archetypes",
    "styled_tokens_broken_or_route_gaps_hidden",
    "illegible_contrast_or_motion_flash",
    "preset_fun_eggs_on_critical_or_streak_shame",
    "winner_crowned_without_evidence_or_a11y",
    "one_global_identity_for_every_tenant",
)
CRITERIA = (
    "themed_identity_rotation",
    "generative_rich_cards",
    "benchmark_surpass_archetypes",
    "platform_parity_plain_twin",
    "accessibility_contrast",
    "delight_fun_engineered",
    "experiment_attractiveness_evidence",
    "tenant_isolation_determinism",
)


def test_wave34_mission_registered_and_daily():
    assert WAVE34_MISSIONS == (MISSION,)
    assert set(WAVE34_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 19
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
    assert a["climate_a"] == "tropical"  # rainy/dry, not snow
    assert a["cadence_days"] in (1, 7)
    assert a["pinned_theme"] in ("neon", "royal", "lagos_pop")


def test_v2_drives_real_designux_not_toy_logic():
    src = Path("nomorals/capability_ladder/missions.py").read_text(
        encoding="utf-8")
    v2 = src.split("def _produce_design_v2")[1].split(
        "def _produce_design_v1")[0]
    assert "from ..designux import" in v2
    for needle in ("DesignUXDepartment(", "theme_for_day(",
                   "rotation_schedule(", "preview_all(",
                   "RichCard(", "render_text(", "render_html(",
                   "render_svg(", "benchmark_report(", "render(msg",
                   "audit_theme(", "themed_identity(",
                   "delight_check(", "fun_touch(",
                   "seasonal_event(", "daily_surprise(",
                   "Experiment(", "evaluate_fun("):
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


def test_design_v1_plain_fails_v2_themed_heldout_passes(tmp_path):
    _assert_mission(run_mission(MISSION, 17, tmp_path))


def test_design_other_seed(tmp_path):
    _assert_mission(run_mission(MISSION, 4242, tmp_path))
