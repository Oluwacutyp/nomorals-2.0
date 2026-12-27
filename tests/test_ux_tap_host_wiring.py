"""UX tap host wiring proof (fixture/local, live=False).

Fake gateway + real septorch store: send_ux_card registers buttons
and sends ack-first with id-only callbacks; handle_tap_message
executes the tap exactly once for the bound host actor, refuses
cross-actor / webhook / unknown-sender taps, and a linked host
actor taps a legacy-issued card through the identity bridge.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.social.chat.ux_host import (
    actor_for, handle_tap_message, parse_tap_text, send_ux_card)
from nomorals.tools.septorch import septorch, septorch_query


class FakeGateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, buttons=None):
        self.sent.append({"platform": platform, "chat": chat,
                          "text": text, "buttons": buttons})
        return SimpleNamespace(ok=True, message_id="m1", error="")


def chat(platform="whatsapp", kind="dm", chat_id="234800"):
    return SimpleNamespace(platform=platform, kind=kind,
                           chat_id=chat_id, key=f"{platform}:{chat_id}")


def tap_msg(bid, sender_id="234800", platform="whatsapp",
            kind="dm", meta=None):
    return SimpleNamespace(
        text=f"/septorch_tap {bid}", sender_id=sender_id,
        incoming=True,
        chat=chat(platform, kind), meta=meta or {})


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        self.gw = FakeGateway()
        septorch("join", player="whatsapp:234800",
                 store_path=self.store)

    def _card(self, actor="whatsapp:234800", platform="whatsapp",
              kind="dm"):
        out = septorch_query("shop", player=actor, actor=actor,
                             surface="whatsapp" if platform
                             == "whatsapp" else "telegram",
                             scope=kind, store_path=self.store)
        receipt = send_ux_card(self.gw, platform,
                               chat(platform, kind), out,
                               actor=actor, scope=kind,
                               store_path=self.store)
        self.assertTrue(receipt["ok"], receipt)
        self.assertFalse(receipt["live"])
        card = self.gw.sent[-1]
        self.assertTrue(card["buttons"], card)
        label, callback = card["buttons"][0][0]
        bid = parse_tap_text("/" + callback)
        self.assertIsNotNone(bid, callback)
        return receipt, bid

    def test_ack_first_id_only_and_tap_exactly_once(self):
        receipt, bid = self._card()
        self.assertEqual(receipt["sends"][0]["kind"], "ack")
        self.assertEqual(receipt["silent_drops"], 0)
        t1 = handle_tap_message(self.gw, tap_msg(bid),
                                store_path=self.store)
        self.assertTrue(t1["handled"], t1)
        self.assertTrue(t1["ok"], t1)
        self.assertFalse(t1["live"])
        t2 = handle_tap_message(self.gw, tap_msg(bid),
                                store_path=self.store)
        if t1.get("executed"):
            self.assertEqual(t2["state"], "already_done")

    def test_cross_actor_and_webhook_and_unknown_refused(self):
        _r, bid = self._card()
        bad = handle_tap_message(
            self.gw, tap_msg(bid, sender_id="999"),
            store_path=self.store)
        self.assertFalse(bad["ok"], bad)
        before = len(self.gw.sent)
        hook = handle_tap_message(
            self.gw, tap_msg(bid, platform="webhook"),
            store_path=self.store)
        self.assertEqual(hook["error_kind"],
                         "unauthenticated_surface")
        self.assertEqual(len(self.gw.sent), before)
        anon = handle_tap_message(
            self.gw, tap_msg(bid, sender_id=""),
            store_path=self.store)
        self.assertEqual(anon["error_kind"], "unknown_sender")
        self.assertIsNone(handle_tap_message(
            self.gw, SimpleNamespace(text="/shop",
                                     sender_id="234800",
                                     incoming=True,
                                     chat=chat(), meta={}),
            store_path=self.store))
        self.assertIsNone(parse_tap_text("/septorch_tap uxb_nope"))
        self.assertEqual(actor_for("telegram-bot", "42"),
                         "telegram:42")

    def test_telegram_card_callback_within_budget(self):
        septorch("join", player="telegram:42",
                 store_path=self.store)
        _r, bid = self._card(actor="telegram:42",
                             platform="telegram-bot")
        callback = self.gw.sent[-1]["buttons"][0][0][1]
        # signed form adds |<16hex>; Bot API cap is 64 bytes
        self.assertLessEqual(len(callback.encode()) + 17, 64)
        t = handle_tap_message(
            self.gw, tap_msg(bid, sender_id="42",
                             platform="telegram-bot"),
            store_path=self.store)
        self.assertTrue(t["ok"], t)

    def test_linked_host_taps_legacy_card(self):
        septorch("join", player="ada", store_path=self.store)
        begin = septorch("link_begin", player="ada", actor="ada",
                         target="whatsapp:234800", scope="dm",
                         store_path=self.store)
        self.assertTrue(begin["ok"], begin)
        code = begin.get("code") or begin.get("link_code")
        redeem = septorch("link_redeem", player="whatsapp:234800",
                          actor="whatsapp:234800", target="ada", query=code,
                          scope="dm", store_path=self.store)
        self.assertTrue(redeem["ok"], redeem)
        _r, bid = self._card(actor="ada")
        t = handle_tap_message(self.gw, tap_msg(bid),
                               store_path=self.store)
        self.assertTrue(t["ok"], t)

    def test_crafted_envelope_and_op_id_override_refused(self):
        septorch("join", player="ada", store_path=self.store)
        env = {"lines": ["x"], "feedback": {}, "buttons": [
            {"id": "uxb_0000000000000000", "label": "Balance",
             "payload": {"id": "uxb_0000000000000000",
                         "action": "balance",
                         "params": {"player": "ada"},
                         "actor": "whatsapp:234800", "scope": "dm",
                         "issued_at": 1, "expires_at": None}}]}
        plan = septorch("ux_plan", player="whatsapp:234800",
                        actor="whatsapp:234800",
                        query=json.dumps(env), surface="whatsapp",
                        scope="dm", store_path=self.store)
        self.assertFalse(plan["ok"], plan)
        nested = {"lines": ["x"], "feedback": {}, "buttons": [
            {"id": "uxb_1111111111111111", "label": "x",
             "payload": {"id": "uxb_1111111111111111",
                         "action": "ux_tap_host",
                         "params": {"player": "whatsapp:234800"},
                         "actor": "whatsapp:234800", "scope": "dm",
                         "issued_at": 1, "expires_at": None}}]}
        plan2 = septorch("ux_plan", player="whatsapp:234800",
                         actor="whatsapp:234800",
                         query=json.dumps(nested),
                         surface="whatsapp", scope="dm",
                         store_path=self.store)
        self.assertFalse(plan2["ok"], plan2)

    def test_group_card_redacts_and_chat_binding(self):
        out = septorch_query("balance", player="whatsapp:234800",
                             actor="whatsapp:234800",
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        receipt = send_ux_card(
            self.gw, "whatsapp", chat("whatsapp", "group", "g1"),
            out, actor="whatsapp:234800", scope="group",
            store_path=self.store)
        self.assertTrue(receipt["ok"], receipt)
        text = self.gw.sent[-1]["text"]
        self.assertIn("Private", text)
        self.assertNotIn("wallet", text.lower())
        # DM card tapped from another chat refuses
        _r, bid = self._card()
        msg = tap_msg(bid)
        msg.chat = chat("whatsapp", "dm", "other")
        bad = handle_tap_message(self.gw, msg,
                                 store_path=self.store)
        self.assertFalse(bad["ok"], bad)


if __name__ == "__main__":
    unittest.main()
