"""Wave 41 platform: 19 partial -> implemented (9 Discord bot-route
lifecycles + 10 Telegram Bot API lifecycles), fake transports only,
live proof still owed per row."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.platform_gaps.common import FakeTransport, GapError
from nomorals.platform_gaps.discord_bot import DiscordBotRoute
from nomorals.social.chat.transport_seams import GAP_WIRING
from nomorals.tech_radar.platform_parity import catalog, counts, verify_evidence

PROMOTED = (
    "dc.stickers_emoji", "dc.onboarding_welcome", "dc.discovery",
    "dc.boosts_nitro", "dc.history_search",
    "dc.markdown_spoiler_silent", "dc.forward", "dc.presence_status",
    "dc.new_member_welcome", "tg.checklists", "tg.gifts", "tg.boosts",
    "tg.business_connection", "tg.paid_reactions_stars", "tg.games",
    "tg.message_effects", "tg.protected_content",
    "tg.link_preview_control", "tg.deep_links")


def test_counts_promoted_and_wiring():
    c = counts()
    assert c["by_status"] == {"implemented": 147, "partial": 30,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["discord"]["implemented"] == 37
    assert c["by_platform"]["telegram"]["implemented"] == 59
    rows = {f.id: f for f in catalog()}
    wiring = {w.feature_id: w for w in GAP_WIRING}
    for fid in PROMOTED:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
        assert wiring[fid].status == "implemented", fid
        assert wiring[fid].live_owed, fid
    assert "editMessageChecklist" in wiring["tg.checklists"].methods
    assert verify_evidence(Path(__file__).parent.parent) == []


def test_discord_lifecycles_fake_transport():
    t = FakeTransport()
    r = DiscordBotRoute(t, application_id="app1")
    r.list_guild_emojis("g1"); r.get_guild_emoji("g1", "e1")
    r.create_guild_emoji("g1", "wave", image_data_uri="data:image/png;base64,x")
    r.modify_guild_emoji("g1", "e1", name="wave2")
    r.delete_guild_emoji("g1", "e1")
    assert r.custom_emoji_markup("wave", "123", animated=True) == "<a:wave:123>"
    assert r.parse_custom_emoji("hi <a:wave:123>")[0]["animated"]
    with pytest.raises(GapError):
        r.create_guild_emoji("g1", "x", image_data_uri="data:image/png;base64,x")
    r.list_guild_stickers("g1"); r.get_guild_sticker("g1", "s1")
    r.create_guild_sticker("g1", "hi", description="d", tags="hi", file_ref="f")
    r.modify_guild_sticker("g1", "s1", name="hi2")
    out = r.send_sticker_message("c1", ["s1", "s2"])
    assert out["sticker_ids"] == ["s1", "s2"]
    with pytest.raises(GapError):
        r.send_sticker_message("c1", ["1", "2", "3", "4"])
    r.delete_guild_sticker("g1", "s1")
    assert r.parse_sticker_message({"sticker_items": [{"id": "s1", "name": "hi"}]})[0]["id"] == "s1"
    r.get_onboarding("g1")
    r.modify_onboarding("g1", prompts=[{"title": "Pick", "options": []}],
                        default_channel_ids=["c1"], enabled=True, mode=1)
    with pytest.raises(GapError):
        r.modify_onboarding("g1", mode=9)
    r.get_welcome_screen("g1")
    r.modify_welcome_screen("g1", description="welcome",
                            welcome_channels=[{"channel_id": "c1", "description": "start"}],
                            enabled=True)
    with pytest.raises(GapError):
        r.modify_welcome_screen("g1", welcome_channels=[
            {"channel_id": str(i), "description": "x"} for i in range(6)])
    r.get_discovery_metadata("g1")
    r.modify_discovery_metadata("g1", keywords=["arena"], primary_category_id=1)
    with pytest.raises(GapError):
        r.modify_discovery_metadata("g1", keywords=["x"] * 11)
    assert r.discovery_health({"features": ["DISCOVERABLE"]})["discoverable"]
    state = r.parse_boost_state({"premium_tier": 2, "premium_subscription_count": 7})
    assert state["boost_count"] == 7 and state["grants_boosts"] is False
    assert r.can_use_perk({"premium_tier": 2}, "banner")
    assert not r.can_use_perk({"premium_tier": 1}, "banner")
    r.guild_boost_state("g1")
    r.channel_history("c1", limit=10, before="m1")
    with pytest.raises(GapError):
        r.channel_history("c1", before="m1", after="m2")
    found = r.guild_search("g1", content="arena")
    assert "hits" in found and "indexing" in found
    with pytest.raises(GapError):
        r.guild_search("g1")
    parsed = r.parse_search_results({"total_results": 1, "messages": [[{"id": "m1", "hit": True}]]})
    assert parsed["hits"][0]["id"] == "m1"
    sent = r.send_formatted("c1", "secret", silent=True, spoiler=True, bold=True)
    assert sent["flags"] == 4096
    assert t.calls[-1].payload["content"] == "||**secret**||"
    assert t.calls[-1].payload["allowed_mentions"] == {"parse": []}
    fwd = r.forward_message("c2", source_channel_id="c1", message_id="m1", guild_id="g1")
    assert fwd["native"] and fwd["forwarded_from"]["type"] == 1
    snap = r.parse_forward_snapshot({"message_snapshots": [{"message": {
        "content": "hi", "author": {"id": "u1"}, "attachments": [{}]}}]})
    assert snap["author_id"] == "u1" and snap["attachment_count"] == 1
    presence = r.presence_payload(status="idle", activity_name="arena")
    assert presence["op"] == 3 and presence["d"]["status"] == "idle"
    with pytest.raises(GapError):
        r.presence_payload(status="busy")
    assert r.parse_presence_update({"user": {"id": "u1"}, "status": "online"})["user_id"] == "u1"
    join = {"user": {"id": "u9", "username": "nia"}, "guild_id": "g1"}
    assert r.parse_member_join(join)["username"] == "nia"
    welcomed = r.welcome_member("c1", join)
    assert welcomed["welcomed_user_id"] == "u9"
    assert t.calls[-1].payload["allowed_mentions"] == {"users": ["u9"]}


class _FakeBot:
    def __init__(self):
        from nomorals.social.chat.telegram import TelegramBotAdapter
        self.calls = []
        self.adapter = object.__new__(TelegramBotAdapter)
        self.adapter._api = self._api
        self.adapter._bot_username = ""
        self.adapter._business_connections = {}

    def _api(self, method, **params):
        self.calls.append((method, params))
        if method == "getAvailableGifts":
            return {"gifts": [{"id": "g1"}]}
        if method == "getUserChatBoosts":
            return {"boosts": [{"source": {"source": "premium"}}]}
        if method == "getBusinessConnection":
            return {"id": "bc1", "is_enabled": True,
                    "rights": {"can_reply": True}}
        if method == "getGameHighScores":
            return [{"user": {"id": 7}, "score": 10}]
        return {"message_id": 42}


def test_telegram_lifecycles_fake_api():
    bot = _FakeBot(); a = bot.adapter
    chat = SimpleNamespace(chat_id=7)
    # checklist: business connection named, never faked
    assert not a.send_checklist(chat, "Todo", ["one"])["ok"]
    assert a.send_checklist(chat, "Todo", ["one"],
                            business_connection_id="bc1")["ok"]
    assert bot.calls[-1][0] == "sendChecklist"
    assert a.edit_checklist(chat, 42, "Todo", [{"id": 1, "text": "one", "completed_by": {"id": 7}}],
                            business_connection_id="bc1")["ok"]
    assert bot.calls[-1][0] == "editMessageChecklist"
    parsed = a.parse_checklist({"checklist": {"title": "T", "tasks": [
        {"id": 1, "text": "x", "completed_by": {"id": 7}}]}})
    assert parsed["done"] == 1
    # gifts/paid media: Stars spend gates
    assert a.available_gifts()["ok"]
    assert not a.send_gift(7, "g1")["ok"]
    assert a.send_gift(7, "g1", owner_approved=True)["ok"]
    assert bot.calls[-1][0] == "sendGift"
    assert a.parse_received_gift({"gift": {"gift": {"id": "g1", "star_count": 15}}})["gift_id"] == "g1"
    boosts = a.user_chat_boosts(chat, 7)
    assert boosts["boost_count"] == 1 and boosts["sources"] == ["premium"]
    assert a.boost_perk_gate(1)["allowed"]
    assert "userbot-only" in a.boost_perk_gate(0)["giving"]
    conn = a.get_business_connection("bc1")
    assert conn["rights"]["can_reply"] is True
    assert a.send_as_business(chat, "hi", business_connection_id="bc1")["ok"]
    assert bot.calls[-1][1]["business_connection_id"] == "bc1"
    assert a.read_business_message("bc1", chat, 42)["ok"]
    assert a.delete_business_messages("bc1", [42])["ok"]
    assert not a.delete_business_messages("bc1", [])["ok"]
    media = [{"type": "photo", "media": "file1"}]
    assert not a.send_paid_media(chat, 10, media)["ok"]
    assert a.send_paid_media(chat, 10, media, owner_approved=True)["ok"]
    assert bot.calls[-1][0] == "sendPaidMedia"
    assert a.parse_paid_media({"paid_media": {"star_count": 10, "paid_media": [{}]}})["media_count"] == 1
    assert a.parse_paid_media_purchased({"purchased_paid_media": {"from": {"id": 7}, "paid_media_payload": "p"}})["payload"] == "p"
    assert a.parse_paid_reaction({"message_reaction_count": {"chat": {"id": 7}, "message_id": 1,
        "reactions": [{"type": {"type": "paid"}, "total_count": 3}]}})["paid_count"] == 3
    assert a.send_game(chat, "arena_game")["ok"]
    assert not a.send_game(chat, "")["ok"]
    assert a.set_game_score(7, 10, chat=chat, message_id=42)["ok"]
    assert not a.set_game_score(7, 10)["ok"]
    assert a.game_high_scores(7, chat=chat, message_id=42)["ok"]
    assert a.parse_game_callback({"callback_query": {"id": "q1", "game_short_name": "arena_game", "from": {"id": 7}}})["game_short_name"] == "arena_game"
    assert not a.send_with_effect(chat, "hi", message_effect_id="")["ok"]
    assert a.send_with_effect(chat, "hi", message_effect_id="effect1")["ok"]
    assert bot.calls[-1][1]["message_effect_id"] == "effect1"
    assert a.parse_message_effect({"effect_id": "effect1"})["effect_id"] == "effect1"
    assert a.send_protected(chat, "secret")["ok"]
    assert bot.calls[-1][1]["protect_content"] is True
    assert not a.may_forward({"has_protected_content": True})["allowed"]
    assert a.may_forward({})["allowed"]
    assert not a.send_with_link_preview(chat, "x", prefer_small_media=True, prefer_large_media=True)["ok"]
    assert a.send_with_link_preview(chat, "https://example.com", is_disabled=True)["ok"]
    assert bot.calls[-1][1]["link_preview_options"]["is_disabled"] is True
    # deep links never guessed
    assert not a.build_deep_link("arena_1")["ok"]
    a._bot_username = "DevonBot"
    link = a.build_deep_link("arena_1")
    assert link["link"] == "https://t.me/DevonBot?start=arena_1"
    assert not a.build_deep_link("bad payload!")["ok"]
    assert a.parse_deep_link("/start arena_1") == {"payload": "arena_1", "valid": True}
    assert a.route_start_payload("arena_1", {"arena": "arena_home"})["route"] == "arena_home"
