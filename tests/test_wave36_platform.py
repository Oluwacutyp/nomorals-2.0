"""Wave 36 platform: next 10 partial rows wired code-side (builder B).

Fake transports only.  Honest-partial rule under test: every row
stays ``partial`` in the catalog with a named missing leg; no
equivalent is relabelled native, no count/id is invented, and no
spend moves without an explicit confirm.
"""
import pytest

from nomorals.platform_gaps import (DiscordNextService, FakeTransport,
                                    GapError, TelegramNextService,
                                    WhatsAppNextService,
                                    build_next_services)
from nomorals.platform_gaps.next_partial import (
    NEXT_FEATURES, NEXT_WIRING, custom_emoji_markup,
    parse_business_connection, parse_channel_stats,
    parse_custom_emoji_markup, parse_forward_snapshot,
    parse_presence_update, parse_search_results,
    parse_star_transaction, parse_sticker_items,
    parse_successful_payment, presence_payload)
from nomorals.social.chat.transport_seams import build_transport_pool
from nomorals.tech_radar.platform_parity import (CATALOG, ParityStatus,
                                                counts)

G = "123456789012345678"
C = "123456789012345679"


# ------------------------------------------------------------- WhatsApp

def test_channel_stats_honest_counts():
    fake = FakeTransport()
    fake.queue_response({"ok": True, "name": "Devon Daily",
                         "description": "news", "subscribers": 4200})
    fake.queue_response({"ok": True, "posts": [
        {"server_id": "10", "views": 300, "reactions": 5},
        {"server_id": "11", "views": 200},
        {"server_id": "12"}]})          # no views: absence, not 0
    svc = WhatsAppNextService(fake)
    out = svc.channel_stats("120207123456789012@newsletter")
    assert out["followers"] == 4200
    assert out["post_views_total"] == 500
    assert out["posts"][2]["views"] is None
    assert out["native_insights"] is False
    assert "reach" in out["insights_absent"]
    assert fake.methods() == ["wa.channel_info", "wa.channel_posts"]
    with pytest.raises(GapError):
        svc.channel_stats("2348012345678@s.whatsapp.net")
    # bridge without the verb: refusal is the result, not zeros
    fake.queue_response({"ok": False, "error": "unknown cmd"})
    refused = svc.channel_stats("120207123456789012@newsletter")
    assert refused["ok"] is False and "followers" not in refused
    # absent subscriber count stays None
    stats = parse_channel_stats({"name": "x"}, [])
    assert stats["followers"] is None
    assert stats["post_views_total"] is None


def test_block_and_report_are_separate_acts():
    fake = FakeTransport()
    svc = WhatsAppNextService(fake)
    blocked = svc.block_contact("2348012345678@s.whatsapp.net")
    assert blocked["ok"] and blocked["reported"] is False
    assert fake.last().method == "wa.blocklist"
    assert fake.last().payload["action"] == "block"
    # report refuses without explicit confirm, before traffic
    before = len(fake.calls)
    with pytest.raises(GapError):
        svc.report_contact("2348012345678@s.whatsapp.net")
    assert len(fake.calls) == before
    reported = svc.report_contact("2348012345678@s.whatsapp.net",
                                  confirm_report=True)
    assert reported["reported"] is True
    assert reported["blocked"] is False          # no silent block
    assert reported["shape_unverified"] is True  # the partial leg
    assert fake.last().method == "wa.report_contact"
    both = svc.report_contact("2348012345678@s.whatsapp.net",
                              confirm_report=True, also_block=True)
    assert both["blocked"] is True
    assert fake.methods()[-2:] == ["wa.report_contact", "wa.blocklist"]
    with pytest.raises(GapError):
        svc.block_contact("120207123456789012@g.us")
    with pytest.raises(GapError):
        svc.report_contact("2348012345678@s.whatsapp.net",
                           reason="annoying", confirm_report=True)
    assert svc.snapshot()["status"] == "partial"


# ------------------------------------------------------------- Telegram

def test_stars_subscription_lifecycle():
    fake = FakeTransport()
    svc = TelegramNextService(fake)
    out = svc.send_stars_subscription(42, "Pro", "monthly", 250,
                                      payload="pro-sub")
    assert out["proven"] and out["subscription_period"] == 2592000
    call = fake.last()
    assert call.method == "sendInvoice"
    assert call.payload["currency"] == "XTR"
    assert call.payload["subscription_period"] == 2592000
    assert call.payload["prices"] == [{"label": "Pro", "amount": 250}]
    fake.queue_response({"ok": True,
                         "result": "https://t.me/$abc"})
    link = svc.create_stars_subscription_link(
        "Pro", "monthly", 250, payload="pro-link")
    assert link["link"] == "https://t.me/$abc"
    cancelled = svc.cancel_stars_subscription(42, "charge-1")
    assert cancelled["is_canceled"]
    assert fake.last().method == "editUserStarSubscription"
    assert fake.last().payload["is_canceled"] is True
    # refund moves money: confirm required before traffic
    before = len(fake.calls)
    with pytest.raises(GapError):
        svc.refund_stars(42, "charge-1")
    assert len(fake.calls) == before
    assert svc.refund_stars(42, "charge-1",
                            confirm_spend=True)["ok"]
    assert fake.last().method == "refundStarPayment"
    fake.queue_response({"ok": True, "result": {"transactions": [
        {"id": "t1", "amount": 250, "date": 1,
         "source": {"type": "user",
                    "invoice_payload": "pro-sub"}},
        {"bogus": True}]}})
    txns = svc.star_transactions(limit=10)
    assert txns["count"] == 1
    assert txns["transactions"][0]["amount_stars"] == 250
    assert parse_star_transaction({"id": "x"}) is None
    with pytest.raises(GapError):
        svc.star_transactions(limit=101)
    assert svc.snapshot()["ledger"] == [
        {"kind": "stars_refund", "charge_id": "charge-1"}]


def test_fiat_invoice_shipping_precheckout():
    fake = FakeTransport()
    svc = TelegramNextService(fake)
    # raw provider token refused; reference only
    with pytest.raises(GapError):
        svc.send_fiat_invoice(42, "Book", "a book", payload="book-1",
                              currency="USD",
                              prices=[{"label": "Book",
                                       "amount": 1200}],
                              provider_token_ref="123456:live-token")
    with pytest.raises(GapError):       # XTR is not fiat
        svc.send_fiat_invoice(42, "Book", "a book", payload="book-1",
                              currency="XTR",
                              prices=[{"label": "Book",
                                       "amount": 1200}],
                              provider_token_ref="secret://tg/provider")
    out = svc.send_fiat_invoice(
        42, "Book", "a book", payload="book-1", currency="usd",
        prices=[{"label": "Book", "amount": 1200},
                {"label": "Ship", "amount": 300}],
        provider_token_ref="secret://tg/provider",
        need_shipping_address=True, is_flexible=True,
        suggested_tip_amounts=[100, 200])
    assert out["total_amount"] == 1500 and out["currency"] == "USD"
    assert "provider_token" not in fake.last().payload
    # shipping: options or named refusal, never empty ok
    answered = svc.answer_shipping_query(
        {"id": "sq1"},
        options=[{"id": "std", "title": "Standard",
                  "prices": [{"label": "Ship", "amount": 300}]}])
    assert answered["answered_ok"] is True
    refused = svc.answer_shipping_query({"id": "sq2"})
    assert refused["answered_ok"] is False
    assert fake.last().payload["error_message"]
    # pre-checkout: only invoices this service issued approve
    ok = svc.answer_pre_checkout(
        {"id": "pc1", "invoice_payload": "book-1",
         "currency": "USD", "total_amount": 1600})   # +tip is fine
    assert ok["approved"] is True
    for query, reason in (
            ({"id": "pc2", "invoice_payload": "nope",
              "currency": "USD", "total_amount": 1500},
             "unknown invoice payload"),
            ({"id": "pc3", "invoice_payload": "book-1",
              "currency": "EUR", "total_amount": 1500},
             "currency mismatch"),
            ({"id": "pc4", "invoice_payload": "book-1",
              "currency": "USD", "total_amount": 10},
             "amount below invoice total")):
        verdict = svc.answer_pre_checkout(query)
        assert verdict["approved"] is False
        assert verdict["reason"] == reason
        assert fake.last().payload["ok"] is False
    receipt = parse_successful_payment({"successful_payment": {
        "currency": "USD", "total_amount": 1600,
        "invoice_payload": "book-1",
        "telegram_payment_charge_id": "tg1",
        "provider_payment_charge_id": "pr1"}})
    assert receipt["provider_payment_charge_id"] == "pr1"
    assert parse_successful_payment({"text": "paid!"}) is None


def test_business_connection_rights_gate():
    fake = FakeTransport()
    svc = TelegramNextService(fake)
    conn = {"id": "bc1", "user": {"id": 7}, "user_chat_id": 7,
            "is_enabled": True,
            "rights": {"can_reply": True,
                       "can_read_messages": True,
                       "can_manage_stories": True}}
    parsed = svc.note_business_connection(conn)
    assert parsed["can_reply"] is True
    assert parse_business_connection({"rights": {}}) is None
    sent = svc.reply_as_business("bc1", 99, "hello from the shop")
    assert sent["as_business"] and sent["proven"]
    assert fake.last().method == "sendMessage"
    assert fake.last().payload["business_connection_id"] == "bc1"
    assert svc.read_business_message("bc1", 99, 5)["ok"]
    # right not granted: refuse before traffic, no bot-voice fallback
    before = len(fake.calls)
    with pytest.raises(GapError):
        svc.delete_business_messages("bc1", [5])
    with pytest.raises(GapError):
        svc.reply_as_business("unknown", 99, "hi")
    assert len(fake.calls) == before
    fake.queue_response({"ok": True, "result": {
        **conn, "rights": {"can_reply": False}}})
    fetched = svc.fetch_business_connection("bc1")
    assert fetched["connection"]["can_reply"] is False
    with pytest.raises(GapError):
        svc.reply_as_business("bc1", 99, "hi")


def test_premium_gift_owner_spend_guard():
    fake = FakeTransport()
    svc = TelegramNextService(fake, max_gift_stars=3000)
    before = len(fake.calls)
    with pytest.raises(GapError):       # no confirm, no traffic
        svc.gift_premium(42, month_count=12, star_count=2500)
    with pytest.raises(GapError):       # ceiling
        svc.gift_premium(42, month_count=12, star_count=9999,
                         confirm_spend=True)
    with pytest.raises(GapError):       # platform month counts only
        svc.gift_premium(42, month_count=5, star_count=100,
                         confirm_spend=True)
    assert len(fake.calls) == before
    out = svc.gift_premium(42, month_count=12, star_count=2500,
                           text="enjoy", confirm_spend=True)
    assert out["ok"] and out["ledgered"]
    assert fake.last().method == "giftPremiumSubscription"
    assert fake.last().payload["star_count"] == 2500
    assert svc.snapshot()["ledger"][0]["kind"] == "premium_gift"


# -------------------------------------------------------------- Discord

def test_stickers_emoji_inventory_send_markup():
    fake = FakeTransport()
    fake.queue_response({"result": [
        {"id": C, "name": "wave_hands", "animated": True,
         "available": True},
        {"id": "bad", "name": "x"}]})
    fake.queue_response({"result": [
        {"id": C, "name": "cat", "format_type": 3,
         "available": True, "tags": "cat"}]})
    svc = DiscordNextService(fake)
    emojis = svc.list_guild_emojis(G)
    assert emojis["count"] == 1
    assert emojis["emojis"][0]["markup"] == f"<a:wave_hands:{C}>"
    stickers = svc.list_guild_stickers(G)
    assert stickers["stickers"][0]["format"] == "lottie"
    sent = svc.send_stickers(C, [G, C])
    assert sent["proven"]
    assert fake.last().payload["sticker_ids"] == [G, C]
    with pytest.raises(GapError):
        svc.send_stickers(C, [G, C, G, C])      # >3 / duplicates
    with pytest.raises(GapError):
        svc.send_stickers(C, [])
    assert custom_emoji_markup("wave", C) == f"<:wave:{C}>"
    found = parse_custom_emoji_markup(f"hi <a:wave:{C}> <:ok:{G}>")
    assert [f["name"] for f in found] == ["wave", "ok"]
    assert found[0]["animated"] is True
    with pytest.raises(GapError):
        custom_emoji_markup("bad name!", C)
    items = parse_sticker_items({"sticker_items": [
        {"id": C, "name": "cat", "format_type": 1}]})
    assert items[0]["format"] == "png"
    # plain attachment never upgraded to a sticker
    assert parse_sticker_items(
        {"attachments": [{"id": C, "filename": "cat.png"}]}) == []


def test_native_forward_and_labelled_copy():
    fake = FakeTransport()
    svc = DiscordNextService(fake)
    out = svc.forward_message(C, source_channel_id=G,
                              source_message_id=C,
                              source_guild_id=G)
    assert out["native_forward"] is True and out["proven"]
    ref = fake.last().payload["message_reference"]
    assert ref == {"type": 1, "message_id": C, "channel_id": G,
                   "guild_id": G}
    snap = parse_forward_snapshot({
        "message_reference": ref,
        "message_snapshots": [{"message": {
            "content": "original", "author": {"id": G},
            "timestamp": "2026-12-23T00:00:00Z"}}]})
    assert snap["kind"] == "native_forward"
    assert snap["snapshot_content"] == "original"
    # ordinary / copy-forwarded messages never upgraded
    assert parse_forward_snapshot({"content": "Forwarded: hi"}) is None
    assert parse_forward_snapshot(
        {"message_reference": {"type": 0, "message_id": C}}) is None
    plan = svc.copy_forward_plan(
        {"id": C, "content": "hi",
         "author": {"username": "ada"}})
    assert plan["native_forward"] is False
    assert plan["content"].startswith("Forwarded from ada")
    # live-route refusal surfaces with the labelled fallback named
    fake.queue_response({"ok": False, "error": "cannot forward"})
    refused = svc.forward_message(C, source_channel_id=G,
                                  source_message_id=C)
    assert refused["ok"] is False
    assert refused["fallback"] == "copy_forward"


def test_presence_custom_status_owner_controlled():
    payload = presence_payload(status="dnd",
                               custom_status="building Devon")
    assert payload["op"] == 3
    assert payload["d"]["activities"] == [
        {"name": "Custom Status", "type": 4,
         "state": "building Devon"}]
    with pytest.raises(GapError):
        presence_payload(status="busy")
    with pytest.raises(GapError):
        presence_payload(activity={"name": "x", "type": 1})
    fake = FakeTransport()
    svc = DiscordNextService(fake)
    with pytest.raises(GapError):       # owner control required
        svc.set_presence(custom_status="hi")
    assert fake.calls == []
    out = svc.set_presence(custom_status="hi",
                           owner_controlled=True)
    assert out["ok"] and out["gateway_leg_bound"] is False
    assert fake.last().method == "gateway op3 presence_update"
    parsed = parse_presence_update({
        "user": {"id": G}, "guild_id": C, "status": "idle",
        "activities": [{"name": "Custom Status", "type": 4,
                        "state": "away"},
                       {"name": "Devon", "type": 0}]})
    assert parsed["custom_status"] == "away"
    assert parsed["activities"][1]["type"] == "playing"
    assert parse_presence_update({"status": "online"}) is None


def test_history_search_indexing_aware():
    fake = FakeTransport()
    fake.queue_response({
        "total_results": 2, "doing_deep_historical_index": True,
        "documents_indexed": 100,
        "messages": [[{"id": C, "channel_id": G,
                       "author": {"id": G}, "content": "hit",
                       "timestamp": "2026-12-23T00:00:00Z"},
                      {"id": G, "content": "context"}]]})
    svc = DiscordNextService(fake)
    out = svc.search_guild_messages(G, content="hit",
                                    has=["link"], limit=10)
    assert out["total_results"] == 2
    assert out["hits"][0]["content"] == "hit"
    assert out["hits"][0]["context_size"] == 2
    assert out["indexing"] is True and out["complete"] is False
    assert fake.last().method == f"GET /guilds/{G}/messages/search"
    with pytest.raises(GapError):       # unfiltered = not search
        svc.search_guild_messages(G)
    with pytest.raises(GapError):
        svc.search_guild_messages(G, content="x", has=["bogus"])
    with pytest.raises(GapError):
        svc.search_guild_messages(G, content="x", limit=26)
    assert parse_search_results({})["complete"] is True
    fake.queue_response({"result": [
        {"id": C, "author": {"id": G}, "content": "old",
         "timestamp": "2026-12-22T00:00:00Z"}]})
    hist = svc.channel_history(C, limit=5, before=G)
    assert hist["count"] == 1 and hist["cursor"] == "before"
    assert fake.last().payload == {"limit": 5, "before": G}
    with pytest.raises(GapError):
        svc.channel_history(C, before=G, after=G)


# --------------------------------------------------------------- wiring

def test_next_ten_honest_partial_registry():
    assert len(NEXT_FEATURES) == 10
    assert len(NEXT_WIRING) == 10
    assert {w.feature_id for w in NEXT_WIRING} == set(NEXT_FEATURES)
    assert all(w.status == "partial" for w in NEXT_WIRING)
    assert all(w.live_owed for w in NEXT_WIRING)
    assert all(why and owed for why, owed in NEXT_FEATURES.values())
    by_id = {row.id: row for row in CATALOG}
    for fid in NEXT_FEATURES:
        # wave36 left them partial; wave40 promoted the two
        # telegram payment rows (code-complete, live owed)
        if fid in ("tg.stars_payments", "tg.payments_fiat",
                   "tg.business_connection", "dc.stickers_emoji",
                   "dc.forward", "dc.presence_status",
                   "dc.history_search", "tg.premium_gift",
                   "wa.block_report",
                   "wa.channel_stats"):  # all ten promoted by w45
            assert by_id[fid].status is ParityStatus.IMPLEMENTED, fid
            assert "live-proof owed" in by_id[fid].remedy, fid
        else:
            assert by_id[fid].status is ParityStatus.PARTIAL, fid
    assert counts()["by_status"]["partial"] == 8
    assert counts()["by_status"]["implemented"] == 169


def test_build_next_services_fake_and_pool():
    svc = build_next_services()
    assert svc.missing_platforms == ()
    assert svc.whatsapp is not None and svc.telegram is not None
    assert svc.discord is not None
    described = svc.describe()
    assert len(described["wiring"]) == 10
    assert all(w["status"] == "partial" for w in described["wiring"])
    assert all(w["why_partial"] for w in described["wiring"])
    # partial construction names what is missing; strict refuses
    partial = build_next_services(
        transports={"telegram": FakeTransport()}, partial=True)
    assert partial.telegram is not None
    assert partial.whatsapp is None and partial.discord is None
    assert partial.missing_platforms == ("whatsapp", "discord")
    with pytest.raises(GapError):
        build_next_services(transports={"telegram": FakeTransport()})
    # over the real (fake-default) transport-seams pool
    pooled = build_next_services(build_transport_pool())
    assert pooled.missing_platforms == ()
    out = pooled.telegram.send_stars_subscription(
        42, "Pro", "monthly", 100, payload="pool-pro")
    assert out["proven"]
    out = pooled.discord.send_stickers(C, [G])
    assert out["proven"]
