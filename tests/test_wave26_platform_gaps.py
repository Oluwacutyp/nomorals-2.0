"""Wave 26 builder D: WA/TG/Discord platform-gap departments.

Fake transport only — no network, no credentials, no adapter imports
beyond the parity catalog itself.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from pathlib import Path

import pytest

from nomorals.platform_gaps import (
    ComponentRow, DiscordBotRoute, FakeTransport, GapError,
    LinkPreviewOptions, SlashCommand, CommandOption, TelegramGapService,
    WhatsAppGapService, build_deep_link, build_startapp_link, button,
    compute_permissions, modal, parse_deep_link, parse_start_payload,
    permission_bits, select_menu, verify_login_widget, voice_speed_plan,
)
from nomorals.tech_radar.platform_parity import CATALOG, counts, verify_evidence

ROOT = Path(__file__).resolve().parents[1]
# 2026-12-23 12:00 UTC / 03:00 UTC anchors for automation windows
NOON = 1798027200.0
NIGHT = NOON - 9 * 3600


# ------------------------------------------------------------------ WhatsApp

def test_wa_saved_replies_lifecycle_and_send():
    svc = WhatsAppGapService()
    svc.create_saved_reply("hours", "Hi {name}, we open at 9.",
                           keywords=("open", "hours"))
    svc.create_saved_reply("/price", "See the catalog.")
    assert [r.shortcut for r in svc.list_saved_replies()] == \
        ["/hours", "/price"]
    assert svc.suggest_saved_replies("what are your hours?")[0].shortcut \
        == "/hours"
    out = svc.send_saved_reply("123@s.whatsapp.net", "hours",
                               {"name": "Ana"})
    assert out["text"] == "Hi Ana, we open at 9." and out["message_id"]
    assert svc.transport.last().method == "wa.send_text"
    payload = svc.quick_replies_sync_payload()
    assert payload["quickReplies"][0]["shortcut"] == "/hours"
    with pytest.raises(GapError):
        svc.send_saved_reply("x", "hours")          # missing {name}
    with pytest.raises(GapError):
        svc.create_saved_reply("/Bad Shortcut!", "x")
    assert svc.delete_saved_reply("price") is True


def test_wa_away_greeting_automation_windows_and_cooldown():
    svc = WhatsAppGapService()
    svc.configure_automation(greeting_message="Welcome!",
                             away_message="Closed now.",
                             open_hour=9, close_hour=17)
    assert svc.handle_inbound("c1", now=NOON, first_contact=True) \
        == "Welcome!"
    assert svc.handle_inbound("c1", now=NOON + 60) is None   # cooldown
    assert svc.handle_inbound("c2", now=NIGHT) == "Closed now."
    assert svc.transport.calls[-1].payload["automation"] == "away_message"
    # overnight window wraps midnight
    svc.configure_automation(away_message="away", open_hour=22,
                             close_hour=6)
    assert svc.automation.is_open(NOON) is False
    assert svc.automation.is_open(NIGHT) is True


def test_wa_live_location_session_lifecycle():
    svc = WhatsAppGapService()
    s = svc.start_live_location("g1", 40.0, -3.0, duration_s=900, now=NOON)
    svc.update_live_location(s.session_id, 40.1, -3.1, now=NOON + 60)
    assert s.updates == 1 and s.latitude == 40.1
    assert svc.transport.methods() == ["wa.live_location.start",
                                       "wa.live_location.update"]
    with pytest.raises(GapError):
        svc.update_live_location(s.session_id, 0, 0, now=NOON + 901)
    assert svc.expire_live_locations(NOON + 901) == [s.session_id]
    assert s.stopped is True
    with pytest.raises(GapError):
        svc.start_live_location("g1", 91, 0)                 # bad latitude
    with pytest.raises(GapError):
        svc.start_live_location("g1", 0, 0, duration_s=9 * 3600)


def test_wa_group_events_rsvp_roster_cancel():
    svc = WhatsAppGapService()
    ev = svc.create_event("g1", "Launch", NOON + 86400,
                          ends_at=NOON + 90000, location="HQ")
    svc.rsvp_event(ev.event_id, "u1", "going", now=NOON)
    svc.rsvp_event(ev.event_id, "u2", "maybe", now=NOON)
    svc.rsvp_event(ev.event_id, "u1", "declined", now=NOON)  # change mind
    assert ev.roster() == {"going": [], "maybe": ["u2"],
                           "declined": ["u1"]}
    assert "wa.group_event.create" in svc.transport.methods()
    svc.cancel_event(ev.event_id)
    with pytest.raises(GapError):
        svc.rsvp_event(ev.event_id, "u3", "going", now=NOON)
    with pytest.raises(GapError):
        svc.create_event("g1", "Bad", NOON, ends_at=NOON)


def test_wa_cart_orders_checkout_and_status_flow():
    svc = WhatsAppGapService()
    cart = svc.cart_for("c1", "EUR")
    cart.add("p1", "Mug", 1200, 2)
    cart.add("p1", "Mug", 1200)
    cart.add("p2", "Tea", 500)
    assert cart.total_minor() == 4100
    order = svc.checkout_cart("c1", note="gift wrap")
    assert order.total_minor == 4100 and order.status == "pending"
    assert svc.transport.last().method == "wa.order_message.send"
    assert cart.items == {}
    svc.update_order_status(order.order_id, "confirmed")
    with pytest.raises(GapError):
        svc.update_order_status(order.order_id, "pending")   # backwards
    inbound = svc.parse_order_message("c9", {
        "order_id": "ord-9", "currency": "EUR",
        "items": [{"product_id": "p7", "title": "Hat",
                   "unit_price_minor": 2000, "quantity": 1}]})
    assert inbound.total_minor == 2000
    with pytest.raises(GapError):
        svc.checkout_cart("nobody")


def test_wa_voice_speed_plan():
    plan = voice_speed_plan(60, 1.5)
    assert plan["atempo_filter"] == "atempo=1.5"
    assert plan["expected_duration_s"] == 40
    assert voice_speed_plan(60, 2.0)["ffmpeg_argv"][0] == "ffmpeg"
    with pytest.raises(GapError):
        voice_speed_plan(60, 1.25)


# ------------------------------------------------------------------ Telegram

def test_tg_checklist_send_toggle_progress():
    svc = TelegramGapService()
    out = svc.send_checklist(42, "Groceries", ["milk", "eggs"],
                             others_can_add_tasks=True)
    call = svc.transport.last()
    assert call.method == "sendChecklist"
    assert call.payload["checklist"]["tasks"] == [
        {"id": 1, "text": "milk"}, {"id": 2, "text": "eggs"}]
    checklist = svc.toggle_checklist_task(out["message_id"], 1,
                                          by_user="ana")
    assert checklist.progress() == (1, 2)
    with pytest.raises(GapError):
        svc.send_checklist(42, "Empty", [])
    with pytest.raises(GapError):
        svc.toggle_checklist_task(out["message_id"], 99)


def test_tg_message_effects_require_real_ids():
    svc = TelegramGapService()
    with pytest.raises(GapError):
        svc.send_with_effect(1, "party", "confetti")   # unregistered name
    svc.register_effect("confetti", "5046509860389126442")
    out = svc.send_with_effect(1, "party", "confetti")
    assert out["message_effect_id"] == "5046509860389126442"
    assert svc.transport.last().payload["message_effect_id"] \
        == "5046509860389126442"
    with pytest.raises(GapError):
        svc.register_effect("fake", "not-numeric")


def test_tg_link_preview_and_protected_content():
    svc = TelegramGapService()
    svc.send_text(1, "see https://example.com",
                  link_preview=LinkPreviewOptions(prefer_small_media=True,
                                                  show_above_text=True))
    assert svc.transport.last().payload["link_preview_options"] == {
        "is_disabled": False, "prefer_small_media": True,
        "show_above_text": True}
    svc.send_text(1, "no preview", disable_web_page_preview=True)
    assert svc.transport.last().payload["link_preview_options"] == \
        {"is_disabled": True}
    svc.send_protected(1, "secret")
    assert svc.transport.last().payload["protect_content"] is True
    assert svc.may_forward({"protect_content": True}) is False
    assert svc.may_forward({"no_forward": True}) is False
    assert svc.may_forward({}) is True
    with pytest.raises(GapError):
        LinkPreviewOptions(prefer_small_media=True,
                           prefer_large_media=True)


def test_tg_deep_links_build_parse_route():
    assert build_deep_link("@DevonBot", "ref_alice__src_group") == \
        "https://t.me/DevonBot?start=ref_alice__src_group"
    assert build_startapp_link("DevonBot", "room42", app_short_name="app") \
        == "https://t.me/DevonBot/app?startapp=room42"
    link = parse_deep_link("https://t.me/DevonBot?start=ref_alice")
    assert (link.kind, link.referral) == ("start", "alice")
    assert parse_start_payload("/start@DevonBot ref_bob").referral == "bob"
    assert parse_start_payload("hello") is None
    with pytest.raises(GapError):
        build_deep_link("DevonBot", "has spaces!")
    with pytest.raises(GapError):
        parse_deep_link("https://evil.example/DevonBot?start=x")
    svc = TelegramGapService(bot_username="DevonBot")
    svc.on_start("ref_", lambda l: f"referred by {l.referral}")
    assert svc.route_start("/start ref_carol") == "referred by carol"
    assert svc.route_start("/start other") is None


def test_tg_login_widget_verification_exact():
    token = "123456:test-token"
    data = {"id": "7", "first_name": "Ana", "auth_date": str(int(NOON))}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hashlib.sha256(token.encode()).digest()
    data["hash"] = hmac.new(secret, check.encode(),
                            hashlib.sha256).hexdigest()
    assert verify_login_widget(data, token, now=NOON + 60) is True
    assert verify_login_widget({**data, "id": "8"}, token,
                               now=NOON + 60) is False       # tampered
    assert verify_login_widget(data, token, now=NOON + 90000) is False
    assert verify_login_widget(data, "wrong", now=NOON) is False


def test_tg_suggested_posts_approve_decline():
    svc = TelegramGapService()
    svc.approve_suggested_post(-100, 55)
    svc.decline_suggested_post(-100, 56, comment="off-topic")
    assert svc.transport.methods() == ["approveSuggestedPost",
                                       "declineSuggestedPost"]
    assert svc.transport.last().payload["comment"] == "off-topic"


# ------------------------------------------------------------------- Discord

def _route():
    return DiscordBotRoute(application_id="app1",
                           bot_token_ref="discord-bot-token")


def test_dc_slash_autocomplete_context_menu_and_dispatch():
    route = _route()
    route.register_command(
        SlashCommand("poll", "Start a poll", options=(
            CommandOption("question", "The question", required=True),
            CommandOption("topic", "Topic", autocomplete=True))),
        handler=lambda i: "poll started")
    route.register_command(SlashCommand("Inspect", type="user"))
    route.register_autocomplete("poll", lambda q: [("games", "games")])
    out = route.sync_commands(guild_id="g1")
    assert out["synced"] == 2
    payload = route.transport.last().payload["commands"]
    assert payload[0]["options"][1]["autocomplete"] is True
    assert payload[1]["type"] == 2                       # context menu
    assert route.handle_interaction(
        {"type": 2, "data": {"name": "poll"}})["data"]["content"] \
        == "poll started"
    auto = route.handle_interaction({"type": 4, "data": {
        "name": "poll", "options": [{"focused": True, "value": "ga"}]}})
    assert auto["data"]["choices"] == [{"name": "games", "value": "games"}]
    unknown = route.handle_interaction({"type": 2, "data": {"name": "nope"}})
    assert unknown["data"]["flags"] == 64                # ephemeral
    assert route.handle_interaction({"type": 1}) == {"type": 1}
    with pytest.raises(GapError):
        SlashCommand("Bad Name", "x")
    with pytest.raises(GapError):
        SlashCommand("ok", "x", options=(
            CommandOption("a", "a"), CommandOption("b", "b",
                                                   required=True)))


def test_dc_components_buttons_selects_modals():
    route = _route()
    row = ComponentRow([button("yes", "Yes", style=3),
                        button("no", "No", style=4)])
    route.send_message_with_components("c1", "Proceed?", [row])
    comps = route.transport.last().payload["components"]
    assert comps[0]["components"][0]["custom_id"] == "yes"
    assert select_menu("pick", [("A", "a")])["type"] == 3
    assert modal("form", "Details", [("name", "Name")])["type"] == 9
    with pytest.raises(GapError):
        route.send_message_with_components("c1", "x", [row] * 6)
    with pytest.raises(GapError):
        button("x" * 101, "too long")


def test_dc_automod_audit_roles_overwrites():
    route = _route()
    route.create_automod_rule("g1", "spam", ["free nitro"],
                              actions=("block_message", "send_alert"),
                              alert_channel_id="modlog")
    call = route.transport.last()
    assert "auto-moderation" in call.method
    assert call.payload["trigger_metadata"]["keyword_filter"] \
        == ["free nitro"]
    with pytest.raises(GapError):
        route.create_automod_rule("g1", "x", ["y"],
                                  actions=("send_alert",))
    route.transport.queue_response({"audit_log_entries": [
        {"action_type": 20, "user_id": "u1"},
        {"action_type": 20, "user_id": "u2"},
        {"action_type": 72, "user_id": "u1"}]})
    entries = route.fetch_audit_log("g1", action_type=20)
    summary = route.summarize_audit_log(entries)
    assert summary == {"total": 3, "by_action": {"20": 2, "72": 1},
                       "by_user": {"u1": 2, "u2": 1}}
    route.create_role("g1", "Mods", permissions=["manage_messages",
                                                 "moderate_members"])
    assert route.transport.last().payload["permissions"] == \
        str(permission_bits(["manage_messages", "moderate_members"]))
    route.assign_role("g1", "u1", "r1")
    assert route.transport.last().method == \
        "PUT /guilds/g1/members/u1/roles/r1"
    route.set_permission_overwrite("c1", "r1", allow=["send_messages"],
                                   deny=["mention_everyone"])
    base = permission_bits(["view_channel", "mention_everyone"])
    resolved = compute_permissions(base, permission_bits(["send_messages"]),
                                   permission_bits(["mention_everyone"]))
    assert resolved & permission_bits(["send_messages"])
    assert not resolved & permission_bits(["mention_everyone"])
    admin = permission_bits(["administrator"])
    assert compute_permissions(admin, 0, admin) == admin


def test_dc_pinned_webhooks_invites_slowmode():
    route = _route()
    route.pin_message("c1", "m1")
    route.transport.queue_response({"pinned": [{"id": "m1"}]})
    assert route.list_pinned("c1") == [{"id": "m1"}]
    route.unpin_message("c1", "m1")
    route.transport.queue_response({"id": "wh1", "token": "s3cret"})
    created = route.create_webhook("c1", "announcer")
    assert created == {"webhook_id": "wh1", "has_token": True}
    route.send_webhook("wh1", "s3cret", "hello", username="Devon")
    recorded = route.transport.last().payload
    assert recorded["webhook_token"] == "<redacted>"     # never logged raw
    route.transport.queue_response({"code": "abc123"})
    invite = route.create_invite("c1", max_uses=5)
    assert invite["url"] == "https://discord.gg/abc123"
    route.revoke_invite("abc123")
    route.set_slowmode("c1", 30)
    assert route.transport.last().payload["rate_limit_per_user"] == 30
    with pytest.raises(GapError):
        route.set_slowmode("c1", 99999)


def test_dc_events_forum_media_channels():
    route = _route()
    route.create_scheduled_event("g1", "Demo", "2026-12-24T18:00:00Z",
                                 ends_at="2026-12-24T19:00:00Z",
                                 location="stage")
    assert "scheduled-events" in route.transport.last().method
    with pytest.raises(GapError):
        route.create_scheduled_event("g1", "Nowhere",
                                     "2026-12-24T18:00:00Z")
    route.create_forum_channel("g1", "help", tags=("bug", "idea"))
    assert route.transport.last().payload["type"] == 15
    route.create_forum_post("fc1", "How?", "details",
                            applied_tag_ids=("t1",))
    assert route.transport.last().payload["applied_tags"] == ["t1"]
    route.create_media_channel("g1", "gallery")
    assert route.transport.last().payload["type"] == 16


def test_fake_transport_failure_and_redaction():
    fake = FakeTransport(fail_next=1)
    with pytest.raises(ConnectionError):
        fake.request("x", {"api_token": "raw"})
    fake.request("x", {"nested": {"secret": "raw", "keep": 1}})
    assert fake.last().payload == {"nested": {"secret": "<redacted>",
                                              "keep": 1}}


# ------------------------------------------------------------- parity catalog

UPGRADED = {
    "wa.business_quick_replies", "wa.business_away_greeting",
    "wa.catalog_cart_orders", "wa.voice_speed", "wa.live_location",
    "wa.group_events",
    "tg.checklists", "tg.suggested_posts", "tg.link_preview_control",
    "tg.deep_links", "tg.login_widget", "tg.protected_content",
    "tg.message_effects",
    "dc.forum_channels", "dc.media_channels", "dc.slash_commands",
    "dc.components", "dc.pinned", "dc.events", "dc.automod",
    "dc.audit_log", "dc.roles_permissions", "dc.webhooks",
    "dc.autocomplete_context_menu", "dc.invites_slowmode_admin",
}


def test_parity_counts_after_wave26():
    c = counts()
    assert c["total"] == 181
    # wave26: implemented 72, partial 41->65, gap 54->32 (22 gaps +
    # 2 platform-limited lifted).  Wave32 lifted 21 more gaps
    # (partial 86 / gap 11); wave33 lifted the last 11, so the live
    # catalog now reads partial 97 / gap 0 (see
    # test_wave33_platform.py for the wave-33 assertion).
    assert c["by_status"] == {"implemented": 131, "partial": 46, "gap": 0,
                              "platform-limited": 4, "unverified": 0}
    assert c["by_platform"]["whatsapp"]["gap"] == 0
    assert c["by_platform"]["telegram"]["gap"] == 0
    assert c["by_platform"]["discord"]["gap"] == 0
    assert c["by_platform"]["discord"]["platform-limited"] == 0


def test_upgraded_rows_partial_with_matching_probes():
    rows = {r.id: r for r in CATALOG}
    # wave40 promoted the 12 dc.* rows below to implemented
    # (code-complete, live-proof owed in remedy)
    promoted40 = {f for f in UPGRADED if f.startswith("dc.")}
    promoted41 = {"tg.checklists", "tg.message_effects",
                  "tg.link_preview_control", "tg.deep_links",
                  "tg.protected_content"}
    for fid in UPGRADED:
        row = rows[fid]
        if fid in promoted40 or fid in promoted41:
            assert row.status.value == "implemented", fid
            assert "live-proof owed" in row.remedy, fid
        else:
            assert row.status.value == "partial", fid
        assert ("platform_gaps" in row.evidence
                or "social/chat/telegram.py" in row.evidence), fid
        assert "not live-wired" in row.remedy or \
            "wired code-side" in row.remedy or \
            "fallback" in row.remedy or \
            "live-proof owed" in row.remedy, fid
        hits = [f for f in row.files()
                if re.search(row.probe, (ROOT / f).read_text())]
        assert hits, f"{fid}: probe {row.probe!r} matches no probe file"
    # whole catalog still drift-free against the real tree
    assert verify_evidence(ROOT) == []
