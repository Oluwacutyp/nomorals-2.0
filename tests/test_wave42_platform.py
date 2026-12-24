"""Wave 42 platform: 16 partial -> implemented (6 Discord bot-route,
6 Telegram Bot API, 4 WhatsApp adapter lifecycles), fake transports
only, live proof still owed per row. Wiring/catalog drift zero."""
import hashlib
import hmac
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.platform_gaps.common import FakeTransport, GapError
from nomorals.platform_gaps.discord_bot import DiscordBotRoute
from nomorals.social.chat.telegram import TelegramBotAdapter
from nomorals.social.chat.transport_seams import GAP_WIRING
from nomorals.social.chat.whatsapp import WhatsAppAdapter
from nomorals.tech_radar.platform_parity import (
    catalog, counts, verify_evidence)

PROMOTED = (
    "dc.super_reactions", "dc.soundboard", "dc.activities",
    "dc.voice_stage", "dc.avatar_deco_shop",
    "dc.voice_transcription", "tg.suggested_posts",
    "tg.premium_gift", "tg.profile", "tg.login_widget",
    "tg.mtproto_proxy", "tg.translation", "wa.poll_multiselect",
    "wa.voice_speed", "wa.hd_media", "wa.sticker_reactions")


def test_counts_promoted_and_wiring_agree():
    c = counts()
    assert c["by_status"] == {"implemented": 131, "partial": 46,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["discord"]["implemented"] == 37
    assert c["by_platform"]["telegram"]["implemented"] == 53
    assert c["by_platform"]["whatsapp"]["implemented"] == 41
    rows = {f.id: f for f in catalog()}
    wiring = {w.feature_id: w for w in GAP_WIRING}
    assert len(GAP_WIRING) == 105
    for fid in PROMOTED:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
        assert wiring[fid].status == "implemented", fid
        assert wiring[fid].live_owed, fid
    # Wave-42 drift root-fix: wiring status == catalog status
    # for every wired row, no exceptions.
    drift = [(w.feature_id, w.status, rows[w.feature_id].status.value)
             for w in GAP_WIRING
             if rows[w.feature_id].status.value != w.status]
    assert drift == []
    assert verify_evidence(Path(__file__).parent.parent) == []


def test_discord_lifecycles_fake_transport():
    t = FakeTransport()
    r = DiscordBotRoute(t, application_id="app1")
    out = r.send_super_reaction("c1", "m1", "🔥")
    assert out["type"] == 1
    assert "type=1" in t.methods()[-1]
    r.remove_super_reaction("c1", "m1", "🔥")
    with pytest.raises(GapError):
        r.send_super_reaction("c1", "m1", "")
    parsed = r.parse_reaction_event(
        {"message_id": "m1", "channel_id": "c1", "user_id": "u1",
         "emoji": {"name": "🔥"}, "burst": True})
    assert parsed["burst"] and parsed["type"] == 1
    r.list_soundboard_sounds("g1")
    r.create_soundboard_sound("g1", "airhorn", sound_b64="AAAA",
                              volume=0.5)
    with pytest.raises(GapError):
        r.create_soundboard_sound("g1", "x", sound_b64="A",
                                  volume=2)
    r.delete_soundboard_sound("g1", "s1")
    assert r.send_soundboard_sound(
        "c1", "s1", source_guild_id="g1")["ok"]
    with pytest.raises(GapError):
        r.send_soundboard_sound("c1", "")
    t.queue_response({"code": "abc123"})
    act = r.launch_activity("c1", "app9")
    assert act["url"] == "https://discord.gg/abc123"
    assert t.last().payload["target_type"] == 2
    with pytest.raises(GapError):
        r.launch_activity("c1", "")
    r.create_stage_instance("c1", "Arena night")
    with pytest.raises(GapError):
        r.create_stage_instance("c1", "x", privacy_level=9)
    r.modify_stage_instance("c1", topic="New topic")
    r.delete_stage_instance("c1")
    assert r.request_to_speak("g1", channel_id="c1")["requested"]
    join = r.voice_join_payload("g1", "c1", self_mute=True)
    assert join["op"] == 4 and join["d"]["self_mute"]
    deco = r.parse_avatar_decorations(
        {"id": "u1",
         "avatar_decoration_data": {"asset": "a", "sku_id": "s"},
         "collectibles": {"nameplate": {}}})
    assert deco["avatar_decoration"]["sku_id"] == "s"
    assert deco["purchases_owner_only"] is True
    voice = {"id": "m1", "channel_id": "c1", "flags": 8192,
             "attachments": [{"url": "https://x/v.ogg",
                              "waveform": "AAAA",
                              "duration_secs": 3}]}
    assert r.parse_voice_message(voice)["is_voice_message"]
    assert r.parse_voice_message({"id": "m2"}) is None
    with pytest.raises(GapError):
        r.transcribe_voice_message(voice, None)
    out = r.transcribe_voice_message(
        voice, lambda parsed: "hello arena")
    assert out["transcript"] == "hello arena" and out["reply_id"]


class _FakeBot:
    def __init__(self):
        self.calls = []
        self.adapter = object.__new__(TelegramBotAdapter)
        self.adapter._api = self._api
        self.adapter._bot_username = ""
        self.adapter._business_connections = {}

    def _api(self, method, **params):
        self.calls.append((method, params))
        if method == "getMyName":
            return {"name": "Devon"}
        if method == "getMyDescription":
            return {"description": "arena bot"}
        if method == "getMyShortDescription":
            return {"short_description": "arena"}
        return {"message_id": 42}


def test_telegram_lifecycles_fake_api():
    bot = _FakeBot()
    a = bot.adapter
    chat = SimpleNamespace(chat_id=7)
    parsed = a.parse_suggested_post(
        {"suggested_post_info": {
            "state": "pending",
            "price": {"amount": 100, "currency": "XTR"}}})
    assert parsed["price_amount"] == 100
    assert a.approve_suggested_post(chat, 42)["ok"]
    assert bot.calls[-1][0] == "approveSuggestedPost"
    assert a.decline_suggested_post(chat, 42, comment="no")["ok"]
    # premium gift: Stars spend gate + month/star validation
    assert not a.gift_premium_subscription(
        7, month_count=3, star_count=1000)["ok"]
    assert not a.gift_premium_subscription(
        7, month_count=5, star_count=1000,
        owner_approved=True)["ok"]
    assert not a.gift_premium_subscription(
        7, month_count=3, owner_approved=True)["ok"]
    assert a.gift_premium_subscription(
        7, month_count=3, star_count=1000,
        owner_approved=True)["ok"]
    assert bot.calls[-1][0] == "giftPremiumSubscription"
    profile = a.get_bot_profile()
    assert profile["name"] == "Devon"
    assert a.set_bot_profile(name="Devon2")["ok"]
    assert not a.set_bot_profile(name="x" * 65)["ok"]
    assert not a.set_bot_profile()["ok"]
    # login widget: exact HMAC, stale refuses
    token = "123:fake-token"
    data = {"id": 7, "first_name": "S", "username": "steph",
            "auth_date": int(time.time())}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hashlib.sha256(token.encode()).digest()
    data["hash"] = hmac.new(secret, check.encode(),
                            hashlib.sha256).hexdigest()
    assert a.verify_login_widget(data, token)["ok"]
    bad = dict(data, username="mallory")
    assert not a.verify_login_widget(bad, token)["ok"]
    assert not a.login_widget_embed(auth_url="https://x/auth")["ok"]
    a._bot_username = "DevonBot"
    embed = a.login_widget_embed(auth_url="https://x/auth")
    assert 'data-telegram-login="DevonBot"' in embed["html"]
    # proxy links
    link = a.build_proxy_link("proxy.example", 443, "ee" * 16)
    assert link["ok"] and "t.me/proxy" in link["link"]
    assert a.parse_proxy_link(link["link"])["port"] == 443
    assert not a.build_proxy_link("h", 443, "zz")["ok"]
    assert a.parse_proxy_link("https://example.com/") is None
    # translation: Devon-labelled, unbound refuses
    assert not a.translate_message(chat, 1, "hola", None)["ok"]
    out = a.translate_message(
        chat, 1, "hola", lambda text, lang: "hello")
    assert out["ok"] and out["native_premium"] is False
    assert "Devon translation" in bot.calls[-1][1]["text"]


def test_whatsapp_lifecycles_fake_bridge():
    adapter = object.__new__(WhatsAppAdapter)
    calls = []

    def fake_admin(cmd, payload, timeout=15):
        calls.append((cmd, payload))
        return {"ok": True, "message_id": "m1"}

    adapter._admin_cmd = fake_admin
    adapter._jid = lambda chat: "123@s.whatsapp.net"
    chat = SimpleNamespace(chat_id="123")
    plan = adapter.voice_speed_plan(10, 1.5, source_path="a.ogg",
                                    output_path="b.ogg")
    assert plan["ok"] and plan["filter"] == "atempo=1.5"
    assert plan["new_duration_s"] == pytest.approx(10 / 1.5)
    assert not adapter.voice_speed_plan(10, 1.25)["ok"]
    unbound = adapter.send_voice_at_speed(
        chat, "a.ogg", duration_s=10, speed=2.0)
    assert not unbound["ok"] and unbound["plan"]["ok"]
    adapter.send_voice = lambda chat, path, caption="": \
        SimpleNamespace(ok=True, message_id="v1", error="")
    sent = adapter.send_voice_at_speed(
        chat, "a.ogg", duration_s=10, speed=2.0,
        runner=lambda argv: "b.ogg", output_path="b.ogg")
    assert sent["ok"] and sent["message_id"] == "v1"
    hd = adapter.send_media_hd(chat, "p.jpg", kind="image",
                               width=4000, height=3000)
    assert hd["ok"] and hd["hd_requested"]
    assert calls[-1][1]["hd"] is True
    assert not adapter.send_media_hd(
        chat, "a.ogg", kind="audio")["ok"]
    out = adapter.react_with_sticker(chat, "m1", "s.webp")
    assert out["ok"] and calls[-1][0] == "sticker_reaction"
    assert not adapter.react_with_sticker(chat, "m1", "")["ok"]
    parsed = adapter.parse_sticker_reaction(
        {"message_id": "m1", "sender": "u1",
         "sticker_reaction": {"sticker_id": "s1"}})
    assert parsed["sticker_id"] == "s1"
    assert adapter.parse_sticker_reaction({}) is None
