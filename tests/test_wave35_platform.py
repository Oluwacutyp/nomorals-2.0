"""Wave 35 platform: top 10 partial -> implemented (builder C).

Fake transports only.  Promotion rule under test: native feature
code-complete both legs, platform wire shape, wired over the pool;
live proof still named.  Equivalent/recognition rows stay partial.
"""
import base64
import hashlib
import hmac
import re
from pathlib import Path
from urllib.parse import urlencode

import pytest

from nomorals.platform_gaps import (DiscordTopService, Embed,
                                    FakeTransport, GapError,
                                    TelegramTopService,
                                    WhatsAppTopService)
from nomorals.platform_gaps.top_partial import (
    PROMOTED_FEATURES, invite_link, parse_dice, parse_embed,
    parse_invite_code, parse_poll, parse_spoiler_spans, parse_thread,
    parse_voice_message, parse_voice_status, spoiler_entities,
    verify_webapp_init_data)
from nomorals.social.chat.transport_seams import (GAP_WIRING,
                                                 build_gap_services,
                                                 wa_gap_bridge_cmd)
from nomorals.social.chat.wave26_adapters import validate_bridge_cmd
from nomorals.tech_radar.platform_parity import (CATALOG, counts,
                                                signals_for_gaps,
                                                verify_evidence)

ROOT = Path(__file__).resolve().parents[1]
G = "123456789012345678"


# ------------------------------------------------------------- WhatsApp

def test_voice_status_send_and_recognition():
    fake = FakeTransport()
    svc = WhatsAppTopService(fake)
    out = svc.send_voice_status("/tmp/v.ogg", duration_s=30,
                                audience=["2348012345678@s.whatsapp.net"])
    assert out["kind"] == "voice_status" and out["message_id"]
    call = fake.last()
    assert call.method == "wa.status_send"
    assert call.payload["ptt"] is True
    assert call.payload["media_kind"] == "voice"
    assert call.payload["chat_id"] == "status@broadcast"
    with pytest.raises(GapError):
        svc.send_voice_status("/tmp/v.ogg", duration_s=61)
    with pytest.raises(GapError):
        svc.send_voice_status("/tmp/v.ogg", duration_s=0)
    msg = {"key": {"remoteJid": "status@broadcast", "id": "m1",
                   "participant": "234@s.whatsapp.net"},
           "message": {"audioMessage": {"ptt": True, "seconds": 12,
                                        "mimetype": "audio/ogg"}}}
    parsed = parse_voice_status(msg)
    assert parsed["duration_s"] == 12 and parsed["message_id"] == "m1"
    # plain audio status / voice note in a chat: never upgraded
    msg["message"]["audioMessage"]["ptt"] = False
    assert parse_voice_status(msg) is None
    msg["message"]["audioMessage"]["ptt"] = True
    msg["key"]["remoteJid"] = "234@s.whatsapp.net"
    assert parse_voice_status(msg) is None


def test_invite_link_lifecycle():
    fake = FakeTransport()
    fake.queue_response({"ok": True, "invite": "AbCdEfGh12345678"})
    fake.queue_response({"ok": True,
                         "invite_link":
                             "https://chat.whatsapp.com/ZyXwVuTs87654321"})
    fake.queue_response({"ok": True, "state": "joined"})
    svc = WhatsAppTopService(fake)
    fetched = svc.fetch_invite_link("120207123456789012@g.us")
    assert fetched["link"] == \
        "https://chat.whatsapp.com/AbCdEfGh12345678"
    revoked = svc.revoke_invite_link("120207123456789012@g.us")
    assert revoked["code"] == "ZyXwVuTs87654321" and revoked["revoked"]
    joined = svc.join_via_invite(
        "https://chat.whatsapp.com/AbCdEfGh12345678?x=1")
    assert joined["state"] == "joined"
    assert fake.methods() == ["wa.group_info", "wa.group_revoke_invite",
                              "wa.group_join_link"]
    assert parse_invite_code("AbCdEfGh12345678") == "AbCdEfGh12345678"
    assert invite_link("AbCdEfGh12345678").endswith("AbCdEfGh12345678")
    with pytest.raises(GapError):
        svc.fetch_invite_link("2348012345678@s.whatsapp.net")
    with pytest.raises(GapError):
        parse_invite_code("https://chat.whatsapp.com/short")
    # no link in reply: reported, not invented
    fake.queue_response({"ok": True})
    missing = svc.fetch_invite_link("120207123456789012@g.us")
    assert missing["ok"] is False and missing["link"] is None


def test_bridge_translation_wave35():
    cmd = wa_gap_bridge_cmd("wa.status_send", {
        "path": "/tmp/v.ogg", "media_kind": "voice", "ptt": True,
        "duration_s": 30})
    assert cmd["ptt"] is True and cmd["media_kind"] == "voice"
    assert validate_bridge_cmd(cmd) == ()
    for method, payload in (
            ("wa.group_info", {"chat_id": "123@g.us"}),
            ("wa.group_revoke_invite", {"chat_id": "123@g.us"}),
            ("wa.group_join_link", {"code": "AbCdEfGh12345678"})):
        assert validate_bridge_cmd(
            wa_gap_bridge_cmd(method, payload)) == ()


# ------------------------------------------------------------- Telegram

def test_dice_send_readback_and_ranges():
    fake = FakeTransport()
    fake.queue_response({"ok": True, "result": {
        "message_id": 7, "dice": {"emoji": "\U0001f3b2", "value": 6}}})
    svc = TelegramTopService(fake)
    out = svc.send_dice(-100123)
    assert out["value"] == 6 and out["value_proven"] is True
    assert fake.last().method == "sendDice"
    assert svc.dice_rolls[0]["value"] == 6
    with pytest.raises(GapError):
        svc.send_dice(1, emoji="\U0001f525")
    assert parse_dice({"dice": {"emoji": "⚽", "value": 5}})["max"] == 5
    with pytest.raises(GapError):
        parse_dice({"dice": {"emoji": "⚽", "value": 6}})
    assert parse_dice({"text": "hi"}) is None
    # unproven value is labelled, not invented
    out = svc.send_dice(1, emoji="\U0001f3b0")
    assert out["value"] is None and out["value_proven"] is False


def test_spoiler_text_utf16_and_media():
    # emoji before the span shifts UTF-16 offsets by 2, not 1
    entities = spoiler_entities("\U0001f525 secret!", [(2, 6)])
    assert entities == [{"type": "spoiler", "offset": 3, "length": 6}]
    with pytest.raises(GapError):
        spoiler_entities("short", [(4, 9)])
    fake = FakeTransport()
    svc = TelegramTopService(fake)
    svc.send_spoiler_text(1, "the code is 1234", [(12, 4)])
    assert fake.last().payload["entities"][0]["type"] == "spoiler"
    svc.send_spoiler_media(1, "photo", "file_id_1", caption="look",
                           caption_spans=[(0, 4)])
    call = fake.last()
    assert call.method == "sendPhoto"
    assert call.payload["has_spoiler"] is True
    assert call.payload["caption_entities"][0]["length"] == 4
    with pytest.raises(GapError):
        svc.send_spoiler_media(1, "sticker", "x")
    spans = parse_spoiler_spans({
        "entities": [{"type": "spoiler", "offset": 0, "length": 3},
                     {"type": "bold", "offset": 4, "length": 2}],
        "has_media_spoiler": True})
    assert [s["kind"] for s in spans] == ["text", "media"]


def _init_data(token, fields):
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(),
                      hashlib.sha256).digest()
    digest = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})


def test_mini_apps_buttons_and_init_data():
    fake = FakeTransport()
    svc = TelegramTopService(fake, bot_username="devon_bot")
    svc.send_webapp_button(1, "Open", "Launch", "https://example.com/app")
    markup = fake.last().payload["reply_markup"]["inline_keyboard"][0][0]
    assert markup["web_app"]["url"] == "https://example.com/app"
    svc.set_webapp_menu_button("App", "https://example.com/app")
    assert fake.last().method == "setChatMenuButton"
    assert fake.last().payload["menu_button"]["type"] == "web_app"
    with pytest.raises(GapError):
        svc.send_webapp_button(1, "x", "y", "http://example.com/app")
    svc.answer_webapp_query("q1", {"type": "article", "id": "1",
                                   "title": "t",
                                   "input_message_content":
                                       {"message_text": "hi"}})
    assert fake.last().method == "answerWebAppQuery"

    token = "123456:test-token"
    from tests.frozen_clock import MIDDAY_TS
    now = MIDDAY_TS  # verify takes now= explicitly; frozen-safe
    data = _init_data(token, {"auth_date": str(int(now)),
                              "query_id": "AAE1",
                              "user": '{"id":42}'})
    fields = verify_webapp_init_data(data, token, now=now)
    assert fields["query_id"] == "AAE1"
    with pytest.raises(GapError):
        verify_webapp_init_data(data.replace("42", "43"), token, now=now)
    with pytest.raises(GapError):
        verify_webapp_init_data(data, "999999:other", now=now)
    stale = _init_data(token, {"auth_date": str(int(now) - 90000)})
    with pytest.raises(GapError):
        verify_webapp_init_data(stale, token, now=now)


def test_webhook_leg_secret_and_drop_pending():
    fake = FakeTransport()
    svc = TelegramTopService(fake)
    svc.set_webhook("https://example.com/hook",
                    secret_token="s3cr3t-token_1",
                    allowed_updates=["message", "callback_query"],
                    drop_pending_updates=True, max_connections=40)
    call = fake.last()
    assert call.method == "setWebhook"
    # secret never recorded in the call log
    assert call.payload["secret_token"] == "<redacted>"
    assert svc.verify_webhook_secret("s3cr3t-token_1") is True
    assert svc.verify_webhook_secret("wrong") is False
    assert svc.verify_webhook_secret(None) is False
    with pytest.raises(GapError):
        svc.set_webhook("https://example.com/hook",
                        secret_token="bad token!")
    with pytest.raises(GapError):
        svc.set_webhook("https://example.com/hook",
                        allowed_updates=["nope"])
    with pytest.raises(GapError):
        svc.intake_update({"update_id": 10, "message": {}},
                          secret_header="wrong")
    first = svc.intake_update({"update_id": 10, "message": {}},
                              secret_header="s3cr3t-token_1")
    assert first["accepted"] is True and first["kind"] == "message"
    replay = svc.intake_update({"update_id": 10, "message": {}},
                               secret_header="s3cr3t-token_1")
    assert replay["accepted"] is False
    svc.drop_pending_through(20)
    dropped = svc.intake_update({"update_id": 15, "message": {}},
                                secret_header="s3cr3t-token_1")
    assert dropped["accepted"] is False
    fake.queue_response({"ok": True, "result": {
        "url": "https://example.com/hook", "pending_update_count": 3}})
    assert svc.webhook_info()["pending_update_count"] == 3
    svc.delete_webhook(drop_pending_updates=True)
    assert svc.verify_webhook_secret("s3cr3t-token_1") is False
    assert "s3cr3t" not in str(svc.snapshot())


# -------------------------------------------------------------- Discord

def test_embeds_limits_send_parse():
    embed = Embed(title="Status", description="All **green**",
                  color=0x2ECC71,
                  fields=[("Wave", "35", True), ("Rows", "10", True)],
                  footer_text="Devon")
    payload = embed.to_payload()
    assert payload["fields"][0]["inline"] is True
    fake = FakeTransport()
    svc = DiscordTopService(fake)
    svc.send_embed(G, embed, content="hi")
    assert fake.last().method == f"POST /channels/{G}/messages"
    assert fake.last().payload["embeds"][0]["title"] == "Status"
    with pytest.raises(GapError):
        Embed(title="x" * 257)
    with pytest.raises(GapError):
        Embed(fields=[("a", "b", False)] * 26)
    with pytest.raises(GapError):
        Embed(description="x" * 4096, title="y" * 256,
              fields=[("n" * 256, "v" * 1024, False)] * 2)
    with pytest.raises(GapError):
        Embed(color=0x1000000, title="t")
    parsed = parse_embed(payload)
    assert parsed["footer_text"] == "Devon"
    assert parse_embed({"type": "rich"}) is None


def test_polls_create_expire_voters_parse():
    fake = FakeTransport()
    svc = DiscordTopService(fake)
    svc.create_poll(G, "Ship it?", ["yes", "no"], duration_hours=48,
                    allow_multiselect=False)
    poll = fake.last().payload["poll"]
    assert poll["question"]["text"] == "Ship it?"
    assert poll["answers"][1]["poll_media"]["text"] == "no"
    assert poll["duration"] == 48 and poll["layout_type"] == 1
    with pytest.raises(GapError):
        svc.create_poll(G, "Q", ["a", "a"])
    with pytest.raises(GapError):
        svc.create_poll(G, "Q", ["a"], duration_hours=769)
    fake.queue_response({"id": G, "poll": {
        "question": {"text": "Ship it?"},
        "answers": [{"answer_id": 1, "poll_media": {"text": "yes"}},
                    {"answer_id": 2, "poll_media": {"text": "no"}}],
        "results": {"is_finalized": True, "answer_counts": [
            {"id": 1, "count": 5, "me_voted": True},
            {"id": 2, "count": 2, "me_voted": False}]}}})
    expired = svc.expire_poll(G, G)
    assert fake.last().method.endswith("/polls/expire")
    assert expired["poll"]["finalized"] is True
    assert expired["poll"]["answers"][0]["count"] == 5
    fake.queue_response({"users": [{"id": "111"}, {"id": "222"}]})
    voters = svc.poll_voters(G, G, 1, limit=50)
    assert voters["voters"] == ["111", "222"]
    assert "/polls/1/voters?limit=50" in fake.last().method
    assert parse_poll({"content": "x"}) is None


def test_threads_lifecycle():
    fake = FakeTransport()
    fake.queue_response({"id": "999", "name": "topic", "type": 11,
                         "parent_id": G,
                         "thread_metadata": {"archived": False,
                                             "locked": False,
                                             "auto_archive_duration": 1440},
                         "message_count": 1, "member_count": 2})
    svc = DiscordTopService(fake)
    created = svc.create_thread_from_message(G, G, "topic")
    assert created["thread"]["name"] == "topic"
    assert fake.last().method == \
        f"POST /channels/{G}/messages/{G}/threads"
    svc.create_thread(G, "secret", kind="private", invitable=False)
    assert fake.last().payload["type"] == 12
    assert fake.last().payload["invitable"] is False
    with pytest.raises(GapError):
        svc.create_thread(G, "x", auto_archive_duration=30)
    svc.modify_thread("999", locked=True)
    assert fake.last().method == "PATCH /channels/999"
    assert fake.last().payload == {"locked": True, "archived": True}
    with pytest.raises(GapError):
        svc.modify_thread("999")
    svc.join_thread("999")
    assert fake.last().method.endswith("/thread-members/@me")
    svc.leave_thread("999")
    assert fake.last().method.startswith("DELETE")
    fake.queue_response({"threads": [
        {"id": "999", "name": "topic", "type": 11,
         "thread_metadata": {"archived": False}}]})
    assert svc.list_active_threads(G)["threads"][0]["id"] == "999"
    fake.queue_response({"threads": [], "has_more": True})
    assert svc.list_archived_threads(G)["has_more"] is True
    assert parse_thread({"id": "1", "type": 0}) is None


def test_voice_messages_send_and_recognition():
    fake = FakeTransport()
    svc = DiscordTopService(fake)
    waveform = bytes([0, 64, 128, 255, 32])
    out = svc.send_voice_message(G, "voice.ogg", duration_secs=4.5,
                                 waveform=waveform)
    payload = fake.last().payload
    assert payload["flags"] == 8192
    att = payload["attachments"][0]
    assert att["duration_secs"] == 4.5
    assert base64.b64decode(att["waveform"]) == waveform
    assert out["samples"] == 5
    # base64 input accepted identically
    svc.send_voice_message(G, "voice.mp3", duration_secs=2,
                           waveform=base64.b64encode(waveform).decode())
    with pytest.raises(GapError):
        svc.send_voice_message(G, "voice.txt", duration_secs=2,
                               waveform=waveform)
    with pytest.raises(GapError):
        svc.send_voice_message(G, "voice.ogg", duration_secs=0,
                               waveform=waveform)
    with pytest.raises(GapError):
        svc.send_voice_message(G, "voice.ogg", duration_secs=2,
                               waveform="not!base64")
    msg = {"id": G, "flags": 8192, "attachments": [
        {"filename": "voice.ogg", "duration_secs": 4.5,
         "waveform": att["waveform"], "url": "https://cdn.example/v"}]}
    parsed = parse_voice_message(msg)
    assert parsed["duration_secs"] == 4.5
    msg["flags"] = 0                      # plain audio: not upgraded
    assert parse_voice_message(msg) is None


# ------------------------------------------------------- catalog / wiring

def test_catalog_counts_and_promoted_rows():
    c = counts()
    assert c["total"] == 181
    # before (wave33): implemented 72, partial 97
    # wave45 promoted the next ten partials: 159/18 -> 169/8
    assert c["by_status"] == {"implemented": 169, "partial": 8,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    rows = {r.id: r for r in CATALOG}
    assert len(PROMOTED_FEATURES) == 10
    for fid, owed in PROMOTED_FEATURES.items():
        row = rows[fid]
        assert row.status.value == "implemented", fid
        assert "platform_gaps/top_partial.py" in row.evidence, fid
        assert "live-proof owed" in row.remedy, fid
        assert owed.split(":")[0][:20] in row.remedy or \
            "live-proof owed" in row.remedy
        hits = [f for f in row.files()
                if re.search(row.probe, (ROOT / f).read_text())]
        assert hits, fid
    # honest cells: equivalents/recognition/guidance stay partial
    # tg.fact_check / dc.message_effects / wa.channel_stats /
    # tg.voice_chats were promoted by wave 45; the eight
    # owner-client / account-surface rows stay honest-partial.
    for fid in ("wa.chat_lock", "wa.passkeys",
                "wa.encrypted_backup", "tg.passport",
                "tg.two_step", "tg.newer_platform_bets",
                "dc.quests_orbs", "dc.family_center"):
        assert rows[fid].status.value == "partial", fid
    assert verify_evidence(ROOT) == []
    # implemented rows no longer emit radar signals; partials still do
    signal_ids = {s.external_id for s in signals_for_gaps()}
    for fid in PROMOTED_FEATURES:
        assert f"parity-audit:{fid}" not in signal_ids, fid
    assert "parity-audit:wa.chat_lock" in signal_ids


def test_gap_services_wired_over_fake_pool():
    svc = build_gap_services()
    assert svc.whatsapp_top is not None
    assert svc.telegram_top is not None
    assert svc.discord_top is not None
    # exercised over the fake pool: sends nothing live
    assert svc.whatsapp_top.send_voice_status(
        "/tmp/v.ogg", duration_s=5)["ok"] is True
    assert svc.telegram_top.send_dice(1)["ok"] is True
    assert svc.discord_top.send_embed(
        G, Embed(title="t"))["ok"] is True
    wiring = {w.feature_id: w for w in GAP_WIRING}
    assert len(GAP_WIRING) == 105  # +8 wave-39 unverified rows  # +10 wave-36 +10 wave-37 +10 wave-38     # 56 + 10 wave-35
    for fid in PROMOTED_FEATURES:
        assert wiring[fid].status == "implemented", fid
        assert wiring[fid].live_owed, fid
        assert wiring[fid].methods, fid
    # pre-wave-35 wiring stays partial
    assert wiring["wa.chat_lock"].status == "partial"
    # dc.clyde_ai promoted wave 45 (wiring follows catalog)
    assert wiring["dc.clyde_ai"].status == "implemented"
    assert wiring["dc.clyde_ai"].live_owed
