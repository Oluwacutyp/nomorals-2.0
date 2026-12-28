"""Dict secret echo + history detail + corrupt naming +
ux clan fold (live=False).

Every public dict surface deep-redacts secret-shaped
free text (legit Secret Society/Token Bello render),
history detail never echoes raw, builder/door corrupt
naming is one closed vocab, ux clan rows above fold
with below-fold count named.  Play NGN,
real_money=False.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _alliance_public, _clan_public, _duel_public,
    _history_public, _public_dict, _tourney_public,
    _war_public,
    bulk_quotes, format_septorch_query, instant_feedback,
    quote, septorch, septorch_query, ux_card)

CANARY = "canary123456"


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

    def assertNoCanary(self, obj):
        self.assertNotIn(CANARY, json.dumps(obj, default=str))

    # --- history detail / hash ---
    def test_history_detail_secret_redacted(self):
        self.corrupt(lambda st: st["ledger"].append({
            "player": "p0", "action": "buy",
            "detail": {"note": f"token={CANARY}",
                       "symbol": "BTC"},
            "op_id": "x1", "at": "2026-12-27T00:00:00Z",
            "prev": "genesis", "hash": "a" * 64}))
        r = self.do("history", limit=5)
        self.assertTrue(r["ok"], r)
        self.assertNoCanary(r)
        row = r["rows"][0]
        self.assertIn("secret_redactions", row)
        self.assertEqual(row["detail"]["symbol"], "BTC")
        self.assertIn("[redacted]", row["detail"]["note"])

    def test_history_hash_secret_redacted_legit_kept(self):
        self.corrupt(lambda st: st["ledger"].extend([
            {"player": "p0", "action": "buy", "detail": {},
             "op_id": "x1", "at": "2026-12-27T00:00:00Z",
             "prev": "genesis", "hash": "b" * 64},
            {"player": "p0", "action": "sell", "detail": {},
             "op_id": f"token={CANARY}",
             "at": "2026-12-27T01:00:00Z",
             "prev": f"password {CANARY}",
             "hash": f"secret={CANARY}"}]))
        r = self.do("history", limit=5)
        self.assertNoCanary(r)
        hashes = [x["hash"] for x in r["rows"]]
        self.assertIn("b" * 64, hashes)

    def test_history_detail_nested_key_and_legit_name(self):
        row = _history_public({
            "player": "p0", "action": "clan_create",
            "detail": {"clan": "Secret Society",
                       f"token={CANARY}": "x",
                       "nested": [{"note":
                                   f"sk-{CANARY}abcd"}]},
            "op_id": "x", "at": "2026-12-27", "prev": "g",
            "hash": "c" * 64})
        self.assertNoCanary(row)
        self.assertEqual(row["detail"]["clan"],
                         "Secret Society")

    def test_history_junk_ledger_rows_counted(self):
        self.corrupt(lambda st: st["ledger"].extend(
            ["junk", {"no_player": 1},
             {"player": "p0", "action": 42,
              "detail": "raw", "hash": 7}]))
        r = self.do("history", limit=50)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["corrupt_ledger_rows"], 2)
        junk = [x for x in r["rows"]
                if x.get("corrupt_fields")]
        self.assertTrue(junk, r["rows"])
        self.assertIn("detail", junk[0]["corrupt_fields"])
        self.assertEqual(junk[0]["corrupt_naming"],
                         "builder_corrupt_fields")
        self.assertIn("corrupt_rows", r)

    # --- builders ---
    def test_clan_builder_secret_name_legit_renders(self):
        state = {"players": {}, "clans": {}}
        c = _clan_public(state, {
            "name": f"token={CANARY}", "leader": "Token Bello",
            "members": [], "officers": [f"key={CANARY}"]})
        self.assertNoCanary(c)
        self.assertEqual(c["leader"], "Token Bello")
        c2 = _clan_public(state, {"name": "Secret Society",
                                  "members": []})
        self.assertEqual(c2["clan"], "Secret Society")

    def test_war_builder_settled_how_hash_redacted(self):
        w = _war_public({"clans": {}}, {
            "id": "war-1", "status": "settled",
            "attacker": "a", "defender": "b",
            "settled_how": f"secret {CANARY}",
            "hash": f"token={CANARY}"})
        self.assertNoCanary(w)
        self.assertIn("[redacted]", w["settled_how"])

    def test_tourney_duel_alliance_secret_redacted(self):
        state = {"players": {}, "clans": {}}
        t = _tourney_public(state, {
            "id": "t1", "name": f"password={CANARY}",
            "status": "settled", "entrants": [],
            "hash": f"ghp_{CANARY}abcd"})
        d = _duel_public(state, {
            "id": "d1", "status": "settled",
            "challenger": f"token={CANARY}",
            "opponent": "p1",
            "rating_delta": {f"key={CANARY}": 5}})
        a = _alliance_public(state, {
            "name": f"secret={CANARY}", "clans": [],
            "founder": f"token {CANARY}"})
        for obj in (t, d, a):
            self.assertNoCanary(obj)

    def test_builder_corrupt_naming_closed_vocab(self):
        c = _clan_public({"players": {}}, {
            "name": 42, "members": "junk",
            "treasury_kobo": float("nan")})
        self.assertEqual(c["corrupt_naming"],
                         "builder_corrupt_fields")
        self.assertIn("name", c["corrupt_fields"])

    # --- boundary ---
    def test_portfolio_secret_key_redacted_copy(self):
        self.corrupt(lambda st: st["players"]["p0"].update({
            "holdings": {f"token={CANARY}":
                         {"units": 3, "cost_kobo": 1}}}))
        r = self.do("portfolio")
        self.assertNoCanary(r)
        self.assertIn("secret_redactions", r)
        # returned copy: mutating it cannot reach state
        r["holdings"]["evil"] = {"units": 99}
        r2 = self.do("portfolio")
        self.assertNotIn("evil", r2["holdings"])

    def test_boundary_legit_names_and_receipt_kept(self):
        r = self.do("balance")
        self.assertTrue(r["ok"], r)
        self.assertNotIn("secret_redactions", r)
        septorch("join", player="p9",
                 store_path=self.store)
        septorch("clan_create", player="p9",
                 clan="Secret Society",
                 store_path=self.store)
        r2 = self.do("clan", player="p9",
                     clan="Secret Society")
        self.assertEqual(r2["clan"], "Secret Society", r2)
        self.assertIn("Secret Society",
                      format_septorch_query(r2))

    def test_bulk_quotes_secret_symbol_key_redacted(self):
        r = bulk_quotes([f"token={CANARY}"],
                        fetcher=lambda url: "")
        self.assertNoCanary(r)

    def test_quote_secret_symbol_redacted(self):
        r = quote(f"token={CANARY}", fetcher=lambda url: "")
        self.assertNoCanary(r)

    def test_instant_feedback_secret_action_redacted(self):
        r = instant_feedback(f"token={CANARY}")
        self.assertNoCanary(r)
        self.assertEqual(r["action"], "[redacted]")

    def test_query_door_secret_detail_redacted(self):
        self.corrupt(lambda st: st["ledger"].append({
            "player": "p0", "action": "buy",
            "detail": {"note": f"bearer {CANARY}"},
            "op_id": "x", "at": "2026-12-27", "prev": "g",
            "hash": "d" * 64}))
        r = septorch_query("history", player="p0",
                           store_path=self.store, limit=5)
        self.assertNoCanary(r)
        self.assertIn("ux", r)

    # --- corrupt summary doors ---
    def test_clans_list_corrupt_summary(self):
        def bad(st):
            k = sorted(st["clans"])[0]
            st["clans"][k]["treasury_kobo"] = "junk"
            st["clans"][k]["rating"] = "junk"
        self.corrupt(bad)
        r = self.do("clans", limit=50)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["corrupt_rows"], 1)
        self.assertIn("treasury_kobo", r["corrupt_fields"])
        self.assertEqual(r["corrupt_scope"],
                         "filtered_pre_query_pre_page")
        self.assertEqual(r["corrupt_policy"],
                         "builder_safe_defaults")
        self.assertEqual(r["corrupt_naming"],
                         "builder_corrupt_fields")

    def test_wars_alliances_corrupt_summary(self):
        def bad(st):
            st["wars"] = {"war-1": {
                "id": "war-1", "status": "settled",
                "attacker": "a", "defender": "b",
                "stake_kobo": "junk"}}
            st["alliances"] = {"al1": {
                "name": "Al", "clans": [],
                "vault_kobo": "junk"}}
        self.corrupt(bad)
        r = self.do("wars", limit=50)
        self.assertEqual(r.get("corrupt_rows"), 1, r)
        self.assertIn("stake_kobo", r["corrupt_fields"])
        r2 = self.do("alliances", limit=50)
        self.assertEqual(r2.get("corrupt_rows"), 1, r2)
        self.assertIn("vault_kobo", r2["corrupt_fields"])

    # --- ux fold ---
    def test_ux_clan_above_fold_below_named(self):
        r = self.do("ranked_board", limit=20)
        card = ux_card(r, actor="p0")
        joined = "\n".join(card["lines"])
        self.assertIn("Clans", joined)
        self.assertIn("Clan", joined)
        self.assertEqual(card["clan_rows_below_fold"], 2)
        self.assertIn("below fold", joined)
        self.assertGreater(card["lines_total"], 12)
        self.assertGreater(card["lines_below_fold"], 0)

    def test_ux_full_player_page_clan_pulled_up(self):
        out = {"ok": True, "action": "ranked_board",
               "rows": [{"player": f"p{i}", "tier": "Bronze",
                         "rating": 1200, "wins": 0,
                         "losses": 0, "draws": 0}
                        for i in range(20)],
               "clan_rows": [{"clan": f"Clan {i}",
                              "tier": "Bronze",
                              "rating": 1200,
                              "tourney_wins": 0}
                             for i in range(6)],
               "clan_rows_total": 6, "clan_rows_shown": 6,
               "clan_rows_page": 1, "clan_rows_pages": 1,
               "clan_rows_not_shown": 0,
               "clan_rows_limit": 20}
        card = ux_card(out, actor="p0")
        joined = "\n".join(card["lines"])
        self.assertIn("Clans (6/6", joined)
        self.assertIn("Clan 0", joined)
        self.assertEqual(card["clan_rows_below_fold"], 3)
        self.assertIn("3 clan rows below fold", joined)

    def test_ux_small_card_no_below_fold(self):
        r = self.do("ranked_board", limit=2)
        card = ux_card(r, actor="p0")
        # 2 of 6 clan rows on card; rest named below fold
        self.assertEqual(card["clan_rows_below_fold"], 4)
        self.assertIn("4 clan rows below fold",
                      "\n".join(card["lines"]))
        self.assertIn("Clans", "\n".join(card["lines"]))


    def test_breaker_regex_variants(self):
        cases = [
            f"tokens={CANARY}", f"token-{CANARY}",
            f"token_{CANARY}", '{"token": "' + CANARY + '"}',
            'password: "correct horse battery staple"',
            "seed phrase alpha bravo charlie delta echo",
            "sk_live_" + CANARY, "ghp_" + CANARY,
            "t\u043eken=" + CANARY,
            "Bearer abcdefghij",
            "Authorization: Basic " + CANARY,
        ]
        for c in cases:
            out = _public_dict({"note": c})
            blob = json.dumps(out)
            self.assertNotIn(CANARY, blob, c)
            self.assertNotIn("horse battery", blob, c)
            self.assertNotIn("bravo charlie", blob, c)
            self.assertIn("secret_redactions", out, c)

    def test_breaker_legit_token_2026_renders(self):
        out = _public_dict({"clan": "Token 2026",
                            "x": "Secret Society 2026"})
        self.assertEqual(out["clan"], "Token 2026")
        self.assertNotIn("secret_redactions", out)

    def test_breaker_payload_integrity(self):
        septorch("join", player="Token abc123456",
                 store_path=self.store)
        r = septorch_query(
            "balance", player="Token abc123456",
            actor="Token abc123456",
            store_path=self.store)
        buttons = r["ux"]["buttons"]
        self.assertTrue(buttons, r)
        payload = buttons[0]["payload"]
        self.assertEqual(payload["actor"],
                         "Token abc123456")
        self.assertEqual(payload["params"]["player"],
                         "Token abc123456")

    def test_breaker_history_search_oracle_closed(self):
        self.corrupt(lambda st: st["ledger"].append({
            "player": "p0", "action": "buy",
            "detail": {"note": "token=canarytarget9"},
            "op_id": "x9", "at": "2026-12-27T00:00:00Z",
            "prev": "genesis", "hash": "c" * 64}))
        r = self.do("history", query="canarytarget9")
        self.assertEqual(r["total"], 0, r)
        self.assertEqual(r["corrupt_scope"],
                         "all_player_rows_pre_page")
        r2 = self.do("history", page=99)
        self.assertFalse(r2["ok"])
        self.assertIn("corrupt_rows", r2)
        self.assertIn("corrupt_ledger_rows", r2)

    def test_breaker_junk_leaf_and_collision(self):
        out = _public_dict({
            "x": b"token=" + CANARY.encode(),
            "y": float("nan"),
            "token=a1": 1, "token=b2": 2})
        blob = json.dumps(out)
        self.assertNotIn(CANARY, blob)
        self.assertIn("bytes", blob)
        self.assertIn("collision", blob)
        self.assertEqual(len([k for k in out
                              if k.startswith("token=[redacted]")]),
                         2)

    def test_breaker_instant_and_clean_summary(self):
        self.assertEqual(
            instant_feedback("sk-" + CANARY)["action"],
            "[redacted]")
        self.assertEqual(
            instant_feedback("secret society")["action"],
            "secret society")
        r = self.do("clans")
        self.assertEqual(r["corrupt_rows"], 0)
        self.assertEqual(r["corrupt_fields"], [])
        r2 = self.do("clans", page=99)
        self.assertFalse(r2["ok"])
        self.assertIn("corrupt_rows", r2)

    def test_breaker_verify_junk_ledger(self):
        state = json.loads(
            Path(self.store).read_text())
        state["ledger"].append("junk")
        state["ledger"].append({"player": "p0"})
        Path(self.store).write_text(json.dumps(state))
        r = self.do("verify")
        self.assertFalse(r["ok"], r)
        self.assertGreaterEqual(r["broken_links"], 2)

if __name__ == "__main__":
    unittest.main()
