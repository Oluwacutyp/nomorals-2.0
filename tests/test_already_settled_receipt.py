"""already_settled/joined finish receipt (live=False).

Settled duel/war/tourney and already-joined join/rally
returned bare ok: no receipt, no op record, so the same
op_id stayed reusable for a different payload and the
outcome left no ledger trace. All five now finish with
receipt + intent/id binding.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import septorch


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        for who in ("ada", "bob", "cy", "di"):
            septorch("join", player=who,
                     store_path=self.store)

    def state(self):
        return json.loads(self.real.read_text())

    def wallet(self, who="ada"):
        return self.state()["players"][who]["wallet_kobo"]

    def duel_settled(self):
        r = septorch("ranked_challenge", player="ada",
                     target="bob", amount=10000,
                     store_path=self.store)
        did = r["duel_id"]
        septorch("ranked_accept", player="bob", item=did,
                 store_path=self.store)
        septorch("ranked_surrender", player="ada",
                 item=did, store_path=self.store)
        return did

    def clans(self):
        septorch("clan_create", player="ada", clan="Alpha",
                 store_path=self.store)
        septorch("clan_create", player="cy", clan="Beta",
                 store_path=self.store)
        septorch("clan_join", player="bob", clan="Alpha",
                 store_path=self.store)
        septorch("clan_join", player="di", clan="Beta",
                 store_path=self.store)
        septorch("clan_deposit", player="ada",
                 amount=500000, store_path=self.store)
        septorch("clan_deposit", player="cy",
                 amount=500000, store_path=self.store)

    def test_join_already_joined_receipt(self):
        before = self.wallet()
        led = len(self.state()["ledger"])
        r = septorch("join", player="ada", op_id="op-j1",
                     store_path=self.store)
        self.assertTrue(r.get("already_joined"), r)
        self.assertTrue(r.get("receipt_hash"), r)
        self.assertEqual(len(self.state()["ledger"]),
                         led + 1)
        self.assertEqual(self.wallet(), before)

    def test_join_op_reuse_conflicts(self):
        septorch("join", player="ada", op_id="op-j2",
                 store_path=self.store)
        # op key is action-scoped; same-action different
        # payload must conflict, not execute
        before = self.wallet()
        r = septorch("join", player="ada", op_id="op-j2",
                     amount=500, store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "conflict", r)
        self.assertEqual(self.wallet(), before)

    def test_join_replay_dedupes(self):
        r1 = septorch("join", player="ada", op_id="op-j3",
                      store_path=self.store)
        led = len(self.state()["ledger"])
        r2 = septorch("join", player="ada", op_id="op-j3",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2["receipt_hash"],
                         r1["receipt_hash"])
        self.assertEqual(len(self.state()["ledger"]), led)

    def test_duel_already_settled_receipt(self):
        did = self.duel_settled()
        before = self.wallet()
        led = len(self.state()["ledger"])
        r = septorch("ranked_settle", player="ada",
                     item=did, op_id="op-d1",
                     store_path=self.store)
        self.assertTrue(r.get("already_settled"), r)
        self.assertTrue(r.get("receipt_hash"), r)
        self.assertEqual(r.get("intent_source"), "named")
        self.assertEqual(len(self.state()["ledger"]),
                         led + 1)
        self.assertEqual(self.wallet(), before)
        entry = self.state()["ledger"][-1]
        self.assertEqual(entry["detail"]["duel_id"], did)
        self.assertTrue(
            entry["detail"]["already_settled"])

    def test_duel_settle_replay_dedupes_intent(self):
        did = self.duel_settled()
        r1 = septorch("ranked_settle", player="ada",
                      item=did, op_id="op-d2",
                      store_path=self.store)
        r2 = septorch("ranked_settle", player="ada",
                      item=did, op_id="op-d2",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2["receipt_hash"],
                         r1["receipt_hash"])
        self.assertEqual(r2.get("intent_source"),
                         "named")
        self.assertEqual(r2.get("duel_id"), did)

    def test_duel_settle_op_reuse_conflicts(self):
        did = self.duel_settled()
        septorch("ranked_settle", player="ada", item=did,
                 op_id="op-d3", store_path=self.store)
        before = self.wallet()
        r = septorch("ranked_settle", player="ada",
                     item=did, amount=999,
                     op_id="op-d3", store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "conflict", r)
        self.assertEqual(self.wallet(), before)

    def test_duel_settle_unnamed_settled_not_open(self):
        # unnamed resolves open only: a settled duel is
        # not silently substituted, and no receipt mints
        self.duel_settled()
        led = len(self.state()["ledger"])
        r = septorch("ranked_settle", player="ada",
                     op_id="op-d4",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "not_found", r)
        self.assertEqual(len(self.state()["ledger"]), led)

    def test_war_already_settled_receipt(self):
        self.clans()
        r = septorch("war_declare", player="ada",
                     clan="Beta", amount=100000,
                     store_path=self.store)
        wid = r["war"]["war_id"]
        septorch("war_accept", player="cy", item=wid,
                 store_path=self.store)
        septorch("war_surrender", player="ada", item=wid,
                 store_path=self.store)
        before = self.wallet()
        r = septorch("war_settle", player="ada", item=wid,
                     op_id="op-w1",
                     store_path=self.store)
        self.assertTrue(r.get("already_settled"), r)
        self.assertTrue(r.get("receipt_hash"), r)
        self.assertEqual(r.get("intent_source"), "named")
        self.assertEqual(self.wallet(), before)
        r2 = septorch("war_settle", player="ada",
                      item=wid, op_id="op-w1",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2.get("war_id"), wid)

    def test_tourney_already_settled_receipt(self):
        self.clans()
        # third/fourth clans for a 4-size tourney
        for who, clan in (("ada2", "Gamma"),
                          ("cy2", "Delta")):
            septorch("join", player=who,
                     store_path=self.store)
            septorch("clan_create", player=who,
                     clan=clan, store_path=self.store)
            septorch("clan_deposit", player=who,
                     amount=500000,
                     store_path=self.store)
        r = septorch("tourney_create", player="ada",
                     amount=50000, qty=4,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        tid = r["tourney_id"]
        for who in ("cy", "ada2", "cy2"):
            rr = septorch("tourney_join", player=who,
                          item=tid, amount=50000,
                          store_path=self.store)
            self.assertTrue(rr.get("ok"), rr)
        st = self.state()
        st["tournaments"][tid]["status"] = "settled"
        self.real.write_text(json.dumps(st))
        before = self.wallet()
        r = septorch("tourney_settle", player="ada",
                     item=tid, op_id="op-t1",
                     store_path=self.store)
        self.assertTrue(r.get("already_settled"), r)
        self.assertTrue(r.get("receipt_hash"), r)
        self.assertEqual(r.get("intent_source"), "named")
        self.assertEqual(self.wallet(), before)
        r2 = septorch("tourney_settle", player="ada",
                      item=tid, op_id="op-t1",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2.get("tourney_id"), tid)

    def test_rally_already_joined_receipt(self):
        self.clans()
        r = septorch("war_declare", player="ada",
                     clan="Beta", amount=100000,
                     store_path=self.store)
        wid = r["war"]["war_id"]
        septorch("war_accept", player="cy", item=wid,
                 store_path=self.store)
        r = septorch("war_joint_open", player="ada",
                     target="di", item=wid,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        rid = r.get("rally_id") or r["rally"]["rally_id"]
        r = septorch("war_joint_join", player="ada",
                     item=rid, op_id="op-r1",
                     store_path=self.store)
        self.assertTrue(r.get("already_joined"), r)
        self.assertTrue(r.get("receipt_hash"), r)
        self.assertEqual(r.get("intent_source"), "named")
        r2 = septorch("war_joint_join", player="ada",
                      item=rid, op_id="op-r1",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2.get("rally_id"), rid)

    def test_no_season_points_for_already(self):
        did = self.duel_settled()
        pts = self.state()["players"]["ada"].get(
            "season_points", 0)
        septorch("ranked_settle", player="ada", item=did,
                 op_id="op-s1", store_path=self.store)
        septorch("join", player="ada", op_id="op-s2",
                 store_path=self.store)
        self.assertEqual(
            self.state()["players"]["ada"].get(
                "season_points", 0), pts)

    def test_amount_binding_still_refuses(self):
        did = self.duel_settled()
        led = len(self.state()["ledger"])
        r = septorch("ranked_settle", player="ada",
                     item=did, amount=999,
                     op_id="op-a1",
                     store_path=self.store)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(len(self.state()["ledger"]), led)


if __name__ == "__main__":
    unittest.main()
