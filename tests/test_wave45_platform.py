"""Wave 45 platform: 10 of the last 18 partial -> implemented
(5 WhatsApp, 3 Telegram, 2 Discord), fake transports + injected
legs only, live proof still owed per row.  The 8 owner-client /
account-surface rows stay partial by name.

Note for the integrator: count pins in earlier wave suites still
carry 159/18; flip them to 169/8 (Discord 40, Telegram 66,
WhatsApp 63).  GAP_WIRING already follows via _W45_IMPLEMENTED.
"""
from pathlib import Path

import pytest

from nomorals.platform_gaps import FakeTransport, GapError
from nomorals.platform_gaps.wave45_partial import (
    WAVE45_FEATURES,
    WAVE45_STILL_PARTIAL,
    DiscordWave45Service,
    TelegramWave45Service,
    WhatsAppWave45Service,
    parse_channel_insights,
    parse_monoforum_update,
)
from nomorals.platform_gaps.whatsapp_more import Annotation, ChannelTier
from nomorals.social.chat.transport_seams import GAP_WIRING
from nomorals.tech_radar.platform_parity import catalog, counts, verify_evidence

CHAT = "123@s.whatsapp.net"
CHANNEL = "120207123456789012@newsletter"
SNOW = "123456789012345678"


def test_counts_promoted_and_still_partial():
    c = counts()
    assert c["by_status"] == {"implemented": 169, "partial": 8,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    assert c["by_platform"]["discord"]["implemented"] == 40
    assert c["by_platform"]["telegram"]["implemented"] == 66
    assert c["by_platform"]["whatsapp"]["implemented"] == 63
    rows = {f.id: f for f in catalog()}
    assert len(WAVE45_FEATURES) == 10
    for fid in WAVE45_FEATURES:
        assert rows[fid].status.value == "implemented", fid
        assert "live-proof owed" in rows[fid].remedy, fid
        assert "wave45_partial" in rows[fid].evidence, fid
    # owner-client / account-surface rows stay partial, by name
    assert set(WAVE45_STILL_PARTIAL) == {
        f.id for f in catalog() if f.status.value == "partial"}
    for fid in WAVE45_STILL_PARTIAL:
        assert rows[fid].status.value == "partial", fid
    assert verify_evidence(Path(__file__).parent.parent) == []
    # wiring agrees with the catalog, no drift either way
    wiring = {w.feature_id: w.status for w in GAP_WIRING}
    for fid in WAVE45_FEATURES:
        assert wiring[fid] == "implemented", fid
    for fid in WAVE45_STILL_PARTIAL:
        if fid in wiring:
            assert wiring[fid] == "partial", fid


def _wa(**kw):
    transport = FakeTransport()
    return WhatsAppWave45Service(transport, **kw), transport


def test_whatsapp_annotations_and_avatar_render_legs():
    renders = []

    def renderer(argv, out):
        renders.append((argv, out))
        return out

    wa, transport = _wa(renderer=renderer)
    out = wa.render_and_send_annotated(
        "t1", CHAT, "in.jpg",
        [Annotation("text", "Arena", x=0.5, y=0.2),
         {"kind": "emoji", "content": "🔥"}],
        "out.jpg", caption="hi")
    assert out["ok"] and out["rendered"] and out["annotations"] == 2
    assert out["native_annotation"] is False
    assert "wa.send_media_annotated" in transport.methods()
    assert renders[0][0][0] == "ffmpeg"
    bare, bare_transport = _wa()
    refused = bare.render_and_send_annotated(
        "t1", CHAT, "in.jpg", [Annotation("text", "x")], "out.jpg")
    assert not refused["ok"]
    assert refused["reason"] == "renderer_unbound"
    assert not refused["sent"]
    assert bare_transport.methods() == []
    # avatar: render persona stickers -> register -> send -> intake
    out = wa.render_persona_stickers(
        "t1", "Devon", base_path="base.png",
        emotions=["happy", "wave"], description="persona")
    assert out["ok"] and out["registered"]
    assert out["native_avatar"] is False
    assert set(out["persona"]["stickers"]) == {"happy", "wave"}
    sent = wa.send_avatar_sticker(CHAT, "Devon", emotion="happy")
    assert sent["ok"] and sent["native_avatar"] is False
    msg = {"id": "m1", "avatar_sticker": {"id": "a1"}}
    assert wa.record_avatar_message("t1", msg)["duplicate"] is False
    assert wa.record_avatar_message("t1", msg)["duplicate"] is True
    assert wa.record_avatar_message("t1", {"id": "m2"}) is None
    assert not bare.render_persona_stickers(
        "t1", "Devon", base_path="b.png",
        emotions=["happy"])["ok"]


def test_whatsapp_channel_stats_trend_and_insights():
    transport = FakeTransport()
    wa = WhatsAppWave45Service(
        transport,
        insights_leg=lambda jid: {"reach": 900,
                                  "impressions": 1400,
                                  "demographics": "nope"})
    transport.queue_response({"ok": True, "name": "Arena",
                              "subscribers": 100})
    transport.queue_response({"ok": True, "posts": [
        {"id": "p1", "views": 50, "reactions": 3}]})
    first = wa.channel_stats_report("t1", CHANNEL, now=1000)
    assert first["ok"] and first["followers"] == 100
    assert first["trend"] is None
    assert first["native_insights"] is True
    assert first["insights"] == {"reach": 900, "impressions": 1400}
    assert "demographics" in first["insights_absent"]
    transport.queue_response({"ok": True, "name": "Arena",
                              "subscribers": 125})
    transport.queue_response({"ok": True, "posts": [
        {"id": "p1", "views": 80, "reactions": 5}]})
    second = wa.channel_stats_report("t1", CHANNEL, now=2000)
    assert second["trend"]["followers_delta"] == 25
    assert second["trend"]["post_views_delta"] == 30
    assert len(wa.channel_stats_history("t1", CHANNEL)) == 2
    assert wa.channel_stats_history("other", CHANNEL) == []
    # unbound insights leg: counts honest, insights absent by name
    bare_transport = FakeTransport()
    bare = WhatsAppWave45Service(bare_transport)
    bare_transport.queue_response({"ok": True, "subscribers": 7})
    bare_transport.queue_response({"ok": True, "posts": []})
    out = bare.channel_stats_report("t1", CHANNEL, now=1000)
    assert out["ok"] and out["native_insights"] is False
    assert out["insights_reason"] == "insights_leg_unbound"
    assert "reach" in out["insights_absent"]
    assert parse_channel_insights(None)["insights"] == {}


def test_whatsapp_monetization_verified_evidence():
    verdicts = []

    def verifier(payload):
        verdicts.append(payload)
        return {"ok": True, "amount_minor": 50000,
                "currency": "NGN", "member_id": payload["member_id"]}

    wa, _ = _wa(payment_verifier=verifier)
    wa.create_tier(ChannelTier(CHANNEL, "Gold", 50000,
                               currency="NGN", period_days=30,
                               perks=("early",)))
    out = wa.intake_payment_evidence(
        "t1", CHAT, CHANNEL, "Gold",
        evidence={"ref": "rcpt-1"}, now=1000)
    assert out["ok"] and out["granted"]
    assert out["native_subscription"] is False
    assert verdicts[0]["expected_amount_minor"] == 50000
    assert wa.entitlement(CHAT, CHANNEL, now=2000)["entitled"]
    # replayed receipt never extends twice
    replay = wa.intake_payment_evidence(
        "t1", CHAT, CHANNEL, "Gold",
        evidence={"ref": "rcpt-1"}, now=3000)
    assert not replay["ok"] and replay["duplicate"]
    # wrong amount / unbound verifier grant nothing
    bad, _ = _wa(payment_verifier=lambda p: {
        "ok": True, "amount_minor": 1, "currency": "NGN"})
    bad.create_tier(ChannelTier(CHANNEL, "Gold", 50000,
                                currency="NGN"))
    rejected = bad.intake_payment_evidence(
        "t1", CHAT, CHANNEL, "Gold", evidence={"ref": "rcpt-2"})
    assert not rejected["ok"]
    assert rejected["reason"] == "evidence_rejected"
    assert not bad.entitlement(CHAT, CHANNEL)["entitled"]
    bare, _ = _wa()
    bare.create_tier(ChannelTier(CHANNEL, "Gold", 50000,
                                 currency="NGN"))
    assert bare.intake_payment_evidence(
        "t1", CHAT, CHANNEL, "Gold",
        evidence={"ref": "rcpt-3"})["reason"] == \
        "payment_verifier_unbound"
    with pytest.raises(GapError):
        wa.intake_payment_evidence(
            "t1", CHAT, CHANNEL, "Gold",
            evidence={"ref": "r", "card_token": "x"})
    assert wa.revoke_subscription(CHAT, CHANNEL)
    assert not wa.entitlement(CHAT, CHANNEL, now=2000)["entitled"]


class _UsernameLeg:
    def __init__(self):
        self.taken = {"taken.name"}
        self.current_name = ""

    def check(self, username):
        return {"available": username not in self.taken}

    def claim(self, username):
        if username in self.taken:
            return {"ok": False, "error": "taken"}
        self.current_name = username
        return {"ok": True, "lid": "999@lid"}

    def current(self):
        return {"username": self.current_name, "lid": "999@lid"}


def test_whatsapp_usernames_claim_leg():
    wa, _ = _wa(username_leg=_UsernameLeg())
    assert wa.check_username("t1", "devon.arena")["available"]
    assert not wa.check_username("t1", "taken.name")["available"]
    assert not wa.check_username("t1", "1bad")["ok"]
    # owner confirmation is a hard gate
    assert wa.claim_username_bound(
        "t1", "devon.arena")["reason"] == \
        "owner_confirmation_owed"
    out = wa.claim_username_bound("t1", "devon.arena",
                                  owner_confirmed=True)
    assert out["ok"] and out["claimed"] and out["verified"]
    assert out["lid"] == "999@lid" and out["phone_stored"] is False
    resolved = wa.resolve_username("t1", "@devon.arena")
    assert resolved["lid"] == "999@lid"
    assert resolved["phone"] is None
    assert wa.resolve_username("t1", "nobody")["lid"] is None
    # unbound leg: availability unknown, claim refuses (wave-39 law)
    bare, _ = _wa()
    checked = bare.check_username("t1", "devon.arena")
    assert checked["available"] is None
    assert not bare.claim_username_bound(
        "t1", "devon.arena", owner_confirmed=True)["ok"]


class _LiveStoryLeg:
    def start(self, chat_id, title):
        return {"ok": True, "story_id": "story-1", "viewers": 3}

    def stop(self, story_id):
        return {"ok": True, "viewers": 42}


def test_telegram_live_stories_and_monoforum():
    transport = FakeTransport()
    tg = TelegramWave45Service(transport,
                               live_story_leg=_LiveStoryLeg())
    out = tg.start_live_story_bound("t1", -1001, title="Arena live")
    assert out["ok"] and out["started"]
    assert out["native_live_story"] is True
    assert out["shape_unverified"] is True
    assert "sendMessage" in transport.methods()
    intake = tg.record_live_story("t1", {
        "story": {"id": "story-1", "chat_id": -1001,
                  "live_story": {"viewers": 10}}})
    assert intake["duplicate"] and intake["viewers"] == 10
    assert tg.record_live_story(
        "t1", {"story": {"id": "s2"}}) is None
    stopped = tg.stop_live_story("t1", "story-1")
    assert stopped["ok"] and stopped["viewers"] == 42
    assert not tg.stop_live_story("t1", "story-1")["ok"]
    bare = TelegramWave45Service(FakeTransport())
    refused = bare.start_live_story_bound("t1", -1001, title="x")
    assert not refused["ok"] and not refused["started"]
    # monoforum intake -> dedupe -> triage -> routed reply -> report
    update = {"message": {
        "message_id": 77, "text": "need help",
        "chat": {"id": -1002, "title": "DMs", "monoforum": True},
        "from": {"id": 555}}}
    assert parse_monoforum_update(update)["message_id"] == "77"
    assert parse_monoforum_update({"message": {
        "message_id": 1, "text": "post",
        "chat": {"id": -1003, "type": "channel"}}}) is None
    queued = tg.ingest_direct_message("t1", update, now=1000)
    assert queued["ok"] and queued["queued"]
    again = tg.ingest_direct_message("t1", update, now=1001)
    assert again["duplicate"] and not again["queued"]
    assert not tg.ingest_direct_message(
        "t1", {"message": {"text": "x", "chat": {"id": 1}}})["ok"]
    tg.triage_direct_message(queued["id"], assignee="mod")
    reply = tg.reply_direct_message(queued["id"], text="on it")
    assert reply["state"] == "replied"
    assert reply["routed_to"] == "-1002"
    assert transport.last().payload["reply_to_message_id"] == 77
    report = tg.direct_message_report("t1", now=2000)
    assert report["counts"] == {"replied": 1}
    assert report["unanswered"] == 0


def test_telegram_fact_check_reviewed_devon_label():
    transport = FakeTransport()
    tg = TelegramWave45Service(transport)
    sighting = tg.record_fact_check("t1", {
        "chat_id": -1001, "message_id": 9,
        "fact_check": {"text": "Disputed", "country_code": "NG"}})
    assert sighting["text"] == "Disputed"
    assert sighting["applied_by_devon"] is False
    assert tg.record_fact_check("t1", {"text": "plain"}) is None
    label = tg.propose_devon_label(
        "t1", -1001, 9, text="Claim is false",
        source="https://example.org/check", proposer="mod-a")
    assert label["state"] == "proposed"
    assert label["native_fact_check"] is False
    assert label["auto_applied"] is False
    # self-approval refused; second reviewer sends, labelled
    assert tg.approve_and_send_label(
        label["id"], approver="mod-a")["reason"] == \
        "self_approval_refused"
    sent = tg.approve_and_send_label(label["id"], approver="mod-b")
    assert sent["ok"] and sent["sent"]
    assert "not a Telegram label" in transport.last().payload["text"]
    assert transport.last().payload["reply_to_message_id"] == 9
    assert not tg.approve_and_send_label(
        label["id"], approver="mod-b")["ok"]
    other = tg.propose_devon_label(
        "t1", -1001, 10, text="x", source="s", proposer="mod-a")
    assert tg.reject_label(other["id"], approver="mod-b")["ok"]
    # native apply still refuses, always
    with pytest.raises(GapError):
        tg.apply_native_fact_check(-1001, 9, "Disputed")


def test_discord_effects_and_clyde():
    transport = FakeTransport()
    dc = DiscordWave45Service(
        transport,
        effect_leg=lambda ch, msg, eff: {"ok": True,
                                          "effect_id": eff},
        llm=lambda text: f"answer: {text}")
    out = dc.send_message_effect("t1", SNOW, SNOW,
                                 effect_id="confetti")
    assert out["ok"] and out["native_message_effect"] is True
    assert out["shape_unverified"] is True
    # leg that does not echo the effect is a failure
    lying = DiscordWave45Service(
        FakeTransport(),
        effect_leg=lambda ch, msg, eff: {"ok": True,
                                          "effect_id": "other"})
    assert not lying.send_message_effect(
        "t1", SNOW, SNOW, effect_id="confetti")["ok"]
    # unbound: labelled reaction fallback, or named refusal
    bare = DiscordWave45Service(FakeTransport())
    fallback = bare.send_message_effect(
        "t1", SNOW, SNOW, effect_id="confetti", emoji_fallback="🎉")
    assert fallback["ok"] and fallback["fallback"]
    assert fallback["native_message_effect"] is False
    assert bare.send_message_effect(
        "t1", SNOW, SNOW, effect_id="confetti")["reason"] == \
        "effect_leg_unbound"
    msg = {"id": SNOW, "channel_id": SNOW,
           "message_effect": {"id": "confetti"}}
    assert dc.record_message_effect("t1", msg)["duplicate"] is False
    assert dc.record_message_effect("t1", msg)["duplicate"] is True
    assert dc.record_message_effect("t1", {"id": SNOW}) is None
    # Clyde: intake recognition + Devon-labelled answer, deduped
    clyde = dc.record_clyde_message("t1", {
        "id": SNOW, "channel_id": SNOW,
        "author": {"username": "clyde", "id": "1"}})
    assert clyde["native_clyde"] is True
    answer = dc.answer_ai_mention(
        "t1", SNOW, text="what is Devon?", message_id=SNOW)
    assert answer["ok"] and answer["sent"]
    assert answer["native_clyde"] is False
    assert answer["surface"] == "devon"
    assert answer["impersonation"] is False
    assert transport.last().payload["content"].startswith("Devon:")
    again = dc.answer_ai_mention(
        "t1", SNOW, text="what is Devon?", message_id=SNOW)
    assert again["duplicate"]
    assert bare.answer_ai_mention(
        "t1", SNOW, text="hi")["reason"] == "llm_unbound"
