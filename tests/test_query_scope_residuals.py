"""Query-scope residuals (live=False).

ranked_board clan_rows query-filtered same scope with
totals named; market dict field rows (query=":" matches
nothing, qualified key exact handle); secret-shaped query
refused in any separator shape, never echoed, bare keyword
legit.  Pagination contract unchanged.  Play NGN,
real_money=False.
"""
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _page, _secret_query, septorch)


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = str(self.dir / "s.json")
        for who in ("ada", "bob", "cy"):
            septorch("join", player=who, store_path=self.store)
        septorch("clan_create", player="ada",
                 clan="Red Lions", store_path=self.store)
        septorch("clan_join", player="bob", clan="Red Lions",
                 store_path=self.store)
        septorch("clan_create", player="cy",
                 clan="Àpò", store_path=self.store)

    def do(self, action, player="ada", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    # --- clan_rows ---
    def test_clan_rows_query_filtered(self):
        r = self.do("ranked_board", query="red-lions")
        self.assertTrue(r["ok"], r)
        self.assertEqual([x["clan"] for x in r["clan_rows"]],
                         ["Red Lions"], r)
        self.assertEqual(r["clan_rows_total"], 1)
        self.assertEqual(r["clan_rows_unfiltered_total"], 2)
        self.assertEqual(r["clan_rows_shown"], 1)
        self.assertTrue(r["clan_rows_query_filtered"])
        self.assertFalse(r["clan_rows_paginated"])
        self.assertEqual(r["meta_scope"], "player_rows")
        self.assertEqual(
            r["clan_rows_query_scope"],
            "visible_fields+exact_handle")

    def test_clan_rows_fold_and_no_match(self):
        r = self.do("ranked_board", query="apo")
        self.assertEqual([x["clan"] for x in r["clan_rows"]],
                         ["Àpò"], r)
        r = self.do("ranked_board", query="zzz-no-such")
        self.assertEqual(r["clan_rows"], [], r)
        self.assertEqual(r["clan_rows_total"], 0)
        self.assertEqual(r["clan_rows_unfiltered_total"], 2)
        self.assertEqual(r["rows"], [], r)

    def test_clan_rows_no_query_whole_named(self):
        r = self.do("ranked_board")
        self.assertEqual(len(r["clan_rows"]), 2, r)
        self.assertEqual(r["clan_rows_total"], 2)
        self.assertEqual(r["clan_rows_unfiltered_total"], 2)
        self.assertFalse(r["clan_rows_query_filtered"])
        self.assertEqual(r["meta_scope"], "player_rows")

    def test_clan_rows_rating_not_searchable(self):
        # rating/tourney_wins numbers are not visible text
        r = self.do("ranked_board", query="1200")
        self.assertEqual(r["clan_rows"], [], r)
        r = self.do("ranked_board", query="tourney_wins")
        self.assertEqual(r["clan_rows"], [], r)

    def test_clan_rows_with_clan_param_and_query(self):
        r = self.do("ranked_board", clan="Red Lions",
                    query="apo")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_rows"], [], r)
        self.assertEqual(r["clan_rows_unfiltered_total"], 1)

    def test_clan_rows_tier_searchable(self):
        r = self.do("ranked_board")
        tier = r["clan_rows"][0]["tier"]
        r = self.do("ranked_board", query=tier)
        self.assertTrue(r["clan_rows"], r)
        self.assertTrue(all(x["tier"] == tier
                            for x in r["clan_rows"]), r)

    # --- market ---
    def test_market_colon_matches_nothing(self):
        r = self.do("market", query=":")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["total"], 0, r)
        self.assertEqual(r["quotes"], [], r)

    def test_market_symbol_and_kind(self):
        r = self.do("market", query="btc")
        self.assertEqual(r["total"], 1, r)
        r = self.do("market", query="crypto", limit=50)
        self.assertGreater(r["total"], 10, r)
        self.assertTrue(all(q.get("kind") == "crypto"
                            for q in r["quotes"]
                            if q.get("ok")), r)

    def test_market_qualified_exact_handle(self):
        from nomorals.tools.septorch import MARKETS
        qualified = [k for k in MARKETS if ":" in k]
        self.assertTrue(qualified)
        key = sorted(qualified)[0]
        r = self.do("market", query=key)
        self.assertEqual(r["total"], 1, (key, r))
        # prefix of the handle is not a substring match
        r = self.do("market", query=key.split(":")[0] + ":")
        self.assertEqual(r["total"], 0, r)

    def test_market_pagination_unchanged(self):
        r = self.do("market", page=9999)
        self.assertFalse(r["ok"], r)
        self.assertTrue(r["page_beyond_end"], r)
        r = self.do("market", limit=51)
        self.assertFalse(r["ok"], r)

    def test_string_rows_compat_market_field_scoped(self):
        # _page string rows keep compat; the market DOOR
        # pages dict rows so ":" matches nothing there.
        rows, meta = _page(["BTC"], query="btc",
                           page=1, limit=20)
        self.assertEqual(rows, ["BTC"], meta)
        r = self.do("market", query="crypto:BTC")
        self.assertEqual(r["total"], 1, r)
        r = self.do("catalog", query="crypto:BTC")
        self.assertEqual(r["total"], 1, r)
        self.assertEqual(r["rows"][0]["canonical_id"],
                         "BTC", r)

    # --- secret query shapes ---
    def test_secret_query_shapes_unit(self):
        for q in ("token xyz", "token: xyz", "token=xyz",
                  "password hunter2", "key abc123",
                  "api key abc", "api-key abc",
                  "private key abc", "seed phrase abc def",
                  "mnemonic abc", "secret abc",
                  "my token is abc123",
                  "password is hunter2",
                  "token-abc123", "token_abc123",
                  "token.abc123", "token/abc123",
                  "'token' 'abc123'",
                  "TOKEN XYZ", "ｔｏｋｅｎ xyz",
                  "tok\u200ben xyz", "tóken xyz",
                  "t\u043eken xyz", "tokens xyz",
                  "token|xyz", "token@xyz", "token#xyz",
                  "token;xyz", "passphrase xyz",
                  "bearer xyz", "token's xyz"):
            self.assertTrue(_secret_query(q), q)

    def test_secret_query_legit_unit(self):
        for q in ("token", "key", "password", "tokens",
                  "tokenize xyz", "keynote speaker",
                  "air shield", "red lions", "btc",
                  "crypto:BTC", "shop:bunker", "",
                  "seed", "private", "api",
                  "monkey business", "private jet",
                  "api key", "secret"):
            self.assertFalse(_secret_query(q), q)

    def test_secret_query_refused_not_echoed_doors(self):
        for action in ("catalog", "market", "browse",
                       "shops", "ranked_board", "clans",
                       "history", "armoury"):
            r = self.do(action, query="token xyzsecret")
            self.assertFalse(r["ok"], (action, r))
            self.assertNotIn("xyzsecret",
                             json.dumps(r), action)

    def test_secret_query_refused_write_uncharged(self):
        before = self.do("balance")
        r = self.do("transfer", target="bob", amount=100,
                    query="password hunter2secret")
        self.assertFalse(r["ok"], r)
        self.assertNotIn("hunter2secret", json.dumps(r))
        after = self.do("balance")
        self.assertEqual(before["wallet_ngn"],
                         after["wallet_ngn"])

    def test_bare_keyword_query_legit(self):
        for action in ("catalog", "market", "browse"):
            r = self.do(action, query="token")
            self.assertTrue(r["ok"], (action, r))
            self.assertEqual(r["query"], "token", r)

    def test_secret_query_beyond_end_not_echoed(self):
        r = self.do("catalog", query="key abcsecret",
                    page=9999)
        self.assertFalse(r["ok"], r)
        self.assertNotIn("abcsecret", json.dumps(r))

    def test_legit_query_still_echoed_next_page(self):
        r = self.do("catalog", query="btc")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["query"], "btc")

    def test_closed_vocab_echo_refused(self):
        for kw in ({"kind": "token xyzsecret"},
                   {"sort": "token xyzsecret"}):
            r = self.do("browse", **kw)
            self.assertFalse(r["ok"], (kw, r))
            self.assertNotIn("xyzsecret", json.dumps(r))
        r = self.do("quotes", symbols="token xyzsecret")
        self.assertFalse(r["ok"], r)
        self.assertNotIn("xyzsecret",
                         json.dumps(r).lower())

    def test_suggest_free_text_legit(self):
        r = self.do("suggest",
                    query="add a token reward system")
        self.assertTrue(r["ok"], r)

    def test_non_str_query_not_echoed(self):
        for action in ("browse", "shops"):
            r = self.do(action, query=["token", "xyzsecret"])
            self.assertFalse(r["ok"], (action, r))
            self.assertNotIn("xyzsecret", json.dumps(r))
        r = self.do("market", query="token\x7fxyzsecret")
        self.assertFalse(r["ok"], r)
        self.assertNotIn("xyzsecret", json.dumps(r))

    def test_clan_rows_canonical_handle(self):
        r = self.do("ranked_board", query="red-lions")
        self.assertEqual(
            r["clan_rows"][0]["canonical_id"],
            "red lions", r)


if __name__ == "__main__":
    unittest.main()
