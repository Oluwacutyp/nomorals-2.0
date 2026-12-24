"""Wave 32 platform gaps: remaining feasible rows, fake transports.

21 gap rows lifted to partial code-side (WA 6 / TG 7 / DC 8);
nothing live-proofed, Devon equivalents labelled, money/asset and
voice/purchase guards refuse by name.
"""
import re
from pathlib import Path

import pytest

from nomorals.platform_gaps import (
    Annotation, ChannelTier, DiscordExtendedGapService, FlowMessage,
    FormField, GapError, TelegramExtendedGapService,
    WhatsAppExtendedGapService, build_proxy_link, parse_clip,
    parse_collectible_gift, parse_ctwa_referral, parse_fact_check,
    parse_flow_response, parse_profile_decorations, parse_proxy_link,
    parse_super_reaction)
from nomorals.platform_gaps.common import FakeTransport
from nomorals.social.chat.transport_seams import (
    GAP_WIRING, RouteUnsupported, build_gap_services,
    build_transport_pool, wa_gap_bridge_cmd)
from nomorals.tech_radar.platform_parity import (
    CATALOG, counts, verify_evidence)

ROOT = Path(__file__).resolve().parent.parent
UPGRADED = {
    "wa.status_music_collage", "wa.sticker_annotations",
    "wa.channel_monetization", "wa.flows", "wa.click_to_whatsapp_ads",
    "wa.chat_lock", "tg.paid_reactions_stars", "tg.collectible_gifts",
    "tg.games", "tg.mtproto_proxy", "tg.affiliate", "tg.fact_check",
    "tg.ai_editor", "dc.super_reactions", "dc.soundboard",
    "dc.activities", "dc.onboarding_welcome", "dc.discovery",
    "dc.boosts_nitro", "dc.avatar_deco_shop", "dc.clips_remix",
}
REMAINING_GAPS = {
    "wa.passkeys", "wa.avatar", "tg.live_stories",
    "tg.direct_messages_channel", "tg.passport", "tg.voice_chats",
    "dc.voice_stage", "dc.message_effects", "dc.quests_orbs",
    "dc.family_center", "dc.clyde_ai",
}
G = "123456789012345678"          # snowflake-shaped ids
C = "987654321098765432"


def wa():
    return WhatsAppExtendedGapService(FakeTransport())


def tg(**kw):
    return TelegramExtendedGapService(FakeTransport(), **kw)


def dc():
    return DiscordExtendedGapService(FakeTransport())


# ------------------------------------------------------------- WhatsApp

def test_collage_plan_geometry_music_and_send():
    svc = wa()
    plan = svc.collage_plan(["a.jpg", "b.jpg", "c.jpg"], "/tmp/o.mp4",
                            music_path="m.mp3", music_start_s=5,
                            music_duration_s=15, caption="hi")
    assert plan.cells[0] == {"x": 0, "y": 0, "w": 540, "h": 960}
    assert plan.cells[2]["y"] == 960
    argv = plan.ffmpeg_argv()
    assert argv[0] == "ffmpeg" and "xstack=inputs=3" in argv[argv.index(
        "-filter_complex") + 1]
    assert "-shortest" in argv and plan.native_composer is False
    out = svc.send_collage_status(plan, audience=["1@s.whatsapp.net"])
    assert out["native_composer"] is False and out["message_id"]
    assert svc.transport.methods() == ["wa.status_send"]
    assert svc.transport.last().payload["chat_id"] == "status@broadcast"


def test_collage_validation():
    svc = wa()
    with pytest.raises(GapError):
        svc.collage_plan([], "/tmp/o.jpg")
    with pytest.raises(GapError):
        svc.collage_plan(["a.jpg"] * 10, "/tmp/o.jpg")
    with pytest.raises(GapError):       # music over status ceiling
        svc.collage_plan(["a.jpg"], "/tmp/o.mp4", music_path="m.mp3",
                         music_duration_s=61)
    with pytest.raises(GapError):       # flag-shaped path refused
        svc.collage_plan(["-i"], "/tmp/o.jpg")
    strip = svc.collage_plan(["a.jpg", "b.jpg"], "/tmp/o.jpg",
                             layout="strip")
    assert strip.cells[1] == {"x": 0, "y": 960, "w": 1080, "h": 960}


def test_annotation_plan_and_send():
    svc = wa()
    plan = svc.annotation_plan("in.jpg", [
        Annotation("text", "hi: there", x=0.5, y=0.2),
        Annotation("sticker", "s.webp", rotation_deg=15)], "/tmp/o.jpg")
    filt = plan["argv"][plan["argv"].index("-filter_complex") + 1]
    assert "drawtext" in filt and "hi\\: there" in filt
    assert "overlay" in filt and plan["native_annotation"] is False
    out = svc.send_annotated_media("1@s.whatsapp.net", plan)
    assert out["native_annotation"] is False
    assert svc.transport.methods() == ["wa.send_media_annotated"]
    with pytest.raises(GapError):
        Annotation("text", "x", x=1.5)
    with pytest.raises(GapError):
        Annotation("text", "x", color="red")


def test_channel_monetization_gating_lifecycle():
    svc = wa()
    svc.create_tier(ChannelTier("chan1", "pro", 500, "NGN", 30,
                                ("early",)))
    with pytest.raises(GapError):       # duplicate tier
        svc.create_tier(ChannelTier("chan1", "pro", 500))
    with pytest.raises(GapError):       # no evidence, no grant
        svc.grant_subscription("u1", "chan1", "pro",
                               payment_evidence_ref="", now=1000)
    sub = svc.grant_subscription("u1", "chan1", "pro",
                                 payment_evidence_ref="receipt-9",
                                 now=1000)
    assert sub.native_subscription is False
    ent = svc.entitlement("u1", "chan1", now=2000)
    assert ent["entitled"] and ent["perks"] == ["early"]
    # renewal extends from current expiry, not from now
    sub2 = svc.grant_subscription("u1", "chan1", "pro",
                                  payment_evidence_ref="receipt-10",
                                  now=2000)
    assert sub2.expires_at == sub.expires_at + 30 * 86400
    assert svc.entitlement("u1", "chan1",
                           now=sub2.expires_at + 1)["reason"] == "expired"
    assert svc.revoke_subscription("u1", "chan1")
    assert svc.entitlement("u1", "chan1", now=2000)["reason"] == "revoked"
    assert svc.entitlement("ghost", "chan1")["entitled"] is False
    with pytest.raises(GapError):       # float money refused
        ChannelTier("c", "t", 4.99)  # type: ignore[arg-type]


def test_flow_message_cloud_shape_and_response_parse():
    svc = wa()
    flow = FlowMessage("2348012345678", "flow-1", "Book", "Pick a slot",
                       flow_token="tok_1", screen="WELCOME",
                       data={"name": "Ada"})
    payload = flow.cloud_payload()
    params = payload["interactive"]["action"]["parameters"]
    assert payload["type"] == "interactive"
    assert params["flow_message_version"] == "3"
    assert params["flow_action_payload"]["screen"] == "WELCOME"
    out = svc.send_flow(flow)
    assert out["route"] == "wa-cloud" and out["native_flow"] is True
    parsed = parse_flow_response({"interactive": {"nfm_reply": {
        "response_json": '{"flow_token":"tok_1","slot":"9am"}'}}})
    assert parsed == {"flow_token": "tok_1", "screen": "",
                      "response": {"slot": "9am"}}
    bridge = parse_flow_response({"interactiveResponseMessage": {
        "nativeFlowResponseMessage": {"paramsJson": '{"a": 1}'}}})
    assert bridge["response"] == {"a": 1}
    with pytest.raises(GapError):
        parse_flow_response({"text": "hello"})
    with pytest.raises(GapError):       # navigate needs a screen
        FlowMessage("1", "f", "Go", "body")


def test_form_fallback_session():
    svc = wa()
    session = svc.start_form("1@s.whatsapp.net", "Booking", [
        FormField("name", "Your name?"),
        FormField("slot", "Pick a slot", "choice", ("9am", "10am")),
        FormField("guests", "How many guests?", "number")])
    assert session.native_flow is False
    svc.form_prompt_send("1@s.whatsapp.net")
    assert svc.transport.methods() == ["wa.send_text"]
    with pytest.raises(GapError):       # bad choice stays on the field
        session.answer("nope") if session.index == 1 else None
        session.answer("Ada")
        session.answer("nope")
    assert session.index == 1
    assert session.answer("2")["answers"]["slot"] == "10am"
    done = session.answer("3")
    assert done["done"] and done["answers"]["guests"] == 3


def test_ctwa_referral_first_touch_and_fingerprint():
    svc = wa()
    msg = {"referral": {"source_type": "ad", "source_id": "ad-7",
                        "source_url": "https://fb.example/ad",
                        "headline": "Sale", "ctwa_clid": "raw-click-id"}}
    ref = parse_ctwa_referral(msg)
    assert ref.source_id == "ad-7"
    assert "raw-click-id" not in ref.ctwa_clid_fingerprint
    assert len(ref.ctwa_clid_fingerprint) == 64
    assert parse_ctwa_referral({"text": "organic"}) is None
    first = svc.record_first_contact("1@s.whatsapp.net", msg, now=10)
    again = svc.record_first_contact(
        "1@s.whatsapp.net",
        {"referral": {"source_type": "ad", "source_id": "ad-99"}},
        now=20)
    assert again["duplicate"] and \
        again["referral"]["source_id"] == "ad-7"   # first-touch wins
    assert svc.record_first_contact("2@s.whatsapp.net",
                                    {"text": "hi"}) is None
    assert svc.attribution_funnel() == {"ad-7": 1}
    assert "raw-click-id" not in str(svc.snapshot())


def test_chat_lock_devon_side():
    svc = wa()
    out = svc.set_chat_lock("1@s.whatsapp.net", "1234")
    assert out["native_chat_lock"] is False
    assert svc.chat_visible("1@s.whatsapp.net", now=100) is False
    assert svc.chat_visible("other", now=100) is True
    with pytest.raises(GapError):
        svc.unlock_chat("1@s.whatsapp.net", "9999", now=100)
    svc.unlock_chat("1@s.whatsapp.net", "1234", ttl_s=60, now=100)
    assert svc.chat_visible("1@s.whatsapp.net", now=150) is True
    assert svc.chat_visible("1@s.whatsapp.net", now=200) is False
    with pytest.raises(GapError):
        svc.set_chat_lock("2@s.whatsapp.net", "abc")
    assert svc.remove_chat_lock("1@s.whatsapp.net", "1234", now=300)
    assert svc.chat_visible("1@s.whatsapp.net", now=300) is True


def test_chat_lock_lockout():
    svc = wa()
    svc.set_chat_lock("c", "1234")
    for _ in range(5):
        with pytest.raises(GapError):
            svc.unlock_chat("c", "0000", now=100)
    with pytest.raises(GapError, match="cooling down"):
        svc.unlock_chat("c", "1234", now=110)   # even correct PIN waits
    svc.unlock_chat("c", "1234", now=500)       # after cooldown


# ------------------------------------------------------------- Telegram

def test_paid_media_owner_gate_and_shape():
    svc = tg()
    with pytest.raises(GapError, match="monetization"):
        svc.send_paid_media(1, [{"type": "photo", "media": "file1"}],
                            star_count=50)
    svc = tg(paid_media_enabled=True)
    out = svc.send_paid_media(
        1, [{"type": "photo", "media": "file1"}], star_count=50,
        payload="unlock-1")
    assert out["star_count"] == 50
    assert svc.transport.methods() == ["sendPaidMedia"]
    with pytest.raises(GapError):
        svc.send_paid_media(1, [{"type": "audio", "media": "x"}],
                            star_count=5)
    with pytest.raises(GapError):
        svc.send_paid_media(1, [{"type": "photo", "media": "x"}],
                            star_count=0)


def test_paid_reaction_ledger():
    svc = tg()
    svc.record_paid_reaction({"chat_id": 1, "message_id": 9,
                              "user_id": 7, "star_count": 30})
    out = svc.record_paid_reaction({"chat_id": 1, "message_id": 9,
                                    "user_id": 8, "star_count": 20})
    assert out["message_total_stars"] == 50
    assert svc.top_paid_supporters(1)[0] == {"user_id": "7",
                                             "star_count": 30}
    with pytest.raises(GapError):
        svc.record_paid_reaction({"chat_id": 1, "message_id": 9,
                                  "user_id": 7, "star_count": -5})


def test_gifts_owner_guard_and_recognition():
    svc = tg()
    svc.transport.queue_response({"ok": True, "result": {"gifts": [
        {"id": "g1", "star_count": 25, "upgrade_star_count": 100,
         "unique_gift": {"name": "Plush Pepe", "number": 42,
                         "model": {"name": "Gold"},
                         "backdrop": {"name": "Sky"},
                         "symbol": {"name": "Star"}}}]}})
    gifts = svc.available_gifts()
    assert gifts[0]["is_collectible"] and gifts[0]["number"] == 42
    assert gifts[0]["model"] == "Gold"
    with pytest.raises(GapError, match="owner"):
        svc.send_gift(7, "g1")
    out = svc.send_gift(7, "g1", owner_approved=True, text="hi")
    assert out["gift_id"] == "g1"
    assert svc.transport.methods()[-1] == "sendGift"
    with pytest.raises(GapError, match="owner-asset"):
        svc.upgrade_or_transfer_gift("g1", to_user=8)
    plain = parse_collectible_gift({"id": "g2", "star_count": 15})
    assert plain["is_collectible"] is False


def test_games_send_scores_leaderboard():
    svc = tg()
    svc.send_game(1, "devon_quest")
    assert svc.transport.methods() == ["sendGame"]
    with pytest.raises(GapError):
        svc.send_game(1, "bad name!")
    svc.set_game_score(7, 100, chat_id=1, message_id=5,
                       game_short_name="devon_quest")
    svc.set_game_score(7, 50, chat_id=1, message_id=5,
                       game_short_name="devon_quest")  # best kept
    svc.set_game_score(8, 80, chat_id=1, message_id=5,
                       game_short_name="devon_quest")
    board = svc.local_leaderboard("devon_quest")
    assert board[0] == {"user_id": "7", "score": 100, "position": 1}
    svc.set_game_score(7, 10, chat_id=1, message_id=5, force=True,
                       game_short_name="devon_quest")
    assert svc.local_leaderboard("devon_quest")[0]["user_id"] == "8"
    svc.transport.queue_response({"ok": True, "result": [
        {"position": 1, "user": {"id": 8}, "score": 80}]})
    assert svc.game_high_scores(8, chat_id=1, message_id=5)[0][
        "score"] == 80
    assert svc.parse_game_callback(
        {"callback_query": {"game_short_name": "devon_quest"}}) \
        == "devon_quest"
    with pytest.raises(GapError):
        svc.set_game_score(7, -1, chat_id=1, message_id=5)


def test_mtproto_proxy_links_roundtrip_and_redaction():
    secret = "ee" + "ab" * 16
    link = build_proxy_link("proxy.example.com", 443, secret)
    links = link.links()
    assert links["tg"].startswith("tg://proxy?server=proxy.example.com")
    parsed = parse_proxy_link(links["https"])
    assert parsed == link
    described = link.describe()
    assert described["secret"] == "<redacted>"
    assert secret not in str(described)
    with pytest.raises(GapError):
        build_proxy_link("proxy.example.com", 0, secret)
    with pytest.raises(GapError):
        build_proxy_link("proxy.example.com", 443, "short")
    with pytest.raises(GapError):
        parse_proxy_link("https://example.com/proxy?server=x")


def test_affiliate_ledger_first_touch_commission():
    svc = tg(bot_username="DevonBot")
    reg = svc.register_affiliate("ada", commission_percent=20)
    assert reg["link"] == "https://t.me/DevonBot?start=aff_ada"
    assert reg["native_program_enrolled"] is False
    assert svc.record_referral("ada", 7)["duplicate"] is False
    svc.register_affiliate("bola", commission_percent=10)
    assert svc.record_referral("bola", 7)["ref_code"] == "ada"
    out = svc.record_stars_revenue(7, 99)
    assert out["commission_stars"] == 19        # floors, never rounds up
    assert svc.record_stars_revenue(999, 50)["attributed"] is False
    report = {r["ref_code"]: r for r in svc.affiliate_report()}
    assert report["ada"]["users"] == 1
    assert report["ada"]["stars_commission"] == 19
    with pytest.raises(GapError):
        svc.register_affiliate("x", commission_percent=95)


def test_fact_check_recognition_only():
    svc = tg()
    label = parse_fact_check({"fact_check": {
        "text": "Missing context", "country_code": "NG"}})
    assert label["display"] == "Fact check: Missing context"
    assert label["applied_by_devon"] is False
    assert parse_fact_check({"text": "plain post"}) is None
    sighting = svc.record_fact_check(
        {"chat_id": 1, "message_id": 2,
         "fact_check": {"text": "Disputed"}})
    assert sighting["chat_id"] == "1"
    with pytest.raises(GapError, match="never applies"):
        svc.apply_fact_check(1, 2, "Disputed")


def test_ai_editor_equivalent():
    svc = tg()
    plan = svc.rewrite("hello @ada see https://x.example", "formal")
    assert plan["rewritten"] is None and plan["native_ai_editor"] is False
    assert "@mention" in plan["prompt"]
    svc = tg(llm=lambda prompt: "Hello @ada, see https://x.example.")
    out = svc.rewrite("hello @ada see https://x.example", "formal")
    assert out["tokens_preserved"] is True
    assert "Translate into Yoruba" in svc.rewrite_prompt(
        "hello", "translate:Yoruba")
    with pytest.raises(GapError):
        svc.rewrite("hello", "shouty")


# -------------------------------------------------------------- Discord

def test_super_reaction_recognition_and_send():
    svc = dc()
    assert parse_super_reaction({"burst": False}) is None
    parsed = svc.record_super_reaction({"d": {
        "burst": True, "burst_colors": [16711680], "channel_id": C,
        "message_id": G, "user_id": "111222333444555666",
        "emoji": {"name": "🔥"}}})
    assert parsed["super_reaction"] and parsed["emoji"] == "🔥"
    out = svc.send_super_reaction(C, G, "🔥")
    assert out["super_reaction"]
    assert svc.transport.methods()[0].endswith("@me?type=1")


def test_soundboard_rest_and_voice_guard():
    svc = dc()
    svc.transport.queue_response({"items": [{"sound_id": G,
                                             "name": "airhorn"}]})
    assert svc.list_soundboard_sounds(G)[0]["name"] == "airhorn"
    created = svc.create_soundboard_sound(G, "drum",
                                          sound_ref="media://drum.ogg",
                                          volume=0.5)
    assert created["name"] == "drum"
    with pytest.raises(GapError, match="voice"):
        svc.send_soundboard_sound(C, G)          # no voice leg, no fake
    out = svc.send_soundboard_sound(C, G, source_guild_id=G,
                                    voice_connected=True)
    assert out["sound_id"] == G
    assert svc.transport.methods()[-1] == \
        f"POST /channels/{C}/send-soundboard-sound"
    with pytest.raises(GapError):
        svc.create_soundboard_sound(G, "x", sound_ref="y", volume=2)


def test_activity_launch_invite():
    svc = dc()
    svc.transport.queue_response({"code": "abc123"})
    out = svc.launch_activity(C, G)
    assert out["invite_url"] == "https://discord.gg/abc123"
    payload = svc.transport.last().payload
    assert payload["target_type"] == 2
    assert payload["target_application_id"] == G
    with pytest.raises(GapError):
        svc.launch_activity("not-a-snowflake", G)


def test_onboarding_and_welcome_screen():
    svc = dc()
    channels = [str(100000000000000000 + i) for i in range(7)]
    out = svc.modify_onboarding(G, prompts=[{
        "title": "Interests?", "single_select": False, "required": True,
        "options": [{"title": "Games", "role_ids": [C],
                     "channel_ids": [channels[0]]}]}],
        default_channel_ids=channels)
    assert out["enabled"] and out["prompts"] == 1
    assert svc.transport.methods()[-1] == f"PUT /guilds/{G}/onboarding"
    with pytest.raises(GapError, match=">=7"):
        svc.modify_onboarding(G, prompts=[{"title": "t", "options": [
            {"title": "o"}]}], default_channel_ids=channels[:3])
    welcome = svc.modify_welcome_screen(G, description="Welcome!",
                                        welcome_channels=[{
                                            "channel_id": C,
                                            "description": "Start here",
                                            "emoji_name": "👋"}])
    assert welcome["channels"] == 1
    with pytest.raises(GapError):
        svc.modify_welcome_screen(
            G, description="x",
            welcome_channels=[{"channel_id": C, "description": "d"}] * 6)


def test_discovery_metadata_and_health():
    svc = dc()
    out = svc.modify_discovery_metadata(
        G, primary_category_id=C, keywords=["games", "music"])
    assert out["keywords"] == ["games", "music"]
    with pytest.raises(GapError):
        svc.modify_discovery_metadata(G, primary_category_id=C,
                                      keywords=["k"] * 11)
    health = svc.discovery_health({
        "id": G, "features": ["DISCOVERABLE", "COMMUNITY"],
        "description": "A guild", "icon": "abc",
        "approximate_member_count": 500})
    assert health["healthy"] and health["failing"] == []
    sick = svc.discovery_health({"id": G, "features": []})
    assert not sick["healthy"] and "discoverable_feature" in \
        sick["failing"]


def test_boost_perks_gating():
    svc = dc()
    svc.transport.queue_response({"premium_tier": 2,
                                  "premium_subscription_count": 14,
                                  "features": ["COMMUNITY"]})
    state = svc.boost_state(G)
    assert state["premium_tier"] == 2
    assert state["perks"]["emoji_slots"] == 150
    assert state["perks"]["banner"] is True
    assert state["perks"]["vanity_url"] is False
    assert svc.can_use_perk({"premium_tier": 3}, "vanity_url")
    assert not svc.can_use_perk({"premium_tier": 0}, "animated_icon")
    with pytest.raises(GapError):
        svc.can_use_perk({"premium_tier": 9}, "banner")


def test_decorations_and_clips_recognition():
    svc = dc()
    deco = parse_profile_decorations({
        "id": G, "avatar_decoration_data": {"asset": "a_123",
                                            "sku_id": C},
        "collectibles": {"nameplate": {}}})
    assert deco["has_decoration"]
    assert deco["avatar_decoration"]["cdn_url"].endswith("a_123.png")
    assert parse_profile_decorations({"id": G})["has_decoration"] \
        is False
    with pytest.raises(GapError, match="owner-surface"):
        svc.purchase_decoration(G, C)
    clip = parse_clip({"id": G, "attachments": [
        {"id": C, "filename": "clip-1.mp4", "url": "https://x/y"}]})
    assert clip["attachments"][0]["filename"] == "clip-1.mp4"
    assert parse_clip({"id": G, "attachments": []}) is None
    plan = svc.clip_plan("in.mp4", "/tmp/clip.mp4", start_s=5,
                         duration_s=30)
    assert plan["native_clip"] is False and plan["argv"][0] == "ffmpeg"
    with pytest.raises(GapError):
        svc.clip_plan("in.mp4", "/tmp/c.mp4", start_s=0, duration_s=999)


# ------------------------------------------------------- wiring / catalog

def test_wa_bridge_translation_and_flow_refusal():
    assert wa_gap_bridge_cmd("wa.status_send",
                             {"path": "/tmp/o.jpg", "caption": "hi"}) \
        == {"cmd": "status_send", "chat": "status@broadcast",
            "path": "/tmp/o.jpg", "caption": "hi"}
    cmd = wa_gap_bridge_cmd("wa.send_media_annotated",
                            {"chat_id": "1@s.whatsapp.net",
                             "path": "/tmp/o.jpg"})
    assert cmd["cmd"] == "send_media"
    with pytest.raises(RouteUnsupported, match="Cloud API"):
        wa_gap_bridge_cmd("wa.flow_message.send", {"chat_id": "1"})


def test_gap_services_over_fake_pool():
    services = build_gap_services(env={})
    assert services.whatsapp_more is not None
    assert services.telegram_more is not None
    assert services.discord_more is not None
    plan = services.whatsapp_more.collage_plan(["a.jpg"], "/tmp/o.jpg")
    assert services.whatsapp_more.send_collage_status(plan)["ok"]
    assert services.telegram_more.send_game(1, "devon_quest")["ok"]
    assert services.discord_more.launch_activity(C, G)["ok"]


def test_flow_fails_over_to_cloud_route():
    seen = []

    def bridge(cmd):
        seen.append(cmd)
        return {"ok": True, "id": "bridge-1"}

    def cloud(method, payload):
        seen.append((method, payload))
        return {"ok": True, "id": "cloud-1"}

    pool = build_transport_pool(
        env={"NM_TRANSPORT_ROUTES":
             "wa-whatsmeow,wa-cloud,tg-bot,discord-bot"},
        injections={"wa-whatsmeow": bridge, "wa-cloud": cloud})
    services = build_gap_services(pool)
    out = services.whatsapp_more.send_flow(
        FlowMessage("2348012345678", "flow-1", "Book", "body",
                    screen="WELCOME"))
    assert out["message_id"] == "cloud-1"   # bridge refused, cloud took it
    assert seen[-1][0] == "wa.flow_message.send"


def test_catalog_counts_after_wave32():
    c = counts()
    assert c["total"] == 181
    # wave32: partial 65->86, gap 32->11 (21 gaps lifted).
    # Wave33 lifted the last 11, so the live catalog now reads
    # partial 97 / gap 0 (see test_wave33_platform.py).
    assert c["by_status"] == {"implemented": 131, "partial": 46,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["whatsapp"]["gap"] == 0
    assert c["by_platform"]["telegram"]["gap"] == 0
    assert c["by_platform"]["discord"]["gap"] == 0


def test_upgraded_rows_partial_with_matching_probes():
    rows = {r.id: r for r in CATALOG}
    promoted41 = {"tg.paid_reactions_stars", "tg.games",
                  "dc.onboarding_welcome", "dc.discovery",
                  "dc.boosts_nitro"}
    for fid in UPGRADED:
        row = rows[fid]
        if fid in promoted41:  # wave-41 bot-route lifecycles
            assert row.status.value == "implemented", fid
            assert "wave41 code-complete" in row.remedy, fid
        else:
            assert row.status.value == "partial", fid
            assert "platform_gaps" in row.evidence, fid
            assert "_more.py" in row.evidence, fid
            assert "wave32 wired code-side" in row.remedy, fid
        assert "live-proof owed" in row.remedy, fid
        hits = [f for f in row.files()
                if re.search(row.probe, (ROOT / f).read_text())]
        assert hits, f"{fid}: probe {row.probe!r} matches no probe file"
    gaps = {r.id for r in CATALOG if r.status.value == "gap"}
    # wave32 left REMAINING_GAPS; wave33 lifted all 11 to partial
    assert gaps == set()
    assert all(rows[fid].status.value == "partial"
               for fid in REMAINING_GAPS)
    assert verify_evidence(ROOT) == []


def test_gap_wiring_covers_wave32_rows():
    wiring = {w.feature_id: w for w in GAP_WIRING}
    assert UPGRADED <= set(wiring)
    # 24 wave-26/27 + 21 wave-32 + 11 wave-33
    assert len(GAP_WIRING) == 105  # +8 wave-39 unverified rows  # +10 wave-36 +10 wave-37 +10 wave-38  # +10 wave-35 implemented
    promoted41 = {"tg.paid_reactions_stars", "tg.games",
                  "dc.onboarding_welcome", "dc.discovery",
                  "dc.boosts_nitro"}
    for fid in UPGRADED:
        assert wiring[fid].status == (
            "implemented" if fid in promoted41 else "partial"), fid
        assert wiring[fid].live_owed
    assert wiring["wa.flows"].routes[0] == "wa-cloud"
