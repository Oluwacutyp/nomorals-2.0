"""Wave 33 identity themes — Neon Empire / Royal Ledger / Lagos Pop.
Stephanie picked all three, rotating by season/tenant.  Fake only."""
from collections import Counter
from datetime import date, timedelta

import pytest

from nomorals.designux import (
    SEASONS,
    THEME_FAMILIES,
    THEME_NAMES,
    THEME_PICK,
    RotationPolicy,
    audit_identity,
    audit_theme,
    contrast_ratio,
    identity_for,
    preview_all,
    preview_theme,
    record_pick,
    rotation_schedule,
    theme_family,
    theme_for_day,
    themed_identity,
)
from nomorals.designux.typography import FONTS


def test_three_named_families_complete():
    assert THEME_NAMES == ("neon", "royal", "lagos_pop")
    assert [THEME_FAMILIES[n].display for n in THEME_NAMES] == [
        "Neon Empire", "Royal Ledger", "Lagos Pop"]
    for fam in THEME_FAMILIES.values():
        assert fam.status == THEME_PICK
        assert fam.tagline and fam.description and fam.motifs
        assert fam.pattern and fam.season_affinity
        for font in (fam.header_font, fam.body_font, fam.accent_font):
            assert font in FONTS
        assert FONTS[fam.body_font].readability >= 0.85
        # light and dark are genuinely different palettes
        assert fam.light.background != fam.dark_palette.background
    # families are distinct looks, not recolours of one another
    assert len({f.header_font for f in THEME_FAMILIES.values()}) == 3
    assert len({f.motif for f in THEME_FAMILIES.values()}) == 3
    assert len({f.divider for f in THEME_FAMILIES.values()}) == 3


def test_aliases_and_unknown_loud():
    assert theme_family("Lagos Pop").name == "lagos_pop"
    assert theme_family("LagosPop").name == "lagos_pop"
    assert theme_family("Neon Empire").name == "neon"
    assert theme_family("Royal Ledger").name == "royal"
    assert theme_family("lagos-pop").name == "lagos_pop"
    assert theme_family("NEON").name == "neon"
    with pytest.raises(ValueError):
        theme_family("beige")


def test_wcag_every_family_season_variant():
    for name in THEME_NAMES:
        for dark in (False, True):
            for season in SEASONS:
                audit = audit_theme(name, season, dark,
                                    tenant="lagos-group")
                assert audit["ok"], (name, dark, season, audit)
                assert audit["pairs"]["ink_on_bg"] >= 7.0     # AAA ink
                assert audit["pairs"]["muted_on_bg"] >= 4.5   # AA muted
                assert audit["pairs"]["accent_ink_on_accent"] >= 4.5
                assert audit["pairs"]["accent_on_bg"] >= 3.0
                assert audit["labelled_not_colour_only"]


def test_themed_identity_deterministic_and_tenant_cousins():
    a = themed_identity("group-a", "royal", "autumn")
    assert a == themed_identity("group-a", "royal", "autumn")
    assert a.theme == "royal" and a.motif == "♛"
    assert a.to_dict()["theme"] == "royal"
    accents = {themed_identity(f"g{i}", "lagos_pop", "dry")
               .palette.accent for i in range(12)}
    assert len(accents) > 1            # cousins, not clones
    for i in range(12):                # ...but always legible
        ident = themed_identity(f"g{i}", "lagos_pop", "dry")
        assert audit_identity(ident).ok
    # generative identity untouched: no theme, same fingerprint shape
    assert identity_for("group-a", "autumn").theme == ""


def test_season_bends_accent_without_rebranding():
    dry = themed_identity("g", "lagos_pop", "dry").palette.accent
    winter = themed_identity("g", "lagos_pop", "winter").palette.accent
    assert dry != winter
    for accent in (dry, winter):       # still a warm amber/orange
        r, g, b = (int(accent[i:i + 2], 16) for i in (1, 3, 5))
        assert r > g > b


def test_rotation_covers_all_no_repeats_two_years():
    for cadence in (1, 7, 30):
        for climate in ("temperate", "tropical"):
            slots = rotation_schedule(
                "lagos-group", date(2026, 1, 1), 730,
                policy=RotationPolicy(cadence_days=cadence),
                climate=climate)
            counts = Counter(s.theme for s in slots)
            assert set(counts) == set(THEME_NAMES)
            assert max(counts.values()) - min(counts.values()) <= cadence
            blocks = [s.theme for i, s in enumerate(slots)
                      if i == 0 or s.theme != slots[i - 1].theme]
            assert all(a != b for a, b in zip(blocks, blocks[1:]))


def test_rotation_tenants_not_synced_and_season_known():
    day = date(2026, 12, 23)
    themes = Counter(theme_for_day(f"tenant-{i}", day).theme
                     for i in range(90))
    assert set(themes) == set(THEME_NAMES)     # spread across groups
    tropical = theme_for_day("lagos-group", day, climate="tropical")
    assert tropical.season == "dry"            # honest local season
    south = theme_for_day("sydney-group", day, hemisphere="south")
    assert south.season == "summer"
    assert tropical.next_change > day
    assert tropical.source == "rotation"
    assert tropical.status == THEME_PICK


def test_rotation_policy_validation_and_subset():
    with pytest.raises(ValueError):
        RotationPolicy(cadence_days=0)
    with pytest.raises(ValueError):
        RotationPolicy(order=("nope",))
    policy = RotationPolicy(cadence_days=3, order=("neon", "LagosPop"))
    assert policy.order == ("neon", "lagos_pop")
    slots = rotation_schedule("g", date(2026, 3, 1), 30, policy=policy)
    assert {s.theme for s in slots} == {"neon", "lagos_pop"}


def test_pin_and_tenant_override_precedence_and_expiry():
    day = date(2026, 12, 23)
    pinned = theme_for_day("g", day, pinned="Royal Ledger")
    assert (pinned.theme, pinned.source, pinned.next_change) == (
        "royal", "pinned", None)
    override = {"theme": "neon", "pinned_until": "2026-12-31"}
    live = theme_for_day("g", day, tenant_override=override)
    assert (live.theme, live.source) == ("neon", "tenant-override")
    assert live.next_change == date(2027, 1, 1)
    expired = theme_for_day("g", date(2027, 2, 1),
                            tenant_override=override)
    assert expired.source == "rotation"
    assert any("expired" in r for r in expired.reasons)
    # explicit pin outranks tenant override
    both = theme_for_day("g", day, pinned="lagos_pop",
                         tenant_override=override)
    assert both.theme == "lagos_pop" and both.source == "pinned"
    # schedule flattens under a pin
    slots = rotation_schedule("g", day, 14, pinned="neon")
    assert {s.theme for s in slots} == {"neon"}


def test_tenant_slot_overrides_contrast_repaired():
    ident = themed_identity("g", "neon", "winter", overrides={
        "accent": "#123456", "ink": "#101827", "motif": "★",
        "header_font": "serif_bold"})
    assert ident.motif == "★" and ident.header_font == "serif_bold"
    assert "ink:contrast-repaired" in ident.overrides
    assert contrast_ratio(ident.palette.ink,
                          ident.palette.background) >= 4.5
    assert audit_identity(ident).ok
    via_day = theme_for_day("g", date(2026, 12, 23), tenant_override={
        "theme": "royal", "dark": True, "slots": {"divider": "✦ ✦ ✦"}})
    assert via_day.identity.dark and via_day.identity.divider == "✦ ✦ ✦"
    with pytest.raises(ValueError):
        themed_identity("g", "neon", overrides={"sparkle": "yes"})


def test_preview_cards_text_svg_alt_audit():
    for name in THEME_NAMES:
        preview = preview_theme(name, "lagos-group",
                                date(2026, 12, 23), climate="tropical")
        fam = theme_family(name)
        assert preview.status == THEME_PICK
        assert fam.display.upper() not in preview.text  # styled head
        assert "plain twin: Arena Champion" in preview.text
        assert "WCAG" in preview.text and THEME_PICK in preview.text
        for role, _ in fam.swatches(preview.dark):
            assert role in preview.text and role in preview.svg
        assert preview.svg.startswith("<svg")
        assert "role='img'" in preview.svg
        assert preview.alt_text in preview.svg
        assert fam.display in preview.alt_text
        assert preview.audit["ok"]
        assert preview.to_dict(include_svg=False).get("svg") is None


def test_preview_escapes_tenant():
    preview = preview_theme("neon", "<script>x</script>",
                            date(2026, 12, 23))
    assert "<script>" not in preview.svg
    assert "&lt;script&gt;" in preview.svg


def test_preview_all_pick_packet_rotate_all_three():
    packet = preview_all("lagos-group", date(2026, 12, 23),
                         climate="tropical")
    assert packet["status"] == THEME_PICK and packet["pick"] == "rotate"
    assert packet["choices"] == ["neon", "royal", "lagos_pop", "rotate"]
    assert [p["display"] for p in packet["previews"]] == [
        "Neon Empire", "Royal Ledger", "Lagos Pop"]
    assert len(packet["rotation"]) == 21
    assert all(s["season"] == "dry" for s in packet["rotation"])


def test_record_pick_family_or_rotate():
    assert record_pick("Lagos Pop")["pick"] == "lagos_pop"
    assert record_pick("Neon Empire")["display"] == "Neon Empire"
    rotate = record_pick("rotate", cadence_days=1)
    assert rotate["pick"] == "rotate"
    assert rotate["policy"]["cadence_days"] == 1
    assert rotate["policy"]["order"] == list(THEME_NAMES)
    with pytest.raises(ValueError):
        record_pick("beige")


def test_decision_matches_schedule():
    start = date(2026, 6, 1)
    slots = rotation_schedule("group-9", start, 60, climate="tropical")
    for slot in slots[::7]:
        decision = theme_for_day("group-9", slot.day,
                                 climate="tropical")
        assert decision.theme == slot.theme
        assert decision.identity.theme == slot.theme
        assert decision.season == slot.season


def test_dark_variant_choice_respected():
    assert themed_identity("g", "neon").dark is True     # family default
    assert themed_identity("g", "royal").dark is False
    assert themed_identity("g", "neon", dark=False).dark is False
    assert audit_theme("neon", dark=False)["ok"]
    assert audit_theme("royal", dark=True)["ok"]
    # next change is exactly one cadence block out, never in the past
    decision = theme_for_day("g", date(2026, 12, 23),
                             policy=RotationPolicy(cadence_days=1))
    assert decision.next_change == date(2026, 12, 24)
    _ = timedelta(days=1)
