"""Wave 25 richmsg: catalog audit, builders, creative engine, safety,
confirmation ledger (exactly-once), Telegram parity, multi-tenancy."""
import pytest

from nomorals.richmsg import (BY_KEY, CATALOG, Ledger, Mode, Relation, RichMessageStudio,
                              RichMsgError, build_contact, build_event,
                              build_interactive_buttons, build_list_message, build_location,
                              build_order, build_poll, build_product_card,
                              build_request_payment, build_template_message, catalog_summary,
                              contrast_ratio, design_card, format_amount, generative_variant,
                              personalize, render_html_preview, render_text_preview,
                              to_telegram, wrap_ephemeral, wrap_view_once)
from nomorals.richmsg.catalog import ROUTES

HUGE_BRL_MINOR = 99_999_999_00  # R$99,999,999.00 — the screenshot amount


# --- catalog audit ---
def test_catalog_covers_required_types_and_labels_claims_unverified():
    required = {"request_payment", "send_payment", "order", "product", "catalog",
                "interactive", "buttons", "list", "template", "location", "live_location",
                "contact", "poll", "event", "album", "document", "audio_voice", "video_note",
                "sticker", "reaction", "edit", "revoke", "pin", "keep", "ephemeral",
                "view_once", "newsletter_status", "group_invite"}
    assert required <= set(BY_KEY)
    for e in CATALOG:
        assert "unverified" in e.provenance
        assert set(e.routes) == set(ROUTES)
    assert catalog_summary()["total"] == len(CATALOG) >= 40


# --- money / builders ---
def test_format_amount_minor_units_and_zero_exponent():
    assert format_amount(HUGE_BRL_MINOR, "BRL") == "99,999,999.00 BRL"
    assert format_amount(500, "JPY") == "500 JPY"
    assert format_amount(1234, "KWD") == "1.234 KWD"


def test_floats_and_bad_currency_rejected():
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=10.5, currency="BRL", request_from="x")
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=100, currency="brl", request_from="x")
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=0, currency="BRL", request_from="x")


def test_request_payment_spec_shape_and_amount1000():
    s = build_request_payment(amount_minor=1234, currency="BRL", request_from="5511@s.whatsapp.net",
                              item_count=3, note="lunch", expiry_ts=9_999_999_999)
    assert s["proto_name_claim"] == "requestPaymentMessage"
    assert "unverified" in s["provenance"]
    assert s["fields"]["amount1000"] == 12340  # milli-units claim
    assert s["fields"]["itemCount"] == 3
    assert "TEST" in s["fields"]["noteMessage"]["conversation"]  # labelled in-card


def test_expired_expiry_rejected():
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=100, currency="USD", request_from="x",
                              expiry_ts=100, now=200)


def test_other_builders_validate():
    assert build_poll(question="q?", options=["a", "b"])["fields"]["selectableOptionsCount"] == 1
    with pytest.raises(RichMsgError):
        build_poll(question="q?", options=["a", "a"])
    with pytest.raises(RichMsgError):
        build_location(lat=91, lon=0)
    assert "waid=5511999999999" in build_contact(display_name="Ana", phone="+55 11 99999-9999")["fields"]["vcard"]
    with pytest.raises(RichMsgError):
        build_interactive_buttons(body="hi", buttons=[{"id": "a", "text": "A"}, {"id": "a", "text": "B"}])
    lst = build_list_message(title="Menu", button_text="Open",
                             sections=[{"title": "S", "rows": [{"id": "1", "title": "One"}]}])
    assert lst["fields"]["sections"][0]["rows"][0]["id"] == "1"
    with pytest.raises(RichMsgError):
        build_event(name="x", start_ts=200, end_ts=100)
    with pytest.raises(RichMsgError):
        build_template_message(template_name="Bad Name", language="en")
    assert wrap_view_once(lst)["kind"] == "view_once"
    assert wrap_ephemeral(lst, 86400)["fields"]["expiration"] == 86400
    assert build_order(order_id="o1", title="T", item_count=2, total_minor=500,
                       currency="USD", seller_jid="s")["meta"]["guard"]["labelled"]
    assert build_product_card(product_id="p1", name="N", price_minor=500, currency="USD")["kind"] == "product"


# --- safety by design ---
def test_owner_creative_unlimited_but_labelled():
    s = build_request_payment(amount_minor=HUGE_BRL_MINOR, currency="BRL", request_from="owner",
                              mode=Mode.CREATIVE_OWNER, relation=Relation.OWNER_SELF, note="dream")
    assert "CREATIVE" in s["fields"]["noteMessage"]["conversation"]
    assert s["meta"]["guard"]["watermark"] == s["meta"]["guard"]["label"]


def test_test_mode_capped_and_stranger_creative_blocked():
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=HUGE_BRL_MINOR, currency="BRL", request_from="x",
                              mode=Mode.TEST, relation=Relation.OWNER_SELF)
    with pytest.raises(RichMsgError):  # no fake huge amounts to strangers, even labelled
        build_request_payment(amount_minor=HUGE_BRL_MINOR, currency="BRL", request_from="x",
                              mode=Mode.CREATIVE_OWNER, relation=Relation.STRANGER)


def test_real_mode_needs_consent_and_no_strangers():
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=5000, currency="USD", request_from="x",
                              mode=Mode.REAL, relation=Relation.KNOWN)
    with pytest.raises(RichMsgError):
        build_request_payment(amount_minor=5000, currency="USD", request_from="x",
                              mode=Mode.REAL, relation=Relation.STRANGER, consent_context="agreed")
    s = build_request_payment(amount_minor=5000, currency="USD", request_from="x",
                              mode=Mode.REAL, relation=Relation.KNOWN_CONSENTING,
                              consent_context="client agreed invoice #7 in chat")
    assert s["meta"]["guard"]["label"] is None


def test_label_stripping_refused_at_send(tmp_path):
    studio = RichMessageStudio(Ledger(tmp_path / "l.db"))
    spec = build_request_payment(amount_minor=HUGE_BRL_MINOR, currency="BRL", request_from="o",
                                 mode=Mode.CREATIVE_OWNER)
    spec["fields"]["noteMessage"]["conversation"] = "pay me"  # strip label
    with pytest.raises(RichMsgError):
        studio.draft("t1", spec, "k1")


# --- creative engine + preview ---
def test_generative_variant_deterministic_and_contrast_ok():
    assert generative_variant("stephanie") == generative_variant("stephanie")
    assert generative_variant("a") != generative_variant("b")
    assert contrast_ratio("#FFFFFF", "#000000") == 21.0
    assert personalize("Hi {name}, {missing}", {"name": "Ana"}) == "Hi Ana, {missing}"


def test_creative_card_bundle_beats_screenshot(tmp_path):
    studio = RichMessageStudio(Ledger(tmp_path / "l.db"))
    bundle = studio.creative_payment_card(
        tenant_id="t1", amount_minor=HUGE_BRL_MINOR, currency="BRL", request_from="owner",
        note="Silent Tech could never", seed="devon-1", personal={"name": "Stephanie"})
    spec = bundle["spec"]
    assert spec["meta"]["amount_display"] == "99,999,999.00 BRL"
    assert spec["meta"]["design"]["contrast_text_bg"] >= 4.5
    assert spec["meta"]["design"]["animation"]["reduced_motion_fallback"]
    assert "Stephanie" in bundle["preview_text"] and "CREATIVE" in bundle["preview_text"]
    assert "watermark" in bundle["preview_html"] and "CREATIVE" in bundle["preview_html"]
    assert bundle["telegram"]["method"] == "sendInvoice" and bundle["telegram"]["labelled"]


def test_html_preview_escapes_injection():
    spec = build_request_payment(amount_minor=100, currency="USD", request_from="o",
                                 note="<script>alert(1)</script>", mode=Mode.CREATIVE_OWNER)
    html_out = render_html_preview(design_card(spec, personal={"name": "<b>x</b>"}))
    assert "<script>" not in html_out and "&lt;script&gt;" in html_out
    assert "<b>x</b>" not in html_out


# --- confirmation ledger: exactly-once, tenant isolation, hash chain ---
def _real_spec():
    return build_request_payment(amount_minor=5000, currency="USD", request_from="shop",
                                 mode=Mode.REAL, relation=Relation.KNOWN_CONSENTING,
                                 consent_context="agreed in chat")


def test_confirmation_flow_exactly_once(tmp_path):
    studio = RichMessageStudio(Ledger(tmp_path / "l.db"))
    d = studio.draft("t1", _real_spec(), "order-7")
    assert studio.draft("t1", _real_spec(), "order-7")["replayed"] is True
    pend = studio.request_confirmation("t1", d["intent_id"])
    with pytest.raises(RichMsgError):
        studio.confirm_and_send("t1", d["intent_id"], "wrong-token", "buyer")
    out = studio.confirm_and_send("t1", d["intent_id"], pend["confirm_token"], "buyer")
    assert out["state"] == "sent" and out["receipt"]["transport"] == "fake"
    replay = studio.confirm_and_send("t1", d["intent_id"], pend["confirm_token"], "buyer")
    assert replay["replayed"] is True and len(studio.transport.sent) == 1  # no double-send
    assert studio.ledger.verify_chain() is True
    events = [a["event"] for a in studio.ledger.audit_trail("t1", d["intent_id"])]
    assert events == ["draft_created", "confirmation_requested", "confirm_rejected_bad_token",
                      "confirmed", "sent"]


def test_tenant_isolation_and_commerce_needs_confirmation(tmp_path):
    studio = RichMessageStudio(Ledger(tmp_path / "l.db"))
    d = studio.draft("tenant-a", _real_spec(), "k")
    with pytest.raises(RichMsgError):
        studio.request_confirmation("tenant-b", d["intent_id"])
    studio.save_template("tenant-a", "gold", {"palette": "midnight_gold"})
    with pytest.raises(RichMsgError):
        studio.get_template("tenant-b", "gold")
    with pytest.raises(RichMsgError):
        studio.send_direct("tenant-a", _real_spec(), "buyer")
    poll = build_poll(question="q?", options=["a", "b"])
    assert studio.send_direct("tenant-a", poll, "group")["kind"] == "poll"


# --- Telegram parity ---
def test_telegram_parity_mappings_and_named_gaps():
    btns = build_interactive_buttons(body="Pick", buttons=[{"id": "y", "text": "Yes"}])
    tg = to_telegram(btns)
    assert tg["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "y"
    assert to_telegram(build_poll(question="q?", options=["a", "b"], selectable=2))["allows_multiple_answers"]
    assert to_telegram(build_location(lat=1, lon=2))["method"] == "sendLocation"
    ev = to_telegram(build_event(name="Party", start_ts=9_999_999_999))
    assert ev["gaps"]  # honest gap, not silent
    # wave 26: sticker parity implemented (sendSticker spec + named gaps);
    # truly unmapped kinds still raise instead of silently degrading
    assert to_telegram({"kind": "sticker", "fields": {"mediaRef": "cas:x"},
                        "meta": {}})["method"] == "sendSticker"
    with pytest.raises(RichMsgError):
        to_telegram({"kind": "album", "fields": {}, "meta": {}})
