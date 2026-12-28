"""List query fold + ranked/season board clan (live=False).

_page matched raw lowercase substrings, so a list query for
"red-lions"/"apo" paged empty over "Red Lions"/"Àpò" rows
while browse search folded.  ranked_board/season_board (and
leaderboard/duels) silently ignored clan/item and returned
the whole board.  Now _page folds both sides and board
clan/item resolves like every clan door: exact canon wins,
unique fold filters named, ambiguous/conflicting refuses,
unknown is not_found.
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
        septorch("clan_join", player="bob", clan="Red Lions",
                 store_path=self.store)
        septorch("clan_create", player="cy",
                 clan="Blue-Whales", store_path=self.store)
        septorch("clan_join", player="di", clan="Blue-Whales",
                 store_path=self.store)
        septorch("clan_create", player="eve",
                 clan="Àpò", store_path=self.store)

    def do(self, action, player="ada", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def state(self):
        return json.loads(self.real.read_text())

    def save(self, st):
        self.real.write_text(json.dumps(st))

    def test_clans_query_fold_hyphen(self):
        r = self.do("clans", query="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Red Lions"])
        r = self.do("clans", query="BLUE_WHALES")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Blue-Whales"])

    def test_clans_query_fold_diacritic(self):
        r = self.do("clans", query="apo")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Àpò"])
        r = self.do("clans", query="àpò")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Àpò"])

    def test_query_fold_empty_keeps_raw(self):
        r = self.do("clans", query="---")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["rows"], [])
        r = self.do("clans", query="purple")
        self.assertEqual(r["rows"], [])

    def test_ranked_board_clan_fold_filters(self):
        r = self.do("ranked_board", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertEqual(r["intent_source"], "clan_name")
        self.assertEqual(
            sorted(x["player"] for x in r["rows"]),
            ["ada", "bob"])
        self.assertEqual(
            [x["clan"] for x in r["clan_rows"]], ["Red Lions"])

    def test_ranked_board_item_and_agreeing(self):
        r = self.do("ranked_board", item="BLUE_WHALES")
        self.assertEqual(
            sorted(x["player"] for x in r["rows"]),
            ["cy", "di"])
        r = self.do("ranked_board", clan="Red Lions",
                    item="red_lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["total"], 2)

    def test_ranked_board_conflict_unknown_ambiguous(self):
        r = self.do("ranked_board", clan="Red Lions",
                    item="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("ranked_board", clan="Purple Bears")
        self.assertEqual(r.get("error_kind"), "not_found", r)
        septorch("clan_create", player="fay",
                 clan="Red-Lions", store_path=self.store)
        r = self.do("ranked_board", clan="red_lions")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("ranked_board", clan="Red Lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["total"], 2)

    def test_season_board_clan_filters(self):
        st = self.state()
        st["players"]["ada"]["season_points"] = 50
        st["players"]["cy"]["season_points"] = 90
        self.save(st)
        r = self.do("season_board", clan="blue whales")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Blue-Whales")
        self.assertEqual(
            sorted(x["player"] for x in r["rows"]),
            ["cy", "di"])
        r = self.do("season_board", query="blue-whales")
        self.assertEqual(
            sorted(x["player"] for x in r["rows"]),
            ["cy", "di"])

    def test_board_clan_and_query_compose(self):
        r = self.do("ranked_board", clan="Red Lions",
                    query="bob")
        self.assertEqual([x["player"] for x in r["rows"]],
                         ["bob"])
        self.assertEqual(r["total"], 1)
        r = self.do("ranked_board", clan="Red Lions",
                    query="cy")
        self.assertEqual(r["rows"], [])

    def test_ranked_singular_own_clan_guard(self):
        r = self.do("ranked", "ada", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertGreaterEqual(r["rank"], 1)
        r = self.do("ranked", "ada", clan="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_ranked_singular_rank_is_global(self):
        st = self.state()
        st["players"]["cy"]["rating"] = 2000
        st["players"]["ada"]["rating"] = 1500
        for who in ("bob", "di", "eve", "fay"):
            st["players"][who]["rating"] = 1000
        self.save(st)
        r = self.do("ranked", "ada", clan="Red Lions")
        self.assertEqual(r["rank"], 2, r)

    def test_leaderboard_clan_filters(self):
        r = self.do("leaderboard", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        self.assertEqual(
            sorted(x["player"] for x in r["rows"]),
            ["ada", "bob"])
        r = septorch("leaderboard", clan="purple-bears",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)

    def test_duels_clan_filters(self):
        r = self.do("ranked_challenge", "ada", target="cy",
                    amount=10000)
        self.assertTrue(r.get("ok"), r)
        r = self.do("duels", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        r = self.do("duels", clan="Àpò")
        self.assertEqual(r["rows"], [])
        r = self.do("duels", query="ada")
        self.assertEqual(r["total"], 1)

    def test_legacy_player_clan_field_counts(self):
        st = self.state()
        st["clans"]["red lions"]["members"].remove("bob")
        st["players"]["bob"]["clan"] = "red-lions"
        self.save(st)
        r = self.do("ranked_board", clan="Red Lions")
        self.assertIn("bob",
                      [x["player"] for x in r["rows"]])

    def test_junk_rating_named_not_crash(self):
        st = self.state()
        st["players"]["ada"]["rating"] = "high"
        self.save(st)
        r = self.do("ranked_board", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        r = self.do("season_board", clan="Red Lions")
        self.assertTrue(r.get("ok"), r)

    def test_season_clan_named_not_ignored(self):
        r = self.do("season", clan="red-lions")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["resolved_clan"], "Red Lions")
        r = self.do("season", clan="purple-bears")
        self.assertEqual(r.get("error_kind"), "not_found", r)

    def test_falsy_junk_clan_refused(self):
        for bad in ([], 0, False):
            r = self.do("ranked_board", clan=bad)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (bad, r))

    def test_stale_legacy_field_no_dual_membership(self):
        st = self.state()
        st["players"]["bob"]["clan"] = "blue-whales"
        self.save(st)
        r = self.do("ranked_board", clan="Blue-Whales")
        self.assertNotIn("bob",
                         [x["player"] for x in r["rows"]])
        r = self.do("ranked", "bob", clan="Blue-Whales")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_junk_duel_named_corrupt(self):
        st = self.state()
        st["duels"]["duel-9"] = "junk"
        self.save(st)
        r = self.do("duels")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        r = self.do("duels", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_duels_kind_validated(self):
        self.do("ranked_challenge", "ada", target="cy",
                amount=10000)
        r = self.do("duels", kind=" challenged")
        self.assertEqual(r["total"], 1, r)
        r = self.do("duels", kind="bogus")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("duels", kind=123)
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_junk_money_named_corrupt(self):
        st = self.state()
        st["players"]["bob"]["wallet_kobo"] = "rich"
        self.save(st)
        r = self.do("leaderboard", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        r = self.do("leaderboard", clan="Blue-Whales")
        self.assertTrue(r.get("ok"), r)

    def test_junk_clan_rating_named_corrupt(self):
        st = self.state()
        st["clans"]["red lions"]["rating"] = "high"
        self.save(st)
        r = self.do("ranked_board", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_ranked_singular_other_clan_junk_rating(self):
        st = self.state()
        st["players"]["cy"]["rating"] = "high"
        self.save(st)
        r = self.do("ranked", "ada", clan="Red Lions")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_board_ignored_params_refused(self):
        for kw in ({"kind": "bogus"}, {"symbol": "BTC"},
                   {"target": "cy"}, {"sort": "price_asc"}):
            r = self.do("ranked_board", **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        r = self.do("ranked", "ada", query="cy")
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = self.do("season", query="zzz")
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_market_empty_query_ok(self):
        r = septorch("market", query="zzz-no-such",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["rows"], [])

    def test_unfiltered_boards_unchanged(self):
        r = self.do("ranked_board")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["total"], 6)
        self.assertNotIn("resolved_clan", r)
        r = self.do("season_board")
        self.assertEqual(r["total"], 6)
        r = self.do("clans", query="lions")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Red Lions"])


if __name__ == "__main__":
    unittest.main()
