"""UX consumer + identity bridge proof (fixture/local, not live)."""
import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    septorch, septorch_query, ux_activation, ux_host_plan)

class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player="ada", store_path=self.store)
    def test_ux_plan_whatsapp_ack_first_and_tap_host_once(self):
        out = septorch_query("shop", player="ada", actor="ada",
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        plan = ux_host_plan("ada", "ada",
                        json.dumps(out["ux"]),
                        "whatsapp", "dm", self.store,
                        chat_key="whatsapp:ada")
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["sends"][0]["kind"], "ack")
        card = plan["sends"][1]["payload"]["interactive"]
        btns = card["action"]["buttons"]
        self.assertLessEqual(len(btns), 3)
        self.assertTrue(all(len(b["reply"]["title"]) <= 20
                            for b in btns))
        self.assertEqual(plan["silent_drops"], 0)
        self.assertFalse(plan["live"])
        # two-phase: pending until host activates after send
        bid = btns[0]["reply"]["id"]
        pend = septorch("ux_tap_host", player="ada", actor="ada",
                        query=bid, scope="dm",
                        store_path=self.store,
                        chat_key="whatsapp:ada")
        self.assertFalse(pend["ok"], pend)
        act = ux_activation("ada", "ada",
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key="whatsapp:ada",
            activate=True)
        self.assertTrue(act["ok"], act)
        # tap first button by id only, twice: exactly once
        t1 = septorch("ux_tap_host", player="ada", actor="ada",
                      query=bid, scope="dm", store_path=self.store,
                      chat_key="whatsapp:ada")
        t2 = septorch("ux_tap_host", player="ada", actor="ada",
                      query=bid, scope="dm", store_path=self.store,
                      chat_key="whatsapp:ada")
        self.assertTrue(t1["ok"], t1)
        if t1.get("executed"):
            self.assertEqual(t2["state"], "already_done")
    def test_ux_plan_telegram_callback_id_only_cross_actor(self):
        out = septorch_query("balance", player="ada", actor="ada",
                             surface="telegram", scope="dm",
                             store_path=self.store)
        plan = septorch("ux_plan", player="ada", actor="ada",
                        query=json.dumps(out), surface="telegram",
                        scope="dm", store_path=self.store)
        rows = plan["sends"][-1]["payload"]["reply_markup"][
            "inline_keyboard"]
        cb = rows[0][0]["callback_data"]
        self.assertLessEqual(len(cb.encode()), 64)
        bad = septorch("ux_tap_host", player="mallory",
                       actor="mallory", query=cb, scope="dm",
                       store_path=self.store)
        self.assertFalse(bad["ok"])
        unknown = septorch("ux_tap_host", player="ada",
                           actor="ada", query="uxb_nope",
                           scope="dm", store_path=self.store)
        self.assertEqual(unknown["error_kind"], "not_found")
    def test_link_bridge_alias_preserves_record(self):
        septorch("deposit", player="ada", actor="ada",
                 amount=1000, store_path=self.store)
        begin = septorch("link_begin", player="ada", actor="ada",
                         target="whatsapp:234800", scope="dm",
                         store_path=self.store)
        self.assertTrue(begin["ok"], begin)
        wrong = septorch("link_redeem", player="whatsapp:234800",
                         actor="whatsapp:234800", target="ada",
                         query="AAAA-AAAA", scope="dm",
                         store_path=self.store)
        self.assertFalse(wrong["ok"])
        self.assertNotIn(begin["code"], json.dumps(wrong))
        ok = septorch("link_redeem", player="whatsapp:234800",
                      actor="whatsapp:234800", target="ada",
                      query=begin["code"], scope="dm",
                      op_id="link1", store_path=self.store)
        self.assertTrue(ok["ok"], ok)
        bal = septorch("balance", player="whatsapp:234800",
                       actor="whatsapp:234800",
                       store_path=self.store)
        self.assertTrue(bal["ok"], bal)
        # legacy record: starting 1,000,000 - 1,000 deposit wallet
        self.assertEqual(bal["wallet_ngn"], 999000)
        st = septorch("link_status", player="whatsapp:234800",
                      store_path=self.store)
        self.assertEqual(st["canonical_key"], "ada")
        again = septorch("link_begin", player="ada", actor="ada",
                         target="telegram:99", scope="dm",
                         store_path=self.store)
        self.assertEqual(again["error_kind"], "conflict")
        un = septorch("link_unlink", player="whatsapp:234800",
                      actor="whatsapp:234800", target="ada",
                      scope="dm", store_path=self.store)
        self.assertTrue(un["ok"], un)
    def test_link_refusals_group_nonempty_no_actor(self):
        g = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:1", scope="group",
                     store_path=self.store)
        self.assertFalse(g["ok"])
        septorch("join", player="whatsapp:555",
                 store_path=self.store)
        septorch("deposit", player="whatsapp:555",
                 actor="whatsapp:555", amount=500,
                 store_path=self.store)
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:555", scope="dm",
                     store_path=self.store)
        self.assertEqual(b["error_kind"], "conflict")
        b2 = septorch("link_begin", player="ada", actor="ada",
                      target="telegram:7", scope="dm",
                      store_path=self.store)
        noactor = septorch("link_redeem", player="telegram:7",
                           actor="", target="ada",
                           query=b2["code"], scope="dm",
                           store_path=self.store)
        self.assertFalse(noactor["ok"])
    def test_unlink_refused_after_post_link_activity(self):
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:9", scope="dm",
                     store_path=self.store)
        ok = septorch("link_redeem", player="whatsapp:9",
                      actor="whatsapp:9", target="ada",
                      query=b["code"], scope="dm",
                      store_path=self.store)
        self.assertEqual(ok["trust_root"][:17],
                         "operator-attested")
        septorch("deposit", player="whatsapp:9",
                 actor="whatsapp:9", amount=10,
                 store_path=self.store)
        un = septorch("link_unlink", player="whatsapp:9",
                      actor="whatsapp:9", target="ada",
                      scope="dm", store_path=self.store)
        self.assertEqual(un["error_kind"], "conflict")
    def test_wa_truncated_label_collision_falls_back(self):
        import hashlib as _h
        def _btn(label, nonce):
            body = {"action": "balance", "params": {},
                    "actor": "ada", "scope": "dm",
                    "issued_at": int(__import__("time").time()),
                    "nonce": nonce}
            bid = "uxb_" + _h.sha256(json.dumps(
                body, sort_keys=True).encode()).hexdigest()[:16]
            return {"id": bid, "label": label,
                    "payload": {**body, "id": bid,
                                "expires_at": None}}
        env = {"lines": ["pick"], "feedback": {},
               "buttons": [
                   _btn("Confirm trainall x100 total one", "a"),
                   _btn("Confirm trainall x100 total two", "b")]}
        plan = septorch("ux_plan", player="ada", actor="ada",
                        query=json.dumps(env), surface="whatsapp",
                        scope="dm", store_path=self.store)
        self.assertTrue(any("collide" in w
                            for w in plan["warnings"]))
        self.assertEqual(plan["sends"][-1]["payload"]["type"],
                         "text")
if __name__ == "__main__":
    unittest.main()
