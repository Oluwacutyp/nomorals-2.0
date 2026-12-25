"""Wave 43 platform: 16 partial -> implemented (10 WhatsApp
adapter, 6 Telegram Bot API lifecycles), fake transports only,
live proof still owed per row. Wiring/catalog drift zero."""
from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.telegram import TelegramBotAdapter
from nomorals.social.chat.transport_seams import GAP_WIRING
from nomorals.social.chat.whatsapp import WhatsAppAdapter
from nomorals.tech_radar.platform_parity import (
    catalog, counts, verify_evidence)

PROMOTED = (
    "wa.list_messages", "wa.buttons",
    "wa.business_quick_replies", "wa.business_away_greeting",
    "wa.catalog_cart_orders", "wa.flows", "wa.broadcast_lists",
    "wa.live_location", "wa.group_events", "wa.block_report",
    "tg.collectible_gifts", "tg.view_once_ttl",
    "tg.voice_transcription", "tg.giveaways", "tg.affiliate",
    "tg.ai_editor")


def test_counts_promoted_and_wiring_agree():
    c = counts()
    assert c["by_status"] == {"implemented": 169, "partial": 8,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["discord"]["implemented"] == 40
    assert c["by_platform"]["telegram"]["implemented"] == 66
    assert c["by_platform"]["whatsapp"]["implemented"] == 63
    rows = {f.id: f for f in catalog()}
    wiring = {w.feature_id: w for w in GAP_WIRING}
    assert len(GAP_WIRING) == 105
    for fid in PROMOTED:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
        assert wiring[fid].status == "implemented", fid
        assert wiring[fid].live_owed, fid
    drift = [(w.feature_id, w.status, rows[w.feature_id].status.value)
             for w in GAP_WIRING
             if rows[w.feature_id].status.value != w.status]
    assert drift == []
    assert verify_evidence(Path(__file__).parent.parent) == []


def _wa():
    adapter = object.__new__(WhatsAppAdapter)
    calls = []

    def fake_admin(cmd, payload, timeout=15):
        calls.append((cmd, payload))
        return {"ok": True, "message_id": "m1"}

    adapter._admin_cmd = fake_admin
    adapter._jid = lambda chat: "123@s.whatsapp.net"
    return adapter, calls


def test_whatsapp_lifecycles_fake_bridge():
    a, calls = _wa()
    chat = SimpleNamespace(chat_id="123")
    out = a.send_list_message(
        chat, body="Pick", button_text="Open",
        sections=[{"title": "Food", "rows": [
            {"id": "pizza", "title": "Pizza"},
            {"id": "sushi", "title": "Sushi"}]}])
    assert out["ok"] and calls[-1][0] == "send_list"
    assert not a.send_list_message(
        chat, body="x", button_text="y" * 21,
        sections=[{"rows": [{"id": "a", "title": "A"}]}])["ok"]
    assert not a.send_list_message(
        chat, body="x", button_text="Open",
        sections=[{"rows": [
            {"id": str(i), "title": f"R{i}"}
            for i in range(11)]}])["ok"]
    out = a.send_buttons_message(chat, body="Choose", buttons=[
        {"id": "yes", "title": "Yes"},
        {"id": "site", "title": "Site", "kind": "url",
         "url": "https://example.com"}])
    assert out["ok"] and calls[-1][0] == "send_buttons"
    assert not a.send_buttons_message(
        chat, body="x", buttons=[
            {"id": str(i), "title": f"B{i}"}
            for i in range(4)])["ok"]
    tap = a.parse_interactive_tap(
        {"interactive": {"selected_id": "pizza",
                         "kind": "list"},
         "message_id": "m9", "sender": "u1"})
    assert tap["selected_id"] == "pizza"
    assert a.parse_interactive_tap({}) is None
    # quick replies
    assert a.upsert_quick_reply(
        "hi", "Hello {name}")["ok"]
    assert not a.upsert_quick_reply("two words", "x")["ok"]
    assert a.list_quick_replies()["ok"]
    assert a.send_quick_reply(
        chat, "hi", body="Hello {name}",
        variables={"name": "Steph"})["ok"]
    # Wave 68: quick_reply_send was unknown to both bridges;
    # the rendered body rides the real send verb.
    assert calls[-1][0] == "send"
    assert calls[-1][1]["text"] == "Hello Steph"
    assert not a.send_quick_reply(
        chat, "hi", body="Hello {name}")["ok"]
    assert a.delete_quick_reply("hi")["ok"]
    # away / greeting
    assert a.set_business_automation(
        "away", "Closed now")["ok"]
    assert not a.set_business_automation("lunch", "x")["ok"]
    assert a.decide_auto_reply(
        "away", now_hour=23)["fire"]
    assert not a.decide_auto_reply(
        "away", now_hour=12)["fire"]
    assert a.decide_auto_reply(
        "greeting", now_hour=12, first_contact=True)["fire"]
    sent = a.handle_business_inbound(
        chat, kind="away", message="Closed", now_hour=23)
    assert sent["sent"] and sent["ok"]
    quiet = a.handle_business_inbound(
        chat, kind="away", message="Closed", now_hour=12)
    assert quiet["ok"] and not quiet["sent"]
    # cart / orders
    out = a.checkout_cart(chat, [
        {"product_id": "p1", "title": "Rice", "quantity": 2,
         "unit_price_minor": 500},
        {"product_id": "p2", "quantity": 1,
         "unit_price_minor": 250}], currency="ngn")
    assert out["ok"] and out["total_minor"] == 1250
    assert calls[-1][1]["currency"] == "NGN"
    assert not a.checkout_cart(chat, [])["ok"]
    order = a.parse_order_message({"order": {
        "order_id": "o1", "currency": "NGN",
        "items": [{"product_id": "p1", "quantity": 2,
                   "unit_price_minor": 500}]},
        "sender": "u1"})
    assert order["total_minor"] == 1000
    assert a.update_order_status("o1", "shipped")["ok"]
    assert not a.update_order_status("o1", "teleported")["ok"]
    # flows: authored route named; wave 68 send_flow verb on
    # both bridges (was flow_message_send, unknown live)
    assert not a.send_flow(
        chat, flow_id="f1", flow_token="t1",
        route="baileys")["ok"]
    out = a.send_flow(chat, flow_id="f1", flow_token="t1",
                      screen="WELCOME")
    assert out["ok"] and calls[-1][0] == "send_flow"
    params = out["cloud_payload"]["interactive"]["action"][
        "parameters"]
    assert params["flow_id"] == "f1"
    parsed = a.parse_flow_response({"interactive": {
        "nfm_reply": {"name": "flow",
                      "response_json": '{"size": "L"}'}}})
    assert parsed["data"] == {"size": "L"}
    assert not a.parse_flow_response({"interactive": {
        "nfm_reply": {"response_json": "not json"}}})["ok"]
    # broadcast fan-out labelled, opt-outs skipped
    out = a.broadcast_send(
        ["1@s.whatsapp.net", "2@s.whatsapp.net",
         "3@s.whatsapp.net"], "Arena night",
        opt_outs=["2@s.whatsapp.net"])
    assert out["ok"] and out["sent"] == 2
    assert out["native_broadcast"] is False
    assert out["skipped_opt_out"] == ["2@s.whatsapp.net"]
    # live location
    assert a.start_live_location(chat, 6.5, 3.3)["ok"]
    assert not a.start_live_location(chat, 999, 3.3)["ok"]
    assert a.update_live_location("s1", 6.6, 3.4)["ok"]
    assert a.stop_live_location("s1")["ok"]
    assert not a.stop_live_location("")["ok"]
    # group events
    assert a.create_group_event(
        chat, "Arena night", starts_at=1_800_000_000)["ok"]
    assert not a.create_group_event(
        chat, "x", starts_at=100, ends_at=50)["ok"]
    assert a.rsvp_group_event("e1", "going")["ok"]
    assert not a.rsvp_group_event("e1", "shrug")["ok"]
    assert a.cancel_group_event("e1")["ok"]
    assert a.parse_event_rsvp({"event_rsvp": {
        "event_id": "e1", "state": "maybe"}})["state"] == "maybe"
    # block / report separate acts, confirm gate
    assert not a.report_contact("9@s.whatsapp.net")["ok"]
    assert a.report_contact(
        "9@s.whatsapp.net", reason="spam",
        confirmed=True)["ok"]
    both = a.block_and_report(
        "9@s.whatsapp.net", confirmed=True)
    assert both["ok"] and both["block"]["ok"] \
        and both["report"]["ok"]


class _FakeBot:
    def __init__(self):
        self.calls = []
        self.adapter = object.__new__(TelegramBotAdapter)
        self.adapter._api = self._api
        self.adapter._bot_username = "DevonBot"
        self.adapter._business_connections = {}

    def _api(self, method, **params):
        self.calls.append((method, params))
        return {"message_id": 42}


def test_telegram_lifecycles_fake_api():
    bot = _FakeBot()
    a = bot.adapter
    chat = SimpleNamespace(chat_id=7)
    # collectible gifts
    assert a.available_gifts()["ok"]
    assert not a.send_gift(7, "g1")["ok"]  # spend gate
    assert a.send_gift(7, "g1", owner_approved=True)["ok"]
    parsed = a.parse_collectible_gift({"gift": {
        "gift": {"id": "g1", "star_count": 100},
        "unique_gift": {"name": "Plush Pepe", "number": 7,
                        "model": {"name": "Gold"},
                        "backdrop": {"name": "Night"},
                        "symbol": {"name": "Star"}}}})
    assert parsed["collectible"]
    assert parsed["unique_name"] == "Plush Pepe"
    assert not a.upgrade_or_transfer_gift("g1")["ok"]
    # view-once TTL: injected userbot leg, unbound refuses
    assert not a.send_ttl_media(chat, "x.jpg")["ok"]
    out = a.send_ttl_media(
        chat, "x.jpg",
        userbot_sender=lambda cid, media, **kw: {"ok": True})
    assert out["ok"] and out["view_once"]
    guard = a.parse_ttl_media(
        {"view_once": True, "photo": [{}],
         "media_ref": "secret-ref", "message_id": 5})
    assert guard["persist_media"] is False
    assert "secret" not in str(guard)
    assert a.parse_ttl_media({"photo": [{}]}) is None
    # voice transcription labelled
    assert not a.transcribe_voice(chat, 1, "v.ogg", None)["ok"]
    out = a.transcribe_voice(
        chat, 1, "v.ogg", lambda ref: "hello arena")
    assert out["ok"] and out["native_premium"] is False
    assert "Devon transcript" in bot.calls[-1][1]["text"]
    # giveaways: native parse + seeded Devon draw replay
    native = a.parse_giveaway_message(
        {"giveaway": {"quantity": 3,
                      "premium_subscription_month_count": 6}})
    assert native["quantity"] == 3
    draw = a.open_giveaway_draw(chat, "Arena pass",
                                winners_count=1, seed="s1")
    assert draw["ok"] and not draw["native_giveaway"]
    did = draw["draw_id"]
    assert a.enter_giveaway_draw(did, "u1")["entered"]
    assert not a.enter_giveaway_draw(did, "u1")["entered"]
    a.enter_giveaway_draw(did, "u2")
    closed = a.close_giveaway_draw(did)
    assert closed["ok"] and len(closed["winners"]) == 1
    assert not a.close_giveaway_draw(did)["ok"]
    # affiliate ledger
    reg = a.register_affiliate("steph", commission_bps=1000)
    assert reg["ok"] and "ref_steph" in reg["link"]
    assert not a.register_affiliate("steph")["ok"]
    assert a.record_affiliate_referral("steph", "u9")["recorded"]
    assert not a.record_affiliate_referral(
        "steph", "u9")["recorded"]
    rev = a.record_affiliate_revenue("steph", 1000)
    assert rev["commission_stars"] == 100
    assert not a.record_affiliate_revenue("ghost", 10)["ok"]
    # AI editor labelled, style law
    assert not a.rewrite_message(
        chat, 1, "hi", "shouty", lambda t, s: "HI")["ok"]
    assert not a.rewrite_message(
        chat, 1, "hi", "formal", None)["ok"]
    out = a.rewrite_message(
        chat, 1, "hi there", "formal",
        lambda t, s: "Hello there.")
    assert out["ok"] and out["native_ai_editor"] is False
    assert "Devon rewrite (formal)" in bot.calls[-1][1]["text"]
