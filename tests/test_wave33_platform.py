"""Wave 33 platform gaps: the last 11 rows, fake transports only.

Every row lands on ``partial``: recognition, a labelled Devon
equivalent, guidance/attestation, or a real REST/link shape —
never native.  Guards refuse enrollment/avatar creation/live-story
start/Passport decrypt/voice join/native effect/quest claims/teen
access/Clyde impersonation by name, and RADAR_WATCH names the
radar watch + live proof owed per row.
"""
import re
from pathlib import Path

import pytest

from nomorals.platform_gaps import (
    RADAR_WATCH,
    REMAINING_FEATURES,
    DiscordRemainingGapService,
    GapError,
    TelegramRemainingGapService,
    WhatsAppRemainingGapService,
    parse_avatar_message,
    parse_clyde_message,
    parse_live_story,
    parse_message_effect,
    parse_monoforum_chat,
    parse_passport_data,
    parse_quest_payload,
    parse_voice_chat_event,
    parse_voice_stage_channel,
)
from nomorals.platform_gaps.common import FakeTransport
from nomorals.social.chat.transport_seams import (
    GAP_WIRING,
    RouteUnsupported,
    build_gap_services,
    build_transport_pool,
    wa_gap_bridge_cmd,
)
from nomorals.tech_radar.platform_parity import CATALOG, counts, signals_for_gaps, verify_evidence

ROOT = Path(__file__).resolve().parent.parent
G = "123456789012345678"          # snowflake-shaped ids
C = "987654321098765432"
NOW = [1_800_000_000.0]


def clock():
    return NOW[0]


def wa():
    return WhatsAppRemainingGapService(FakeTransport(), clock=clock)


def tg(**kw):
    return TelegramRemainingGapService(FakeTransport(), clock=clock,
                                       **kw)


def dc():
    return DiscordRemainingGapService(FakeTransport(), clock=clock)


# ------------------------------------------------------------- WhatsApp

def test_passkey_guidance_and_send_labelled():
    svc = wa()
    guide = svc.passkey_guidance("main number")
    assert guide["native_passkey_enrolled"] is False
    assert guide["verified"] is False
    assert "passkey_created" in guide["checks"]
    assert guide["radar"]["proof_owed"]
    out = svc.send_passkey_guidance("234@s.whatsapp.net", "main")
    assert out["message_id"] and out["verified"] is False
    assert svc.transport.methods() == ["wa.send_text"]
    assert "not WhatsApp native" in \
        svc.transport.last().payload["text"]


def test_passkey_attestation_score_and_never_verified():
    svc = wa()
    rec = svc.record_passkey_attestation(
        "main", attested_by="owner", checks={
            "passkey_created": True, "recovery_email_set": True,
            "two_step_pin_set": True})
    assert rec["status"] == "attested_unverified"
    assert rec["verified"] is False
    assert rec["native_passkey_enrolled"] is False
    assert rec["missing"] == ["linked_devices_reviewed",
                              "backup_codes_stored"]
    assert rec["score"] == 0.6 and rec["complete"] is False
    with pytest.raises(GapError):
        svc.record_passkey_attestation(
            "main", attested_by="owner", checks={"bogus": True})
    with pytest.raises(GapError):
        svc.enroll_passkey("main")


def test_avatar_persona_sticker_send_and_recognition():
    svc = wa()
    card = svc.register_persona(
        "Devon", traits=["warm"],
        stickers={"happy": "/tmp/happy.webp"})
    assert card["native_avatar"] is False
    assert card["native_ai_character"] is False
    out = svc.send_avatar_sticker("1@s.whatsapp.net", "Devon",
                                  emotion="happy")
    assert out["native_avatar"] is False and out["message_id"]
    assert svc.transport.methods() == ["wa.send_media"]
    assert svc.transport.last().payload["media_kind"] == "sticker"
    with pytest.raises(GapError):
        svc.send_avatar_sticker("1@s.whatsapp.net", "Devon",
                                emotion="sad")
    with pytest.raises(GapError):
        svc.create_native_avatar("Devon")
    seen = svc.record_avatar_message(
        {"id": "m1", "avatar_sticker": {"id": "a1"}})
    assert seen["kind"] == "avatar_sticker"
    assert seen["shape_unverified"] is True
    assert parse_avatar_message({"meta_ai": {"x": 1}})["kind"] == \
        "meta_ai_character"
    assert parse_avatar_message({"text": "hi"}) is None
    assert svc.record_avatar_message({"text": "hi"}) is None


# ------------------------------------------------------------- Telegram

def test_live_story_recognition_never_upgrades_plain_story():
    svc = tg()
    assert parse_live_story({"story": {"id": 1}}) is None
    seen = svc.record_live_story(
        {"story": {"id": 2, "chat_id": -100,
                   "live_story": {"viewers": 12}}})
    assert seen["native_live_story"] is True
    assert seen["viewers"] == 12 and seen["shape_unverified"] is True
    assert svc.record_live_story({"story": {"id": 3}}) is None
    with pytest.raises(GapError):
        svc.start_native_live_story(-100)


def test_devon_live_session_announce_and_end():
    svc = tg()
    session = svc.announce_live_session(-100, title="Studio",
                                        join_hint="audio room 1")
    assert session["native_live_story"] is False
    assert "not a Telegram live story" in \
        svc.transport.last().payload["text"]
    ended = svc.end_live_session(session["session_id"])
    assert ended["ended_at"] == NOW[0]
    with pytest.raises(GapError):
        svc.end_live_session(session["session_id"])


def test_monoforum_recognition_and_triage_queue():
    assert parse_monoforum_chat({"id": -1, "type": "channel"}) is None
    chat = parse_monoforum_chat(
        {"id": -1001, "type": "channel", "monoforum": True,
         "title": "DMs"})
    assert chat["native_direct_messages_channel"] is True
    svc = tg()
    rec = svc.record_direct_message(channel_id=-1001, sender="ada",
                                    text="price?")
    assert rec["state"] == "new" and rec["shape_unverified"] is True
    svc.triage_direct_message(rec["id"], assignee="owner")
    out = svc.reply_direct_message(rec["id"], text="see pinned")
    assert out["state"] == "replied" and out["reply_message_id"]
    assert svc.transport.methods() == ["sendMessage"]
    assert svc.direct_message_counts() == {"replied": 1}
    with pytest.raises(GapError):
        svc.triage_direct_message(rec["id"], state="closed")


def test_passport_owner_gated_scope_link_and_fingerprint_intake():
    locked = tg()
    with pytest.raises(GapError):
        locked.build_passport_request(
            bot_id=42, scopes=["email"], public_key="KEY",
            nonce="n1")
    svc = tg(passport_enabled=True)
    req = svc.build_passport_request(
        bot_id=42, scopes=["email",
                           {"type": "passport", "selfie": True}],
        public_key="PUBLIC-KEY", nonce="n1")
    assert req["url"].startswith("tg://passport?")
    assert req["scopes"] == ["email", "passport"]
    assert "PUBLIC-KEY" not in req["public_key_fingerprint"]
    with pytest.raises(GapError):
        svc.build_passport_request(bot_id=42, scopes=["bogus"],
                                   public_key="K", nonce="n")
    with pytest.raises(GapError):
        svc.build_passport_request(
            bot_id=42, scopes=["email", "email"], public_key="K",
            nonce="n")
    msg = {"from": {"id": 7}, "passport_data": {
        "data": [{"type": "email", "email": "a@b.c"}],
        "credentials": {"data": "ENCRYPTED", "hash": "h",
                        "secret": "s"}}}
    rec = svc.record_passport_data(msg)
    assert rec["element_types"] == ["email"]
    assert rec["decrypted"] is False
    assert rec["plaintext_stored"] is False
    assert "ENCRYPTED" not in str(svc.snapshot())
    assert parse_passport_data({"text": "hi"}) is None
    with pytest.raises(GapError):
        locked.record_passport_data(msg)
    with pytest.raises(GapError):
        svc.decrypt_passport_data(msg)


def test_voice_chat_events_plan_and_join_guard():
    svc = tg()
    assert parse_voice_chat_event({"text": "hi"}) is None
    started = svc.record_voice_chat_event(
        {"chat": {"id": -100}, "video_chat_started": {}})
    assert started["kind"] == "started"
    assert started["session_state"] == "live"
    assert started["devon_joined"] is False
    ended = svc.record_voice_chat_event(
        {"chat": {"id": -100}, "video_chat_ended": {"duration": 60}})
    assert ended["session_state"] == "ended"
    plan = svc.group_call_plan(-100, title="standup")
    assert plan["plan_only"] is True
    assert "phone.joinGroupCall" in plan["constructors"]
    with pytest.raises(GapError):
        svc.join_voice_chat(-100)
    bound = svc.bind_audio_room(-100, room_id="room-1")
    assert bound["native_voice_chat"] is False


# -------------------------------------------------------------- Discord

def test_voice_stage_channel_recognition():
    assert parse_voice_stage_channel({"id": C, "type": 0}) is None
    voice = parse_voice_stage_channel(
        {"id": C, "guild_id": G, "type": 2, "name": "general"})
    assert voice["kind"] == "voice"
    stage = parse_voice_stage_channel({"id": C, "type": 13})
    assert stage["kind"] == "stage"


def test_stage_instance_and_voice_state_rest_shapes():
    svc = dc()
    out = svc.create_stage_instance(C, topic="Town hall",
                                    privacy_level=2)
    assert out["native_voice_stage"] is True
    assert svc.transport.last().method == "POST /stage-instances"
    assert svc.transport.last().payload["topic"] == "Town hall"
    with pytest.raises(GapError):
        svc.create_stage_instance(C, topic="x", privacy_level=9)
    svc.modify_stage_instance(C, topic="New topic")
    assert svc.transport.last().method == \
        f"PATCH /stage-instances/{C}"
    svc.delete_stage_instance(C)
    assert svc.transport.last().method == \
        f"DELETE /stage-instances/{C}"
    req = svc.request_to_speak(G, C)
    assert req["requesting_to_speak"] is True
    assert svc.transport.last().method == \
        f"PATCH /guilds/{G}/voice-states/@me"
    assert svc.transport.last().payload[
        "request_to_speak_timestamp"]
    withdrawn = svc.request_to_speak(G, C, withdraw=True)
    assert withdrawn["requesting_to_speak"] is False
    assert svc.transport.last().payload[
        "request_to_speak_timestamp"] is None
    svc.set_voice_suppress(G, C, suppress=True, channel_id=C)
    assert svc.transport.last().payload["suppress"] is True


def test_voice_join_payload_plan_and_join_guard():
    svc = dc()
    payload = svc.voice_join_payload(G, C, self_mute=True)
    assert payload["op"] == 4 and payload["plan_only"] is True
    assert payload["joined"] is False
    assert payload["d"]["self_mute"] is True
    with pytest.raises(GapError):
        svc.join_voice_channel(G, C)
    assert svc.transport.methods() == []   # nothing faked/sent


def test_message_effect_recognition_and_equivalent():
    svc = dc()
    assert parse_message_effect({"id": "1", "content": "hi"}) is None
    seen = svc.record_message_effect(
        {"id": "2", "channel_id": C,
         "message_effect": {"name": "confetti"}})
    assert seen["native_message_effect"] is True
    assert seen["shape_unverified"] is True
    with pytest.raises(GapError):
        svc.send_native_message_effect(C, "2")
    out = svc.send_effect_equivalent(C, C, emoji="🎉")
    assert out["native_message_effect"] is False
    assert svc.transport.last().method.startswith(
        f"PUT /channels/{C}/messages/{C}/reactions/")


def test_quests_orbs_ledger_and_claim_guard():
    svc = dc()
    assert parse_quest_payload({"text": "hi"}) is None
    rec = svc.record_quest_payload(
        {"quest": {"id": "q1", "name": "Play", "completed": True},
         "orbs": 50}, reported_by="owner")
    assert rec["claimed_by_devon"] is False
    assert rec["source"] == "owner_reported"
    first = svc.record_orbs_balance(C, balance=50,
                                    reported_by="owner")
    assert first["delta"] is None and first["moved_by_devon"] is False
    second = svc.record_orbs_balance(C, balance=80,
                                     reported_by="owner")
    assert second["delta"] == 30
    with pytest.raises(GapError):
        svc.record_orbs_balance(C, balance=1.5, reported_by="owner")
    with pytest.raises(GapError):
        svc.record_orbs_balance(C, balance=-1, reported_by="owner")
    with pytest.raises(GapError):
        svc.claim_quest_reward("q1")


def test_family_center_guidance_attestation_and_teen_guard():
    svc = dc()
    guide = svc.family_center_guidance("guardian")
    assert guide["native_family_center"] is False
    assert guide["verified"] is False
    rec = svc.record_family_center_attestation(
        "guardian", attested_by="owner", checks={
            "guardian_linked": True,
            "activity_summary_reviewed": True,
            "privacy_settings_reviewed": True,
            "dm_safety_settings_reviewed": True,
            "report_block_known": True})
    assert rec["complete"] is True and rec["score"] == 1.0
    assert rec["teen_content_stored"] is False
    with pytest.raises(GapError):
        svc.record_family_center_attestation(
            "g", attested_by="owner", checks={"teen_messages": True})
    with pytest.raises(GapError):
        svc.read_teen_account(C)


def test_clyde_recognition_routing_and_impersonation_guard():
    svc = dc()
    assert parse_clyde_message(
        {"author": {"username": "ada"}}) is None
    seen = svc.record_clyde_message(
        {"id": "1", "channel_id": C,
         "author": {"id": "9", "username": "Clyde"}})
    assert seen["native_clyde"] is True
    routed = svc.route_ai_mention(text="@Clyde hello")
    assert routed["surface"] == "devon"
    assert routed["native_clyde"] is False
    assert routed["impersonation"] is False
    with pytest.raises(GapError):
        svc.send_as_clyde(C, text="hi")
    out = svc.send_devon_reply(C, text="Devon here")
    assert out["surface"] == "devon" and out["message_id"]
    assert svc.transport.last().method == \
        f"POST /channels/{C}/messages"


# --------------------------------------------------------------- wiring

def test_radar_watch_names_all_eleven():
    assert set(RADAR_WATCH) == set(REMAINING_FEATURES)
    assert len(REMAINING_FEATURES) == 11
    for fid, entry in RADAR_WATCH.items():
        assert entry["watch"], fid
        assert entry["proof_owed"], fid


def test_wa_send_media_bridge_translation():
    cmd = wa_gap_bridge_cmd("wa.send_media", {
        "chat_id": "1@s.whatsapp.net", "path": "a.webp",
        "media_kind": "sticker"})
    assert cmd == {"cmd": "send_media", "chat": "1@s.whatsapp.net",
                   "path": "a.webp", "caption": "",
                   "media_kind": "sticker"}
    with pytest.raises(RouteUnsupported):
        wa_gap_bridge_cmd("wa.passkey_enroll", {})


def test_gap_services_over_fake_pool():
    services = build_gap_services()
    assert services.whatsapp_remaining is not None
    assert services.telegram_remaining is not None
    assert services.discord_remaining is not None
    # Passport stays owner-gated off in the wired department
    assert services.telegram_remaining.passport_enabled is False
    out = services.whatsapp_remaining.send_passkey_guidance(
        "1@s.whatsapp.net", "main")
    assert out["message_id"]
    stage = services.discord_remaining.create_stage_instance(
        C, topic="Hall")
    assert stage["ok"] is True


def test_persona_sticker_over_injected_bridge():
    seen = []

    def bridge(cmd):
        seen.append(cmd)
        return {"ok": True, "id": "bridge-1"}

    pool = build_transport_pool(
        env={"NM_TRANSPORT_ROUTES":
             "wa-whatsmeow,tg-bot,discord-bot"},
        injections={"wa-whatsmeow": bridge})
    services = build_gap_services(pool)
    services.whatsapp_remaining.register_persona(
        "Devon", stickers={"happy": "/tmp/h.webp"})
    out = services.whatsapp_remaining.send_avatar_sticker(
        "1@s.whatsapp.net", "Devon", emotion="happy")
    assert out["message_id"] == "bridge-1"
    assert seen[-1]["cmd"] == "send_media"
    assert seen[-1]["media_kind"] == "sticker"


def test_catalog_counts_after_wave33():
    c = counts()
    assert c["total"] == 181
    # before: partial 86, gap 11 -> last 11 lifted to partial;
    # wave35 promoted top 10 partial -> implemented (82/87);
    # waves 42/43/45 promotions landed at 169/8 (wave-45
    # platform doc; wave40-45 pins already carry it)
    assert c["by_status"] == {"implemented": 169, "partial": 8,
                              "gap": 0, "platform-limited": 4,
                              "unverified": 0}
    for platform in ("whatsapp", "telegram", "discord"):
        assert c["by_platform"][platform]["gap"] == 0


def test_upgraded_rows_partial_with_matching_probes():
    rows = {r.id: r for r in CATALOG}
    for fid in REMAINING_FEATURES:
        row = rows[fid]
        if row.status.value == "implemented":
            # Promoted by a later wave (dc.voice_stage, w42):
            # live proof still owed, probe still matches.
            assert "live-proof owed" in row.remedy, fid
        else:
            assert row.status.value == "partial", fid
            assert "platform_gaps/remaining.py" in row.evidence, fid
            assert "wave33 wired code-side" in row.remedy, fid
            assert "live-proof owed" in row.remedy, fid
            assert "radar:" in row.remedy, fid
        hits = [f for f in row.files()
                if re.search(row.probe, (ROOT / f).read_text())]
        assert hits, f"{fid}: probe {row.probe!r} matches no file"
    assert {r.id for r in CATALOG if r.status.value == "gap"} == set()
    assert verify_evidence(ROOT) == []


def test_partial_rows_still_emit_radar_signals():
    signal_ids = {s.external_id for s in signals_for_gaps()}
    rows = {r.id: r for r in CATALOG}
    for fid in REMAINING_FEATURES:
        if rows[fid].status.value == "partial":
            assert f"parity-audit:{fid}" in signal_ids, fid


def test_gap_wiring_covers_wave33_rows():
    wiring = {w.feature_id: w for w in GAP_WIRING}
    assert set(REMAINING_FEATURES) <= set(wiring)
    assert len(GAP_WIRING) == 105  # +8 wave-39 unverified rows  # +10 wave-36 +10 wave-37 +10 wave-38  # +10 wave-35 implemented  # 24 + 21 wave-32 + 11 wave-33
    rows = {r.id: r for r in CATALOG}
    for fid in REMAINING_FEATURES:
        # Wiring status follows the catalog: dc.voice_stage
        # promoted w42, wa.avatar (+ siblings) w45; the rest
        # of the wave-33 rows stay partial in both places.
        assert wiring[fid].status == rows[fid].status.value, fid
        assert wiring[fid].live_owed
    assert wiring["dc.voice_stage"].methods[0] == \
        "POST /stage-instances"
    assert wiring["wa.avatar"].methods == ("wa.send_media",)
