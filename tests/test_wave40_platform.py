"""Wave 40 platform: 14 partial rows -> implemented
(12 Discord bot-route lifecycles + Telegram Stars/fiat),
fake transports only, live proof still owed per row."""
from pathlib import Path

import pytest

from nomorals.platform_gaps.common import FakeTransport, GapError
from nomorals.platform_gaps.discord_bot import (
    DiscordBotRoute, SlashCommand, entity_select_menu)
from nomorals.tech_radar.platform_parity import (
    catalog, counts, verify_evidence)

PROMOTED = (
    "dc.slash_commands", "dc.autocomplete_context_menu",
    "dc.components", "dc.automod", "dc.audit_log",
    "dc.roles_permissions", "dc.pinned", "dc.webhooks",
    "dc.invites_slowmode_admin", "dc.events",
    "dc.forum_channels", "dc.media_channels",
    "tg.stars_payments", "tg.payments_fiat")


def test_counts_and_promoted_rows():
    c = counts()
    assert c["by_status"] == {"implemented": 147, "partial": 30,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    rows = {f.id: f for f in catalog()}
    for fid in PROMOTED:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
    assert verify_evidence(Path(__file__).parent.parent) == []


def test_discord_lifecycles_fake_transport():
    transport = FakeTransport()
    route = DiscordBotRoute(transport, application_id="app1")
    route.register_command(SlashCommand("ping", "Ping"))
    assert route.sync_commands()["synced"] == 1
    route.list_commands()
    route.delete_command("cmd1")
    route.pin_message("c1", "m1")
    route.unpin_message("c1", "m1")
    route.list_pinned("c1")
    hook = route.create_webhook("c1", "hook")
    assert "token" not in hook
    route.list_webhooks(channel_id="c1")
    route.modify_webhook("w1", name="renamed")
    route.send_webhook("w1", "secret-token", "hello")
    route.edit_webhook_message("w1", "secret-token", "m1", "edit")
    route.delete_webhook_message("w1", "secret-token", "m1")
    route.delete_webhook("w1")
    route.create_automod_rule("g1", "rule", ["spam"])
    route.get_automod_rule("g1", "r1")
    route.modify_automod_rule("g1", "r1", enabled=False)
    route.delete_automod_rule("g1", "r1")
    page = route.fetch_audit_log_page("g1", limit=10)
    assert "summary" in page
    route.create_role("g1", "mod")
    route.list_roles("g1")
    route.modify_role("g1", "role1", mentionable=True)
    route.assign_role("g1", "u1", "role1")
    assert route.member_roles("g1", "u1") == []
    route.remove_role("g1", "u1", "role1")
    route.set_permission_overwrite("c1", "role1",
                                   allow=["send_messages"])
    route.delete_permission_overwrite("c1", "role1")
    route.delete_role("g1", "role1")
    route.create_scheduled_event("g1", "party",
                                 "2026-12-25T00:00:00Z",
                                 ends_at="2026-12-25T02:00:00Z",
                                 location="hall")
    route.modify_scheduled_event("g1", "e1", status=2)
    route.list_event_users("g1", "e1")
    route.delete_scheduled_event("g1", "e1")
    assert route.parse_event_rsvp(
        {"guild_scheduled_event_id": "e1", "user_id": "u1"}
    )["event_id"] == "e1"
    route.create_forum_channel("g1", "forum", tags=("news",))
    route.create_forum_post("c1", "title", "body")
    route.modify_forum_channel("c1", topic="t")
    route.modify_post("th1", archived=True, locked=True)
    route.list_archived_posts("c1")
    route.create_media_channel("g1", "media")
    route.create_media_post("c2", "title", "body")
    route.modify_media_channel("c2", topic="t")
    route.create_invite("c1")
    route.list_channel_invites("c1")
    route.get_invite("abc")
    route.revoke_invite("abc")
    route.modify_channel("c1", slowmode_s=30, nsfw=False)
    assert any("auto-moderation" in m
               for m in transport.methods())
    # token never in a returned record
    assert "secret-token" not in str(hook)


def test_discord_components_and_modal_intake():
    assert entity_select_menu("pick", "user")["type"] == 5
    with pytest.raises(GapError):
        entity_select_menu("pick", "nope")
    route = DiscordBotRoute(FakeTransport(), application_id="a")
    seen = []
    route.register_command(
        SlashCommand("survey", "Survey"),
        handler=lambda parsed: seen.append(parsed) or "thanks")
    out = route.handle_interaction({
        "type": 5,
        "data": {"custom_id": "survey", "components": [
            {"components": [{"custom_id": "q1", "value": "yes"}]}]}})
    assert out["data"]["content"] == "thanks"
    assert seen[0]["fields"] == {"q1": "yes"}
    parsed = route.parse_component_interaction(
        {"data": {"custom_id": "pick", "component_type": 5,
                  "values": ["u1"]}})
    assert parsed["values"] == ["u1"]


class _FakeBot:
    """Telegram adapter payment surface over a fake _api."""

    def __init__(self):
        from nomorals.social.chat.telegram import TelegramBotAdapter
        self.calls = []
        self.adapter = object.__new__(TelegramBotAdapter)
        self.adapter._api = self._api

    def _api(self, method, **params):
        self.calls.append((method, params))
        if method == "createInvoiceLink":
            return "https://t.me/invoice/abc"
        if method == "getStarTransactions":
            return {"transactions": [{"id": "tx1"}]}
        if method == "sendInvoice":
            return {"message_id": 42}
        return True


def test_telegram_stars_and_fiat_fake_transport():
    from types import SimpleNamespace
    bot = _FakeBot()
    a = bot.adapter
    chat = SimpleNamespace(chat_id=7)
    out = a.send_invoice(chat, "Sub", "monthly", 100,
                         subscription_period=2592000)
    assert out["ok"]
    method, params = bot.calls[-1]
    assert params["subscription_period"] == 2592000
    assert params["currency"] == "XTR"
    bad = a.send_invoice(chat, "Sub", "monthly", 100,
                         subscription_period=86400)
    assert not bad["ok"]
    assert a.refund_star_payment(7, "charge1")["ok"]
    assert bot.calls[-1][0] == "refundStarPayment"
    txs = a.get_star_transactions(limit=10)
    assert txs["transactions"] == [{"id": "tx1"}]
    assert a.edit_user_star_subscription(
        7, "charge1", is_canceled=True)["ok"]
    fiat = a.send_fiat_invoice(
        chat, "Ticket", "entry", "payload1", "provider-secret",
        "USD", [("ticket", 1500)], need_shipping_address=True,
        is_flexible=True)
    assert fiat["ok"] and fiat["total"] == 1500
    assert "provider-secret" not in str(fiat)
    method, params = bot.calls[-1]
    assert params["provider_token"] == "provider-secret"
    assert params["is_flexible"] is True
    link = a.create_fiat_invoice_link(
        "Ticket", "entry", "payload1", "provider-secret",
        "EUR", [("ticket", 1500)])
    assert link["ok"] and link["link"].startswith("https://")
    assert not a.send_fiat_invoice(
        chat, "T", "d", "p", "", "USD", [("x", 1)])["ok"]
    assert not a.send_fiat_invoice(
        chat, "T", "d", "p", "tok", "XTR", [("x", 1)])["ok"]
    # shipping handshake answers with configured options
    a._handle_shipping_query({"id": "sq1"})
    method, params = bot.calls[-1]
    assert method == "answerShippingQuery" and params["ok"]
    assert params["shipping_options"]
    receipt = a.parse_successful_payment({"successful_payment": {
        "currency": "XTR", "total_amount": 100,
        "invoice_payload": "p",
        "telegram_payment_charge_id": "c1",
        "is_recurring": True}})
    assert receipt["telegram_payment_charge_id"] == "c1"
    assert receipt["is_recurring"] is True
