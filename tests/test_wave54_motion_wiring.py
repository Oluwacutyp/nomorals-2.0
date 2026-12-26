"""Wave 54 builder B: design motion cards wired.

festival_card / arena_moment_card packets into the card photo
lane (poster PNG via the wave-50 atelier, exactly-once, caption
+ buttons, SVG/text fallback) and the Telegram live-edit lane
(cumulative frames through LiveEditSession, complete final),
reduced-motion static twin, honest WhatsApp labelling (poster
photo rides; animated sticker spec only, no sticker bytes; no
live edit).  Fake legs only: injected gateway/adapter/
transport/renderer, tmp spool dirs, fake clock — no network,
no live send.  Control/parity/departments are the integrator's
edit; the kinds they need are pinned here exactly.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import date

import pytest

from nomorals.arena.card_photo_lane import CardPhotoLane
from nomorals.arena.motion_card_delivery import (
    MOTION_KINDS,
    arena_moment_card_actions,
    build_arena_moment_card_packet,
    build_festival_card_packet,
    build_motion_card_packet,
    catalog_entries,
    control_entries,
    deliver_motion_card_photo,
    deliver_telegram_live_edit,
    deliver_telegram_live_edit_adapter,
    deliver_whatsapp_motion_card,
    festival_card_actions,
    motion_card_media_head,
    motion_card_reply_note,
    motion_card_result,
    motion_wiring_bundle,
    parity_cells,
    parse_motion_args,
    poster_spec,
    telegram_live_edit_frames,
    whatsapp_leg_label,
)
from nomorals.designux.card_atelier import pillow_status
from nomorals.social.chat.live_edit import LiveEditTransport

DAY = date(2026, 12, 24)
FEST = {"name": "Empire Nights Festival",
        "tagline": "Three stages, one skyline",
        "date_label": "Sat 20 Dec", "venue": "Tafawa Balewa Square",
        "lineup": [{"name": "Ada Waves", "stage": "Main",
                    "time": "20:00"}, "Chidi Keys"],
        "prize": 500000}
ARENA = {"moment": "champion", "subject": "Ada", "winner": "Ada",
         "score": "3-2", "prize_pool": 250000,
         "rows": [["Rounds", "5"]]}
FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"wave54-fake-poster-bytes"


def _fest(**kw):
    kw.setdefault("tenant", "group-1")
    kw.setdefault("day", DAY)
    kw.setdefault("theme", "neon")
    kw.setdefault("png_renderer", lambda spec: FAKE_PNG)
    return build_festival_card_packet(FEST, **kw)


def _arena(**kw):
    kw.setdefault("tenant", "group-1")
    kw.setdefault("day", DAY)
    kw.setdefault("theme", "royal")
    kw.setdefault("png_renderer", lambda spec: FAKE_PNG)
    return build_arena_moment_card_packet(ARENA, **kw)


class _FakeGateway:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def send_file(self, platform, chat, path, *, caption="",
                  kind="", name="", buttons=None, send_id=""):
        self.calls.append({"platform": platform, "chat": chat,
                           "path": path, "caption": caption,
                           "kind": kind, "name": name,
                           "buttons": buttons,
                           "send_id": send_id})
        if self.fail:
            raise RuntimeError("bridge down")
        return {"ok": True, "message_id": "photo-1"}


class _FakePhotoAdapter:
    name = "telegram-bot"

    def __init__(self):
        self.photos = []
        self.sends = []
        self.queued = []
        self.edits = []

    def send_photo(self, chat, path, *, caption="", buttons=None):
        self.photos.append({"chat": chat, "path": path,
                            "caption": caption,
                            "buttons": buttons})
        return {"ok": True, "message_id": "tg-photo-1"}

    def send(self, chat, text, *, buttons=None,
             origin_command=None):
        self.sends.append({"chat": chat, "text": text,
                           "buttons": buttons})
        return {"ok": True, "message_id": "tg-msg-1"}

    def queue_live_edit(self, chat, message_id, text, *,
                        buttons=None, parse_mode="",
                        origin_command=""):
        self.queued.append({"message_id": message_id,
                            "text": text, "buttons": buttons})
        return True

    def edit_message(self, chat, message_id, text, *,
                     buttons=None, parse_mode="",
                     origin_command=""):
        self.edits.append({"message_id": message_id,
                           "text": text, "buttons": buttons})
        return {"ok": True, "message_id": message_id}


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, float(seconds))


class _FakeTransport:
    def __init__(self, fail_send=False):
        self.sends = []
        self.edits = []
        self.fail_send = fail_send

    def transport(self):
        def send(text, buttons):
            if self.fail_send:
                raise RuntimeError("route down")
            self.sends.append({"text": text, "buttons": buttons})
            return "tg-live-1"

        def edit(message_id, text, buttons):
            self.edits.append({"message_id": message_id,
                               "text": text, "buttons": buttons})
            return True

        return LiveEditTransport(send=send, edit=edit)


# ── designux exports ────────────────────────────────────────────

def test_designux_exports_motion_cards_and_command_alias():
    import nomorals.designux as designux
    from nomorals.designux import motion_cards
    for name in motion_cards.__all__:
        assert name in designux.__all__, name
        assert getattr(designux, name) is getattr(
            motion_cards, name), name
    # The declared command name is the same builder.
    assert designux.arena_moment_card is designux.arena_card
    assert "arena_moment_card" in designux.__all__
    assert designux.festival_card is motion_cards.festival_card


# ── packet shape: preview + photo lane in one ───────────────────

@pytest.mark.parametrize("builder,command,kind,scenes", [
    (_fest, "festival_card", "festival",
     ["opening", "lineup", "detail", "finale"]),
    (_arena, "arena_moment_card", "arena",
     ["opening", "detail", "verdict", "finale"])])
def test_packet_carries_both_shapes(builder, command, kind, scenes):
    packet = builder()
    assert packet["command"] == command
    assert packet["kind"] == kind
    assert packet["raster_status"] == "png_ready"
    image = packet["image"]
    assert image["format"] == "png"
    assert base64.b64decode(image["b64"]) == FAKE_PNG
    assert image["sha256"] == hashlib.sha256(FAKE_PNG).hexdigest()
    assert packet["svg"].startswith("<svg")
    assert packet["plain_caption"]
    assert packet["caption"] and "(plain:" in packet["caption"]
    assert packet["poster_audit"]["ok"], \
        packet["poster_audit"]["findings"]
    assert packet["audit"]["ok"]
    assert packet["fake_transport_only"] is True
    assert "owed" in packet["live_proof"]
    frames = telegram_live_edit_frames(packet)
    assert [f["scene"] for f in frames] == scenes
    # Cumulative + monotonic: each frame extends the previous,
    # so LiveEditSession.update never drops one as backwards.
    for prev, cur in zip(frames, frames[1:]):
        assert cur["text"].startswith(prev["text"])
        assert cur["at_ms"] > prev["at_ms"]
    final = packet["final_text"]
    assert final.startswith(frames[-1]["text"])
    for scene in packet["storyboard"]["scenes"]:
        assert scene["headline"] in final
    assert "1. " in final          # numbered picks complete it
    json.dumps(packet)              # serialisable or it is a bug


def test_packet_deterministic_and_kind_aliases():
    assert _fest()["fingerprint"] == _fest()["fingerprint"]
    by_kind = build_motion_card_packet(
        "festival", FEST, tenant="group-1", day=DAY, theme="neon",
        png_renderer=lambda spec: FAKE_PNG)
    assert by_kind["command"] == "festival_card"
    with pytest.raises(ValueError):
        build_motion_card_packet("bogus_card", FEST)


@pytest.mark.skipif(not pillow_status()["available"],
                    reason="Pillow unavailable in isolated venv; "
                           "raster_unavailable path covered below")
@pytest.mark.parametrize("theme", ["neon", "royal", "lagos_pop"])
@pytest.mark.parametrize("builder", [
    build_festival_card_packet, build_arena_moment_card_packet])
def test_real_poster_png_via_atelier(builder, theme):
    data = FEST if builder is build_festival_card_packet else ARENA
    packet = builder(data, tenant="group-1", day=DAY, theme=theme)
    assert packet["raster_status"] == "png_ready"
    raw = base64.b64decode(packet["image"]["b64"])
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    assert packet["poster_audit"]["ok"]
    assert packet["poster_audit"]["png"]["valid_magic"] is True
    assert packet["poster_audit"]["min_ratio"] >= 3.0


def test_poster_spec_is_atelier_scene_with_facts():
    from nomorals.designux import festival_card
    sb = festival_card(FEST, tenant="group-1", day=DAY,
                       theme="lagos_pop")
    spec = poster_spec(sb)
    assert spec.kind == "festival" and spec.width == 1080
    assert spec.buttons == sb.buttons
    assert "Ada Waves" in spec.alt_text or \
        "Empire Nights" in spec.alt_text
    assert spec.fingerprint


# ── card photo lane legs ────────────────────────────────────────

def test_whatsapp_photo_lane_gateway_caption_buttons_dedupe(tmp_path):
    packet = _fest()
    gateway = _FakeGateway()
    lane = CardPhotoLane()
    leg = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:123@g.us", gateway=gateway,
        op_id="m1", lane=lane, spool_dir=str(tmp_path))
    assert leg["status"] == "sent"
    assert leg["verb"] == "gateway.send_file"
    assert leg["command"] == "festival_card"
    assert leg["live_edit"] is False
    assert leg["sticker_bytes_rendered"] is False
    assert "spec only" in leg["wa_leg_label"]
    assert "no sticker bytes" in leg["wa_leg_label"]
    assert leg["sticker"]["status"].startswith("spec only")
    call = gateway.calls[0]
    assert call["caption"] == packet["caption"]
    flat = [pair for row in call["buttons"] for pair in row]
    assert [d for _label, d in flat] == [
        "festival:lineup", "festival:remind", "festival:share"]
    with open(call["path"], "rb") as fh:
        assert fh.read() == FAKE_PNG
    # Redelivery of the same inbound message stands down.
    again = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:123@g.us", gateway=gateway,
        op_id="m1", lane=lane, spool_dir=str(tmp_path))
    assert again["status"] == "deduped"
    assert len(gateway.calls) == 1
    # A fresh ask is a new send.
    fresh = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:123@g.us", gateway=gateway,
        op_id="m2", lane=lane, spool_dir=str(tmp_path))
    assert fresh["status"] == "sent"
    assert len(gateway.calls) == 2


def test_telegram_photo_lane_adapter_and_media_head(tmp_path):
    packet = _arena()
    adapter = _FakePhotoAdapter()
    leg = deliver_motion_card_photo(
        packet, surface="telegram-bot", chat="tg:42",
        adapter=adapter, op_id="t1", lane=CardPhotoLane(),
        spool_dir=str(tmp_path))
    assert leg["status"] == "sent"
    assert leg["verb"] == "adapter.send_photo"
    assert leg["command"] == "arena_moment_card"
    assert "wa_leg_label" not in leg
    flat = [pair for row in adapter.photos[0]["buttons"]
            for pair in row]
    assert [d for _label, d in flat] == [
        "arena:rematch", "arena:share", "arena:play"]
    # Runtime reply-lane seam: media head + honest leg, deduped.
    lane = CardPhotoLane()
    media, head_leg = motion_card_media_head(
        packet, surface="telegram", chat="telegram:42",
        op_id="t9", lane=lane, spool_dir=str(tmp_path))
    assert media["kind"] == "image"
    assert media["name"] == "arena-card.png"
    assert head_leg["status"] == "ready"
    media2, leg2 = motion_card_media_head(
        packet, surface="telegram", chat="telegram:42",
        op_id="t9", lane=lane, spool_dir=str(tmp_path))
    assert media2 is None and leg2["status"] == "deduped"


def test_raster_unavailable_and_invalid_are_honest_fallbacks(tmp_path):
    for renderer, marker in [(lambda spec: None,
                              "raster_unavailable"),
                             (lambda spec: b"not-a-png",
                              "raster_invalid")]:
        packet = _fest(png_renderer=renderer)
        assert packet["raster_status"].startswith(marker)
        assert packet["image"]["format"] == "svg"
        gateway = _FakeGateway()
        leg = deliver_whatsapp_motion_card(
            packet, chat="whatsapp:1@g.us", gateway=gateway,
            op_id="x1", lane=CardPhotoLane(),
            spool_dir=str(tmp_path))
        assert leg["status"] == "fallback"
        assert gateway.calls == []      # never a pretend photo
        assert leg["fallback"]["svg_available"] is True
        assert "Empire Nights" in leg["fallback"]["text"]
        assert "spec only" in leg["wa_leg_label"]


def test_photo_lane_no_route_pending_then_sends(tmp_path):
    packet = _fest()
    lane = CardPhotoLane()
    leg = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:1@g.us", op_id="p1", lane=lane,
        spool_dir=str(tmp_path))
    assert leg["status"] == "pending"
    gateway = _FakeGateway()
    sent = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:1@g.us", gateway=gateway,
        op_id="p1", lane=lane, spool_dir=str(tmp_path))
    assert sent["status"] == "sent"     # pending kept no claim


def test_photo_route_failure_fallback_claim_kept(tmp_path):
    packet = _arena()
    gateway = _FakeGateway(fail=True)
    lane = CardPhotoLane()
    leg = deliver_motion_card_photo(
        packet, surface="whatsapp", chat="whatsapp:2@g.us",
        gateway=gateway, op_id="f1", lane=lane,
        spool_dir=str(tmp_path))
    assert leg["status"] == "fallback"
    assert "bridge down" in leg["reason"]
    again = deliver_motion_card_photo(
        packet, surface="whatsapp", chat="whatsapp:2@g.us",
        gateway=_FakeGateway(), op_id="f1", lane=lane,
        spool_dir=str(tmp_path))
    assert again["status"] == "deduped"


# ── Telegram live-edit lane ─────────────────────────────────────

def test_telegram_live_edit_paced_frames_complete_final():
    packet = _fest()
    fake = _FakeTransport()
    clock = _Clock()
    leg = deliver_telegram_live_edit(
        packet, fake.transport(), clock=clock,
        sleeper=clock.sleep, pace_sleeper=clock.sleep)
    assert leg["status"] == "sent"
    assert leg["kind"] == "live_edit_storyboard"
    assert leg["frames_offered"] == 4
    assert leg["paced"] is True
    assert leg["fallback_used"] is False
    assert leg["updates_dropped_nonmonotonic"] == 0
    # Placeholder send is frame one; interim edits cumulative;
    # the terminal edit is the complete storyboard + buttons.
    assert len(fake.sends) == 1
    assert "opening" in fake.sends[0]["text"]
    assert leg["edits_attempted"] >= 3
    texts = [e["text"] for e in fake.edits]
    for prev, cur in zip(texts, texts[1:]):
        assert cur.startswith(prev)
    final_edit = fake.edits[-1]
    assert final_edit["text"] == packet["final_text"]
    flat = [pair for row in final_edit["buttons"] for pair in row]
    assert [d for _label, d in flat] == [
        "festival:lineup", "festival:remind", "festival:share"]
    assert all(e["message_id"] == "tg-live-1"
               for e in fake.edits)


def test_telegram_live_edit_unpaced_coalesces_but_final_complete():
    packet = _arena()
    fake = _FakeTransport()
    clock = _Clock()
    leg = deliver_telegram_live_edit(
        packet, fake.transport(), clock=clock,
        sleeper=clock.sleep)
    assert leg["status"] == "sent"
    assert leg["paced"] is False
    assert "coalesced" in leg["reason"]
    assert fake.edits[-1]["text"] == packet["final_text"]


def test_telegram_live_edit_no_transport_pending():
    leg = deliver_telegram_live_edit(_fest(), None)
    assert leg["status"] == "pending"
    assert leg["frames_offered"] == 4
    assert "no live-edit transport" in leg["reason"]


def test_telegram_live_edit_route_failure_is_failed_not_faked():
    fake = _FakeTransport(fail_send=True)
    clock = _Clock()
    leg = deliver_telegram_live_edit(
        _fest(), fake.transport(), clock=clock,
        sleeper=clock.sleep, pace_sleeper=clock.sleep)
    assert leg["status"] == "failed"
    assert leg["error"]


def test_telegram_live_edit_adapter_seam():
    packet = _arena()
    adapter = _FakePhotoAdapter()
    clock = _Clock()
    leg = deliver_telegram_live_edit_adapter(
        packet, adapter, "tg:42", clock=clock,
        sleeper=clock.sleep, pace_sleeper=clock.sleep)
    assert leg["status"] == "sent"
    assert len(adapter.sends) == 1          # placeholder
    assert adapter.queued                   # interim queue edits
    assert adapter.edits[-1]["text"] == packet["final_text"]
    assert adapter.edits[-1]["buttons"]     # final markup rides


# ── reduced motion ──────────────────────────────────────────────

def test_reduced_motion_static_everywhere_same_facts():
    packet = _fest(reduced_motion=True)
    assert packet["reduced_motion"] is True
    assert packet["storyboard"]["choreography"]["travel_px"] == 0
    assert packet["storyboard"]["choreography"][
        "particle_count"] == 0
    wa = packet["legs"]["whatsapp"]
    assert wa["kind"] == "poster_plus_caption"
    assert "sticker" not in wa
    label = whatsapp_leg_label(packet)
    assert "reduced motion" in label
    assert "no animated sticker" in label
    assert "no live edit" in label
    # Same facts as the kinetic twin.
    kinetic = _fest()
    for fact in ("Empire Nights Festival", "Ada Waves",
                 "Tafawa Balewa Square"):
        assert fact in packet["final_text"]
        assert fact in kinetic["final_text"]
    # TG: exactly one static send, zero edits.
    fake = _FakeTransport()
    leg = deliver_telegram_live_edit(packet, fake.transport())
    assert leg["status"] == "sent"
    assert leg["kind"] == "static_final_send"
    assert leg["edits_attempted"] == 0
    assert len(fake.sends) == 1 and fake.edits == []
    assert fake.sends[0]["text"] == packet["final_text"]


def test_reduced_motion_photo_lane_still_poster(tmp_path):
    packet = _arena(reduced_motion=True)
    gateway = _FakeGateway()
    leg = deliver_whatsapp_motion_card(
        packet, chat="whatsapp:3@g.us", gateway=gateway,
        op_id="r1", lane=CardPhotoLane(), spool_dir=str(tmp_path))
    assert leg["status"] == "sent"
    assert leg["reduced_motion"] is True
    assert "reduced motion" in leg["wa_leg_label"]


# ── honest WA labelling / caps ──────────────────────────────────

def test_whatsapp_label_names_spec_and_no_live_edit():
    packet = _fest()
    wa = packet["legs"]["whatsapp"]
    assert wa["live_edit"] is False
    assert wa["sticker"]["format"] == "webp-spec"
    assert "no sticker bytes" in wa["sticker"]["status"]
    assert packet["wa_leg_label"] == wa["wa_leg_label"]
    assert "spec only" in packet["wa_leg_label"]
    assert "no live edit on WhatsApp" in packet["wa_leg_label"]
    assert any("no live edit" in gap for gap in wa["gaps"])


def test_button_caps_wa_list_and_tg_callback_omitted():
    many = [(f"festival:act{i}", f"Act {i}") for i in range(5)]
    packet = build_festival_card_packet(
        {**FEST, "buttons": many}, tenant="group-1", day=DAY,
        theme="neon", png_renderer=lambda spec: FAKE_PNG)
    wa = packet["legs"]["whatsapp"]
    assert wa["kind"] == "poster_plus_list"
    assert len(wa["rows"]) == 5
    long_id = "festival:" + "x" * 80
    packet2 = build_festival_card_packet(
        {**FEST, "buttons": [(long_id, "Long"),
                             ("festival:ok", "OK")]},
        tenant="group-1", day=DAY, theme="neon",
        png_renderer=lambda spec: FAKE_PNG)
    tg = packet2["legs"]["telegram"]
    assert tg["omitted_buttons"] == [long_id]   # listed, not cut
    flat = [b["callback_data"] for row in
            tg["reply_markup"]["inline_keyboard"] for b in row]
    assert flat == ["festival:ok"]


# ── integrator data: kinds pinned exactly ───────────────────────

def test_control_catalog_parity_kinds_exact():
    assert MOTION_KINDS == ("festival_card", "arena_moment_card")
    assert [e["kind"] for e in control_entries()] == list(
        MOTION_KINDS)
    assert [e["name"] for e in catalog_entries()] == list(
        MOTION_KINDS)
    for entry in control_entries():
        assert entry["control_arity"] == (0, None)
        assert entry["public"] is True
        assert "spec-only" in entry["help"]["what"] or \
            "spec only" in entry["help"]["what"]
    cells = parity_cells()
    assert len(cells) == 6
    for cell in cells:
        if cell["surface"] == "numbered":
            assert cell["status"] == "works"
        else:
            assert cell["status"] == "degraded"
            assert "not yet probed" in cell["note"]
    wa_notes = [c["note"] for c in cells
                if c["surface"] == "whatsapp"]
    assert all("no sticker bytes" in n for n in wa_notes)
    bundle = motion_wiring_bundle()
    assert bundle["control_kinds_needed"] == [
        "festival_card", "arena_moment_card"]
    assert bundle["fake_legs"] is True
    assert "owed" in bundle["live_proof"]


def test_parse_motion_args_and_actions():
    parsed = parse_motion_args(["lagos_pop", "reduced"],
                               allow_moment=True)
    assert parsed == {"theme": "lagos_pop", "moment": "",
                      "reduced_motion": True,
                      "accessible": False, "unknown": []}
    parsed = parse_motion_args(["champion", "bogus"],
                               allow_moment=True)
    assert parsed["moment"] == "champion"
    assert parsed["unknown"] == ["bogus"]
    parsed = parse_motion_args(["champion"])
    assert parsed["unknown"] == ["champion"]
    for actions in (festival_card_actions(),
                    arena_moment_card_actions()):
        assert {a["command"] for a in actions} <= set(MOTION_KINDS)
        assert any(a["args"] == "reduced" for a in actions)


def test_result_shape_and_runtime_note_seam():
    packet = _fest()
    result = motion_card_result(packet)
    assert result["ok"] is True
    assert result["card_art"] is packet
    assert result["command"] == "festival_card"
    assert result["raster_status"] == "png_ready"
    assert all(leg["status"] == "pending"
               for leg in result["delivery"])
    assert "spec only" in result["wa_leg_label"]
    # The exact shape runtime._arena_card_photo rewrites.
    note = motion_card_reply_note(packet)
    assert re.search(
        r"🖼 Card photo packet ready \([^)]*\); live "
        r"photo send not yet probed — caption \+ "
        r"buttons below work now\.", note)
