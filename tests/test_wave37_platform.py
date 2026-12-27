"""Wave 37 platform: deeper-ten partials + wave-36/37 GAP_WIRING
registration + bridge-verb translation.  Fake transports only."""
import pytest

from nomorals.platform_gaps import (
    DEEPER_FEATURES,
    DEEPER_WIRING,
    FakeTransport,
    build_deeper_services,
    parse_available_gift,
    parse_chat_boost,
    parse_received_gift,
    parse_voice_message,
    validate_sticker_pack,
    welcome_copy,
)
from nomorals.platform_gaps.common import GapError
from nomorals.social.chat.transport_seams import GAP_WIRING, build_gap_services, wa_gap_bridge_cmd
from nomorals.social.chat.wave26_adapters import validate_bridge_cmd
from nomorals.tech_radar.platform_parity import CATALOG, ParityStatus, counts, verify_evidence

ROOT = __file__.rsplit("/tests/", 1)[0]
JID = "12345678901@s.whatsapp.net"
JID2 = "10987654321@s.whatsapp.net"


def pack(n=3, **over):
    manifest = {"name": "Lagos Pop", "publisher": "Devon",
                "tray_icon": "tray.png",
                "stickers": [{"path": f"s{i}.webp", "width": 512,
                              "height": 512, "emojis": ["🔥"]}
                             for i in range(n)]}
    manifest.update(over)
    return manifest


def test_sticker_pack_parity_and_defects():
    ok = validate_sticker_pack(pack())
    assert ok["valid"] and ok["native_metadata"] is False
    bad = validate_sticker_pack(pack(2, publisher=""))
    assert not bad["valid"]
    assert any("publisher" in d for d in bad["defects"])
    assert any("3..30" in d for d in bad["defects"])
    svc = build_deeper_services().whatsapp
    sent = svc.send_sticker_pack("t1", JID, pack())
    assert sent["ok"] and sent["proven"]
    refused = svc.send_sticker_pack("t1", JID, pack(1))
    assert refused["ok"] is False and refused["sent"] is False


def test_view_once_open_once_tenant_sealed():
    svc = build_deeper_services().whatsapp
    svc.note_view_once("t1", "m1")
    assert svc.open_view_once("t1", "m1")["ok"]
    again = svc.open_view_once("t1", "m1")
    assert again["ok"] is False
    assert again["reason"] == "already_opened"
    # another tenant's record is a different universe
    assert svc.open_view_once("t2", "m1")["reason"] == \
        "unknown_message"
    assert svc.refuse_view_once("t1", "m1", "forward")["ok"] \
        is False
    audit = svc.snapshot()["view_once_audit"]
    assert audit["media_persisted"] == 0


def test_broadcast_fanout_labelled_optout_and_stop():
    fake = FakeTransport()
    svc = build_deeper_services(
        transports={"whatsapp": fake}).whatsapp \
        if False else None
    from nomorals.platform_gaps import WhatsAppDeeperService
    svc = WhatsAppDeeperService(fake)
    with pytest.raises(GapError, match="confirm_fanout"):
        svc.broadcast_send("t1", [JID], "hi")
    svc.broadcast_opt_out("t1", JID2)
    out = svc.broadcast_send("t1", [JID, JID2], "hi",
                             confirm_fanout=True)
    assert out["ok"] and out["native_broadcast"] is False
    assert out["skipped_opt_out"] == [JID2]
    assert len(out["receipts"]) == 1
    # opt-out is tenant-scoped
    out2 = svc.broadcast_send("t2", [JID2], "hi",
                              confirm_fanout=True)
    assert out2["skipped_opt_out"] == []
    # mid-fan-out failure stops and names the boundary
    fake.fail_next = 1
    out3 = svc.broadcast_send("t1", [JID, JID2], "hi",
                              confirm_fanout=True)
    assert out3["ok"] is False and out3["failed_at"] == JID
    assert out3["complete"] is False


def test_wa_transcript_labelled_with_buttons():
    svc = build_deeper_services().whatsapp
    out = svc.surface_transcript(
        "t1", JID, transcript="hello arena", language="en",
        confidence=0.9, message_id="m9")
    assert out["ok"] and out["native_transcription"] is False
    assert out["engine"] == "devon_stt"
    assert [b["action"] for b in out["buttons"]] == [
        "wa_transcript_full", "wa_transcript_translate",
        "wa_transcript_summarise"]
    with pytest.raises(GapError):
        svc.surface_transcript("t1", JID, transcript="x",
                               confidence=1.5)


def test_tg_gifts_spend_guard_and_intake():
    svc = build_deeper_services().telegram
    with pytest.raises(GapError, match="confirm_spend"):
        svc.send_gift("t1", 42, "gift1", star_count=25)
    with pytest.raises(GapError, match="ceiling"):
        svc.send_gift("t1", 42, "gift1", star_count=25,
                      confirm_spend=True)
    with pytest.raises(GapError, match="above"):
        svc.send_gift("t1", 42, "gift1", star_count=50,
                      confirm_spend=True, max_gift_stars=25)
    out = svc.send_gift("t1", 42, "gift1", star_count=25,
                        confirm_spend=True, max_gift_stars=25)
    assert out["ok"]
    assert svc.snapshot()["spend_ledger"][0]["tenant_id"] == "t1"
    assert parse_available_gift({"id": "g", "star_count": 0}) \
        is None
    assert parse_received_gift({"text": "paid!"}) is None
    got = parse_received_gift({"gift": {
        "gift": {"id": "g1", "star_count": 25},
        "owned_gift_id": "o1", "convert_star_count": 10}})
    assert got["gift"]["id"] == "g1"
    assert got["convert_star_count"] == 10


def test_tg_boosts_parse_and_perk_gate():
    svc = build_deeper_services().telegram
    boost = parse_chat_boost({
        "boost_id": "b1", "add_date": 1, "expiration_date": 2,
        "source": {"source": "premium", "user": {"id": 7}}})
    assert boost["user_id"] == "7"
    assert parse_chat_boost({"nope": 1}) is None
    update = svc.parse_boost_update({"chat_boost": {
        "chat": {"id": -100}, "boost": {"boost_id": "b2"}}})
    assert update["kind"] == "chat_boost"
    assert svc.parse_boost_update({"message": {}}) is None
    assert svc.perk_gate(3, required=5) == {
        "unlocked": False, "boost_count": 3, "required": 5,
        "missing": 2}
    out = svc.user_boosts(-100, 7)
    assert out["can_give_boost"] is False


def test_tg_ttl_guard_expiry():
    svc = build_deeper_services().telegram
    sent = svc.send_ttl_media("t1", 42, media="file1",
                              ttl_seconds=60, route="bot")
    assert sent["ok"] and sent["native_ttl"] is False
    svc.note_ttl_received("t1", "m1", ttl_seconds=10, now=100.0)
    assert svc.open_ttl("t1", "m1", now=105.0)["ok"]
    svc.note_ttl_received("t1", "m2", ttl_seconds=10, now=100.0)
    expired = svc.open_ttl("t1", "m2", now=111.0)
    assert expired["reason"] == "expired"
    assert expired["persisted"] is False


def test_tg_translation_tokens_and_label():
    svc = build_deeper_services().telegram
    affordance = svc.translate_affordance("t1", 42, 9,
                                          target_language="yo")
    assert affordance["native_translation"] is False
    assert affordance["buttons"][0][0]["action"] == "tg_translate"
    with pytest.raises(GapError, match="translator"):
        svc.translate_text("t1", "hi @ada", target_language="yo")
    out = svc.translate_text(
        "t1", "hi @ada see https://x.example /arena_fun",
        target_language="yo",
        translator=lambda text, lang: text.upper())
    assert "@ada" in out["text"]
    assert "https://x.example" in out["text"]
    assert "/arena_fun" in out["text"]
    assert out["protected_tokens"] == 3
    again = svc.translate_text(
        "t1", "hi @ada see https://x.example /arena_fun",
        target_language="yo",
        translator=lambda text, lang: "different")
    assert again["cached"] is True
    assert again["text"] == out["text"]


def test_dc_voice_transcript_no_upgrade():
    svc = build_deeper_services().discord
    plain = {"id": "1", "attachments": [{"filename": "a.ogg"}]}
    assert parse_voice_message(plain) is None
    with pytest.raises(GapError, match="never upgraded"):
        svc.surface_transcript("t1", "123456789012345678", plain,
                               transcript="hi")
    voice = {"id": "2", "channel_id": "123456789012345678",
             "flags": 8192,
             "attachments": [{"waveform": "AA==",
                              "duration_secs": 4.5}]}
    out = svc.surface_transcript("t1", "123456789012345678",
                                 voice, transcript="hello",
                                 confidence=0.8)
    assert out["ok"] and out["native_transcription"] is False
    assert out["voice"]["duration_secs"] == 4.5


def test_dc_welcome_generated_buttons_raid_held():
    svc = build_deeper_services().discord
    a = welcome_copy("t1", "123456789012345679", day="2026-12-23")
    b = welcome_copy("t1", "123456789012345679", day="2026-12-23")
    c = welcome_copy("t2", "123456789012345679", day="2026-12-23")
    assert a == b and a["fingerprint"] != c["fingerprint"]
    out = svc.welcome_member("t1", "123456789012345678",
                             "123456789012345679", now=1000.0,
                             raid_burst_limit=2)
    assert out["ok"] and out["buttons"]
    svc.welcome_member("t1", "123456789012345678",
                       "123456789012345680", now=1001.0,
                       raid_burst_limit=2)
    held = svc.welcome_member("t1", "123456789012345678",
                              "123456789012345681", now=1002.0,
                              raid_burst_limit=2)
    assert held["held"] is True
    assert held["reason"] == "raid_burst_held"
    # another tenant is not throttled by t1's raid
    other = svc.welcome_member("t2", "123456789012345678",
                               "123456789012345681", now=1002.0,
                               raid_burst_limit=2)
    assert other["ok"]


def test_deeper_registry_honest_partial_vs_catalog():
    assert len(DEEPER_WIRING) == 10 == len(DEEPER_FEATURES)
    by_id = {f.id: f for f in CATALOG}
    # all ten promoted by wave 45 (wa.sticker_maker,
    # wa.view_once_receive, wa.voice_transcription last)
    promoted = {"tg.gifts", "tg.boosts", "dc.new_member_welcome",
                "tg.translation", "dc.voice_transcription",
                "wa.broadcast_lists", "tg.view_once_ttl",
                "wa.sticker_maker", "wa.view_once_receive",
                "wa.voice_transcription"}
    for wiring in DEEPER_WIRING:
        assert wiring.status == "partial"  # wave-37 registry shape
        row = by_id[wiring.feature_id]
        if wiring.feature_id in promoted:
            assert row.status is ParityStatus.IMPLEMENTED
            assert "live-proof owed" in row.remedy
        else:
            assert row.status is ParityStatus.PARTIAL
            assert "wave37" in row.remedy
    # wave-36 rows re-judged too, counts unchanged
    assert counts()["by_status"] == {
        "implemented": 169, "partial": 8, "gap": 0,
        "platform-limited": 4, "unverified": 0}
    assert verify_evidence(ROOT) == []


def test_gap_wiring_registers_wave36_and_37():
    wired = {w.feature_id: w for w in GAP_WIRING}
    for fid in ("wa.channel_stats", "wa.block_report",
                "tg.stars_payments", "tg.payments_fiat",
                "tg.business_connection", "tg.premium_gift",
                "dc.stickers_emoji", "dc.forward",
                "dc.presence_status", "dc.history_search",
                *DEEPER_FEATURES):
        assert fid in wired, fid
        # Drift law: wiring status follows the catalog as
        # later waves promote rows (w41-w43).
        rows = {r.id: r for r in CATALOG}
        assert wired[fid].status == rows[fid].status.value, fid
        assert wired[fid].live_owed
    svc = build_gap_services()
    assert svc.whatsapp_next is not None
    assert svc.telegram_next is not None
    assert svc.discord_next is not None
    assert svc.whatsapp_deeper is not None
    assert svc.telegram_deeper is not None
    assert svc.discord_deeper is not None
    described = {w["feature"] for w in svc.describe()["wiring"]}
    assert set(DEEPER_FEATURES) <= described


def test_wa_bridge_verb_translation_validates():
    cases = [
        ("wa.channel_info", {"chat_id": "1@newsletter"},
         "channel_info"),
        ("wa.channel_posts", {"chat_id": "1@newsletter",
                              "limit": 5}, "channel_fetch"),
        ("wa.blocklist", {"jid": JID, "action": "block"},
         "blocklist"),
        ("wa.report_contact", {"jid": JID, "reason": "spam"},
         "report_contact"),
    ]
    for method, payload, verb in cases:
        cmd = wa_gap_bridge_cmd(method, payload)
        assert cmd["cmd"] == verb
        assert validate_bridge_cmd(cmd) == ()
    report = wa_gap_bridge_cmd("wa.report_contact",
                               {"jid": JID, "reason": "spam"})
    assert report["shape_unverified"] is True
    pack_cmd = wa_gap_bridge_cmd("wa.send_media", {
        "chat_id": JID, "path": "s0.webp",
        "media_kind": "sticker_pack",
        "sticker_pack": {"name": "Lagos Pop"},
        "stickers": [{"path": "s0.webp"}]})
    assert pack_cmd["sticker_pack"]["name"] == "Lagos Pop"
    assert validate_bridge_cmd(pack_cmd) == ()
