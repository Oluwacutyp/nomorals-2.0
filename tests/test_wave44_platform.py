"""Wave 44 platform: 12 partial -> implemented (7 WhatsApp,
4 Telegram, 1 Discord), fake transports + injected legs only,
live proof still owed per row.  Telegram Serverless is a parked
future route: radar note only, no build, no catalog row.

Note for the integrator: GAP_WIRING (social/chat/transport_seams)
and the count pins in earlier wave suites still carry 147/30;
flip the twelve WAVE44_FEATURES wiring rows to implemented and
the pins to 159/18 (Discord 38, Telegram 63, WhatsApp 58).
"""
from pathlib import Path

import pytest

from nomorals.platform_gaps import FakeTransport, GapError
from nomorals.platform_gaps.wave44_partial import (
    WAVE44_FEATURES, DiscordWave44Service, TelegramWave44Service,
    WhatsAppWave44Service, parse_status_music,
    parse_sticker_pack_message, parse_view_once_message)
from nomorals.tech_radar.platform_parity import (
    catalog, counts, parked_routes, verify_evidence)

CHAT = "123@s.whatsapp.net"


def test_counts_promoted_and_parked_route():
    c = counts()
    assert c["by_status"] == {"implemented": 159, "partial": 18,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["discord"]["implemented"] == 38
    assert c["by_platform"]["telegram"]["implemented"] == 63
    assert c["by_platform"]["whatsapp"]["implemented"] == 58
    rows = {f.id: f for f in catalog()}
    assert len(WAVE44_FEATURES) == 12
    for fid in WAVE44_FEATURES:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
    # guidance / recognition / owner-client rows stay partial
    for fid in ("wa.passkeys", "wa.avatar", "wa.chat_lock",
                "wa.encrypted_backup", "tg.passport",
                "tg.two_step", "tg.live_stories",
                "dc.family_center", "dc.clyde_ai"):
        assert rows[fid].status.value == "partial", fid
    assert verify_evidence(Path(__file__).parent.parent) == []
    # Telegram Serverless: parked future route only, no build
    parked = parked_routes()
    assert [p["id"] for p in parked] == ["tg.serverless"]
    assert parked[0]["status"] == "parked"
    assert parked[0]["build"] is False
    assert parked[0]["catalog_row"] is False
    assert "tg.serverless" not in rows
    assert "speed" in parked[0]["note"]


def _wa(**kw):
    transport = FakeTransport()
    return WhatsAppWave44Service(transport, **kw), transport


def test_whatsapp_render_rows_fake_legs():
    renders = []

    def renderer(argv, out):
        renders.append((argv, out))
        return out

    wa, transport = _wa(renderer=renderer)
    out = wa.render_and_send_collage_status(
        "t1", ["a.jpg", "b.jpg"], "out.mp4", music_path="song.mp3",
        music_duration_s=15, caption="Arena")
    assert out["ok"] and out["rendered"] and out["music"]
    assert out["native_composer"] is False
    assert "wa.status_send" in transport.methods()
    assert parse_status_music(
        {"music": {"track_id": "x", "title": "T"}})["track_id"] == "x"
    assert parse_status_music({"image": {}}) is None
    # unbound renderer refuses, never posts an unrendered path
    bare, _ = _wa()
    refused = bare.render_and_send_collage_status(
        "t1", ["a.jpg"], "out.mp4")
    assert not refused["ok"]
    assert refused["reason"] == "renderer_unbound"
    assert not refused["sent"]
    # sticker maker: render -> validate -> send
    out = wa.make_and_send_sticker_pack(
        "t1", CHAT, name="Devon Pack", publisher="Devon",
        sources=[{"path": f"s{i}.png", "emojis": ["🔥"]}
                 for i in range(3)])
    assert out["ok"] and out["made"]
    assert out["pack"]["valid"]
    assert parse_sticker_pack_message(
        {"sticker_pack": {"name": "P", "stickers": [1, 2]}}
    )["sticker_count"] == 2
    assert not bare.make_and_send_sticker_pack(
        "t1", CHAT, name="P", publisher="D",
        sources=[{"path": f"s{i}.png", "emojis": ["x"]}
                 for i in range(3)])["ok"]


def test_whatsapp_view_once_ctwa_transcription():
    wa, _ = _wa(transcriber=lambda ref: {
        "text": "hello arena", "language": "en",
        "confidence": 0.9})
    msg = {"message_id": "m1", "sender": CHAT,
           "view_once": {"kind": "image"}, "media_url": "secret"}
    parsed = parse_view_once_message(msg)
    assert parsed["media_carried"] is False
    assert "secret" not in str(parsed)
    assert wa.receive_view_once("t1", msg)["ok"]
    assert not wa.receive_view_once(
        "t1", {"message_id": "m2", "image": {}})["ok"]
    assert wa.open_view_once("t1", "m1")["ok"]
    assert not wa.open_view_once("t1", "m1")["ok"]  # open once
    assert not wa.open_view_once("other", "m1")["ok"]  # sealed
    # CTWA first touch -> conversion, deduped, funnel honest
    wa.extended.record_first_contact(CHAT, {"referral": {
        "source_type": "ad", "source_id": "ad-1",
        "ctwa_clid": "clid-raw"}})
    conv = wa.record_ctwa_conversion(
        "t1", CHAT, conversion_id="c1", value_minor=500,
        currency="ngn")
    assert conv["attributed"] and conv["source_id"] == "ad-1"
    assert wa.record_ctwa_conversion(
        "t1", CHAT, conversion_id="c1")["duplicate"]
    organic = wa.record_ctwa_conversion(
        "t1", "999@s.whatsapp.net", conversion_id="c2")
    assert not organic["attributed"]
    report = wa.ctwa_funnel_report("t1")
    assert report["conversions"] == 2
    assert report["attributed_conversions"] == 1
    # transcription deduped + labelled; unbound refuses
    out = wa.transcribe_voice_note(
        "t1", CHAT, message_id="v1", media_ref="voice.ogg")
    assert out["ok"] and out["transcript"] == "hello arena"
    assert out["native_transcription"] is False
    assert wa.transcribe_voice_note(
        "t1", CHAT, message_id="v1",
        media_ref="voice.ogg")["duplicate"]
    bare, _ = _wa()
    assert bare.transcribe_voice_note(
        "t1", CHAT, message_id="v9",
        media_ref="x.ogg")["reason"] == "transcriber_unbound"


def test_whatsapp_reminders_and_ai():
    wa, transport = _wa(
        summarizer=lambda texts: f"sum({len(texts)})",
        translator=lambda text, lang: f"[{lang}] {text}")
    wa.further.set_reminder("t1", CHAT, "Arena night",
                            due_at=2000, now=1000)
    report = wa.reminder_report("t1", now=3000, fire=True)
    assert report["due_count"] == 1 and report["fired_count"] == 1
    assert report["native_remind"] is False
    again = wa.reminder_report("t1", now=3000, fire=True)
    assert again["fired_count"] == 0  # exactly once
    # chunked summary combines partials, counts stay honest
    out = wa.summarise_chunked(
        "t1", [f"m{i}" for i in range(120)], chunk_size=50)
    assert out["ok"] and out["chunks"] == 3
    assert out["message_count"] == 120
    assert out["native_meta_ai"] is False
    sent = wa.translate_and_send("t1", CHAT, "hello",
                                 target_lang="yo")
    assert sent["ok"] and sent["sent"]
    assert "Devon translation" in transport.last().payload["text"]
    bare, _ = _wa()
    assert not bare.summarise_chunked("t1", ["a"])["ok"]
    assert not bare.translate_and_send(
        "t1", CHAT, "hi", target_lang="yo")["sent"]


def test_telegram_privacy_voice_stream_collectible():
    state = {"rules": [{"category": "phone", "level": "contacts"}]}
    calls = []

    def userbot(method, payload):
        calls.append(method)
        if method == "privacy.set":
            state["rules"] = [
                r for r in state["rules"]
                if r["category"] != payload["category"]]
            state["rules"].append(
                {"category": payload["category"],
                 "level": payload["level"]})
            return {"ok": True}
        return list(state["rules"])

    media = []
    tg = TelegramWave44Service(
        FakeTransport(), userbot=userbot,
        media_leg=lambda m, p: media.append(m) or {"call_id": "c1"},
        stream_leg=lambda m, p: {"stream_id": "s1", "rtmp": True},
        fragment_leg=lambda m, p: {"ok": True})
    assert tg.fetch_privacy("t1")["known_categories"] == ["phone"]
    out = tg.set_privacy_verified("t1", "phone", "nobody")
    assert out["ok"] and out["verified"]
    assert out["read_back"]["level"] == "nobody"
    with pytest.raises(GapError):
        tg.set_privacy_verified("t1", "nope", "nobody")
    bare = TelegramWave44Service(FakeTransport())
    assert bare.fetch_privacy("t1")["reason"] == \
        "userbot_route_unbound"
    assert not bare.set_privacy_verified(
        "t1", "phone", "nobody")["ok"]
    # voice chat lifecycle over the media leg
    assert tg.join_voice_chat("t1", -100, title="Arena")["joined"]
    assert tg.set_voice_chat_mute(
        "t1", -100, muted=False)["speaking"]
    assert tg.leave_voice_chat("t1", -100)["left"]
    assert not tg.leave_voice_chat("t1", -100)["ok"]
    assert media == ["voice_chat.join", "voice_chat.mute",
                     "voice_chat.leave"]
    assert bare.join_voice_chat("t1", -100)["reason"] == \
        "media_leg_unbound"
    # livestream start/stop; stream keys refused unread
    out = tg.start_live_stream_bound("t1", -100, title="Finals")
    assert out["started"] and out["announce"]["ok"]
    assert tg.stop_live_stream("t1", -100)["stopped"]
    with pytest.raises(GapError):
        tg.start_live_stream_bound(
            "t1", -100, title="x", stream_key="nope")
    assert bare.start_live_stream_bound(
        "t1", -100, title="x")["reason"] == "mtproto_route_unbound"
    # collectible valuation history + crossing alert + gated bid
    first = tg.record_valuation(
        "t1", {"username": "devon_arena", "price_ton": 100},
        alert_below_ton=50)
    assert first["ok"] and not first["alert"]
    crossed = tg.record_valuation(
        "t1", {"username": "devon_arena", "price_ton": 40},
        alert_below_ton=50)
    assert crossed["alert"] and crossed["history_points"] == 2
    still = tg.record_valuation(
        "t1", {"username": "devon_arena", "price_ton": 30},
        alert_below_ton=50)
    assert not still["alert"]  # once per crossing
    assert tg.bid_collectible_bound(
        "t1", "devon_arena", amount_ton=10)["reason"] == \
        "owner_guard"
    assert tg.bid_collectible_bound(
        "t1", "devon_arena", amount_ton=60, confirm_spend=True,
        ceiling_ton=50)["reason"] == "over_ceiling"
    bid = tg.bid_collectible_bound(
        "t1", "devon_arena", amount_ton=40, confirm_spend=True,
        ceiling_ton=50)
    assert bid["bid_placed"] and bid["moved"] == 40
    assert bare.bid_collectible_bound(
        "t1", "devon_arena", amount_ton=40, confirm_spend=True,
        ceiling_ton=50)["reason"] == "fragment_route_unbound"


def test_discord_clips_remix():
    transport = FakeTransport()
    dc = DiscordWave44Service(
        transport, renderer=lambda argv, out: out)
    out = dc.render_and_send_clip(
        "t1", "123456789", "match.mp4", "clip.mp4", start_s=10,
        duration_s=30, caption="winner",
        remix={"effects": ["zoom"],
               "captions": [{"text": "gg", "at_s": 2}]})
    assert out["ok"] and out["rendered"]
    assert out["native_clip"] is False
    assert transport.methods() == [
        "POST /channels/123456789/messages"]
    bare = DiscordWave44Service(FakeTransport())
    refused = bare.render_and_send_clip(
        "t1", "123456789", "m.mp4", "c.mp4", start_s=0,
        duration_s=10)
    assert refused["reason"] == "renderer_unbound"
    assert not refused["sent"]
    assert dc.record_clip({"id": "9", "clip": {"x": 1}})["ok"]
    assert not dc.record_clip({"id": "9"})["ok"]
