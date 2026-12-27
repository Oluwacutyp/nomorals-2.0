"""Tap-vs-deactivate TOCTOU + empty chat_key (live=False)."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.social.chat.ux_host import (
    handle_tap_message, send_ux_card)
from nomorals.tools.septorch import (
    septorch, septorch_query, ux_activation, ux_card,
    ux_host_plan)

ACTOR = "whatsapp:234800"
CHAT = "whatsapp:234800"


class FakeGateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, buttons=None):
        self.sent.append({"platform": platform, "text": text,
                          "buttons": buttons})
        return SimpleNamespace(ok=True, message_id="m1",
                               error="")


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player=ACTOR, store_path=self.store)
        septorch("deposit", player=ACTOR, actor=ACTOR,
                 amount=100000, store_path=self.store)

    def _env(self):
        out = septorch_query("shop", player=ACTOR, actor=ACTOR,
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        return ux_card(out, surface="whatsapp", actor=ACTOR,
                       scope="dm")

    def _armed(self, env=None):
        env = env or self._env()
        plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key=CHAT)
        self.assertTrue(plan["ok"], plan)
        act = ux_activation(
            ACTOR, ACTOR,
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key=CHAT,
            activate=True)
        self.assertTrue(act["ok"], act)
        return plan, plan["shown_button_ids"][0]

    def _state(self, bid):
        st = json.loads(Path(self.store).read_text())
        return st["ux_buttons"][bid]

    def _set_entry(self, bid, **kw):
        st = json.loads(Path(self.store).read_text())
        st["ux_buttons"][bid].update(kw)
        Path(self.store).write_text(json.dumps(st))

    def _tap(self, bid, chat_key=CHAT):
        return septorch("ux_tap_host", player=ACTOR,
                        actor=ACTOR, query=bid, scope="dm",
                        store_path=self.store,
                        chat_key=chat_key)

    def _deactivate(self, plan, bid, chat_key=CHAT):
        return ux_activation(
            ACTOR, ACTOR,
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": [bid]}),
            store_path=self.store, chat_key=chat_key,
            activate=False)

    def test_deactivate_first_refuses_tap(self):
        plan, bid = self._armed()
        off = self._deactivate(plan, bid)
        self.assertTrue(off["ok"], off)
        out = self._tap(bid)
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("executed"))

    def test_claim_first_refuses_deactivate_then_releases(self):
        plan, bid = self._armed()
        # Simulate a tap that claimed first (in-flight).
        self._set_entry(bid, state="tapping",
                        tap_claimed_at=int(time.time()),
                        tap_claim_nonce="other-tap")
        off = self._deactivate(plan, bid)
        self.assertFalse(off["ok"], off)
        self.assertEqual(off["refused"], [bid])
        self.assertEqual(self._state(bid)["state"], "tapping")
        # Concurrent second tap: in_progress, nothing executed.
        out = self._tap(bid)
        self.assertEqual(out.get("state"), "in_progress", out)
        self.assertFalse(out.get("executed"))
        # Host message must not lie "nothing charged".
        gw = FakeGateway()
        msg = SimpleNamespace(
            text=f"/septorch_tap {bid}", sender_id="234800",
            incoming=True, meta={},
            chat=SimpleNamespace(platform="whatsapp",
                                 kind="dm", key=CHAT))
        rec = handle_tap_message(gw, msg,
                                 store_path=self.store)
        self.assertEqual(rec["sent"], "in_progress")
        self.assertIn("wait", gw.sent[-1]["text"].lower())
        self.assertNotIn("nothing charged",
                         gw.sent[-1]["text"].lower())

    def test_stale_claim_reclaimed_and_deactivatable(self):
        plan, bid = self._armed()
        stale = int(time.time()) - 3600
        self._set_entry(bid, state="tapping",
                        tap_claimed_at=stale,
                        tap_claim_nonce="crashed")
        out = self._tap(bid)
        self.assertTrue(out["ok"], out)
        # Claim released back to active after execution.
        self.assertEqual(self._state(bid)["state"], "active")
        self.assertNotIn("tap_claim_nonce", self._state(bid))
        # Stale claim also deactivates.
        self._set_entry(bid, state="tapping",
                        tap_claimed_at=stale,
                        tap_claim_nonce="crashed2")
        off = self._deactivate(plan, bid)
        self.assertTrue(off["ok"], off)
        self.assertEqual(self._state(bid)["state"], "inactive")

    def test_concurrent_tap_and_deactivate_linearize(self):
        # Whichever wins, never both execute+deactivate-first:
        # if tap executed, deactivate must have refused or
        # landed after; final state inactive only via a
        # deactivate that reported flipped after release, or
        # active with deactivate refused. Run the race.
        for _ in range(6):
            self.setUp()
            plan, bid = self._armed()
            results = {}

            def do_tap():
                results["tap"] = self._tap(bid)

            def do_off():
                results["off"] = self._deactivate(plan, bid)

            ts = [threading.Thread(target=do_tap),
                  threading.Thread(target=do_off)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(30)
            tap, off = results["tap"], results["off"]
            if tap.get("executed"):
                # Claim won: deactivate refused the fresh
                # claim (or flipped only a released entry,
                # which requires tap already done — either
                # way execution preceded deactivation).
                self.assertIn(self._state(bid)["state"],
                              ("active", "inactive"))
            else:
                self.assertTrue(off["ok"], (tap, off))
                self.assertEqual(self._state(bid)["state"],
                                 "inactive")

    def test_empty_chat_key_host_plan_refused(self):
        env = self._env()
        for bad in ("", "   ", " whatsapp:234800",
                    "whatsapp:234 800", "x" * 300, 123):
            plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                                "whatsapp", "dm", self.store,
                                chat_key=bad)
            self.assertFalse(plan["ok"], (bad, plan))
            self.assertIn("chat_key", plan["error"])
        st = json.loads(Path(self.store).read_text())
        self.assertFalse(st.get("ux_buttons"))
        # Tool-door dry run still plans (registers nothing).
        dry = septorch("ux_plan", player=ACTOR, actor=ACTOR,
                       query=json.dumps(env), surface="whatsapp",
                       scope="dm", store_path=self.store)
        self.assertTrue(dry["ok"], dry)
        self.assertTrue(dry["dry_run"])

    def test_empty_chat_key_send_card_plain_fallback(self):
        gw = FakeGateway()
        chat = SimpleNamespace(platform="whatsapp", kind="dm",
                               chat_id="234800", key="")
        out = send_ux_card(gw, "whatsapp", chat, self._env()
                           and septorch_query(
                               "shop", player=ACTOR, actor=ACTOR,
                               surface="whatsapp", scope="dm",
                               store_path=self.store),
                           actor=ACTOR, scope="dm",
                           store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertTrue(out["fallback_sent"], out)
        self.assertTrue(gw.sent)
        self.assertTrue(all(not s["buttons"]
                            for s in gw.sent))

    def test_empty_tap_and_activation_keys_refuse(self):
        plan, bid = self._armed()
        for bad in ("", "whatsapp:other"):
            out = self._tap(bid, chat_key=bad)
            self.assertFalse(out["ok"], (bad, out))
            self.assertFalse(out.get("executed"))
            off = self._deactivate(plan, bid, chat_key=bad)
            self.assertFalse(off["ok"], (bad, off))
        self.assertEqual(self._state(bid)["state"], "active")
        # Exact key still works.
        self.assertTrue(self._tap(bid)["ok"])

    def test_empty_host_chat_entry_retired(self):
        plan, bid = self._armed()
        self._set_entry(bid, host_chat="")
        out = self._tap(bid)
        self.assertFalse(out["ok"], out)
        # Re-plan cannot adopt it into a chat.
        env = self._env()
        # Same envelope buttons may differ; re-plan the exact
        # registered payload envelope via a fresh plan of the
        # stored payload.
        entry = self._state(bid)
        env2 = {"lines": ["x"], "buttons": [
            {"id": bid, "label": entry.get("label", "Open"),
             "payload": entry["payload"],
             "expires_at": entry.get("expires_at")}]}
        replan = ux_host_plan(ACTOR, ACTOR, json.dumps(env2),
                              "whatsapp", "dm", self.store,
                              chat_key=CHAT)
        self.assertFalse(replan["ok"], replan)
        self.assertIn("retired", replan["error"])
        # Deactivate cleanup (safe direction) still works
        # with token+actor+valid chat key.
        off = self._deactivate(plan, bid)
        self.assertTrue(off["ok"], off)
        self.assertEqual(self._state(bid)["state"],
                         "inactive")

    def test_direct_tap_claims_and_releases(self):
        plan, bid = self._armed()
        payload = self._state(bid)["payload"]
        out = septorch("tap", player=ACTOR, actor=ACTOR,
                       query=json.dumps(payload), scope="dm",
                       store_path=self.store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(self._state(bid)["state"], "active")
        # Direct tap while claimed: in_progress.
        self._set_entry(bid, state="tapping",
                        tap_claimed_at=int(time.time()),
                        tap_claim_nonce="other")
        out2 = septorch("tap", player=ACTOR, actor=ACTOR,
                        query=json.dumps(payload), scope="dm",
                        store_path=self.store)
        self.assertEqual(out2.get("state"), "in_progress",
                         out2)


if __name__ == "__main__":
    unittest.main()
