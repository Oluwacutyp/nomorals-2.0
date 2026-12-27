"""Wave 46 design deeper — generative seasonal identity evolution,
typography pairing engine, animated card storyboards, arena-event
delight (exactly-once), WA/TG preview packets.  Fake legs only, no
network, no sends.  Isolated: imports only nomorals.designux."""
import json
from datetime import date, timedelta

import pytest

from nomorals.designux import (
    ARENA_EVENTS,
    FONTS,
    ArenaDelightEngine,
    Button,
    FakeDesignTransport,
    RichCard,
    animated_card_spec,
    arena_event_names,
    best_pairing,
    continuity,
    delight_moment,
    evolution_timeline,
    evolve_identity,
    pair_typography,
    particle_spec,
    plain,
    preview_all_themes,
    preview_packet,
    season_phase,
    type_scale,
)
from nomorals.designux.wave46_design import font_family_of

DAY = date(2026, 12, 24)
THEMES = ("neon", "royal", "lagos_pop")
SEASONS = ("spring", "summer", "autumn", "winter",
           "rainy", "dry", "festival", "neutral")


# --- generative seasonal identity evolution ---------------------------

def test_season_phase_temperate_tropical_and_south():
    season, phase, nxt = season_phase(date(2026, 1, 15))
    assert (season, nxt) == ("winter", "spring")
    assert 0.4 < phase < 0.6                    # mid-winter, not a snap
    assert season_phase(date(2026, 12, 1))[1] == 0.0
    assert season_phase(date(2026, 7, 1), hemisphere="south")[0] == "winter"
    rainy = season_phase(date(2026, 6, 1), climate="tropical")
    dry = season_phase(date(2027, 1, 15), climate="tropical")
    assert rainy[0] == "rainy" and rainy[2] == "dry"
    assert dry[0] == "dry" and dry[2] == "rainy" and 0 < dry[1] < 1


def test_evolution_deterministic_and_family_recognisable():
    a = evolve_identity("lagos-group", DAY, theme="neon")
    b = evolve_identity("lagos-group", DAY, theme="neon")
    assert a == b and a.fingerprint == b.fingerprint
    assert a.display == "Neon Empire" and a.name.startswith("Neon Empire · ")
    assert a.name.endswith("Frost")             # winter noun, generated
    assert a.motif in a.ribbon and len(a.ribbon) >= 10
    other = evolve_identity("another-group", DAY, theme="neon")
    assert other.fingerprint != a.fingerprint   # cousins, not clones


def test_evolution_wcag_every_theme_season_dark_phase():
    for theme in THEMES:
        for season in SEASONS:
            for dark in (True, False):
                for phase in (0.0, 0.5, 0.99):
                    e = evolve_identity("g", DAY, theme=theme,
                                        season=season, phase=phase,
                                        dark=dark)
                    assert e.audit["ok"], (theme, season, dark, phase,
                                           e.audit)
                    pairs, floors = e.audit["pairs"], e.audit["floors"]
                    for pair, floor in floors.items():
                        assert pairs[pair] >= floor, (pair, e)
                    assert e.audit["labelled_not_colour_only"]


def test_evolution_phase_drifts_and_density_swells_mid_season():
    early = evolve_identity("g", date(2026, 12, 2), theme="lagos_pop")
    mid = evolve_identity("g", date(2027, 1, 15), theme="lagos_pop")
    late = evolve_identity("g", date(2027, 2, 25), theme="lagos_pop")
    assert early.phase < mid.phase < late.phase
    assert mid.pattern_density > early.pattern_density
    assert mid.pattern_density > late.pattern_density
    assert early.hue_shift_deg < late.hue_shift_deg   # travels, bounded
    assert abs(late.hue_shift_deg) <= 8
    assert len({early.fingerprint, mid.fingerprint,
                late.fingerprint}) == 3
    assert early.epithet == mid.epithet == late.epithet  # same season name


def test_evolution_rotation_is_default_and_timeline_turns():
    worn = evolve_identity("lagos-group", DAY)
    assert worn.theme in THEMES
    assert any("rotation" in r for r in worn.reasons)
    timeline = evolution_timeline("lagos-group", date(2026, 1, 5),
                                  days=63, step_days=7)
    assert len(timeline) == 9
    assert {e.theme for e in timeline} == set(THEMES)   # all three turn
    pinned = evolution_timeline("g", DAY, days=14, step_days=7,
                                theme="royal")
    assert {e.theme for e in pinned} == {"royal"}


def test_continuity_same_family_vs_rotation_turn():
    a = evolve_identity("g", DAY, theme="neon")
    b = evolve_identity("g", DAY + timedelta(days=3), theme="neon")
    c = evolve_identity("g", DAY, theme="royal")
    assert continuity(a, b)["score"] > continuity(a, c)["score"]
    assert continuity(a, b)["same_theme"] is True
    assert "rotation turn" in continuity(a, c)["verdict"]


def test_evolved_identity_renders_and_alt_text_labels_everything():
    e = evolve_identity("g", DAY, theme="royal")
    ident = e.visual_identity()
    assert ident.theme == "royal" and ident.palette.accent == \
        e.palette["accent"]
    alt = e.alt_text()
    for word in ("Royal Ledger", "winter", "WCAG", "contrast"):
        assert word in alt
    json.dumps(e.to_dict())


# --- typography pairing engine ----------------------------------------

def test_pairing_ranked_scored_and_body_never_a_wall():
    ranked = pair_typography("royal", "announcement", top=5)
    assert len(ranked) == 5
    assert [p.score for p in ranked] == sorted(
        (p.score for p in ranked), reverse=True)
    for p in ranked:
        assert FONTS[p.body].role in ("body", "numeric")
        assert FONTS[p.body].readability >= 0.85
        assert FONTS[p.body].screen_reader != "poor"
        assert set(p.breakdown) == {"readability", "contrast_of_style",
                                    "theme_affinity", "purpose_fit",
                                    "coverage", "screen_reader"}
        assert p.sample["plain_twin"] == "Arena Champion 2026"
        assert plain(p.sample["header"]).lower().startswith("arena")
        json.dumps(p.to_dict())


def test_pairing_purpose_changes_the_voice():
    ledger = best_pairing("royal", "ledger", "Balance 5400")
    party = best_pairing("royal", "celebration", "We won 5400")
    assert (ledger.header, ledger.accent) != (party.header, party.accent)
    assert FONTS[ledger.body].has_digits        # money renders as money
    result = best_pairing("neon", "arena_result", "Score 540")
    assert FONTS[result.body].has_digits
    assert result.breakdown["purpose_fit"] > 0


def test_pairing_accessible_mode_tightens_every_floor():
    for theme in THEMES:
        p = best_pairing(theme, "celebration", accessible=True)
        assert p.body in ("plain", "sans")
        assert FONTS[p.header].readability >= 0.85
        assert FONTS[p.accent].readability >= 0.85
        assert p.accessible is True


def test_pairing_theme_affinity_earns_not_inherits():
    # The family's own trio gets affinity points, yet a purpose can
    # still outrank it — affinity is a voice, not a veto.
    ranked = pair_typography("neon", "celebration", top=60)
    trio = [p for p in ranked
            if (p.header, p.body, p.accent)
            == ("sans_bold_italic", "sans", "monospace")]
    assert trio and trio[0].breakdown["theme_affinity"] == 16.0
    # …yet for a celebration a playful header outranks the house trio:
    # affinity is a voice in the score, not a veto over purpose.
    assert (ranked[0].header, ranked[0].body, ranked[0].accent) != \
        ("sans_bold_italic", "sans", "monospace")
    assert ranked[0].score > trio[0].score


def test_pairing_unknown_purpose_and_theme_are_loud():
    with pytest.raises(ValueError):
        pair_typography("neon", "shouting")
    with pytest.raises(ValueError):
        pair_typography("beige", "ledger")


def test_type_scale_wcag_floors():
    scale = type_scale()
    roles = scale["roles"]
    assert roles["body"]["size_px"] >= 16
    assert roles["body"]["line_height"] >= 1.5
    assert roles["caption"]["size_px"] < roles["body"]["size_px"] \
        < roles["headline"]["size_px"] < roles["display"]["size_px"]
    assert scale["min_touch_target_px"] >= 44
    with pytest.raises(ValueError):
        type_scale(base_px=10)
    with pytest.raises(ValueError):
        type_scale(ratio=2.0)
    assert font_family_of("serif_bold") == "serif"
    assert font_family_of("circled") == "enclosed"


# --- animated card specs ----------------------------------------------

def _card(**kw):
    base = dict(kind="celebration", title="Ada wins the final",
                subtitle="Regal Frost", rows=(("Score", "540"),),
                body="The balance tips, in ink.", badge="win",
                animation="celebrate",
                buttons=(Button("Rematch", "arena rematch"),))
    base.update(kw)
    return RichCard(**base)


def test_animated_storyboard_frames_and_surface_legs():
    e = evolve_identity("g", DAY, theme="royal")
    spec = animated_card_spec(_card(), e, intensity=0.9)
    assert len(spec.frames) == 8
    assert spec.frames[0]["t_ms"] == 0
    assert spec.frames[-1]["progress"] == 1.0
    assert {f["phase"] for f in spec.frames} <= {"enter", "hold", "settle"}
    assert spec.flash_hz <= 3.0
    tg, wa = spec.surfaces["telegram"], spec.surfaces["whatsapp"]
    assert tg["mode"] == "live_edit_ticker" and tg["edit_budget"] <= 12
    assert tg["frames"][-1] == "Ada wins the final"
    assert tg["buttons"][0]["style"] == "success"
    assert wa["live_edit"] is False and "gap" in wa
    assert wa["sticker"]["alt_text"] and wa["poster_fallback"] is True
    assert "style" not in wa["buttons"][0]      # no colour field faked
    assert "prefers-reduced-motion" in spec.surfaces["web"]["css"]
    assert spec.alt_text and "Ada wins" in spec.alt_text
    json.dumps(spec.to_dict())


def test_animated_svg_particles_and_reduced_motion_twin():
    e = evolve_identity("g", DAY, theme="neon")
    spec = animated_card_spec(_card(), e, intensity=1.0)
    assert spec.particles["count"] == 48
    assert "<animate" in spec.svg and "prefers-reduced-motion" in spec.svg
    assert "<animate" not in spec.poster_svg
    reduced = animated_card_spec(_card(), e, intensity=1.0,
                                 reduced_motion=True)
    assert reduced.particles["count"] == 0
    assert len(reduced.frames) == 1
    assert reduced.surfaces["telegram"]["mode"] == "static_final_frame"
    assert reduced.surfaces["whatsapp"]["mode"] == "poster_only"
    assert reduced.loops_effective == 1


def test_particles_seeded_deterministic_and_palette_bound():
    e = evolve_identity("g", DAY, theme="lagos_pop")
    a = particle_spec(e, intensity=0.5, seed_text="comeback")
    b = particle_spec(e, intensity=0.5, seed_text="comeback")
    assert a == b and a["count"] > 0 and a["flash_hz"] == 0.0
    colours = {e.swatches[k] for k in ("accent", "secondary", "tertiary")}
    assert {p["colour"] for p in a["particles"]} <= colours
    assert particle_spec(e, intensity=0)["count"] == 0


def test_animated_svg_escapes_hostile_title():
    e = evolve_identity("g", DAY, theme="neon")
    spec = animated_card_spec(
        _card(title="<script>alert(1)</script>"), e, intensity=0.5)
    assert "<script>alert" not in spec.svg
    assert "&lt;script&gt;" in spec.svg


# --- arena delight moments --------------------------------------------

def test_delight_every_event_every_theme_voiced():
    headlines = {}
    for event in arena_event_names():
        for theme in THEMES:
            m = delight_moment(event, "g", DAY, theme=theme,
                               subject="Ada", magnitude=0.8)
            assert m is not None and m.theme == theme
            assert "Ada" in m.headline_plain and m.body
            assert plain(m.headline).lower().startswith("ada") or \
                "ada" in plain(m.headline).lower()
            assert m.alt_text and m.accessible
            assert m.audio_cue["notes"] and m.buttons
            assert 0 < m.intensity <= 1.0
            headlines.setdefault(event, set()).add(m.headline_plain)
            json.dumps(m.to_dict())
    # Same event, three voices — never one copy recoloured.
    assert all(len(v) == 3 for v in headlines.values())
    assert set(arena_event_names()) == set(ARENA_EVENTS)


def test_delight_magnitude_scales_and_defeat_has_honour():
    small = delight_moment("comeback", "g", DAY, theme="neon",
                           magnitude=0.0)
    huge = delight_moment("comeback", "g", DAY, theme="neon",
                          magnitude=1.0)
    assert huge.intensity > small.intensity
    assert huge.particles["count"] > small.particles["count"]
    defeat = delight_moment("graceful_defeat", "g", DAY, theme="royal",
                            subject="Ada")
    assert defeat.intensity < huge.intensity
    assert "shame" not in defeat.body or "not the shame" in defeat.body
    assert defeat.particles["count"] < huge.particles["count"]


def test_delight_never_interrupts_critical_and_unknown_is_loud():
    for kind in ("error", "moderation", "payment", "security",
                 "refusal"):
        assert delight_moment("champion_crowned", "g", DAY,
                              context_kind=kind) is None
    with pytest.raises(ValueError):
        delight_moment("meteor_strike", "g", DAY)


def test_delight_engine_exactly_once_cooldown_budget():
    now = [1000.0]
    engine = ArenaDelightEngine(budget_per_day=2, clock=lambda: now[0])
    first = engine.offer("comeback", "g", event_id="m1", day=DAY,
                         theme="neon", subject="Ada")
    assert first is not None
    # Same event id again: exactly once, however it is re-offered.
    assert engine.offer("comeback", "g", event_id="m1", day=DAY,
                        theme="royal") is None
    assert engine.stats["duplicate"] == 1
    # New id, same event, inside cooldown: held.
    assert engine.offer("comeback", "g", event_id="m2", day=DAY) is None
    assert engine.stats["cooldown"] == 1
    now[0] += 10_000                            # cooldown over
    assert engine.offer("comeback", "g", event_id="m2", day=DAY) \
        is not None
    # Daily budget of 2 now spent.
    now[0] += 10_000
    assert engine.offer("upset", "g", event_id="m3", day=DAY) is None
    assert engine.stats["budget"] == 1
    assert engine.budget_left("g", DAY) == 0
    assert engine.budget_left("other-tenant", DAY) == 2
    assert engine.stats["delivered"] == 2


def test_delight_engine_critical_does_not_burn_event_id():
    engine = ArenaDelightEngine(clock=lambda: 5000.0)
    assert engine.offer("champion_crowned", "g", event_id="final-1",
                        day=DAY, context_kind="payment") is None
    assert engine.stats["critical"] == 1
    # The same moment can still land once the context is right.
    assert engine.offer("champion_crowned", "g", event_id="final-1",
                        day=DAY, subject="Ada") is not None
    with pytest.raises(ValueError):
        engine.offer("comeback", "g", event_id="", day=DAY)


def test_delight_engine_dry_run_consumes_nothing():
    engine = ArenaDelightEngine(clock=lambda: 5000.0)
    preview = engine.offer("upset", "g", event_id="u1", day=DAY,
                           dry_run=True, subject="Ada")
    assert preview is not None and engine.stats["delivered"] == 0
    assert engine.offer("upset", "g", event_id="u1", day=DAY,
                        subject="Ada") is not None


# --- preview packets ----------------------------------------------------

def test_preview_packet_wa_tg_parity_and_gaps_named():
    transport = FakeDesignTransport()
    packet = preview_packet(
        "lagos-group", DAY, event="comeback", subject="Ada",
        rows=(("Score", "540"), ("Rank", "1")), transport=transport)
    tg, wa = packet.platforms["telegram"], packet.platforms["whatsapp"]
    assert "<b>" in tg["text"] and "<b>" not in wa["text"]
    assert "*" in wa["text"]
    for plat in (tg, wa):
        assert "Ada" in plat["plain"] and "540" in plat["plain"]
        assert plat["within_budget"] is True
        assert plat["accessible_text"]
        assert "Powered by peacethefirst" in plat["text"]
    assert tg["buttons"][0]["style"] == "success"
    assert all("style" not in b for b in wa["buttons"])
    assert any("button colours" in g for g in wa["gaps"])
    assert packet.audit["ok"] is True
    assert packet.critique["accessibility_gate_ok"] is True
    assert packet.critique["overall"] >= 65
    assert packet.delight["event"] == "comeback"
    assert all(leg["fake"] and leg["status"] == "spec-recorded-not-sent"
               for leg in packet.legs)
    assert len(transport.recorded) == len(packet.legs) == 4
    json.dumps(packet.to_dict())
    assert packet.to_dict()["fake_transport_only"] is True


def test_preview_packet_whatsapp_button_cap_overflow_listed():
    buttons = tuple(Button(f"Go {i}", f"arena go{i}") for i in range(5))
    packet = preview_packet("g", DAY, title="Pick a door",
                            buttons=buttons)
    wa = packet.platforms["whatsapp"]
    assert len(wa["buttons"]) == 3
    assert wa["overflow_actions"] == ["arena go3", "arena go4"]
    assert any("cap at 3" in g for g in wa["gaps"])
    assert len(packet.platforms["telegram"]["buttons"]) == 5


def test_preview_packet_all_events_all_themes_audit_ok():
    for event in arena_event_names():
        for theme in THEMES:
            packet = preview_packet("g", DAY, theme=theme, event=event,
                                    subject="Ada Lovelace",
                                    rows=(("Score", "540"),))
            assert packet.audit["ok"], (event, theme, packet.audit)
            assert packet.critique["accessibility_gate_ok"]


def test_preview_packet_escapes_user_text_per_platform():
    packet = preview_packet("g", DAY, title="<b>Ada & Co</b>",
                            body="5 < 6 & *stars*")
    tg, wa = packet.platforms["telegram"], packet.platforms["whatsapp"]
    # Title letters are styled, markup chars are escaped: the only
    # real <b> is the renderer's own emphasis wrapper.
    assert "&lt;" in tg["text"] and "&amp;" in tg["text"]
    assert tg["text"].count("<b>") == 1
    assert "<b>Ada & Co</b>" in tg["plain"]
    assert "\\*stars\\*" in wa["text"]


def test_preview_packet_reduced_and_accessible_modes():
    packet = preview_packet("g", DAY, event="champion_crowned",
                            subject="Ada", reduced_motion=True,
                            accessible=True)
    assert packet.card["particles"]["count"] == 0
    assert packet.pairing["body"] in ("plain", "sans")
    assert packet.pairing["accessible"] is True
    assert packet.audit["flash_hz"] <= packet.audit["flash_cap_hz"]


def test_preview_all_themes_rotation_shop_window():
    out = preview_all_themes("lagos-group", DAY,
                             event="champion_crowned", subject="Ada")
    assert out["pick"] == "rotate"
    assert out["wearing_today"] in THEMES
    assert set(out["themes"]) == set(THEMES)
    names = {v["identity_name"] for v in out["themes"].values()}
    assert len(names) == 3                      # three distinct voices
    assert all(v["audit_ok"] for v in out["themes"].values())
    assert all(v["wcag"] in ("AA", "AAA") for v in out["themes"].values())
    json.dumps(out)


def test_preview_packet_unknown_platform_loud_and_critique_shape():
    with pytest.raises(ValueError):
        preview_packet("g", DAY, platforms=("carrier-pigeon",))
    packet = preview_packet("g", DAY, event="photo_finish",
                            subject="Ada")
    dims = packet.critique["dimensions"]
    assert set(dims) == {"identity_distinctiveness", "typography",
                         "creativity", "coherence", "motion",
                         "delight", "accessibility", "platform_parity"}
    assert all(0 <= v <= 100 for v in dims.values())
