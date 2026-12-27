"""Wave 53 design deeper: Motion Cards generated storyboards.

Festival/arena compositions, generated choreography (not presets),
kinetic typography with dwell budget, WCAG/flash/vestibular audit
measured on the artefact, reduced-motion storyboard, honest WA/TG
legs, powered A/B fun eval.  Fake transport only; no network.
"""
import json
from datetime import date

import pytest

from nomorals.designux.motion_cards import (
    ARENA_MOMENTS,
    FakeMotionTransport,
    FunExperiment,
    MotionCardError,
    analyse_flash,
    arena_card,
    audit_storyboard,
    build_preview_packet,
    critique_storyboard,
    deliver_motion_packet,
    festival_card,
    generate_choreography,
    generation_diversity,
    kinetic_type_plan,
    luminance_series,
    motion_integrator_bundle,
    motion_variants,
    plan_fun_experiment,
    reading_time_ms,
    required_sample_size,
    scene_dwell_ms,
    vestibular_load,
)
from nomorals.designux.typography import plain

DAY = date(2026, 12, 24)
FEST = {"name": "Empire Nights Festival",
        "tagline": "Three stages, one skyline",
        "date_label": "Sat 20 Dec", "venue": "Tafawa Balewa Square",
        "lineup": [{"name": "Ada Waves", "stage": "Main",
                    "time": "20:00"},
                   {"name": "Bola Brass", "stage": "River",
                    "time": "18:30"}, "Chidi Keys"],
        "countdown_label": "6 days", "prize": 500000}
ARENA = {"moment": "champion", "subject": "Ada", "winner": "Ada",
         "score": "3-2", "prize_pool": 250000,
         "rows": [["Rounds", "5"], ["Fastest win", "41s"]]}
THEMES = ["neon", "royal", "lagos_pop"]
DISPLAYS = {"neon": "Neon Empire", "royal": "Royal Ledger",
            "lagos_pop": "Lagos Pop"}


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("builder,data", [(festival_card, FEST),
                                          (arena_card, ARENA)])
def test_every_kind_every_theme_audits_clean(builder, data, theme):
    sb = builder(data, tenant="group-1", day=DAY, theme=theme)
    audit = audit_storyboard(sb)
    assert audit["ok"], audit["findings"]
    assert sb.display == DISPLAYS[theme]
    assert [s.name for s in sb.scenes] == [
        "opening", "lineup" if sb.kind == "festival" else "detail",
        "detail" if sb.kind == "festival" else "verdict", "finale"]
    assert audit["min_ratio"] >= 3.0
    assert audit["flash"]["ok"] and audit["flash"]["flashes"] == 0
    assert sb.alt_text and sb.title.split()[0] in sb.alt_text
    assert 4000 < sb.total_duration_ms <= 12000
    # scenes are contiguous and ordered
    for prev, cur in zip(sb.scenes, sb.scenes[1:]):
        assert cur.start_ms == prev.end_ms


def test_generated_not_presets_deterministic_and_diverse():
    a = festival_card(FEST, tenant="group-1", day=DAY, theme="neon")
    b = festival_card(FEST, tenant="group-1", day=DAY, theme="neon")
    assert a.fingerprint == b.fingerprint
    assert a.choreography == b.choreography
    assert a.contact_sheet_svg() == b.contact_sheet_svg()
    samples = [generate_choreography(
        tenant=f"tenant-{i}", day=DAY, kind="festival",
        subject="Empire Nights", theme="neon") for i in range(24)]
    report = generation_diversity(samples)
    assert report["distinct_ratio"] == 1.0
    assert report["beat_spread_ms"] > 100
    assert len(report["staggers_seen"]) >= 3
    assert len(report["entrances_seen"]) >= 3
    # easing is a generated curve with exact endpoints, no chaos
    for s in samples:
        pts = s["easing"]["points"]
        assert 0.15 <= pts[0] <= 0.7 and pts[3] <= 1.15
        assert s["easing"]["samples"][0] == 0.0
        assert s["easing"]["samples"][-1] == 1.0
        assert s["generated"] is True


def test_vestibular_budget_by_construction():
    for i in range(40):
        choreo = generate_choreography(
            tenant=f"t{i}", day=DAY, kind="arena", subject="Final",
            theme="royal", magnitude=1.0)
        assert choreo["vestibular"]["budget_ok"], choreo["vestibular"]
        assert choreo["vestibular"]["score"] <= 65
    still = vestibular_load({"travel_px": 0, "rotation_deg": 0,
                             "scale_delta": 0, "parallax_layers": 1})
    assert still["band"] == "static" and still["score"] == 0


def test_reduced_motion_is_a_static_storyboard_same_facts():
    full = arena_card(ARENA, tenant="g", day=DAY, theme="lagos_pop")
    reduced = arena_card(ARENA, tenant="g", day=DAY, theme="lagos_pop",
                         reduced_motion=True)
    assert reduced.choreography["travel_px"] == 0
    assert reduced.choreography["rotation_deg"] == 0
    assert reduced.choreography["particle_count"] == 0
    assert reduced.choreography["vestibular"]["band"] == "static"
    assert [s.headline for s in reduced.scenes] == \
        [s.headline for s in full.scenes]
    assert [s.rows for s in reduced.scenes] == \
        [s.rows for s in full.scenes]
    assert "static scenes" in reduced.alt_text
    assert audit_storyboard(reduced)["ok"]
    packet = build_preview_packet(reduced)
    assert packet["legs"]["whatsapp"]["kind"] == "poster_plus_caption"
    assert any("reduced motion" in g
               for g in packet["legs"]["whatsapp"]["gaps"])


def test_kinetic_type_reveal_then_dwell():
    plan = kinetic_type_plan("Ada takes the crown", font="sans_bold",
                             beat_ms=600, stagger_step_ms=100)
    assert [w["at_ms"] for w in plan["words"]] == [0, 100, 200, 300]
    assert plain(plan["headline_styled"]).lower() == \
        "ada takes the crown"
    assert plan["reading_ms"] == reading_time_ms("Ada takes the crown")
    reduced = kinetic_type_plan("Ada wins", font="sans_bold",
                                beat_ms=600, stagger_step_ms=100,
                                reduced_motion=True)
    assert reduced["reveal_ms"] == 0
    # dwell grows with words and rows; scenes honour it
    assert scene_dwell_ms("Hi", "", []) < \
        scene_dwell_ms("A much longer headline here", "and a body",
                       [("A", "1"), ("B", "2")])
    sb = festival_card(FEST, tenant="g", day=DAY, theme="royal")
    for scene in sb.scenes:
        assert scene.duration_ms >= scene.kinetic["reveal_ms"] + \
            scene_dwell_ms(scene.headline, scene.body, scene.rows)


def test_flash_analysis_catches_a_strobe():
    strobe = [{"t_ms": i * 50,
               "luminance": 0.9 if i % 2 else 0.1}
              for i in range(40)]
    result = analyse_flash(strobe)
    assert not result["ok"] and result["worst_flash_hz"] > 3
    calm = [{"t_ms": i * 50, "luminance": 0.4} for i in range(40)]
    assert analyse_flash(calm)["ok"]
    sb = arena_card(ARENA, tenant="g", day=DAY, theme="neon")
    series = luminance_series(sb)
    assert series[0]["t_ms"] == 0
    assert analyse_flash(series)["flashes"] == 0


def test_facts_never_invented():
    versus = arena_card({"moment": "versus", "a": "Ada", "b": "Bola"},
                        tenant="g", day=DAY, theme="neon")
    assert "Still to play" in versus.text_storyboard()
    assert "wins" not in versus.scenes[2].headline
    bare = festival_card({"name": "Mystery Fest"}, tenant="g", day=DAY,
                         theme="royal")
    text = bare.text_storyboard()
    assert "to be announced" in text
    assert bare.decor_line  # decoration exists and is labelled
    assert bare.to_dict()["decor_is_fact_free"] is True


@pytest.mark.parametrize("moment", ARENA_MOMENTS)
def test_every_arena_moment(moment):
    sb = arena_card({"moment": moment, "subject": "Ada", "a": "Ada",
                     "b": "Bola", "winner": "Ada", "score": "2-1",
                     "streak": 7}, tenant="g", day=DAY,
                    theme="lagos_pop")
    assert sb.moment == moment
    assert audit_storyboard(sb)["ok"]


def test_bad_calls_are_loud():
    with pytest.raises(MotionCardError):
        festival_card({}, tenant="g", day=DAY)
    with pytest.raises(MotionCardError):
        arena_card({"moment": "dance_off"}, tenant="g", day=DAY)
    with pytest.raises(MotionCardError):
        build_preview_packet(
            arena_card(ARENA, tenant="g", day=DAY), channels=("sms",))
    with pytest.raises(MotionCardError):
        required_sample_size(baseline_rate=0.2, mde=0)


def test_preview_packet_text_svg_alt_and_honest_legs():
    sb = festival_card(FEST, tenant="g", day=DAY, theme="neon")
    packet = build_preview_packet(sb)
    json.dumps(packet)  # serialisable whole
    assert packet["contact_sheet_svg"].startswith("<svg")
    assert "role='img'" in packet["contact_sheet_svg"]
    assert "prefers-reduced-motion" in packet["contact_sheet_svg"]
    assert packet["poster_svg"].startswith("<svg")
    assert "Ada Waves" in packet["text"]
    assert "Ada Waves" in packet["alt_text"]
    assert packet["plain_text"]
    assert packet["audit"]["ok"]
    assert packet["fake_transport_only"] is True
    tg = packet["legs"]["telegram"]
    assert tg["kind"] == "live_edit_storyboard"
    assert tg["final_frame_is_complete"] is True
    ats = [f["at_ms"] for f in tg["frames"]]
    assert all(b - a >= 1000 for a, b in zip(ats, ats[1:]))
    assert tg["reply_markup"]["inline_keyboard"]
    wa = packet["legs"]["whatsapp"]
    assert wa["live_edit"] is False
    assert any("no live edit" in g for g in wa["gaps"])
    if wa["kind"] == "animated_sticker_plus_poster":
        assert wa["sticker"]["size_px"] == 512
        assert "spec only" in wa["sticker"]["status"]
    assert len(wa.get("buttons", [])) <= 3
    assert "1. Lineup" in packet["legs"]["numbered"]["text"]


def test_button_overflow_and_callback_budget():
    many = [{"id": f"festival:act{i}", "label": f"Act {i}"}
            for i in range(6)]
    sb = festival_card({**FEST, "buttons": many}, tenant="g", day=DAY,
                       theme="royal")
    packet = build_preview_packet(sb)
    wa = packet["legs"]["whatsapp"]
    assert wa["kind"] == "poster_plus_list"
    assert len(wa["rows"]) == 6
    long_id = "arena:" + "x" * 80
    sb2 = arena_card({**ARENA, "buttons": [(long_id, "Too long"),
                                           ("arena:play", "Play")]},
                     tenant="g", day=DAY, theme="neon")
    tg = build_preview_packet(sb2)["legs"]["telegram"]
    assert tg["omitted_buttons"] == [long_id]
    flat = [b for row in tg["reply_markup"]["inline_keyboard"]
            for b in row]
    assert [b["callback_data"] for b in flat] == ["arena:play"]


def test_fake_legs_pending_dedupe_failed():
    packet = build_preview_packet(
        arena_card(ARENA, tenant="g", day=DAY, theme="neon"))
    pending = deliver_motion_packet(packet)
    assert all(leg["status"] == "pending" for leg in pending)
    transport = FakeMotionTransport(fail=("whatsapp",))
    first = deliver_motion_packet(packet, transport)
    by_channel = {leg["channel"]: leg["status"] for leg in first}
    assert by_channel == {"whatsapp": "failed",
                          "telegram": "sent", "numbered": "sent"}
    second = deliver_motion_packet(packet, transport)
    by_channel = {leg["channel"]: leg["status"] for leg in second}
    assert by_channel["telegram"] == "deduped"
    assert by_channel["whatsapp"] == "failed"  # retryable, not faked


def test_privacy_scrubbing():
    sb = arena_card({"moment": "champion",
                     "winner": "+234 801 234 5678",
                     "subject": "ada@example.com"},
                    tenant="g", day=DAY, theme="neon")
    blob = sb.text_storyboard() + sb.alt_text + sb.contact_sheet_svg()
    assert "801" not in blob and "example.com" not in blob


def test_rotation_decides_theme_when_unpinned():
    seen = {festival_card(FEST, tenant=f"group-{i}", day=DAY).theme
            for i in range(12)}
    assert seen <= set(THEMES) and len(seen) >= 2


def test_critique_is_measured_and_gated():
    sb = arena_card(ARENA, tenant="g", day=DAY, theme="royal")
    critique = critique_storyboard(sb)
    assert critique["accessibility_gate_ok"] is True
    assert set(critique["dimensions"]) == {
        "hierarchy", "balance", "rhythm", "typography", "motion",
        "creativity", "accessibility"}
    assert critique["overall"] >= 65
    assert "live proof owed" in critique["verdict"]


def test_narration_script_timed_and_honest():
    sb = festival_card(FEST, tenant="g", day=DAY, theme="lagos_pop")
    script = sb.narration_script()
    assert [ln["scene"] for ln in script["lines"]] == \
        [s.name for s in sb.scenes]
    assert all(ln["speech_ms"] > 0 for ln in script["lines"])
    assert isinstance(script["fits"], bool)


def test_required_sample_size_maths():
    n = required_sample_size(baseline_rate=0.20, mde=0.03)
    assert 2500 < n < 3500
    # smaller effect = bigger price; higher power = bigger price
    assert required_sample_size(baseline_rate=0.20, mde=0.01) > n
    assert required_sample_size(baseline_rate=0.20, mde=0.03,
                                power=0.90) > n


def test_fun_experiment_guardrails_and_winner():
    sb = arena_card(ARENA, tenant="g", day=DAY, theme="neon")
    plan = plan_fun_experiment(sb, baseline_rate=0.2, mde=0.05)
    assert plan["total_exposures_needed"] == \
        plan["required_sample_per_variant"] * 3
    assert all(v["a11y_score"] >= 80 for v in plan["variants"])
    exp = FunExperiment(sb, baseline_rate=0.2, mde=0.05)
    # reduced-motion people never get kinetic variants
    for i in range(20):
        variant = exp.assign("g", f"user-{i}", reduced_motion=True)
        assert variant.name == "static_poster"
    # deterministic assignment
    assert exp.assign("g", "ada").name == exp.assign("g", "ada").name
    # under-powered: no winner, reason named
    exp.record("kinetic_full", "exposures", 10)
    assert exp.report()["winner"] is None
    # powered + separated + clean: winner ships
    need = exp.required
    for name, conv in (("kinetic_full", int(need * 0.30)),
                       ("kinetic_gentle", int(need * 0.20)),
                       ("static_poster", int(need * 0.18))):
        exp.record(name, "exposures", need)
        exp.record(name, "conversions", conv)
        exp.record(name, "returned_next_day", int(need * 0.4))
        exp.record(name, "completed", int(need * 0.6))
        exp.record(name, "delight_hits", int(need * 0.5))
    report = exp.report()
    assert report["winner"] == "kinetic_full", report["reason"]
    assert report["fun"]["kinetic_full"]["score"] > 0
    assert report["guardrails"]["reduced_motion_never_kinetic"]


def test_fun_experiment_complaint_brake():
    sb = arena_card(ARENA, tenant="g", day=DAY, theme="royal")
    exp = FunExperiment(sb, baseline_rate=0.2, mde=0.05)
    need = exp.required
    for name, conv, complaints in (
            ("kinetic_full", int(need * 0.30), 500),
            ("kinetic_gentle", int(need * 0.20), 0),
            ("static_poster", int(need * 0.18), 0)):
        exp.record(name, "exposures", need)
        exp.record(name, "conversions", conv)
        exp.record(name, "complaints", complaints)
    report = exp.report()
    assert report["winner"] is None
    assert "complaint" in report["reason"]


def test_variants_measured_a11y():
    sb = festival_card(FEST, tenant="g", day=DAY, theme="neon")
    variants = {v.name: v for v in motion_variants(sb)}
    assert variants["static_poster"].a11y_score >= \
        variants["kinetic_full"].a11y_score
    assert dict(variants["static_poster"].params)["reduced_motion"] \
        == "true"


def test_integrator_bundle_declares_unwired():
    bundle = motion_integrator_bundle()
    assert bundle["department"] == "designux.motion_cards"
    assert bundle["themes"] == THEMES
    assert all(not c["wired"] for c in bundle["commands_proposed"])
    assert "live" in bundle["delivery"]
