"""Wave 39 platform: last 8 unverified rows -> honest partial
(GAP_WIRING 96 -> 104, unverified 8 -> 0), fake transports."""
from pathlib import Path

import pytest

from nomorals.platform_gaps import build_unverified_services
from nomorals.platform_gaps.common import FakeTransport, GapError
from nomorals.platform_gaps.unverified_partial import (
    UNVERIFIED_FEATURES,
    UNVERIFIED_WIRING,
    audit_jid_assumptions,
    hd_media_plan,
    parse_live_stream,
    parse_sticker_reaction,
    parse_two_step_status,
    validate_poll_spec,
    validate_wa_username,
)
from nomorals.social.chat.transport_seams import GAP_WIRING, build_gap_services, wa_gap_bridge_cmd
from nomorals.tech_radar.platform_parity import counts, verify_evidence

CHAT = "12345@g.us"


def test_unverified_is_zero_and_wiring_104():
    c = counts()
    assert c["by_status"]["unverified"] == 0
    assert c["by_status"]["partial"] == 8
    assert c["by_status"]["implemented"] == 169
    assert len(GAP_WIRING) == 105
    assert len(UNVERIFIED_WIRING) == 8
    assert set(UNVERIFIED_FEATURES) == {
        w.feature_id for w in UNVERIFIED_WIRING}
    assert all(w.status == "partial" and w.live_owed
               for w in UNVERIFIED_WIRING)
    assert verify_evidence(Path(__file__).parent.parent) == []
    svc = build_gap_services(partial=True)
    assert svc.whatsapp_unverified is not None
    assert svc.telegram_unverified is not None


def test_sticker_reaction_shape_and_intake():
    fake = FakeTransport()
    svc = build_unverified_services(whatsapp=fake).whatsapp
    out = svc.send_sticker_reaction("t1", CHAT, "m1", "stk1")
    assert out["ok"] and out["proven"]
    assert out["native_proven"] is False
    assert fake.last().method == "wa.sticker_reaction"
    cmd = wa_gap_bridge_cmd("wa.sticker_reaction",
                            fake.last().payload)
    assert cmd["cmd"] == "react" and cmd["shape_unverified"]
    assert cmd["sticker_id"] == "stk1"
    parsed = parse_sticker_reaction(
        {"sticker_reaction": {"sticker_id": "s",
                              "target_message_id": "m"}})
    assert parsed["recognised"]
    # ordinary sticker is never upgraded to a reaction
    assert not parse_sticker_reaction(
        {"sticker": {"id": "s"}})["recognised"]


def test_poll_exact_selectable_count_and_vote_law():
    plan = validate_poll_spec({
        "question": "Pick two", "options": ["a", "b", "c", "d"],
        "selectable_count": 2})
    assert plan["valid"] and plan["multi_select"]
    assert plan["anonymous"] is False
    bad = validate_poll_spec({
        "question": "q", "options": ["a", "b"],
        "selectable_count": 3})
    assert not bad["valid"]
    media = validate_poll_spec({
        "question": "q",
        "options": [{"text": "a", "media": "x.jpg"}, "b"]})
    assert not media["valid"]
    assert any("option-media" in d for d in media["defects"])
    fake = FakeTransport()
    svc = build_unverified_services(whatsapp=fake).whatsapp
    sent = svc.send_poll("t1", CHAT, {
        "question": "Pick two", "options": ["a", "b", "c", "d"],
        "selectable_count": 2})
    assert sent["ok"] and sent["proven"]
    cmd = wa_gap_bridge_cmd("wa.poll_create", fake.last().payload)
    assert cmd["cmd"] == "send_poll"
    assert cmd["selectable"] == cmd["selectable_count"] == 2
    vote = svc.record_poll_vote(
        "t1", sent["poll_id"],
        {"voter": "u1", "selected": [0, 2]})
    assert vote["ok"] and vote["tally"] == [1, 0, 1, 0]
    over = svc.record_poll_vote(
        "t1", sent["poll_id"],
        {"voter": "u2", "selected": [0, 1, 2]})
    assert not over["ok"]  # named defect, not truncated
    # tenant isolation: another tenant's poll is unknown
    other = svc.record_poll_vote(
        "t2", sent["poll_id"], {"voter": "u1", "selected": [1]})
    assert other["reason"] == "unknown_poll"


def test_hd_plan_never_labels_reencode_hd():
    hd = hd_media_plan({"kind": "photo", "width": 3000,
                        "height": 2000}, quality="hd")
    assert hd["hd"] and not hd["re_encoded"]
    assert hd["bridge_honours_hd"] is None
    big = hd_media_plan({"kind": "photo", "width": 8000,
                         "height": 6000}, quality="original")
    assert big["send_as"] == "document" and not big["hd"]
    assert big["original_quality"]
    std = hd_media_plan({"kind": "video", "width": 1920,
                         "height": 1080}, quality="standard")
    assert std["re_encoded"] and not std["hd"]
    fake = FakeTransport()
    svc = build_unverified_services(whatsapp=fake).whatsapp
    out = svc.send_hd_media("t1", CHAT, "/tmp/x.jpg",
                            {"kind": "photo", "width": 3000,
                             "height": 2000})
    assert out["ok"] and out["plan"]["hd"]
    cmd = wa_gap_bridge_cmd("wa.send_media", fake.last().payload)
    assert cmd["quality"] == "hd" and cmd["hd"] is True


def test_usernames_and_jid_audit():
    ok = validate_wa_username("@Devon.World")
    assert ok["valid"] and ok["available"] is None
    assert not validate_wa_username("12345")["valid"]
    assert not validate_wa_username("a..b")["valid"]
    audit = audit_jid_assumptions(
        ["123@s.whatsapp.net", "456@lid", "789@g.us", "x@y"])
    assert audit["phone"] == audit["lid"] == 1
    assert audit["phone_assumption_risk"]
    svc = build_unverified_services().whatsapp
    assert svc.watch_username("t1", "devon.world")["ok"]
    assert svc.username_watchlist("t2")["watchlist"] == []
    claim = svc.claim_username("t1", "devon.world")
    assert claim["reason"] == "username_route_unbound"
    assert claim["claimed"] is False


def test_encrypted_backup_owner_guided_secret_refused():
    svc = build_unverified_services().whatsapp
    guide = svc.backup_guidance("t1")
    assert guide["backup_exists"] is None
    assert guide["devon_holds_key"] is False
    with pytest.raises(GapError):
        svc.record_backup_attestation(
            "t1", {"backup_key": "should-not-be-read"})
    rec = svc.record_backup_attestation("t1", {
        "encrypted_backup_enabled": True,
        "backup_key_saved_offline": True,
        "recent_backup_completed": True,
        "restore_drill_done": False,
        "storage_account_known": True})
    assert not rec["complete"]
    assert rec["missing"] == ["restore_drill_done"]
    assert svc.backup_status("t2")["attested"] is False
    drill = svc.restore_drill_plan("t1")
    assert drill["devon_touches_key"] is False


def test_two_step_status_masked_and_password_refused():
    status = parse_two_step_status(
        {"has_password": True, "hint": "blue door",
         "has_recovery_email": True})
    assert status["enabled"] is True
    assert status["hint_masked"] == "b***"
    assert parse_two_step_status({})["enabled"] is None
    svc = build_unverified_services().telegram
    with pytest.raises(GapError):
        svc.set_two_step("t1", password="nope")
    refused = svc.set_two_step("t1")
    assert refused["reason"] == "owner_client_only"
    assert svc.two_step_guidance("t1")["automated"] is False


def test_live_stream_recognition_and_start_refusal():
    parsed = parse_live_stream(
        {"kind": "live_stream", "title": "Finale",
         "chat_id": "-1001", "live": True})
    assert parsed["recognised"] and parsed["viewer_count"] is None
    assert not parse_live_stream(
        {"kind": "video", "title": "clip"})["recognised"]
    fake = FakeTransport()
    svc = build_unverified_services(telegram=fake).telegram
    out = svc.announce_live_stream("t1", "-1001", "Finale")
    assert out["ok"] and out["proven"]
    start = svc.start_live_stream("t1", "-1001")
    assert start["reason"] == "mtproto_route_unbound"
    with pytest.raises(GapError):
        svc.start_live_stream("t1", "-1001", stream_key="x")


def test_newer_bets_radar_and_attestation():
    svc = build_unverified_services().telegram
    radar = svc.newer_bets_radar("t1")
    assert {b["bet"] for b in radar["bets"]} == {
        "passkeys", "age_verification", "cocoon"}
    assert all(not b["route_bound"] for b in radar["bets"])
    rec = svc.record_bet_attestation(
        "t1", "passkeys", {"owner_enrolled": True})
    assert rec["owner_enrolled"] and not rec["route_bound"]
    with pytest.raises(GapError):
        svc.record_bet_attestation(
            "t1", "passkeys", {"passkey": "material"})
    with pytest.raises(GapError):
        svc.record_bet_attestation("t1", "unknown_bet", {})
