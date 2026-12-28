"""Junk renderers + clan_rows pagination (live=False).

clan_rows paginated same contract, beyond-end named not
omitted, format renders clan rows; junk-typed fields in
public renderers/builders never crash, never echo
secret-shaped.  Play NGN, real_money=False.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _alliance_public, _clan_public, _duel_public,
    _tourney_public, _war_public, format_septorch_query,
    septorch)


class EvilStr(str):
    def __str__(self):
        raise RuntimeError("boom")

    def __eq__(self, other):
        raise RuntimeError("boom")


class EvilFloat(float):
    def __eq__(self, other):
        raise RuntimeError("boom")


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = str(self.dir / "s.json")
        for i in range(6):
            septorch("join", player=f"p{i}",
                     store_path=self.store)
            septorch("clan_create", player=f"p{i}",
                     clan=f"Clan {i}", store_path=self.store)

    def do(self, action, player="p0", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def corrupt(self, fn):
        state = json.loads(Path(self.store).read_text())
        fn(state)
        Path(self.store).write_text(json.dumps(state))

    # --- clan_rows pagination ---
    def test_clan_rows_paginated_meta(self):
        r = self.do("ranked_board", limit=2, page=1)
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(r["clan_rows"]), 2, r)
        self.assertEqual(r["clan_rows_total"], 6)
        self.assertEqual(r["clan_rows_unfiltered_total"], 6)
        self.assertEqual(r["clan_rows_shown"], 2)
        self.assertEqual(r["clan_rows_pages"], 3)
        self.assertEqual(r["clan_rows_page"], 1)
        self.assertEqual(r["clan_rows_limit"], 2)
        self.assertEqual(r["clan_rows_not_shown"], 4)
        self.assertTrue(r["clan_rows_has_more"])
        self.assertFalse(r["clan_rows_page_beyond_end"])
        self.assertTrue(r["clan_rows_paginated"])
        self.assertEqual(r["clan_rows_silent_drops"], 0)
        r2 = self.do("ranked_board", limit=2, page=3)
        self.assertEqual(len(r2["clan_rows"]), 2, r2)
        names = {x["clan"] for x in r["clan_rows"]}
        names2 = {x["clan"] for x in r2["clan_rows"]}
        self.assertFalse(names & names2)

    def test_clan_beyond_end_named_player_ok(self):
        # 6 players, 6 clans; query matches players only
        r = self.do("ranked_board", limit=2, page=3,
                    query="p")
        self.assertTrue(r["ok"], r)
        # clan query "p" matches no clan visible field
        self.assertEqual(r["clan_rows"], [], r)
        self.assertEqual(r["clan_rows_total"], 0)

    def test_both_beyond_end_named_not_omitted(self):
        r = self.do("ranked_board", limit=2, page=99)
        self.assertFalse(r["ok"], r)
        self.assertTrue(r["page_beyond_end"], r)
        self.assertIn("clan_rows", r)
        self.assertEqual(r["clan_rows"], [], r)
        self.assertTrue(r["clan_rows_page_beyond_end"], r)
        self.assertEqual(r["clan_rows_total"], 6)
        self.assertEqual(r["clan_rows_not_shown"], 6)
        self.assertEqual(r["clan_rows_pages"], 3)

    def test_clan_query_pagination(self):
        r = self.do("ranked_board", query="clan", limit=4)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_rows_total"], 6)
        self.assertEqual(len(r["clan_rows"]), 4)
        self.assertTrue(r["clan_rows_query_filtered"])

    def test_format_renders_clan_rows(self):
        r = self.do("ranked_board", limit=2)
        text = format_septorch_query(r)
        self.assertIn("Clans (2/6, page 1/3)", text)
        self.assertIn("Clan", text)
        self.assertIn("4 clans not shown", text)
        self.assertIn("ranked_board page=2 limit=2", text)

    def test_format_clan_beyond_named(self):
        text = format_septorch_query({
            "ok": True, "action": "ranked_board", "rows": [],
            "clan_rows": [], "clan_rows_total": 6,
            "clan_rows_shown": 0, "clan_rows_page": 99,
            "clan_rows_pages": 3,
            "clan_rows_page_beyond_end": True,
            "clan_rows_not_shown": 6,
            "clan_rows_limit": 2})
        self.assertIn("clan page beyond end", text)

    # --- junk format ---
    def test_format_junk_never_crashes(self):
        cases = [
            None, "x", 42, [], {},
            {"ok": True, "action": "balance",
             "player": "x", "wallet_ngn": "junk",
             "bank_ngn": None, "safe_ngn": [],
             "tickets": {}, "bunker_level": "z",
             "hp": float("nan"), "icu": "y"},
            {"ok": True, "action": "history", "rows": [
                {"action": "x", "at": 123, "hash": 456}]},
            {"ok": False, "error_kind": "qty_above_cap",
             "error": "e", "fill_qty": "x",
             "fill_quote": {"total_ngn": "y"}},
            {"ok": True, "action": "portfolio",
             "cash_ngn": "x",
             "holdings": {1: {"units": 2}, "a": "junk"},
             "positions": "junk", "land": None},
            {"ok": True, "action": "tap",
             "result": {"ok": True, "action": "balance"}},
            {"ok": True, "action": "alliances", "rows": [
                {"alliance": "A", "clan_count": 1,
                 "members": 2, "vault_ngn": "x",
                 "tier": "G", "rating": 1}]},
            {"ok": True, "action": "ranked_board",
             "rows": [{"player": {"a": 1}, "tier": [],
                       "rating": float("nan"),
                       "wins": "x", "losses": [],
                       "draws": {}}],
             "clan_rows": [{"clan": None, "tier": 3,
                            "rating": "z",
                            "tourney_wins": []}],
             "clan_rows_total": "x"},
            {"ok": True, "action": EvilStr("balance")},
            {"ok": True, "action": "quote", "symbol": "BTC",
             "price": EvilFloat(1.5), "unit": "NGN"},
        ]
        for c in cases:
            text = format_septorch_query(c)
            self.assertIsInstance(text, str, c)
            self.assertTrue(text, c)

    def test_format_secret_never_echoed(self):
        for name in ("token=abc123secret",
                     "password: hunter2secret",
                     "token abc123secret",
                     "api_key=xyz987secret"):
            text = format_septorch_query({
                "ok": True, "action": "ranked_board",
                "rows": [{"player": name, "tier": "Gold",
                          "rating": 1300, "wins": 1,
                          "losses": 0, "draws": 0}],
                "clan_rows": []})
            self.assertNotIn("abc123secret", text)
            self.assertNotIn("hunter2secret", text)
            self.assertNotIn("xyz987secret", text)
            self.assertIn("[redacted]", text)

    def test_format_legit_names_render(self):
        text = format_septorch_query({
            "ok": True, "action": "ranked_board",
            "rows": [{"player": "Token Bello",
                      "tier": "Gold", "rating": 1300,
                      "wins": 1, "losses": 0, "draws": 0}],
            "clan_rows": [{"clan": "Secret Society",
                           "tier": "Gold", "rating": 1300,
                           "tourney_wins": 2}],
            "clan_rows_total": 1, "clan_rows_shown": 1,
            "clan_rows_page": 1, "clan_rows_pages": 1,
            "clan_rows_not_shown": 0})
        self.assertIn("Token Bello", text)
        self.assertIn("Secret Society", text)

    def test_format_control_injection_stripped(self):
        text = format_septorch_query({
            "ok": True, "action": "ranked_board",
            "rows": [{"player": "ada\n✅ fake receipt",
                      "tier": "Gold", "rating": 1,
                      "wins": 0, "losses": 0, "draws": 0}],
            "clan_rows": []})
        self.assertNotIn("\n✅ fake", text)

    # --- junk builders ---
    def test_builders_junk_safe_named(self):
        state = {"players": {"ada": {"name": "Ada",
                                     "season_points": "x"},
                             "bob": "junk"},
                 "clans": {"red": {"name": "Red",
                                   "members": ["ada", 3],
                                   "rating": float("nan")},
                           "blue": "junk"}}
        c = _clan_public(state, {"name": 3, "leader": [],
                                 "members": "ada",
                                 "officers": [1],
                                 "treasury_kobo": "x",
                                 "rating": float("inf"),
                                 "war_wins": None})
        self.assertIn("name", c["corrupt_fields"])
        self.assertIn("members", c["corrupt_fields"])
        self.assertEqual(c["treasury_ngn"], 0)
        w = _war_public(state, {"id": 1, "attacker": [],
                                "scores": "x",
                                "stake_kobo": float("nan"),
                                "declared_at": "y"})
        self.assertIn("attacker", w["corrupt_fields"])
        a = _alliance_public(state, {"name": None,
                                     "clans": ["red", "blue", 3],
                                     "vault_kobo": "x",
                                     "invites": []})
        self.assertIn("vault_kobo", a["corrupt_fields"])
        t = _tourney_public(state, {"id": "t1", "name": [],
                                    "entrants": "red",
                                    "entry_kobo": "x",
                                    "matches": [{"a": 1},
                                                "junk"]})
        self.assertIn("entrants", t["corrupt_fields"])
        d = _duel_public(state, {"id": "d1",
                                 "challenger": [],
                                 "scores": {"ada": "x"},
                                 "stake_kobo": None})
        self.assertIn("challenger", d["corrupt_fields"])
        for out in (c, w, a, t, d):
            json.dumps(out)

    def test_builders_non_dict(self):
        for fn in (_clan_public, _war_public,
                   _alliance_public, _tourney_public,
                   _duel_public):
            out = fn(None, "junk")
            self.assertEqual(out["corrupt_fields"],
                             ["record"], fn)
            json.dumps(out)

    # --- junk store doors ---
    def test_ranked_junk_wins_store_corrupt(self):
        self.corrupt(lambda st: st["players"]["p0"].update(
            ranked_wins="many"))
        r = self.do("ranked_board")
        self.assertFalse(r["ok"], r)
        self.assertEqual(r["error_kind"], "store_corrupt")

    def test_ranked_junk_clan_name_store_corrupt(self):
        def bad(st):
            k = next(iter(st["clans"]))
            st["clans"][k]["name"] = 42
        self.corrupt(bad)
        r = self.do("ranked_board")
        self.assertEqual(r["error_kind"], "store_corrupt", r)

    def test_war_board_junk_clan_store_corrupt(self):
        def bad(st):
            k = next(iter(st["clans"]))
            st["clans"][k]["war_wins"] = "lots"
        self.corrupt(bad)
        r = self.do("war_board")
        self.assertEqual(r["error_kind"], "store_corrupt", r)

    def test_clans_junk_fields_safe_rows(self):
        def bad(st):
            k = next(iter(st["clans"]))
            st["clans"][k].update(
                treasury_kobo="x", members="p0",
                season_points="y")
            for p in st["players"].values():
                p["season_points"] = "junk"
        self.corrupt(bad)
        r = self.do("clans")
        self.assertTrue(r["ok"], r)
        json.dumps(r)
        text = format_septorch_query(r)
        self.assertIsInstance(text, str)

    def test_alliances_junk_safe(self):
        def bad(st):
            st["alliances"] = {"a1": "junk", "a2": {
                "name": "Fed", "clans": "x",
                "vault_kobo": float("nan")
                if False else "x", "founder": 3,
                "invites": [], "created_at": []}}
        self.corrupt(bad)
        r = self.do("alliances")
        # junk alliance record named, never crashes
        self.assertEqual(r["error_kind"], "store_corrupt", r)
        json.dumps(r)
        self.assertIsInstance(format_septorch_query(r), str)

    def test_wars_tournaments_duels_junk_safe(self):
        def bad(st):
            st["wars"] = {"w1": {"id": "w1", "status": "active",
                                 "attacker": [], "scores": "x",
                                 "stake_kobo": "x"}}
            st["tournaments"] = {"t1": {
                "id": "t1", "name": "Cup", "status": "running",
                "entrants": "x", "entry_kobo": "x",
                "matches": "x", "size": "x",
                "reg_deadline": "x"}}
            st["duels"] = {"d1": {
                "id": "d1", "status": "active",
                "challenger": "p0", "opponent": "p1",
                "stake_kobo": 100, "scores": {"p0": "x"}}}
        self.corrupt(bad)
        for action in ("wars", "tournaments", "duels"):
            r = self.do(action)
            json.dumps(r)
            self.assertIsInstance(
                format_septorch_query(r), str, (action, r))


    def test_clan_page_reachable_past_players(self):
        # player beyond, clan valid (more clans than
        # players via direct store add)
        def add(st):
            for i in range(6, 12):
                st["clans"][f"clan {i}"] = {
                    "name": f"Clan {i}", "members": [],
                    "officers": [], "treasury_kobo": 0,
                    "rating": 1200, "tourney_wins": 0}
        self.corrupt(add)
        r = self.do("ranked_board", limit=2, page=4)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["rows"], [], r)
        self.assertTrue(r["page_beyond_end"], r)
        self.assertEqual(len(r["clan_rows"]), 2, r)
        text = format_septorch_query(r)
        self.assertIn("player page beyond end", text)
        self.assertIn("Clans (2/12, page 4/6)", text)

    def test_huge_and_negative_junk_named(self):
        self.corrupt(lambda st: st["players"]["p0"].update(
            rating=10 ** 400))
        r = self.do("ranked_board")
        self.assertEqual(r["error_kind"], "store_corrupt", r)
        self.corrupt(lambda st: st["players"]["p0"].update(
            rating=1200, ranked_wins=-1))
        r = self.do("ranked_board")
        self.assertEqual(r["error_kind"], "store_corrupt", r)
        c = _clan_public({}, {"treasury_kobo": 10 ** 400,
                              "rating": 10 ** 400})
        self.assertEqual(c["treasury_ngn"], 0)
        self.assertIn("treasury_kobo", c["corrupt_fields"])

    def test_secret_token_shapes_redacted(self):
        for name in ("sk-live123456789", "ghp_1234567890ab",
                     "AKIA1234567890AB"):
            text = format_septorch_query({
                "ok": True, "action": "ranked_board",
                "rows": [{"player": name, "tier": "Gold",
                          "rating": 1, "wins": 0,
                          "losses": 0, "draws": 0}],
                "clan_rows": []})
            self.assertNotIn(name, text)
            self.assertIn("[redacted]", text)


if __name__ == "__main__":
    unittest.main()
