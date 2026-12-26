"""Wave 38 platform: further-ten partials (last department-less
rows), GAP_WIRING 86 -> 96, honest partials, fake transports."""
from pathlib import Path

import pytest

from nomorals.platform_gaps import build_further_services
from nomorals.platform_gaps.common import FakeTransport, GapError
from nomorals.platform_gaps.further_partial import (
    FURTHER_FEATURES,
    FURTHER_WIRING,
    compose_discord_markdown,
    parse_collectible,
    parse_giveaway,
    parse_privacy_rules,
    validate_buttons,
    validate_list_message,
)
from nomorals.social.chat.transport_seams import GAP_WIRING, build_gap_services, wa_gap_bridge_cmd
from nomorals.tech_radar.platform_parity import catalog, counts, verify_evidence

CHAT = "2348012345678@g.us"
USER = "2348012345678@s.whatsapp.net"


def test_further_ten_registered_honest_partial():
    assert len(FURTHER_FEATURES) == 10 == len(FURTHER_WIRING)
    assert all(w.status == "partial" and w.live_owed
               for w in FURTHER_WIRING)
    wired = {w.feature_id: w for w in GAP_WIRING}
    assert len(GAP_WIRING) == 105  # +8 wave-39 unverified rows
    # all ten promoted by wave 45 (wa.reminders,
    # wa.ai_summary_translate, tg.privacy,
    # tg.collectible_usernames last)
    promoted41 = {"dc.markdown_spoiler_silent", "tg.profile",
                  "wa.list_messages", "wa.buttons",
                  "tg.voice_transcription", "tg.giveaways",
                  "wa.reminders", "wa.ai_summary_translate",
                  "tg.privacy", "tg.collectible_usernames"}
    for fid in FURTHER_FEATURES:
        assert fid in wired and wired[fid].status == (
            "implemented" if fid in promoted41 else "partial"), fid
        assert wired[fid].live_owed
    rows = {r.id: r for r in catalog()}
    for fid in FURTHER_FEATURES:
        if fid in promoted41:
            assert rows[fid].status.value == "implemented", fid
            assert "live-proof owed" in rows[fid].remedy, fid
        else:
            assert rows[fid].status.value == "partial", fid
            assert "further_partial" in rows[fid].evidence, fid
    assert counts()["by_status"] == {
        "implemented": 169, "partial": 8, "gap": 0,
        "platform-limited": 4, "unverified": 0}  # wave-39
    assert verify_evidence(Path(__file__).parent.parent) == []
    svc = build_gap_services()
    assert svc.whatsapp_further is not None
    assert svc.telegram_further is not None
    assert svc.discord_further is not None


def test_list_validation_and_ack_learning_fallback():
    bad = validate_list_message({
        "body": "Pick", "button_text": "Open",
        "sections": [{"title": "S", "rows": [
            {"id": str(i), "title": "x" * 30}
            for i in range(11)]}]})
    assert not bad["valid"] and len(bad["defects"]) >= 2
    svc = build_further_services().whatsapp
    spec = {"body": "Pick one", "button_text": "Open",
            "sections": [{"title": "Main", "rows": [
                {"id": "a", "title": "Alpha"},
                {"id": "b", "title": "Beta"}]}]}
    out = svc.send_list("t1", CHAT, spec)
    assert out["ok"] and out["form_sent"] == "list"
    assert out["rendering_proven"] is False
    # Wave 68: unacked sends accumulate per tenant but NEVER
    # suppress the authored form into text (no tap != route
    # failure — the live /help plain-list sibling).
    svc.send_list("t1", CHAT, spec)
    svc.send_list("t1", CHAT, spec)
    out = svc.send_list("t1", CHAT, spec)
    assert out["form_sent"] == "list"
    assert out["learning"]["use_text_fallback"] is False
    # another tenant is untouched
    out2 = svc.send_list("t2", CHAT, spec)
    assert out2["form_sent"] == "list"
    # a real tap proves rendering and restores the form
    svc.note_tap("t1", "list", "a")
    assert svc.send_list("t1", CHAT, spec)["form_sent"] == "list"
    # Wave 68: the interactive payload migrates onto the
    # bridges' real send_list verb (it used to ride plain
    # send as an ignored key and land as bare text).
    cmd = wa_gap_bridge_cmd("wa.send_text", {
        "chat_id": CHAT, "text": "Pick",
        "interactive": {"form": "list", "body": "Pick",
                        "button_text": "Open",
                        "sections": spec["sections"]}})
    assert cmd["cmd"] == "send_list"
    assert cmd["sections"] == spec["sections"]


def test_buttons_validation_cta_and_defects():
    checked = validate_buttons([
        {"id": "y", "title": "Yes"},
        {"id": "site", "title": "Site", "kind": "url",
         "url": "https://example.com"},
        {"id": "bad", "title": "Call", "kind": "call",
         "phone": "nope"}])
    assert not checked["valid"]
    svc = build_further_services().whatsapp
    out = svc.send_buttons("t1", CHAT, "Go?", [
        {"id": str(i), "title": f"B{i}"} for i in range(4)])
    assert not out["ok"] and out["reason"] == "button_defects"
    out = svc.send_buttons("t1", CHAT, "Go?",
                           [{"id": "y", "title": "Yes"}])
    assert out["ok"] and out["form_sent"] == "quick_reply"


def test_reminders_tenant_sealed_fire_once():
    svc = build_further_services().whatsapp
    rec = svc.set_reminder("t1", CHAT, "call mum",
                           due_at=2000.0, now=1000.0)
    assert rec["native_remind"] is False
    rid = rec["reminder"]["id"]
    assert svc.due_reminders("t2", now=3000.0)["due"] == []
    with pytest.raises(GapError):
        svc.cancel_reminder("t2", rid)
    svc.snooze_reminder("t1", rid, seconds=500)
    assert svc.due_reminders("t1", now=2400.0)["due"] == []
    fired = svc.due_reminders("t1", now=2600.0, fire=True)
    assert len(fired["fired"]) == 1 and fired["fired"][0]["proven"]
    assert svc.due_reminders("t1", now=2700.0,
                             fire=True)["fired"] == []
    with pytest.raises(GapError):
        svc.set_reminder("t1", CHAT, "past", due_at=1.0, now=2.0)


def test_ai_summary_translate_labelled_and_unbound_refusal():
    svc = build_further_services().whatsapp
    assert svc.summarise("t1", ["hi"])["reason"] \
        == "summarizer_unbound"
    assert svc.translate("t1", "hi", target_lang="yo")["reason"] \
        == "translator_unbound"
    svc = build_further_services(
        summarizer=lambda msgs: f"{len(msgs)} msgs",
        translator=lambda text, lang: text.upper()).whatsapp
    out = svc.summarise("t1", ["a", "b"], chat_id=CHAT)
    assert out["ok"] and out["native_meta_ai"] is False
    assert out["buttons"]
    out = svc.translate("t1", "hello @ada see https://x.io",
                        target_lang="yo")
    assert "@ada" in out["translated"]
    assert "https://x.io" in out["translated"]


def test_tg_voice_profile_privacy():
    svc = build_further_services().telegram
    assert svc.surface_transcript(
        "t1", 1, {"file_id": "f"})["reason"] \
        == "transcriber_unbound"
    svc = build_further_services(
        transcriber=lambda fid: {"text": "hello",
                                 "language": "en",
                                 "confidence": 0.9}).telegram
    out = svc.surface_transcript("t1", 1, {"file_id": "f"})
    assert out["ok"] and out["native_premium"] is False
    with pytest.raises(GapError):
        svc.set_bot_profile("t1", name="x" * 65)
    assert svc.set_bot_profile("t1", name="Devon")["ok"]
    assert svc.set_user_profile("t1", bio="x")["reason"] \
        == "userbot_route_unbound"
    parsed = parse_privacy_rules([
        {"category": "phone", "level": "contacts"},
        {"category": "bogus", "level": "everybody"},
        "junk"])
    assert parsed["rules"]["phone"]["level"] == "contacts"
    assert parsed["rules"]["bio"] is None
    assert parsed["dropped"] == 2
    assert parsed["bot_can_write"] is False
    audit = svc.privacy_audit("t1")
    assert audit["known_categories"] == []
    assert svc.set_privacy("t1", "phone", "nobody")["reason"] \
        == "userbot_route_unbound"
    with pytest.raises(GapError):
        svc.set_privacy("t1", "bogus", "nobody")


def test_tg_giveaway_draw_and_collectible_guard():
    svc = build_further_services().telegram
    assert parse_giveaway({"text": "hi"}) is None
    native = svc.note_native_giveaway("t1", {"giveaway": {
        "chats": [-100], "winner_count": 3,
        "prize_description": "Premium"}})
    assert native["ok"] and native["native"] is True
    draw = svc.open_draw("t1", "Premium", winner_count=2)
    assert draw["native_giveaway"] is False
    did = draw["draw"]["id"]
    for member in ("a", "b", "c"):
        svc.enter_draw("t1", did, member)
    assert svc.enter_draw("t1", did, "a")["duplicate"] is True
    with pytest.raises(GapError):
        svc.enter_draw("t2", did, "x")
    closed = svc.close_draw("t1", did, seed="s")
    assert len(closed["winners"]) == 2
    assert closed["shortfall"] == 0
    # seeded draw is reproducible on a fresh service
    svc2 = build_further_services().telegram
    d2 = svc2.open_draw("t1", "Premium", winner_count=2)
    for member in ("a", "b", "c"):
        svc2.enter_draw("t1", d2["draw"]["id"], member)
    assert svc2.close_draw("t1", d2["draw"]["id"],
                           seed="s")["winners"] \
        == closed["winners"]
    assert parse_collectible({"username": "!!"}) is None
    assert svc.watch_collectible(
        "t1", {"username": "@devon", "price_ton": 12.5})["ok"]
    assert svc.collectible_watchlist("t2")["watchlist"] == []
    assert svc.bid_collectible("t1", "devon",
                               amount_ton=5)["reason"] \
        == "owner_guard"
    assert svc.bid_collectible(
        "t1", "devon", amount_ton=50, confirm_spend=True,
        ceiling_ton=10)["reason"] == "over_ceiling"
    bid = svc.bid_collectible(
        "t1", "devon", amount_ton=5, confirm_spend=True,
        ceiling_ton=10)
    assert bid["reason"] == "fragment_route_unbound"
    assert bid["moved"] == 0


def test_dc_markdown_spoiler_silent():
    composed = compose_discord_markdown(
        "secret ||not spoiler||", spoiler=True, silent=True,
        escape=True)
    assert composed["content"].startswith("||secret \\|\\|")
    assert composed["flags"] == 4096
    assert composed["plain_twin"].startswith("secret")
    svc = build_further_services().discord
    out = svc.send_formatted("t1", "123", "hi", spoiler=True)
    assert out["ok"] and out["proven"] and out["spoiler"]
    fake = FakeTransport()
    svc = build_further_services(discord=fake).discord
    svc.send_formatted("t1", "123", "quiet", silent=True)
    assert fake.last().payload["flags"] == 4096
    assert fake.last().payload["allowed_mentions"] == {"parse": []}
