"""War/tournament read clan-name resolution (live=False).

War read only canon-matched the clan key (hyphen/diacritic
variants missed, item naming a clan ignored); tournament
read ignored clan entirely; wars/tournaments/war_board
lists silently ignored a clan filter.  Exact canon key
wins, unique fold match resolves, ambiguous fold refuses.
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
        for who in ("ada", "bob", "cy", "di", "eve"):
            septorch("join", player=who,
                     store_path=self.store)
        septorch("clan_create", player="ada",
                 clan="Red Lions", store_path=self.store)
        septorch("clan_create", player="cy",
                 clan="Blue-Whales", store_path=self.store)
        septorch("clan_deposit", player="ada",
                 amount=500000, store_path=self.store)
        septorch("clan_deposit", player="cy",
                 amount=500000, store_path=self.store)
        r = septorch("war_declare", player="ada",
                     clan="Blue-Whales", amount=50000,
                     store_path=self.store)
        assert r.get("ok"), r
        self.wid = r["war_id"]
        r = septorch("tourney_create", player="ada",
                     amount=50000, store_path=self.store)
        assert r.get("ok"), r
        self.tid = r["tourney_id"]

    def read(self, action, **kw):
        return septorch(action, store_path=self.store, **kw)

    def test_war_clan_hyphen_variant(self):
        r = self.read("war", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["war_id"], self.wid)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertEqual(r["intent_source"], "clan_name")

    def test_war_item_names_clan(self):
        r = self.read("war", item="BLUE_WHALES")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["war_id"], self.wid)
        self.assertEqual(r["resolved_clan"], "Blue-Whales")

    def test_war_id_plus_participant_clan(self):
        r = self.read("war", item=self.wid,
                      clan="red lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"], "named_id")

    def test_war_id_plus_foreign_clan_refuses(self):
        septorch("clan_create", player="eve",
                 clan="Green Foxes", store_path=self.store)
        r = self.read("war", item=self.wid,
                      clan="green-foxes")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)

    def test_war_conflicting_clan_names_refuse(self):
        r = self.read("war", clan="Red Lions",
                      query="Blue-Whales")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)

    def test_war_unknown_clan_not_found(self):
        r = self.read("war", clan="Purple Bears")
        self.assertEqual(r.get("error_kind"),
                         "not_found", r)

    def test_tournament_clan_name(self):
        r = self.read("tournament", clan="red_lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["tourney_id"], self.tid)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertEqual(r["intent_source"], "clan_name")

    def test_tournament_query_names_clan(self):
        r = self.read("tournament", query="Red-Lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["tourney_id"], self.tid)

    def test_tournament_id_plus_non_entrant_refuses(self):
        r = self.read("tournament", item=self.tid,
                      clan="Blue Whales")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)

    def test_lists_clan_filter(self):
        r = self.read("wars", clan="blue whales")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual([x["war_id"] for x in r["rows"]],
                         [self.wid])
        self.assertEqual(r["resolved_clan"], "Blue-Whales")
        r = self.read("tournaments", clan="red-lions")
        self.assertEqual(
            [x["tourney_id"] for x in r["rows"]],
            [self.tid])
        r = self.read("tournaments", clan="Blue-Whales")
        self.assertEqual(r["rows"], [])
        r = self.read("war_board", clan="red_lions")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Red Lions"])
        r = self.read("wars", clan="Purple Bears")
        self.assertEqual(r.get("error_kind"),
                         "not_found", r)

    def test_ambiguous_fold_refuses_exact_wins(self):
        septorch("clan_create", player="di",
                 clan="Red-Lions", store_path=self.store)
        r = self.read("war", clan="red_lions")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)
        r = self.read("war", clan="Red Lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        r = self.read("clan", clan="red_lions")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)

    def test_clan_read_diacritic_fold(self):
        septorch("clan_create", player="eve",
                 clan="Àpò Kings", store_path=self.store)
        r = self.read("clan", clan="apo-kings")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Àpò Kings")
        r = self.read("clans", clan="apo_kings")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Àpò Kings"])

    def test_id_plus_foreign_name_item_query_refuses(self):
        septorch("clan_create", player="eve",
                 clan="Green Foxes", store_path=self.store)
        for kw in ({"item": self.wid,
                    "query": "Green Foxes"},
                   {"item": "Green Foxes",
                    "query": self.wid},
                   {"item": self.wid,
                    "query": "Purple Bears"}):
            r = self.read("war", **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        for kw in ({"item": self.tid,
                    "query": "Green Foxes"},
                   {"item": "Green Foxes",
                    "query": self.tid}):
            r = self.read("tournament", **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))

    def test_list_item_clan_filter(self):
        septorch("clan_create", player="eve",
                 clan="Green Foxes", store_path=self.store)
        r = self.read("wars", item="green-foxes")
        self.assertEqual(r["rows"], [], r)
        r = self.read("tournaments", item="red_lions")
        self.assertEqual(
            [x["tourney_id"] for x in r["rows"]],
            [self.tid])
        r = self.read("clans", item="Blue Whales")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Blue-Whales"])
        r = self.read("wars", clan="Red Lions",
                      item="Blue-Whales")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)

    def _alliances(self):
        septorch("clan_create", player="eve",
                 clan="Green Foxes", store_path=self.store)
        septorch("clan_deposit", player="ada",
                 amount=500000, store_path=self.store)
        septorch("clan_deposit", player="eve",
                 amount=500000, store_path=self.store)
        r = septorch("alliance_create", player="ada",
                     item="Lion Pact",
                     store_path=self.store)
        assert r.get("ok"), r
        r = septorch("alliance_create", player="eve",
                     item="Fox Pact",
                     store_path=self.store)
        assert r.get("ok"), r

    def test_alliances_clan_filter(self):
        self._alliances()
        r = self.read("alliances", clan="red-lions")
        self.assertEqual(
            [x["alliance"] for x in r["rows"]],
            ["Lion Pact"], r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        r = self.read("alliances", clan="Purple Bears")
        self.assertEqual(r.get("error_kind"),
                         "not_found", r)
        r = self.read("alliance_board",
                      item="green_foxes")
        self.assertEqual(
            [x["alliance"] for x in r["rows"]],
            ["Fox Pact"], r)

    def test_alliance_conflicts_and_fold(self):
        self._alliances()
        r = self.read("alliance", clan="Red Lions",
                      query="Green Foxes")
        self.assertEqual(r.get("error_kind"),
                         "bad_input", r)
        r = self.read("alliance", clan="lion-pact")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["alliance"], "Lion Pact")
        r = self.read("alliance", item="red_lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["alliance"], "Lion Pact")

    def test_malformed_records_named_not_substituted(self):
        state = json.loads(self.real.read_text())
        state["wars"]["war-99"] = None
        state["tournaments"]["tourney-99"] = "junk"
        self.real.write_text(json.dumps(state))
        r = self.read("war", item="war-99",
                      clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        r = self.read("tournament", item="tourney-99")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        r = self.read("wars")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_malformed_top_level_and_entrants(self):
        state = json.loads(self.real.read_text())
        state["tournaments"][self.tid]["entrants"] = \
            "xxred lionsyy"
        self.real.write_text(json.dumps(state))
        r = self.read("tournament", item=self.tid,
                      clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        state = json.loads(self.real.read_text())
        state["wars"] = []
        self.real.write_text(json.dumps(state))
        r = self.read("wars")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)


if __name__ == "__main__":
    unittest.main()
