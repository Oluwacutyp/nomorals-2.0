"""Pagination clamp explicit (live=False).

_page silently clamped page<1->1, limit>50->50, limit<1->1
and defaulted junk page/limit to 1/20, and a page past the
end returned ok rows=[] dressed as a real page, while
browse/shops/catalog refused by name.  Now every _page/browse/shops/catalog list door
refuses out-of-range/junk page/limit by name, beyond-end
is not_found with totals, ""/None are the named defaults,
and meta carries pages/shown/not_shown/page_beyond_end.
"""
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    format_septorch_query, septorch, septorch_query)


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        for who in ("ada", "bob", "cy"):
            septorch("join", player=who, store_path=self.store)
        septorch("clan_create", player="ada",
                 clan="Red Lions", store_path=self.store)
        septorch("clan_create", player="bob",
                 clan="Blue Whales", store_path=self.store)
        septorch("clan_create", player="cy",
                 clan="Green Foxes", store_path=self.store)

    def do(self, action, player="ada", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def test_limit_above_cap_refused_not_clamped(self):
        r = self.do("clans", limit=51)
        self.assertFalse(r.get("ok"), r)
        self.assertIn("limit", r["error"])
        self.assertIn("not clamped", r["error"])

    def test_limit_zero_and_negative_refused(self):
        for bad in (0, -5):
            r = self.do("clans", limit=bad)
            self.assertFalse(r.get("ok"), (bad, r))
            self.assertIn("limit", r["error"])

    def test_page_zero_and_negative_refused(self):
        for bad in (0, -1):
            r = self.do("clans", page=bad)
            self.assertFalse(r.get("ok"), (bad, r))
            self.assertIn("page", r["error"])

    def test_page_huge_refused(self):
        r = self.do("clans", page=10001)
        self.assertFalse(r.get("ok"), r)
        self.assertIn("page", r["error"])

    def test_junk_page_limit_refused_by_name(self):
        for kw in ({"page": "2"}, {"limit": "10"},
                   {"page": 1.5}, {"limit": 2.5},
                   {"page": True}, {"limit": False},
                   {"page": float("nan")},
                   {"limit": float("inf")},
                   {"page": [1]}, {"limit": {"n": 5}}):
            r = self.do("clans", **kw)
            self.assertFalse(r.get("ok"), (kw, r))
            self.assertEqual(r["error_kind"], "bad_input")

    def test_empty_and_none_are_named_defaults(self):
        r = self.do("clans", page="", limit=None)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual((r["page"], r["limit"]), (1, 20))
        self.assertEqual(r["total"], 3)

    def test_integral_float_accepted(self):
        r = self.do("clans", page=1.0, limit=2.0)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual((r["page"], r["limit"],
                          r["shown"]), (1, 2, 2))

    def test_beyond_end_not_found_with_totals(self):
        r = self.do("clans", page=3, limit=2)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(r["error_kind"], "not_found")
        self.assertEqual((r["total"], r["pages"],
                          r["page"], r["limit"]),
                         (3, 2, 3, 2))
        self.assertTrue(r["page_beyond_end"])
        self.assertEqual(r["silent_drops"], 0)

    def test_meta_pages_shown_not_shown(self):
        r = self.do("clans", page=2, limit=2)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual((r["total"], r["pages"],
                          r["shown"], r["not_shown"]),
                         (3, 2, 1, 2))
        self.assertFalse(r["has_more"])
        self.assertFalse(r["page_beyond_end"])
        self.assertEqual(r["silent_drops"], 0)

    def test_empty_list_page2_ok_but_named_beyond(self):
        r = self.do("clans", query="purple", page=2)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["rows"], [])
        self.assertEqual((r["total"], r["pages"]), (0, 0))
        self.assertTrue(r["page_beyond_end"])

    def test_catalog_market_shop_land_doors(self):
        for action in ("catalog", "market", "shop",
                       "land", "leaderboard", "history",
                       "suggestions", "wars", "tournaments",
                       "alliances", "ranked_board",
                       "season_board", "clan_board"):
            r = self.do(action, limit=999)
            self.assertFalse(r.get("ok"), (action, r))
            self.assertIn("limit", r["error"], (action, r))

    def test_browse_shops_defaults_still_work(self):
        for action in ("browse", "shops"):
            r = self.do(action, page="", limit=None)
            self.assertTrue(r.get("ok"), (action, r))
            self.assertEqual((r["page"], r["limit"]),
                             (1, 20))

    def test_browse_beyond_end_unchanged(self):
        r = self.do("browse", query="zzzznope", page=2)
        # empty result: ok, named beyond via pages=0
        self.assertTrue(r.get("ok"), r)
        r = self.do("catalog", page=999, limit=50)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(r["error_kind"], "not_found")

    def test_next_page_button_preserves_limit_kind(self):
        r = septorch_query("catalog", kind="crypto",
                           limit=2, store_path=self.store)
        btn = [b for b in r["ux"]["buttons"]
               if b["label"] == "Next page"][0]
        self.assertEqual(btn["params"]["limit"], 2)
        self.assertEqual(btn["params"]["kind"], "crypto")
        self.assertEqual(btn["params"]["page"], 2)
        r = septorch_query("clans", player="ada", limit=1,
                           store_path=self.store)
        btn = [b for b in r["ux"]["buttons"]
               if b["label"] == "Next page"][0]
        self.assertEqual(btn["params"]["limit"], 1)

    def test_market_empty_quotes_no_crash(self):
        r = septorch_query("market", query="zzzznope",
                           page=2, store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["quotes"], [])
        self.assertIn("Market", format_septorch_query(r))

    def test_browse_empty_beyond_flag_named(self):
        for action in ("browse", "shops"):
            r = self.do(action, query="zzzznope", page=2)
            self.assertTrue(r.get("ok"), (action, r))
            self.assertTrue(r["page_beyond_end"], (action, r))

    def test_pagination_error_carries_action(self):
        r = self.do("shop", limit=51)
        self.assertEqual(r["action"], "shop")
        r = self.do("catalog", page=999, limit=50)
        self.assertEqual(r["action"], "catalog")
        r = self.do("browse", limit=51)
        self.assertEqual(r["action"], "browse")

    def test_eq_hijack_refused(self):
        class EvilInt(int):
            def __eq__(self, other):
                return True
        r = self.do("clans", page=EvilInt(999))
        self.assertFalse(r.get("ok"), r)
        class Boom:
            def __eq__(self, other):
                raise RuntimeError("boom")
        r = self.do("clans", limit=Boom())
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(r["error_kind"], "bad_input")

    def test_ranked_clan_rows_named_unpaginated(self):
        r = self.do("ranked_board", query="ada", limit=1)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["meta_scope"], "player_rows")
        self.assertFalse(r["clan_rows_paginated"])
        self.assertEqual(r["clan_rows_total"],
                         len(r["clan_rows"]))

    def test_refusal_charges_nothing(self):
        before = self.real.read_bytes()
        r = self.do("clans", limit=51)
        self.assertFalse(r.get("ok"))
        self.assertEqual(self.real.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
