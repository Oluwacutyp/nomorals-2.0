"""_page query visible-fields only (live=False).

_page matched the folded query against str(row) — the whole
dict repr — so query="hash"/"status"/"real_money"/"false"/
"ngn", an amount, a timestamp or a hash/id substring
returned rows whose visible text does not contain it.
Now matching is over _search_text: declared visible
name/text fields only (exact str, str list items, history
detail one level with the same allowlist), folded as
before, punctuation-only keeps raw over visible text,
rows with no searchable field never match a query, and
meta names query_scope="visible_fields+exact_handle".  Pagination
contract unchanged.  Play NGN, real_money=False.
"""
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import _page, _search_text, septorch


class EvilStr(str):
    pass


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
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

    # --- unit: _search_text / _page directly ---
    def test_search_text_allowlist_only(self):
        row = {"clan": "Red Lions", "treasury_ngn": 12345,
               "hash": "abc123hash", "real_money": False,
               "war_id": "war-7", "members": ["ada", 9, None],
               "params": {"item": "secret-thing"},
               "scores": {"Red Lions": 3}}
        text = _search_text(row)
        self.assertIn("Red Lions", text)
        self.assertIn("ada", text)
        for banned in ("12345", "abc123hash", "war-7",
                       "secret-thing", "treasury", "hash",
                       "real_money", "False"):
            self.assertNotIn(banned, text)

    def test_search_text_junk_never_crashes(self):
        self.assertEqual(_search_text(None), "")
        self.assertEqual(_search_text(42), "")
        self.assertEqual(_search_text({"name": EvilStr("x")}),
                         "")
        self.assertEqual(
            _search_text({"members": "ada"}), "")
        self.assertEqual(_search_text("BTC"), "BTC")

    def test_page_key_and_amount_queries_match_nothing(self):
        rows = [{"clan": "Red Lions", "treasury_ngn": 5000,
                 "hash": "deadbeef", "real_money": False}]
        for q in ("hash", "treasury", "real_money", "false",
                  "ngn", "5000", "deadbeef", "clan"):
            shown, meta = _page(rows, q, 1, 20)
            self.assertEqual(shown, [], q)
            self.assertEqual(meta["total"], 0, q)
            self.assertEqual(meta["query_scope"],
                             "visible_fields+exact_handle", q)

    def test_page_visible_and_folded_still_match(self):
        rows = [{"clan": "Red Lions"}, {"clan": "Àpò"}]
        shown, _ = _page(rows, "red-lions", 1, 20)
        self.assertEqual([r["clan"] for r in shown],
                         ["Red Lions"])
        shown, _ = _page(rows, "apo", 1, 20)
        self.assertEqual([r["clan"] for r in shown], ["Àpò"])

    def test_page_punctuation_raw_visible_only(self):
        rows = [{"name": "Blue-Whales", "hash": "---x"},
                {"name": "Red Lions", "hash": "---y"}]
        shown, _ = _page(rows, "---", 1, 20)
        self.assertEqual(shown, [])
        shown, _ = _page(rows, "-", 1, 20)
        self.assertEqual([r["name"] for r in shown],
                         ["Blue-Whales"])

    def test_page_no_searchable_field_never_matches(self):
        rows = [{"amount_ngn": 10, "hash": "abc"},
                {"name": "ada", "amount_ngn": 10}]
        shown, meta = _page(rows, "ada", 1, 20)
        self.assertEqual(len(shown), 1)
        shown, meta = _page(rows, "", 1, 20)
        self.assertEqual(meta["total"], 2)

    def test_page_string_rows_search_themselves(self):
        shown, meta = _page(["BTC", "ETH"], "btc", 1, 20)
        self.assertEqual(shown, ["BTC"])
        shown, _ = _page(["BTC"], "hash", 1, 20)
        self.assertEqual(shown, [])

    def test_page_pagination_contract_unchanged(self):
        rows = [{"name": f"n{i}"} for i in range(30)]
        shown, meta = _page(rows, "", 2, 20)
        self.assertEqual(len(shown), 10)
        self.assertEqual(meta["pages"], 2)
        shown, meta = _page(rows, "", 3, 20)
        self.assertIsNone(shown)
        self.assertTrue(meta["page_beyond_end"])
        self.assertEqual(meta["query_scope"],
                         "visible_fields+exact_handle")
        shown, meta = _page(rows, "", 0, 20)
        self.assertIsNone(shown)
        shown, meta = _page(rows, "", 1, 51)
        self.assertIsNone(shown)

    def test_history_detail_allowlist_no_op_or_hash(self):
        row = {"player": "ada", "action": "transfer",
               "detail": {"symbol": "BTC", "amount_ngn": 777,
                          "item": "duel-9", "unit": "NGN",
                          "from": "wallet_kobo",
                          "to": "bank_kobo",
                          "zone": "savanna",
                          "target": "bob",
                          "claimed": ["first-steps"]},
               "op_id": "op-xyz", "hash": "cafe",
               "prev": "beef"}
        text = _search_text(row)
        self.assertIn("transfer", text)
        self.assertIn("BTC", text)
        self.assertIn("savanna", text)
        self.assertIn("first-steps", text)
        for banned in ("777", "duel-9", "op-xyz", "cafe",
                       "beef", "NGN", "wallet_kobo",
                       "bank_kobo"):
            self.assertNotIn(banned, text)
        # detail item is an exact handle, like suggestions
        shown, _ = _page([row], "duel-9", 1, 20)
        self.assertEqual(len(shown), 1)
        shown, _ = _page([row], "duel", 1, 20)
        self.assertEqual(shown, [])
        shown, _ = _page([row], "ngn", 1, 20)
        self.assertEqual(shown, [])
        shown, _ = _page([row], "wallet", 1, 20)
        self.assertEqual(shown, [])

    # --- doors ---
    def test_clans_internal_queries_empty(self):
        for q in ("treasury_ngn", "war_record", "rating",
                  "member_count", "season_points"):
            r = self.do("clans", query=q)
            self.assertTrue(r.get("ok"), (q, r))
            self.assertEqual(r["rows"], [], q)
            self.assertEqual(r["query_scope"],
                             "visible_fields+exact_handle", q)
        r = self.do("clans", query="ada")
        self.assertEqual([x["clan"] for x in r["rows"]],
                         ["Red Lions"])

    def test_catalog_canonical_id_not_searchable(self):
        r = septorch("catalog", query="shop:",
                     store_path=self.store)
        self.assertEqual(r["rows"], [], r)
        r = septorch("catalog", query="canonical_id",
                     store_path=self.store)
        self.assertEqual(r["rows"], [], r)

    def test_market_symbol_searchable_key_not(self):
        r = septorch("market", query="btc",
                     store_path=self.store)
        self.assertEqual(r["total"], 1, r)
        self.assertEqual(r["query_scope"],
                         "visible_fields+exact_handle", r)
        r = septorch("market", query="canonical",
                     store_path=self.store)
        self.assertEqual(r["total"], 0, r)

    def test_duels_id_and_hash_not_searchable(self):
        r = self.do("ranked_challenge", "ada", target="cy",
                    amount=10000)
        self.assertTrue(r.get("ok"), r)
        duel_id = r.get("duel_id") or r.get("id")
        for q in ("hash", "stake_ngn_each", "real_money",
                  "false", "duel_id"):
            rr = self.do("duels", query=q)
            self.assertEqual(rr["rows"], [], (q, rr))
        if duel_id:
            # visible handle: exact lookup finds it, a
            # prefix/token does not match every duel
            rr = self.do("duels", query=str(duel_id))
            self.assertEqual(rr["total"], 1, rr)
            rr = self.do("duels", query="duel")
            self.assertEqual(rr["rows"], [], rr)
        rr = self.do("duels", query="ada")
        self.assertEqual(rr["total"], 1, rr)
        rr = self.do("duels", query="challenged")
        self.assertEqual(rr["total"], 1, rr)

    def test_history_action_searchable_hash_not(self):
        r = self.do("history", query="hash")
        self.assertEqual(r["rows"], [], r)
        r = self.do("history", query="prev")
        self.assertEqual(r["rows"], [], r)
        r = self.do("history", limit=5)
        self.assertTrue(r.get("ok"), r)
        if r["rows"]:
            act = r["rows"][0]["action"]
            rr = self.do("history", query=act)
            self.assertGreaterEqual(rr["total"], 1, rr)
            h = r["rows"][0].get("hash") or ""
            if len(h) >= 8:
                rr = self.do("history", query=h[:8])
                self.assertEqual(rr["rows"], [], rr)

    def test_shop_price_and_key_not_searchable(self):
        r = self.do("shop", query="price_ngn")
        self.assertEqual(r["items"], [], r)
        r = self.do("shop", query="repeatable")
        self.assertEqual(r["items"], [], r)
        r = self.do("shop", limit=1)
        self.assertTrue(r.get("ok"), r)
        slug = r["items"][0]["slug"]
        rr = self.do("shop", query=slug)
        self.assertGreaterEqual(rr["total"], 1, rr)

    def test_land_country_searchable_amount_not(self):
        r = self.do("land", query="rent_ngn_day")
        self.assertEqual(r["countries"], [], r)
        r = self.do("land", query="nigeria")
        self.assertGreaterEqual(r["total"], 1, r)

    def test_units_name_searchable_price_not(self):
        r = self.do("units", query="unit_price_ngn")
        self.assertEqual(r["rows"], [], r)
        r = self.do("units", query="power_each")
        self.assertEqual(r["rows"], [], r)
        r = self.do("units", limit=1)
        unit = r["rows"][0]["unit"]
        rr = self.do("units", query=unit)
        self.assertGreaterEqual(rr["total"], 1, rr)

    def test_rewards_and_next_actions_visible_only(self):
        r = self.do("rewards", query="amount_ngn")
        self.assertEqual(r["rows"], [], r)
        r = self.do("rewards", query="claimable")
        self.assertEqual(r["rows"], [], r)
        r = self.do("next_actions", query="params")
        self.assertEqual(r["rows"], [], r)
        r = self.do("next_actions", query="balance")
        self.assertGreaterEqual(r["total"], 1, r)

    def test_movement_country_searchable_fare_not(self):
        r = self.do("movement", query="fare_ngn")
        self.assertEqual(r["rows"] if "rows" in r else
                         r.get("destinations", []), [], r)
        r = self.do("movement", limit=1)
        self.assertTrue(r.get("ok"), r)

    def test_boards_amount_and_key_not_searchable(self):
        for action in ("ranked_board", "season_board",
                       "leaderboard", "clan_board",
                       "war_board"):
            r = self.do(action, query="rating")
            rows = r.get("rows", [])
            self.assertEqual(rows, [], (action, r))
        r = self.do("leaderboard", query="equity_ngn")
        self.assertEqual(r["rows"], [], r)
        r = self.do("leaderboard", query="ada")
        self.assertEqual([x["player"] for x in r["rows"]],
                         ["ada"], r)

    def test_suggestions_text_not_id(self):
        r = self.do("suggest",
                    query="more dragons please now")
        self.assertTrue(r.get("ok"), r)
        rr = self.do("suggestions", query="dragons")
        self.assertGreaterEqual(rr["total"], 1, rr)
        rr = self.do("suggestions", query="bounty_ngn")
        self.assertEqual(rr["rows"], [], rr)
        sid = self.do("suggestions")["rows"][0]["item"]
        rr = self.do("suggestions", query=str(sid))
        self.assertEqual(rr["total"], 1, rr)

    def test_armoury_composite_scope_named(self):
        r = self.do("armoury", query="total_ngn")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["mech_rows"], [], r)
        self.assertEqual(r["vehicle_rows"], [], r)
        self.assertEqual(
            r["mech_meta"].get("query_scope"),
            "visible_fields+exact_handle", r)

    def test_token_and_across_visible_fields(self):
        rows = [{"kind": "crypto", "symbol": "BTC"},
                {"kind": "crypto", "symbol": "ETH"}]
        shown, _ = _page(rows, "crypto btc", 1, 20)
        self.assertEqual([r["symbol"] for r in shown],
                         ["BTC"])
        shown, _ = _page(rows, "crypto zzz", 1, 20)
        self.assertEqual(shown, [])

    def test_handle_exact_only(self):
        rows = [{"canonical_id": "crypto:DASH",
                 "symbol": "DASH", "kind": "crypto"},
                {"canonical_id": "stock:DASH",
                 "symbol": "DASH", "kind": "stock"}]
        shown, _ = _page(rows, "crypto:dash", 1, 20)
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]["kind"], "crypto")
        shown, _ = _page(rows, "canonical", 1, 20)
        self.assertEqual(shown, [])

    def test_query_gate_uniform_no_echo(self):
        rows = [{"name": "ada"}]
        for bad in (123, True, "x" * 65, "a\x01b",
                    EvilStr("ada")):
            shown, meta = _page(rows, bad, 1, 20)
            self.assertIsNone(shown, bad)
            self.assertFalse(meta.get("ok"), meta)
        for secret in ("api_key=xyz123",
                       "api\u200bkey=xyz123",
                       "ａｐｉ_key=xyz123"):
            shown, meta = _page(rows, secret, 1, 20)
            self.assertIsNone(shown, secret)
            self.assertNotIn("xyz123", str(meta), meta)
            self.assertNotIn("query", meta, meta)
        shown, meta = _page(rows, None, 1, 20)
        self.assertEqual(len(shown), 1)

    def test_junk_rows_never_match_never_crash(self):
        rows = [None, 123, b"btc", ["Red"],
                {"name": 123}, {"members": "alice"},
                {"members": {"alice": 1}},
                {"members": [["alice"], {"name": "alice"}]},
                {"members": 7},
                {"detail": "btc"},
                {"detail": {"detail": {"symbol": "BTC"}}}]
        for q in ("alice", "btc", "123", "red"):
            shown, meta = _page(rows, q, 1, 20)
            self.assertEqual(shown, [], q)
        shown, meta = _page([], "alice", 2, 20)
        self.assertEqual(shown, [])
        self.assertTrue(meta["page_beyond_end"])

    def test_search_caps_named_in_meta(self):
        rows = [{"name": "a" * 600 + "needle"},
                {"members": ["x"] * 100}]
        shown, meta = _page(rows, "needle", 1, 20)
        self.assertEqual(shown, [])
        self.assertEqual(meta["search_truncated_rows"], 2)

    def test_catalog_name_and_handle(self):
        r = septorch("catalog", query="air shield",
                     store_path=self.store)
        self.assertGreaterEqual(r["total"], 1, r)
        r = septorch("catalog", query="shop:bunker",
                     store_path=self.store)
        self.assertEqual(r["total"], 1, r)
        self.assertEqual(r["rows"][0]["canonical_id"],
                         "shop:bunker", r)

    def test_armoury_bad_query_refused_not_empty(self):
        r = self.do("armoury", query="api_key=xyz123")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("xyz123", str(r), r)
        r = self.do("clans", query="x" * 65)
        self.assertFalse(r.get("ok"), r)

    def test_movement_origin_not_searchable(self):
        r = self.do("movement", limit=1)
        self.assertTrue(r.get("ok"), r)
        origin = r["location"]
        rr = self.do("movement", query=origin)
        dests = rr.get("destinations", [])
        self.assertTrue(all(
            d["country"] != origin for d in dests), rr)
        # origin matches only if a destination name
        # contains it — never via the constant from=
        self.assertEqual(
            rr["total"],
            sum(1 for d in self.do(
                "movement", limit=50)["destinations"]
                if origin in d["country"]), rr)


if __name__ == "__main__":
    unittest.main()
