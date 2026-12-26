"""Wave 32 design/UX department — fake transport only, no network,
no push.  Standalone package: imports only nomorals.designux."""
from datetime import date

import pytest

from nomorals.designux import (
    ARCHETYPES,
    Block,
    Button,
    DesignUXDepartment,
    Experiment,
    Message,
    RichCard,
    Variant,
    accessible_text,
    apply_font,
    audit_card,
    audit_identity,
    audit_text,
    benchmark_report,
    button_tone,
    chunk,
    contrast_ratio,
    coverage,
    daily_surprise,
    ease,
    evaluate_fun,
    font_names,
    harmony,
    icon,
    identity_for,
    labelled,
    parse_command,
    plain,
    preset,
    readability,
    render,
    repair_contrast,
    season_for,
    seasonal_event,
    sticker_pack_spec,
    strip_emoji,
    style_text,
    surpasses,
    ticker_frames,
    wilson_interval,
)
from nomorals.designux.delight import DelightEngine, FunState
from nomorals.designux.motion import AnimationSpec, Keyframe
from nomorals.designux.typography import display_width, wrap_display


def card(**kw):
    base = dict(kind="celebration", title="Arena Champion",
                subtitle="Season final",
                rows=(("Winner", "Ada"), ("Score", "540")),
                body="A final worth remembering.", badge="win",
                animation="celebrate",
                buttons=(Button("Rematch", "game rematch"),
                         Button("Delete", "game delete")))
    base.update(kw)
    return RichCard(**base)


# typography ---------------------------------------------------------
def test_fonts_generated_and_invertible():
    assert len(font_names()) >= 20
    for name in font_names():
        styled = apply_font("Arena 540", name)
        if name in ("superscript", "subscript", "squared",
                    "negative_squared", "negative_circled", "smallcaps",
                    "script", "fraktur"):  # partial / case-folding alphabets
            continue  # partial alphabets: coverage is honest, not total
        assert plain(styled) == "Arena 540", name


def test_double_struck_exceptions_and_coverage():
    assert apply_font("R", "double_struck") == "ℝ"
    assert coverage("abc123", "monospace") == 1.0
    assert coverage("abc123", "script") == 0.5  # no digits, said plainly
    assert apply_font("x", "no-such-font") == "x"  # never eats text


def test_style_text_protects_typed_tokens():
    out = style_text("Run /arena now, see https://x.test/a @ada #win",
                     "serif_bold")
    assert "/arena" in out and "https://x.test/a" in out
    assert "@ada" in out and "#win" in out
    assert plain(out).startswith("Run /arena")


def test_readability_and_width():
    assert readability("Arena", "sans") > readability("Arena", "fraktur_bold")
    long = " ".join(["word"] * 40)
    assert readability(long, "sans") < readability("Arena", "sans")
    assert display_width("a你b") == 4
    assert all(display_width(ln) <= 20 for ln in wrap_display(long, 20))


# identity -----------------------------------------------------------
def test_identity_deterministic_tenant_and_season_vary():
    a = identity_for("group-a", "summer")
    assert a == identity_for("group-a", "summer")
    assert a.fingerprint != identity_for("group-b", "summer").fingerprint
    assert a.palette.accent != identity_for("group-a", "winter").palette.accent
    assert identity_for("group-a", "bogus").season == "neutral"


def test_identity_contrast_by_construction_all_seasons_dark_light():
    for season in ("spring", "summer", "autumn", "winter",
                   "rainy", "dry", "festival", "neutral"):
        for dark in (False, True):
            ident = identity_for(f"t-{season}", season, dark=dark)
            audit = ident.palette.audit()
            assert audit["ink_on_bg"] >= 4.5, (season, dark, audit)
            assert audit["accent_ink_on_accent"] >= 4.5


def test_season_hemisphere_and_tropical():
    assert season_for(date(2026, 12, 23)) == "winter"
    assert season_for(date(2026, 12, 23), "south") == "summer"
    assert season_for(date(2026, 12, 23), climate="tropical") == "dry"
    assert season_for(date(2026, 7, 1), climate="tropical") == "rainy"


def test_overrides_sovereign_but_legible():
    ident = identity_for("g", "neutral",
                         overrides={"background": "#000000",
                                    "header_font": "monospace"})
    assert ident.header_font == "monospace"
    assert contrast_ratio(ident.palette.ink, "#000000") >= 4.5
    with pytest.raises(ValueError):
        identity_for("g", overrides={"header_font": "nope"})
    with pytest.raises(ValueError):
        identity_for("g", overrides={"surprise": 1})


def test_colour_tools():
    assert contrast_ratio("#000000", "#FFFFFF") == 21.0
    fixed = repair_contrast("#777777", "#FFFFFF")
    assert contrast_ratio(fixed, "#FFFFFF") >= 4.5
    assert len(harmony("#3366CC", "triadic")) == 3


# formatting ---------------------------------------------------------
def test_render_platform_parity_and_footer_exact():
    ident = identity_for("group-a", "festival")
    msg = Message("Results", (Block("kv", rows=(("Score", "540"),)),
                              Block("body", "Well played <all> & sundry")),
                  buttons=(Button("Rematch", "game rematch"),))
    tg = render(msg, ident, "telegram")
    wa = render(msg, ident, "whatsapp")
    plain_r = render(msg, ident, "plain")
    for out in (tg, wa, plain_r):
        assert out["text"].endswith("Powered by peacethefirst")
        assert "540" in out["plain"]
    assert "&lt;all&gt;" in tg["text"]          # escaped, not injected
    assert tg["buttons"][0]["style"] == "success"
    assert "style" not in wa["buttons"][0]       # WA has no button colours
    assert wa["gaps"]                            # gaps named, not hidden


def test_free_conversation_never_styled_and_chunking():
    ident = identity_for("g", "summer")
    msg = Message.simple("hi", "just talking", system=False, footer=False)
    assert render(msg, ident, "telegram")["plain"] == "hi\njust talking"
    assert chunk("x" * 5000, 2000) == ["x" * 2000, "x" * 2000, "x" * 1000]
    assert button_tone("game delete confirm") == "success"  # last verb wins
    assert button_tone("menu") == "primary"


# cards / hooks ------------------------------------------------------
def test_card_renders_every_fidelity():
    ident = identity_for("group-a", "summer")
    c = card(title="Win <script>alert(1)</script>")
    assert "╭" in c.render_text(ident)
    assert "<script>alert" not in c.render_html(ident)
    svg = c.render_svg(ident)
    assert svg.startswith("<svg") and "<script>" not in svg
    assert "&lt;script&gt;" in svg  # escaped text, never markup
    assert "Ada" in c.alt_text()
    hooks = c.hooks(ident)
    assert {h.kind for h in hooks} == {"image", "sticker", "audio", "animation"}
    assert all(h.alt_text for h in hooks if h.kind in ("image", "sticker"))
    pack = sticker_pack_spec(ident)
    assert pack["stickers"] and all(s["alt_text"] for s in pack["stickers"])
    with pytest.raises(ValueError):
        card(kind="nope")


# icons / motion -----------------------------------------------------
def test_icons_labelled_and_strippable():
    assert icon("win") == "🏆" and icon("nope") == ""
    assert labelled("win", "Ada wins") == "🏆 Ada wins"
    assert "[win]" in strip_emoji("🏆 Ada wins")


def test_motion_easing_reduced_and_flash_cap():
    for name in ("linear", "ease_in_out", "bounce_out", "spring"):
        assert ease(name, 0) == 0 and abs(ease(name, 1) - 1) < 1e-9
    spec = preset("celebrate")
    assert spec.sample(1.0)["opacity"] == 1
    assert spec.reduced().duration_ms <= 200
    assert "prefers-reduced-motion" in spec.css()
    assert ticker_frames("one two three four", spec.reduced()) == ["one two three four"]
    assert ticker_frames("one two three four")[-1] == "one two three four"
    with pytest.raises(ValueError):
        AnimationSpec("flashy", 500,
                      (Keyframe(0.0, (("opacity", 0),)),
                       Keyframe(1.0, (("opacity", 1),))), flash_hz=10)


# delight ------------------------------------------------------------
def test_easter_eggs_cooldown_budget_and_critical_silence():
    now = [1000.0]
    eng = DelightEngine(surprise_budget_per_day=2, clock=lambda: now[0])
    hit = eng.check("g", "u", "happy birthday Ada!", day=date(2026, 12, 23))
    assert hit and hit["egg"] == "birthday-song"
    assert eng.check("g", "u", "happy birthday again",
                     day=date(2026, 12, 23)) is None  # cooldown
    assert eng.check("g", "u", "happy birthday", kind="moderation",
                     day=date(2026, 12, 23)) is None  # critical: no delight
    eng.check("g", "u", "secret menu please", day=date(2026, 12, 23))
    assert eng.check("g", "u", "↑↑↓↓←→←→", day=date(2026, 12, 23)) is None  # budget


def test_fun_streaks_and_generated_events():
    state = FunState()
    assert state.touch(date(2026, 12, 21))["streak"] == 1
    assert state.touch(date(2026, 12, 22))["streak"] == 2
    assert state.touch(date(2026, 12, 25))["streak"] == 1  # reset, no shame
    ev = seasonal_event("rainy", "lagos-group", date(2026, 7, 1))
    assert ev["name"] == "First Rain Dance"
    assert daily_surprise("g", date(2026, 1, 1)) == daily_surprise("g", date(2026, 1, 1))


# accessibility ------------------------------------------------------
def test_audit_catches_and_accessible_twin_repairs():
    styled_wall = apply_font(" ".join(["beautiful"] * 30), "script")
    audit = audit_text(styled_wall)
    assert not audit.ok and audit.score < 100
    twin = accessible_text("🏆 " + apply_font("Arena Champion", "double_struck"))
    assert "Arena Champion" in twin and "[win]" in twin
    ident = identity_for("g", "winter")
    assert audit_identity(ident).ok
    assert audit_card(card(), ident).score >= 80


# experiment / fun eval ----------------------------------------------
def test_ab_assignment_stable_and_winner_needs_evidence():
    exp = Experiment("look", (Variant("a"), Variant("b")),
                     min_sample_per_variant=50)
    assert exp.assign("g", "u1") == exp.assign("g", "u1")
    exp.record("a", "exposures", 100); exp.record("a", "conversions", 10)
    exp.record("b", "exposures", 100); exp.record("b", "conversions", 30)
    report = exp.report()
    assert report["winner"] == "b"
    small = Experiment("small", (Variant("a"), Variant("b")))
    small.record("a", "exposures", 5); small.record("b", "exposures", 5)
    assert small.report()["winner"] is None
    lo, hi = wilson_interval(30, 100)
    assert lo < 0.3 < hi


def test_a11y_guardrail_beats_pretty():
    exp = Experiment("look2", (Variant("pretty", a11y_score=40),
                               Variant("kind", a11y_score=95)),
                     min_sample_per_variant=10)
    for v, conv in (("pretty", 90), ("kind", 20)):
        exp.record(v, "exposures", 100); exp.record(v, "conversions", conv)
    assert exp.report()["winner"] != "pretty"


def test_fun_evaluation():
    good = evaluate_fun(participants=100, returned_next_day=70,
                        completed=80, delight_hits=50, complaints=1)
    bad = evaluate_fun(participants=100, returned_next_day=5,
                       completed=10, delight_hits=2, complaints=20)
    assert good["score"] > bad["score"] and "expand" in good["verdict"]
    assert evaluate_fun(participants=0, returned_next_day=0, completed=0,
                        delight_hits=0, complaints=0)["score"] == 0


# benchmark / department ---------------------------------------------
def test_benchmark_surpasses_archetypes():
    ident = identity_for("group-a", "festival")
    report = benchmark_report(ident, card())
    for name in ARCHETYPES:
        assert report["archetypes"][name]["surpasses"], name
        assert "accessibility" in report["archetypes"][name]["wins"]
    assert surpasses(report["ours"], ARCHETYPES["RichCards"])


def test_department_compose_pipeline_fake_only():
    dept = DesignUXDepartment()
    out = dept.compose("group-a", card(), platform="whatsapp",
                       season="rainy", day=date(2026, 7, 1))
    assert out["identity"]["season"] == "rainy"
    assert out["audit"]["ok"]
    assert out["accessible"] and out["alt_text"]
    assert all(h["fake"] for h in out["hooks"])
    assert out["benchmark"]["ours_total"] > 60
    assert dept.health()["transport"] == "fake-only"
    assert parse_command(".design benchmark")["action"] == "design.benchmark"
    assert parse_command("hello") is None
