"""Wave 52 builder C: card PNG photo send lane.

Packet PNG bytes -> gateway send_file / adapter send_photo /
send_media fake legs, exactly-once dedupe per inbound message
id, caption + buttons attached, SVG/text fallback honest when
raster is unavailable/corrupt or the route fails, runtime
_arena_reply media head, parity cells degraded until live
proof.  Isolated: tmp spool dirs, fresh claim lanes, fake
routes only — no network, no live send.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import os
import tempfile
import types
import unittest

LAND = {"name": "Victoria Island", "tier": "prime",
        "plots_total": 40, "plots_sold": 31,
        "list_price": 50000, "your_price": 62000,
        "duty_note": "18% anti-monopoly"}


def _packet():
    from nomorals.designux.card_atelier import (
        build_card_packet, land_card_art, pillow_status)
    if not pillow_status()["available"]:
        raise unittest.SkipTest("Pillow unavailable")
    return build_card_packet(land_card_art(
        LAND, theme="neon",
        buttons=[("lc_buy", "🛒 Buy"), ("districts", "🗺 Districts")]))


class _FakeGateway:
    def __init__(self, fail=False, refuse=False):
        self.calls = []
        self.fail = fail
        self.refuse = refuse

    def send_file(self, platform, chat, path, *, caption="",
                  kind="", name="", buttons=None, send_id=""):
        self.calls.append({
            "platform": platform, "chat": chat, "path": path,
            "caption": caption, "kind": kind, "name": name,
            "buttons": buttons, "send_id": send_id})
        if self.fail:
            raise RuntimeError("bridge down")
        if self.refuse:
            return types.SimpleNamespace(
                ok=False, error="media rejected", message_id="")
        return types.SimpleNamespace(
            ok=True, error="", message_id="photo-1")


class _FakePhotoAdapter:
    def __init__(self):
        self.calls = []

    def send_photo(self, chat, path, *, caption="", buttons=None):
        self.calls.append({"chat": chat, "path": path,
                           "caption": caption,
                           "buttons": buttons})
        return {"ok": True, "message_id": "tg-photo-1"}


class _FakeMediaAdapter:
    def __init__(self):
        self.calls = []

    def send_media(self, chat, media, *, caption="",
                   buttons=None, parse_mode=""):
        self.calls.append({"chat": chat, "media": media,
                           "caption": caption,
                           "buttons": buttons})
        return types.SimpleNamespace(
            ok=True, error="", message_id="wa-media-1")


class _LaneCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.spool = os.path.join(self._tmp.name, "spool")
        from nomorals.arena.card_photo_lane import CardPhotoLane
        self.lane = CardPhotoLane()
        self.packet = _packet()

    def deliver(self, packet=None, **kw):
        from nomorals.arena.card_photo_lane import (
            deliver_card_photo)
        kw.setdefault("lane", self.lane)
        kw.setdefault("spool_dir", self.spool)
        return deliver_card_photo(
            packet if packet is not None else self.packet, **kw)


class GatewayLegTests(_LaneCase):
    def test_whatsapp_gateway_photo_caption_buttons_dedupe(self):
        gw = _FakeGateway()
        leg = self.deliver(
            surface="whatsapp", chat="whatsapp:123@g.us",
            gateway=gw, platform="whatsapp", op_id="m1")
        self.assertEqual(leg["status"], "sent")
        self.assertEqual(leg["verb"], "gateway.send_file")
        self.assertEqual(leg["message_id"], "photo-1")
        self.assertEqual(len(gw.calls), 1)
        call = gw.calls[0]
        self.assertEqual(call["kind"], "image")
        self.assertEqual(call["caption"],
                         self.packet["caption"])
        flat = [pair for row in call["buttons"] for pair in row]
        self.assertEqual([d for _l, d in flat],
                         ["arena:lc_buy", "arena:districts"])
        self.assertTrue(call["send_id"].startswith("card-photo:"))
        with open(call["path"], "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            self.packet["image"]["sha256"])
        # redelivery of the same request: deduped, no 2nd call
        again = self.deliver(
            surface="whatsapp", chat="whatsapp:123@g.us",
            gateway=gw, platform="whatsapp", op_id="m1")
        self.assertEqual(again["status"], "deduped")
        self.assertEqual(len(gw.calls), 1)
        # asking again (new message id) is a new photo
        fresh = self.deliver(
            surface="whatsapp", chat="whatsapp:123@g.us",
            gateway=gw, platform="whatsapp", op_id="m2")
        self.assertEqual(fresh["status"], "sent")
        self.assertEqual(len(gw.calls), 2)
        # same card spooled once, content-addressed
        self.assertEqual(gw.calls[0]["path"], gw.calls[1]["path"])

    def test_telegram_send_photo_and_wa_send_media_verbs(self):
        tg = _FakePhotoAdapter()
        leg = self.deliver(
            surface="telegram-bot", chat="telegram-bot:-100",
            adapter=tg, op_id="t1",
            buttons=[[("🛒 Buy", "/ix:bound1")]])
        self.assertEqual(leg["status"], "sent")
        self.assertEqual(leg["verb"], "adapter.send_photo")
        self.assertEqual(tg.calls[0]["buttons"],
                         [[("🛒 Buy", "/ix:bound1")]])
        self.assertEqual(tg.calls[0]["caption"],
                         self.packet["caption"])

        wa = _FakeMediaAdapter()
        leg = self.deliver(
            surface="whatsapp", chat="whatsapp:9@g.us",
            adapter=wa, op_id="w1")
        self.assertEqual(leg["status"], "sent")
        self.assertEqual(leg["verb"], "adapter.send_media")
        media = wa.calls[0]["media"]
        self.assertEqual(media.kind, "image")
        self.assertEqual(media.mime, "image/png")
        self.assertTrue(media.path.endswith(".png"))


class FallbackTests(_LaneCase):
    def test_raster_unavailable_svg_text_fallback_no_route_call(self):
        packet = copy.deepcopy(self.packet)
        packet["raster_status"] = (
            "raster_unavailable: Pillow missing, SVG + text only")
        packet["image"] = {
            "format": "svg",
            "b64": base64.b64encode(
                packet["svg"].encode()).decode(),
            "sha256": hashlib.sha256(
                packet["svg"].encode()).hexdigest()}
        gw = _FakeGateway()
        leg = self.deliver(packet, surface="whatsapp",
                           chat="whatsapp:1", gateway=gw,
                           op_id="m1")
        self.assertEqual(leg["status"], "fallback")
        self.assertIn("raster_unavailable", leg["reason"])
        self.assertEqual(gw.calls, [])
        fb = leg["fallback"]
        self.assertEqual(fb["kind"], "svg_text")
        self.assertTrue(fb["svg_available"])
        self.assertIn("1.", fb["text"])  # numbered picks ride

    def test_corrupt_png_never_sent(self):
        for mutate, needle in (
                (lambda p: p["image"].update(
                    sha256="0" * 64), "sha256"),
                (lambda p: p["image"].update(b64=base64.b64encode(
                    b"not a png").decode()), "not a PNG"),
                (lambda p: p["image"].update(b64="!!!"),
                 "undecodable")):
            packet = copy.deepcopy(self.packet)
            mutate(packet)
            gw = _FakeGateway()
            leg = self.deliver(packet, surface="telegram",
                               chat="telegram:1", gateway=gw,
                               op_id="x")
            self.assertEqual(leg["status"], "fallback", needle)
            self.assertIn(needle, leg["reason"])
            self.assertEqual(gw.calls, [])

    def test_route_failure_fallback_claim_kept(self):
        gw = _FakeGateway(fail=True)
        leg = self.deliver(surface="whatsapp", chat="whatsapp:2",
                           gateway=gw, op_id="m9")
        self.assertEqual(leg["status"], "fallback")
        self.assertIn("bridge down", leg["reason"])
        self.assertTrue(leg["fallback"]["svg_available"])
        # redelivery stands down: text fallback already answered,
        # no second photo attempt beside it
        again = self.deliver(surface="whatsapp",
                             chat="whatsapp:2", gateway=gw,
                             op_id="m9")
        self.assertEqual(again["status"], "deduped")
        self.assertEqual(len(gw.calls), 1)

        refusing = _FakeGateway(refuse=True)
        leg = self.deliver(surface="telegram", chat="telegram:2",
                           gateway=refusing, op_id="m10")
        self.assertEqual(leg["status"], "fallback")
        self.assertIn("media rejected", leg["reason"])

    def test_no_route_pending_then_real_route_sends(self):
        leg = self.deliver(surface="whatsapp", chat="whatsapp:3",
                           op_id="m11")
        self.assertEqual(leg["status"], "pending")
        self.assertIn("no photo route", leg["reason"])
        gw = _FakeGateway()
        leg = self.deliver(surface="whatsapp", chat="whatsapp:3",
                           gateway=gw, op_id="m11")
        self.assertEqual(leg["status"], "sent")
        self.assertEqual(len(gw.calls), 1)

    def test_media_head_ready_deduped_and_surface_fallback(self):
        from nomorals.arena.card_photo_lane import (
            card_photo_media_head, photo_lane_note)
        media, leg = card_photo_media_head(
            self.packet, surface="telegram-personal",
            chat="telegram-personal:-5", op_id="a1",
            lane=self.lane, spool_dir=self.spool)
        self.assertEqual(leg["status"], "ready")
        self.assertEqual(media["kind"], "image")
        self.assertTrue(os.path.exists(media["path"]))
        self.assertTrue(media["caption"])  # short headline
        self.assertIn("rides this reply", photo_lane_note(leg))
        media2, leg2 = card_photo_media_head(
            self.packet, surface="telegram-personal",
            chat="telegram-personal:-5", op_id="a1",
            lane=self.lane, spool_dir=self.spool)
        self.assertIsNone(media2)
        self.assertEqual(leg2["status"], "deduped")
        self.assertIn("already went", photo_lane_note(leg2))
        media3, leg3 = card_photo_media_head(
            self.packet, surface="sms", chat="sms:1", op_id="a2",
            lane=self.lane, spool_dir=self.spool)
        self.assertIsNone(media3)
        self.assertEqual(leg3["status"], "fallback")
        self.assertIn("No card photo", photo_lane_note(leg3))


class RuntimeReplyTests(_LaneCase):
    def _runtime(self):
        from nomorals.agents.partner.runtime import PartnerRuntime
        rt = PartnerRuntime.__new__(PartnerRuntime)
        rt.context = types.SimpleNamespace(settings=types.SimpleNamespace(
            home_path=self._tmp.name))
        return rt

    def _result(self):
        return types.SimpleNamespace(
            duplicate=False, tenant="whatsapp:777@g.us",
            member="ada",
            reply=("🏞 Victoria Island land card\n"
                   "🖼 Card photo packet ready (png_ready); live "
                   "photo send not yet probed — caption + "
                   "buttons below work now.\n\n"
                   "1. 🛒 Buy\n2. 🗺 Districts"),
            menu={"buttons": [{"title": "🛒 Buy"},
                              {"title": "🗺 Districts"}]},
            result={
                "menu": "land_card",
                "menu_actions": [
                    {"id": "lc_buy", "label": "🛒 Buy",
                     "command": "arena_buyland"},
                    {"id": "districts", "label": "🗺 Districts",
                     "command": "arena_districts"}],
                "card_art": self.packet,
                "raster_status": "png_ready"})

    def test_arena_reply_carries_photo_head_and_bound_buttons(self):
        rt = self._runtime()
        out = rt._arena_reply(self._result(),
                              "whatsapp:777@g.us",
                              message_id="wave52-m1")
        self.assertTrue(out.media)
        self.assertEqual(out.media["kind"], "image")
        self.assertTrue(os.path.exists(out.media["path"]))
        self.assertIn("card-photos", out.media["path"])
        flat = [pair for row in out.buttons for pair in row]
        self.assertEqual(len(flat), 2)
        self.assertTrue(all(d.startswith("ix:")
                            for _l, d in flat), flat)
        self.assertIn("photo rides this reply", out.text)
        self.assertNotIn("not yet probed — caption", out.text)
        # same inbound id again: no second photo, honest note,
        # caption + buttons + numbered still ride
        out2 = rt._arena_reply(self._result(),
                               "whatsapp:777@g.us",
                               message_id="wave52-m1")
        self.assertIsNone(out2.media)
        self.assertIn("already went", out2.text)
        self.assertTrue(out2.buttons)
        self.assertIn("1. 🛒 Buy", out2.text)


class ParityHonestyTests(unittest.TestCase):
    def test_parity_cells_degraded_lane_named(self):
        from nomorals.arena.card_delivery import (
            card_integrator_bundle, parity_cells)
        cells = parity_cells()
        for cell in cells:
            if cell["surface"] == "numbered":
                self.assertEqual(cell["status"], "works")
            else:
                self.assertEqual(cell["status"], "degraded")
                self.assertIn("photo send lane wired",
                              cell["note"])
                self.assertIn("not yet probed", cell["note"])
        bundle = card_integrator_bundle()
        self.assertIn("card_photo_lane", bundle["photo_lane"])
        self.assertIn("owed", bundle["live_proof"])

    def test_surface_parity_and_wa_route_cells(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        for kind, surface in (
                ("arena_land_card", "whatsapp-group"),
                ("arena_rich_list_card", "telegram-public"),
                ("arena_tournament_card", "telegram-personal")):
            cell = matrix.cell(kind, surface)
            self.assertEqual(cell.verdict.value, "degraded",
                             (kind, surface))
            self.assertIn("photo send lane is wired",
                          cell.reason)
        for cell in wa_routes.arena_wa_card_cells():
            if cell["verdict"] == "degraded":
                self.assertIn("photo lane wired", cell["reason"])
                self.assertIn("not probed", cell["reason"])
        route = wa_routes.arena_wa_route("arena_land_card")
        self.assertEqual(
            route["render"],
            "photo+caption+buttons_or_list+numbered")
        self.assertIn("live photo/tap proof owed",
                      route["fallback"])


if __name__ == "__main__":
    unittest.main()
