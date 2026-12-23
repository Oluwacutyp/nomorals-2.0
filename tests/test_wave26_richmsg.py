"""Wave 26 richmsg: expanded palettes/layouts/motifs/typography/animations,
occasion templates (birthday/invite/menu/announcement/invoice/event/
poll-card/sticker-card/...), generative variants, contrast, preview —
with wave-25 safety labels/caps intact (owner creative unlimited
labelled; stranger fake-payment refused)."""
import pytest

from nomorals.richmsg import (ANIMATIONS, LAYOUTS, MOTIFS, OCCASIONS, PALETTES,
                              TYPOGRAPHY, Ledger, Mode, Relation, RichMessageStudio,
                              RichMsgError, animated_variant, best_text_on,
                              build_invoice, build_occasion_card, build_sticker_card,
                              design_card, generative_variant, generative_variants,
                              occasion_catalog, palette_contrast_report,
                              render_html_preview, render_text_preview, to_telegram)
from nomorals.richmsg.core import assert_label_intact

HUGE = 99_999_999_00


# --- expansion counts + contrast ---
def test_expanded_design_space_counts():
    # wave25: 6 palettes / 4 typography / 4 layouts / 6 motifs / 5 animations
    assert len(PALETTES) == 16 and len(TYPOGRAPHY) == 8
    assert len(LAYOUTS) == 12 and len(MOTIFS) == 14 and len(ANIMATIONS) == 11
    assert len(OCCASIONS) == 14
    combos = len(PALETTES) * len(TYPOGRAPHY) * len(LAYOUTS) * len(MOTIFS)
    assert combos == 16 * 8 * 12 * 14  # 21,504 vs wave25 576


def test_every_palette_passes_wcag_aa_all_pairs():
    report = palette_contrast_report()
    assert set(report) == set(PALETTES)
    for name, ratios in report.items():
        assert ratios["aa"], (name, ratios)
        assert min(v for k, v in ratios.items() if k != "aa") >= 4.5
    assert palette_contrast_report("birthday_candy")["aa"]
    with pytest.raises(RichMsgError):
        palette_contrast_report("nope")
    assert best_text_on("#FFD166") == "#000000"
    assert best_text_on("#0B0B12") == "#FFFFFF"


def test_generative_variants_distinct_deterministic():
    vs = generative_variants("stephanie", 12)
    assert len(vs) == 12
    assert len({(v["palette"], v["typography"], v["layout"], v["motif"])
                for v in vs}) == 12
    assert generative_variants("stephanie", 12) == vs
    assert vs[0] == generative_variant("stephanie")
    for v in vs:
        assert v["palette"] in PALETTES and v["motif"] in MOTIFS
        assert 0 <= v["gradient_angle_deg"] < 360 and v["animation"] in ANIMATIONS
    with pytest.raises(RichMsgError):
        generative_variants("x", 0)


def test_animated_specs_all_kinds_reduced_motion():
    for kind in ANIMATIONS:
        a = animated_variant(kind)
        assert a["reduced_motion_fallback"]
        assert (a["keyframes"] == []) == (kind == "none")
        assert a["loop"] == (kind in ("shimmer", "float", "marquee",
                                       "pulse_ring", "gradient_shift"))
    with pytest.raises(RichMsgError):
        animated_variant("spin_forever")


# --- occasions ---
SAMPLES = {
    "birthday": {"name": "Ana", "message": "Cake at 7!"},
    "invite": {"name": "Ana", "title": "Gala", "start_ts": 9_999_999_999,
               "when": "Friday", "where": "Hall"},
    "menu": {"name": "Cafe", "currency": "BRL",
             "items": [{"label": "Coffee", "price_minor": 900},
                       {"label": "Cake", "price_minor": 1500}]},
    "announcement": {"title": "We moved", "message": "New address inside"},
    "invoice": {"invoice_id": "INV-1", "currency": "USD",
                "items": [{"label": "Work", "qty": 2, "unit_minor": 5000}]},
    "event": {"title": "Launch", "start_ts": 9_999_999_999,
              "when": "Sat", "where": "Studio"},
    "poll_card": {"question": "Lunch?", "options": ["Pizza", "Sushi"],
                  "name": "Ana"},
    "sticker_card": {"media_ref": "cas:abc", "title": "Hi", "message": "yo"},
    "sale": {"product_id": "p1", "title": "Shoes", "price_minor": 4999,
             "currency": "USD", "message": "50% off"},
    "payment_card": {"amount_minor": 2500, "currency": "USD",
                     "request_from": "owner", "name": "Ana"},
    "thank_you": {"name": "Ana", "message": "for everything"},
    "welcome": {"name": "Ana", "message": "glad you're here"},
    "reminder": {"title": "Dentist", "message": "tomorrow 9am"},
    "congratulations": {"name": "Ana", "message": "you did it"},
}


def test_every_occasion_builds_designed_previewable_card():
    assert set(SAMPLES) == set(OCCASIONS)
    catalog = {c["id"]: c for c in occasion_catalog()}
    assert set(catalog) == set(OCCASIONS)
    for occasion, fields in SAMPLES.items():
        spec = build_occasion_card(occasion, fields)
        meta = spec["meta"]
        assert meta["occasion"] == occasion
        assert meta["design"]["occasion"] == occasion
        assert meta["design"]["contrast"]["aa"]
        assert meta["design"]["palette_name"] == OCCASIONS[occasion]["palette"]
        assert meta["commerce"] == OCCASIONS[occasion]["commerce"]
        assert meta["not_a_payment_request"] == (not meta["commerce"])
        text, html = render_text_preview(spec), render_html_preview(spec)
        assert OCCASIONS[occasion]["label"] in text
        assert f'data-occasion="{occasion}"' in html
        assert f'data-motif="{OCCASIONS[occasion]["motif"]}"' in html
        assert to_telegram(spec)["method"]  # every occasion has TG parity


def test_occasion_missing_fields_and_unknown_refused():
    with pytest.raises(RichMsgError):
        build_occasion_card("birthday", {})
    with pytest.raises(RichMsgError):
        build_occasion_card("invoice", {"invoice_id": "x"})
    with pytest.raises(RichMsgError):
        build_occasion_card("wedding", {"name": "Ana"})


def test_occasion_seed_generative_and_override_win():
    a = build_occasion_card("birthday", SAMPLES["birthday"], seed="devon-9")
    b = build_occasion_card("birthday", SAMPLES["birthday"], seed="devon-9")
    assert a["meta"]["design"] == b["meta"]["design"]  # deterministic
    c = build_occasion_card("birthday", SAMPLES["birthday"], seed="devon-9",
                            palette="mono_ink", motif="hearts")
    assert c["meta"]["design"]["palette_name"] == "mono_ink"
    assert c["meta"]["design"]["motif"] == "hearts"
    with pytest.raises(RichMsgError):
        build_occasion_card("birthday", SAMPLES["birthday"], motif="lasers")


def test_menu_and_poll_display_lines_and_cta():
    menu = build_occasion_card("menu", SAMPLES["menu"])
    assert menu["kind"] == "list"
    assert "Coffee — 9.00 BRL" in menu["meta"]["display_lines"]
    assert "[Start an order]" in render_text_preview(menu)
    poll = build_occasion_card("poll_card", SAMPLES["poll_card"])
    assert poll["meta"]["display_lines"] == ["• Pizza", "• Sushi"]
    assert "<li>• Pizza</li>" in render_html_preview(poll)


def test_preview_escapes_occasion_injection():
    spec = build_occasion_card(
        "announcement", {"title": "<script>x</script>", "message": "<b>hi</b>"})
    html = render_html_preview(spec)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<b>hi</b>" not in html


# --- invoice builder + safety inheritance ---
def test_invoice_totals_computed_and_mismatch_refused():
    spec = build_invoice(invoice_id="INV-9", currency="BRL",
                         items=[{"label": "A", "qty": 3, "unit_minor": 1000},
                                {"label": "B", "unit_minor": 500}])
    assert spec["fields"]["total_minor"] == 3500
    assert spec["meta"]["amount_display"] == "35.00 BRL"
    assert "TEST" in spec["fields"]["note"]  # labelled in-card
    with pytest.raises(RichMsgError):
        build_invoice(invoice_id="INV-9", currency="BRL", total_minor=9999,
                      items=[{"label": "A", "unit_minor": 1000}])
    with pytest.raises(RichMsgError):  # float money refused
        build_invoice(invoice_id="INV-9", currency="BRL",
                      items=[{"label": "A", "unit_minor": 10.5}])


def test_commerce_occasions_keep_wave25_safety():
    # owner creative: unlimited, always labelled (invoice + payment card)
    inv = build_occasion_card(
        "invoice", {"invoice_id": "BIG", "currency": "BRL",
                    "items": [{"label": "Dream", "unit_minor": HUGE}]})
    assert "CREATIVE" in inv["fields"]["note"]
    assert inv["meta"]["guard"]["watermark"] == inv["meta"]["guard"]["label"]
    assert_label_intact(inv)
    stripped = build_occasion_card(
        "invoice", {"invoice_id": "BIG", "currency": "BRL",
                    "items": [{"label": "Dream", "unit_minor": HUGE}]})
    stripped["fields"]["note"] = "pay up"
    with pytest.raises(RichMsgError):
        assert_label_intact(stripped)
    # stranger fake-payment refused even labelled, every commerce occasion
    for occasion, fields in (
            ("invoice", {"invoice_id": "X", "currency": "BRL",
                         "items": [{"label": "D", "unit_minor": HUGE}]}),
            ("payment_card", {"amount_minor": HUGE, "currency": "BRL",
                              "request_from": "x"}),
            ("sale", {"product_id": "p", "title": "T", "price_minor": HUGE,
                      "currency": "BRL"})):
        with pytest.raises(RichMsgError):
            build_occasion_card(occasion, fields, relation=Relation.STRANGER)
    # test mode capped; real mode needs consent + no strangers
    with pytest.raises(RichMsgError):
        build_occasion_card(
            "payment_card", {"amount_minor": HUGE, "currency": "BRL",
                             "request_from": "x"}, mode=Mode.TEST)
    with pytest.raises(RichMsgError):
        build_occasion_card("invoice", SAMPLES["invoice"], mode=Mode.REAL,
                            relation=Relation.KNOWN)
    real = build_occasion_card("invoice", SAMPLES["invoice"], mode=Mode.REAL,
                               relation=Relation.KNOWN_CONSENTING,
                               consent_context="client agreed INV-1 in chat")
    assert real["meta"]["guard"]["label"] is None


def test_sticker_card_builder_and_studio_bundle(tmp_path):
    spec = build_sticker_card(media_ref="cas:xyz", caption="hi", animated=True)
    assert spec["kind"] == "sticker" and spec["fields"]["isAnimated"]
    with pytest.raises(RichMsgError):
        build_sticker_card(media_ref="")
    studio = RichMessageStudio(Ledger(tmp_path / "l.db"))
    bundle = studio.occasion_card("birthday", SAMPLES["birthday"], seed="s1")
    assert bundle["telegram"]["method"] == "sendMessage"
    assert "Happy birthday, Ana!" in bundle["preview_text"]
    inv = studio.occasion_card("invoice", SAMPLES["invoice"])
    assert inv["telegram"]["method"] == "sendInvoice"
    assert inv["telegram"]["labelled"] is True
    # commerce occasions still cannot bypass confirmation
    with pytest.raises(RichMsgError):
        studio.send_direct("t1", inv["spec"], "buyer")
    ok = studio.send_direct("t1", bundle["spec"], "group")
    assert ok["kind"] == "interactive"
