"""UX producer + two-phase activation proof (local, live=False).

Pending buttons are untappable until the host activates with the
plan token after a card-send ok verdict; card failure deactivates;
wrong token/actor/chat refused; deactivated never reactivates.
Producer stash shape: septorch result with ux envelope in meta is
what the gateway auto-sends (gateway wiring proven by source
anchor + send_ux_card receipt here, live walk owed).
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.social.chat.ux_host import (
    handle_tap_message, parse_tap_text, send_ux_card)
from nomorals.tools.septorch import (
    septorch, septorch_query, ux_activation)


class FakeGateway:
    def __init__(self, fail_card=False):
        self.sent = []
        self.fail_card = fail_card

    def send(self, platform, chat, text, buttons=None):
        self.sent.append({"platform": platform, "text": text,
                          "buttons": buttons})
        if self.fail_card and buttons:
            return SimpleNamespace(ok=False, message_id="",
                                   error="adapter down")
        return SimpleNamespace(ok=True, message_id="m1", error="")


def chat(platform="whatsapp", kind="dm", chat_id="234800"):
    return SimpleNamespace(platform=platform, kind=kind,
                           chat_id=chat_id,
                           key=f"{platform}:{chat_id}")


def tap_msg(bid, sender_id="234800"):
    return SimpleNamespace(
        text=f"/septorch_tap {bid}", sender_id=sender_id,
        incoming=True, chat=chat(), meta={})


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player="whatsapp:234800",
                 store_path=self.store)

    def _result(self):
        return septorch_query(
            "shop", player="whatsapp:234800",
            actor="whatsapp:234800", surface="whatsapp",
            scope="dm", store_path=self.store)

    def test_pending_untappable_until_activate(self):
        out = self._result()
        self.assertIn("ux", out)
        from nomorals.tools.septorch import ux_card
        env = ux_card(out, surface="whatsapp",
                      actor="whatsapp:234800", scope="dm")
        from nomorals.tools.septorch import ux_host_plan
        plan = ux_host_plan(
            "whatsapp:234800", "whatsapp:234800",
            json.dumps(env), "whatsapp", "dm",
            self.store, chat_key="whatsapp:234800")
        self.assertTrue(plan["ok"], plan)
        bid = plan["shown_button_ids"][0]
        gw = FakeGateway()
        # pending: typed id executes nothing
        t = handle_tap_message(gw, tap_msg(bid),
                               store_path=self.store)
        self.assertFalse(t["ok"], t)
        self.assertFalse(t.get("executed"), t)
        # wrong token refused
        bad = ux_activation("whatsapp:234800", "whatsapp:234800",
            query=json.dumps({"token": "nope",
                              "button_ids": [bid]}),
            store_path=self.store, chat_key="whatsapp:234800",
            activate=True)
        self.assertFalse(bad["ok"], bad)
        # wrong actor refused even with token
        bad2 = ux_activation("whatsapp:999", "whatsapp:999",
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": [bid]}),
            store_path=self.store, chat_key="whatsapp:234800",
            activate=True)
        self.assertFalse(bad2["ok"], bad2)
        # right token+actor+chat activates; tap then works
        ok = ux_activation("whatsapp:234800", "whatsapp:234800",
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key="whatsapp:234800",
            activate=True)
        self.assertTrue(ok["ok"], ok)
        t2 = handle_tap_message(gw, tap_msg(bid),
                                store_path=self.store)
        self.assertTrue(t2["ok"], t2)
        self.assertFalse(t2["live"])

    def test_card_failure_deactivates(self):
        gw = FakeGateway(fail_card=True)
        receipt = send_ux_card(
            gw, "whatsapp", chat(), self._result(),
            actor="whatsapp:234800", scope="dm",
            store_path=self.store)
        self.assertFalse(receipt["ok"], receipt)
        self.assertFalse(receipt["card_ok"], receipt)
        self.assertEqual(receipt["activation"]["action"],
                         "ux_deactivate")
        self.assertTrue(receipt["activation"]["ok"], receipt)
        # definite card failure plain-fallbacks; bid from
        # the failed card send, fallback carries no buttons
        self.assertTrue(receipt["fallback_sent"], receipt)
        _card = [x for x in gw.sent if x["buttons"]][-1]
        bid = parse_tap_text(
            "/" + _card["buttons"][0][0][1])
        t = handle_tap_message(FakeGateway(), tap_msg(bid),
                               store_path=self.store)
        self.assertFalse(t["ok"], t)
        self.assertFalse(t.get("executed"), t)

    def test_card_ok_activates_and_producer_shape(self):
        gw = FakeGateway()
        result = self._result()
        # producer stash predicate shape (brain meta contract)
        self.assertTrue(result.get("action"))
        self.assertIsInstance(result.get("ux"), dict)
        self.assertIs(result.get("real_money"), False)
        receipt = send_ux_card(
            gw, "whatsapp", chat(), result,
            actor="whatsapp:234800", scope="dm",
            store_path=self.store)
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual(receipt["activation"]["action"],
                         "ux_activate")
        self.assertTrue(receipt["activation"]["flipped"],
                        receipt)
        bid = parse_tap_text(
            "/" + gw.sent[-1]["buttons"][0][0][1])
        t = handle_tap_message(gw, tap_msg(bid),
                               store_path=self.store)
        self.assertTrue(t["ok"], t)

    def test_deactivated_never_reactivates(self):
        out = self._result()
        from nomorals.tools.septorch import ux_card
        env = ux_card(out, surface="whatsapp",
                      actor="whatsapp:234800", scope="dm")
        from nomorals.tools.septorch import ux_host_plan
        plan = ux_host_plan(
            "whatsapp:234800", "whatsapp:234800",
            json.dumps(env), "whatsapp", "dm",
            self.store, chat_key="whatsapp:234800")
        q = json.dumps({"token": plan["activation_token"],
                        "button_ids": plan["shown_button_ids"]})
        off = ux_activation("whatsapp:234800", "whatsapp:234800", query=q,
                       store_path=self.store,
                       chat_key="whatsapp:234800", activate=False)
        self.assertTrue(off["ok"], off)
        on = ux_activation("whatsapp:234800", "whatsapp:234800", query=q,
                      store_path=self.store,
                      chat_key="whatsapp:234800", activate=True)
        self.assertFalse(on["ok"], on)
        self.assertEqual(on["flipped"], [])
        # activation is not a dispatchable septorch action
        disp = septorch("ux_activate", player="whatsapp:234800",
                        actor="whatsapp:234800", query=q,
                        store_path=self.store)
        self.assertFalse(disp.get("ok"), disp)
        # crafted tap payload without active registry entry
        env2 = plan["sends"][-1]
        crafted = septorch(
            "tap", player="whatsapp:234800",
            actor="whatsapp:234800",
            query=json.dumps(
                {"id": plan["shown_button_ids"][0],
                 "action": "balance", "params": {},
                 "actor": "whatsapp:234800", "scope": "dm"}),
            store_path=self.store)
        self.assertFalse(crafted.get("ok"), crafted)


if __name__ == "__main__":
    unittest.main()
