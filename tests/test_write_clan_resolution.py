"""Write-side clan/alliance/member name resolution (live=False).

Reads resolved fold variants (hyphen/diacritic/underscore/
case, key or display) while writes stayed canon-only:
clan_join/war_declare/alliance_invite missed the clan a
read just found, clan/item naming different clans silently
used clan, own-clan writes ignored a foreign clan name and
acted on the caller's clan, member kick/promote/transfer
missed fold-variant targets.  Exact canon key wins,
unique fold resolves named, ambiguous/conflicting/foreign
refuses uncharged, unknown is not_found.
"""
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import septorch


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        for who in ("ada", "bob", "cy", "di", "eve", "fay"):
            septorch("join", player=who, store_path=self.store)
        septorch("clan_create", player="ada",
                 clan="Red Lions", store_path=self.store)
        septorch("clan_create", player="cy",
                 clan="Blue-Whales", store_path=self.store)
        septorch("clan_create", player="eve",
                 clan="Green Foxes", store_path=self.store)
        for who in ("ada", "cy", "eve"):
            septorch("clan_deposit", player=who,
                     amount=500000, store_path=self.store)

    def do(self, action, player, **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def state(self):
        return json.loads(self.real.read_text())

    def test_clan_join_fold_variant(self):
        r = self.do("clan_join", "bob", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["clan"], "red lions")
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertEqual(r["intent_source"], "clan_name")
        self.assertIn("bob", self.state()["clans"]
                      ["red lions"]["members"])

    def test_clan_join_item_and_agreeing_names(self):
        r = self.do("clan_join", "bob", item="BLUE_WHALES")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Blue-Whales")
        r = self.do("clan_join", "di", clan="Red Lions",
                    item="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")

    def test_clan_join_conflict_unknown_ambiguous(self):
        r = self.do("clan_join", "bob", clan="Red Lions",
                    item="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("clan_join", "bob", clan="Purple Bears")
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(self.state()["players"]["bob"]
                         .get("clan", ""), "")
        septorch("clan_create", player="fay",
                 clan="Red-Lions", store_path=self.store)
        r = self.do("clan_join", "bob", clan="red_lions")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("clan_join", "bob", clan="Red Lions")
        self.assertTrue(r.get("ok"), r)

    def test_war_declare_fold_defender(self):
        r = self.do("war_declare", "ada", clan="blue whales",
                    amount=50000)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["war"]["defender"], "Blue-Whales")
        self.assertEqual(r["resolved_clan"], "Blue-Whales")
        self.assertEqual(r["intent_source"], "clan_name")

    def test_war_declare_agreeing_and_conflicting(self):
        r = self.do("war_declare", "ada", clan="Blue-Whales",
                    item="blue_whales", amount=50000)
        self.assertTrue(r.get("ok"), r)
        r = self.do("war_declare", "eve", clan="Red Lions",
                    item="Blue-Whales", amount=50000)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(len(self.state()["wars"]), 1)
        r = self.do("war_declare", "eve",
                    clan="purple-bears", amount=50000)
        self.assertEqual(r.get("error_kind"), "not_found", r)

    def test_war_declare_own_clan_fold_refuses(self):
        r = self.do("war_declare", "ada", clan="red-lions",
                    amount=50000)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.state().get("wars", {}), {})

    def _alliance(self):
        r = self.do("alliance_create", "ada",
                    item="Lion Pact")
        assert r.get("ok"), r
        r = self.do("alliance_invite", "ada",
                    clan="green-foxes")
        assert r.get("ok"), r
        return r

    def test_alliance_invite_fold_clan(self):
        r = self._alliance()
        self.assertIn("green foxes", self.state()["alliances"]["lion pact"]["invites"])
        self.assertEqual(r["resolved_clan"], "Green Foxes")
        r = self.do("alliance_invite", "ada",
                    clan="Blue-Whales", item="Green Foxes")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_alliance_accept_fold_name(self):
        self._alliance()
        r = self.do("alliance_accept", "eve",
                    clan="lion-pact")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["alliance_state"]["alliance"], "Lion Pact")
        self.assertEqual(r["resolved_alliance"], "Lion Pact")
        self.assertEqual(r["intent_source"], "alliance_name")
        self.assertEqual(self.state()["clans"]
                         ["green foxes"]["alliance"],
                         "lion pact")

    def test_alliance_decline_conflict_and_unknown(self):
        self._alliance()
        r = self.do("alliance_decline", "eve",
                    clan="Lion Pact", item="Fox Pact")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        # invite kept after refused decline
        self.assertIn("green foxes", self.state()
                      ["alliances"]["lion pact"]["invites"])
        r = self.do("alliance_decline", "eve",
                    item="LION_PACT")
        self.assertTrue(r.get("ok"), r)

    def test_alliance_kick_fold_clan(self):
        self._alliance()
        self.do("alliance_accept", "eve", clan="Lion Pact")
        r = self.do("alliance_kick", "ada",
                    clan="green_foxes")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(self.state()["clans"]["green foxes"].get("alliance",""), "")
        self.assertEqual(r["resolved_clan"], "Green Foxes")

    def test_member_fold_target(self):
        septorch("join", player="Àpò", store_path=self.store)
        r = self.do("clan_join", "Àpò", clan="Red Lions")
        assert r.get("ok"), r
        r = self.do("clan_promote", "ada", target="apo")
        self.assertTrue(r.get("ok"), r)
        r = self.do("clan_kick", "ada", target="APO")
        self.assertTrue(r.get("ok"), r)
        self.assertNotIn("àpò", self.state()["clans"]
                         ["red lions"]["members"])

    def test_own_clan_write_foreign_name_refuses(self):
        before = self.state()["players"]["ada"]["wallet_kobo"]
        r = self.do("clan_deposit", "ada", clan="Blue-Whales",
                    amount=1000)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.state()["players"]["ada"]
                         ["wallet_kobo"], before)
        r = self.do("clan_deposit", "ada", clan="red-lions",
                    amount=1000)
        self.assertTrue(r.get("ok"), r)
        r = self.do("clan_leave", "ada", item="Green Foxes")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_war_tourney_clan_guard_fold(self):
        r = self.do("war_declare", "ada", clan="Blue-Whales",
                    amount=50000)
        assert r.get("ok"), r
        r = self.do("war_accept", "cy", clan="blue whales",
                    item=r["war_id"])
        self.assertTrue(r.get("ok"), r)
        r = self.do("tourney_create", "eve", amount=50000)
        assert r.get("ok"), r
        r = self.do("tourney_join", "ada", clan="red-lions",
                    item=r["tourney_id"], amount=50000)
        self.assertTrue(r.get("ok"), r)

    def test_clan_create_conflicting_names_refuse(self):
        r = self.do("clan_create", "bob", clan="Gold Bears",
                    item="Silver Bears")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertNotIn("gold bears",
                         self.state()["clans"])
        r = self.do("alliance_create", "ada",
                    clan="Lion Pact", item="Tiger Pact")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_scoped_exact_outside_never_folds_in(self):
        # Blue Whales (outside) exact vs Blue-Whales twin
        septorch("join", player="gus", store_path=self.store)
        self.do("clan_create", "gus", clan="Blue Whales")
        self._alliance()
        self.do("alliance_accept", "eve", clan="Lion Pact")
        # invite+kick scope: cy's Blue-Whales not in alliance;
        # naming exact outside clan must not kick eve's clan
        r = self.do("alliance_kick", "ada",
                    clan="Blue Whales")
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("green foxes", self.state()
                      ["alliances"]["lion pact"]["clans"])
        # member: apo exact outside, àpò inside
        septorch("join", player="apo", store_path=self.store)
        septorch("join", player="Àpò", store_path=self.store)
        self.do("clan_join", "Àpò", clan="Red Lions")
        r = self.do("clan_transfer", "ada", target="apo")
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(self.state()["clans"]["red lions"]
                         ["leader"], "ada")
        r = self.do("clan_kick", "ada", target="apo")
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("àpò", self.state()["clans"]
                      ["red lions"]["members"])

    def test_ignored_name_params_refuse(self):
        for kw in ({"query": "Blue-Whales"},
                   {"target": "Blue-Whales"},
                   {"symbol": "Blue-Whales"},
                   {"kind": "Blue-Whales"},
                   {"country": "Blue-Whales"}):
            r = self.do("clan_join", "bob",
                        clan="Red Lions", **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        r = self.do("clan_deposit", "ada", amount=1000,
                    query="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("clan_create", "bob", clan="Gold Bears",
                    query="Silver Bears")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self._alliance()
        r = self.do("alliance_accept", "eve",
                    clan="Lion Pact", query="Fox Pact")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertIn("green foxes", self.state()
                      ["alliances"]["lion pact"]["invites"])

    def test_amount_qty_binding(self):
        r = self.do("clan_join", "bob", clan="Red Lions",
                    amount=5000)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("clan_deposit", "ada", amount=1000,
                    qty=3)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("clan_create", "bob", clan="Gold Bears",
                    amount=999999)
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_malformed_records_store_corrupt(self):
        state = self.state()
        state["clans"]["red lions"] = "junk"
        self.real.write_text(json.dumps(state))
        r = self.do("clan_join", "bob", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        state = self.state()
        state["clans"]["red lions"] = {
            "name": "Red Lions", "leader": "ada",
            "members": "ada", "officers": [],
            "treasury_kobo": 0}
        self.real.write_text(json.dumps(state))
        r = self.do("clan_join", "bob", clan="red-lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        state["clans"]["red lions"]["members"] = \
            ["ada", "ada"]
        self.real.write_text(json.dumps(state))
        r = self.do("clan_deposit", "ada", amount=100)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_tourney_query_foreign_refuses(self):
        r = self.do("tourney_create", "eve", amount=50000)
        assert r.get("ok"), r
        r = self.do("tourney_join", "ada",
                    item=r["tourney_id"], amount=50000,
                    query="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_replay_keeps_resolved(self):
        r1 = self.do("war_declare", "ada",
                     clan="blue_whales", amount=50000,
                     op_id="w1")
        assert r1.get("ok"), r1
        r2 = self.do("war_declare", "ada",
                     clan="blue_whales", amount=50000,
                     op_id="w1")
        self.assertTrue(r2.get("ok"), r2)
        self.assertEqual(r2.get("resolved_clan"),
                         "Blue-Whales")
        self.assertEqual(len(self.state()["wars"]), 1)


if __name__ == "__main__":
    unittest.main()
