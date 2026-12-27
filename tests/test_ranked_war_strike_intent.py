"""Ranked/war named-id + strike symbol intent (live=False).

Named duel/war/tourney id fell back to the open one when
missing; strike symbol= was silently ignored and a basic
strike charged. Named wins exactly or refuses; unnamed
names intent_source=open.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools import septorch as sx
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

    def save(self, st):
        self.real.write_text(json.dumps(st))

    def wallet(self, who="ada"):
        return self.state()["players"][who]["wallet_kobo"]

    def duel(self):
        r = septorch("ranked_challenge", player="ada",
                     target="bob", amount=10000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        return r["duel_id"]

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

    def war(self):
        self.clans()
        r = septorch("war_declare", player="ada",
                     clan="Beta", amount=100000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        return r["war"]["war_id"]

    def test_ranked_named_missing_no_substitute(self):
        did = self.duel()
        before = self.wallet("bob")
        r = septorch("ranked_accept", player="bob",
                     item="duel-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("no other duel was used",
                      r.get("error", ""))
        self.assertEqual(
            self.state()["duels"][did]["status"],
            "challenged")
        self.assertEqual(self.wallet("bob"), before)
        # conflicting names refuse too
        r = septorch("ranked_accept", player="bob",
                     item=did, query="duel-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        # non-id name on accept refuses, not ignored
        r = septorch("ranked_accept", player="bob",
                     item="nuke", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(
            self.state()["duels"][did]["status"],
            "challenged")

    def test_ranked_named_and_open_intent(self):
        did = self.duel()
        r = septorch("ranked_accept", player="bob",
                     item=did, store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")
        r = septorch("ranked_surrender", player="ada",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "open")
        # settled named id: settle is already_settled exact,
        # surrender refuses status — never a substitute
        r = septorch("ranked_settle", player="ada",
                     item=did, store_path=self.store)
        self.assertTrue(r.get("already_settled"), r)
        r = septorch("ranked_surrender", player="ada",
                     item=did, store_path=self.store)
        self.assertEqual(r.get("error_kind"), "refused", r)

    def test_ranked_strike_symbol_binds_item(self):
        did = self.duel()
        septorch("ranked_accept", player="bob",
                 store_path=self.store)
        before = self.wallet()
        # symbol=nuke with none held: insufficient, and no
        # basic strike silently charged instead
        r = septorch("ranked_strike", player="ada",
                     symbol="nuke", store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "insufficient", r)
        self.assertEqual(self.wallet(), before)
        # item/symbol conflict refuses, nothing charged
        r = septorch("ranked_strike", player="ada",
                     item="tank", symbol="nuke",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        # named missing duel + slug: no substitute strike
        r = septorch("ranked_strike", player="ada",
                     query="duel-999", symbol="tank",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(self.wallet(), before)
        # item=duel id + symbol slug resolves both
        st = self.state()
        st["players"]["ada"]["inventory"]["tank"] = 1
        self.save(st)
        r = septorch("ranked_strike", player="ada",
                     item=did, symbol="tank",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")
        self.assertEqual(r["outcome"]["item"], "tank")
        self.assertEqual(self.wallet(), before)

    def test_war_named_missing_no_substitute(self):
        wid = self.war()
        treas = self.state()["clans"]["beta"][
            "treasury_kobo"]
        r = septorch("war_accept", player="cy",
                     item="war-999", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("no other war was used",
                      r.get("error", ""))
        self.assertEqual(
            self.state()["wars"][wid]["status"],
            "challenged")
        self.assertEqual(
            self.state()["clans"]["beta"]["treasury_kobo"],
            treas)
        r = septorch("war_cancel", player="ada",
                     item="banana", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("war_accept", player="cy", item=wid,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")

    def test_war_strike_symbol_binds_item(self):
        wid = self.war()
        septorch("war_accept", player="cy",
                 store_path=self.store)
        before = self.wallet()
        r = septorch("war_strike", player="ada",
                     target="di", symbol="nuke",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "insufficient", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("war_strike", player="ada",
                     target="di", item="tank",
                     symbol="nuke", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("war_strike", player="ada",
                     target="di", query="war-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(self.wallet(), before)
        st = self.state()
        st["players"]["ada"]["inventory"]["tank"] = 1
        self.save(st)
        r = septorch("war_strike", player="ada",
                     target="di", query=wid,
                     symbol="tank", store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")
        self.assertEqual(r["outcome"]["item"], "tank")
        self.assertEqual(self.wallet(), before)

    def test_war_joint_named_war_and_rally(self):
        wid = self.war()
        septorch("war_accept", player="cy",
                 store_path=self.store)
        # joint_open naming a missing war: no open substitute
        r = septorch("war_joint_open", player="ada",
                     target="di", item="war-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(
            self.state().get("joint_rallies", {}), {})
        r = septorch("war_joint_open", player="ada",
                     target="di", item=wid,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")
        rid = r["rally_id"]
        # fire naming a missing rally refuses, war untouched
        before = self.wallet()
        r = septorch("war_joint_fire", player="ada",
                     item="joint-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(self.wallet(), before)
        self.assertEqual(
            self.state()["joint_rallies"][rid]["status"],
            "open")

    def test_tourney_named_missing_no_substitute(self):
        self.clans()
        r = septorch("tourney_create", player="ada",
                     qty=4, amount=50000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        tid = r["tourney_id"]
        treas = self.state()["clans"]["alpha"][
            "treasury_kobo"]
        r = septorch("tourney_cancel", player="ada",
                     query="tourney-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(
            self.state()["tournaments"][tid]["status"],
            "registering")
        self.assertEqual(
            self.state()["clans"]["alpha"]["treasury_kobo"],
            treas)
        # join must name its tournament
        r = septorch("tourney_join", player="cy",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("tourney_join", player="cy",
                     item="tourney-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        r = septorch("tourney_join", player="cy", item=tid,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        # named cancel exact
        r = septorch("tourney_cancel", player="ada",
                     query=tid, store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named")

    def test_malformed_records_store_corrupt(self):
        did = self.duel()
        st = self.state()
        st["duels"]["duel-2"] = dict(st["duels"][did])
        self.save(st)  # id field != key: duplicate id
        r = septorch("ranked_accept", player="bob",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        st = self.state()
        del st["duels"]["duel-2"]
        st["wars"] = {"war-1": {"id": "war-1"}}
        self.save(st)
        self.clans()
        r = septorch("war_accept", player="cy",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_buttons_must_name_id(self):
        # tap gate: unnamed ranked/war/tourney button
        # refused before registry/execution
        for action in ("ranked_accept", "war_strike",
                       "tourney_cancel", "war_joint_fire"):
            payload = json.dumps({
                "action": action,
                "params": {"player": "ada"},
                "actor": "ada"})
            r = sx._ux_tap("ada", "ada", payload, "dm",
                           "", self.store, None)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (action, r))
            self.assertIn("must name its",
                          r.get("error", ""), (action, r))
    def test_amount_qty_clan_target_bind(self):
        did = self.duel()
        before = self.wallet("bob")
        for kw in (dict(amount=1), dict(qty=5),
                   dict(clan="Alpha"), dict(target="cy"),
                   dict(symbol="missile")):
            r = septorch("ranked_accept", player="bob",
                         item=did, store_path=self.store,
                         **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        self.assertEqual(self.wallet("bob"), before)
        self.assertEqual(
            self.state()["duels"][did]["status"],
            "challenged")
        r = septorch("ranked_accept", player="bob",
                     item=did, amount=10000, qty=1,
                     target="ada", store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        before = self.wallet()
        r = septorch("ranked_strike", player="ada",
                     symbol="basic", amount=1,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("ranked_strike", player="ada",
                     symbol="basic", amount=10000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["outcome"]["item_source"],
                         "basic_named")

    def test_create_side_names_and_counter(self):
        r = septorch("ranked_challenge", player="ada",
                     target="bob", amount=10000,
                     item="duel-1", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.state().get("duels", {}), {})
        did = self.duel()
        st = self.state()
        st["duel_counter"] = 0
        self.save(st)
        septorch("ranked_decline", player="bob",
                 store_path=self.store)
        r = septorch("ranked_challenge", player="ada",
                     target="bob", amount=10000,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        self.assertIn(did, self.state()["duels"])
        # war_declare clan/item conflict + ignored symbol
        self.clans()
        r = septorch("war_declare", player="ada",
                     clan="Beta", item="Alpha",
                     amount=100000, store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("war_declare", player="ada",
                     clan="Beta", symbol="nuke",
                     amount=100000, store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.state().get("wars", {}), {})

    def test_tourney_settle_ownership_and_qty(self):
        self.clans()
        r = septorch("tourney_create", player="ada",
                     qty=4.9, amount=50000,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("tourney_create", player="ada",
                     qty=4, amount=50000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        tid = r["tourney_id"]
        # cy not entrant yet: settle refused, not cranked
        r = septorch("tourney_settle", player="cy",
                     query=tid, store_path=self.store)
        self.assertEqual(r.get("error_kind"), "refused", r)
        # join amount must bind entry
        r = septorch("tourney_join", player="cy", item=tid,
                     amount=1, store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("tourney_join", player="cy", item=tid,
                     amount=50000, store_path=self.store)
        self.assertTrue(r.get("ok"), r)


if __name__ == "__main__":
    unittest.main()
