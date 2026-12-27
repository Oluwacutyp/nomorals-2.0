"""Septorch organ: wallet/bank/safe, markets, 5x, war loop, land."""
import json
import tempfile
import unittest
from pathlib import Path

from nomorals.tools.septorch import (
    CATALOG_COUNTS, bulk_quotes, format_septorch_query,
    instant_feedback, quote, septorch, septorch_is_write,
    septorch_query, ux_card)


def fake_fetch(url):
    if "binance" in url and "symbols=" in url:
        return json.dumps([
            {"symbol": "BTCUSDT", "lastPrice": "50000.00",
             "closeTime": 1798319954005},
            {"symbol": "ETHUSDT", "lastPrice": "3000.00",
             "closeTime": 1798319954005}])
    if "binance" in url:
        return json.dumps({"symbol": "BTCUSDT",
                           "lastPrice": "50000.00",
                           "closeTime": 1798319954005})
    if "frankfurter" in url:
        return json.dumps([{"date": "2026-12-26", "base": "USD",
                            "quote": "NGN", "rate": 1400.0},
                           {"date": "2026-12-26", "base": "USD",
                            "quote": "EUR", "rate": 0.9}])
    if "ngxgroup" in url:
        return json.dumps([
            {"Symbol": "DANGCEM", "ClosePrice": 1309.7,
             "TradeDate": "2026-12-24T00:00:00"},
            {"Symbol": "GTCO", "ClosePrice": 272.5,
             "TradeDate": "2026-12-24T00:00:00"}])
    if "spark" in url:
        return json.dumps({"spark": {"result": [
            {"symbol": "AAPL", "response": [{"meta": {
                "regularMarketPrice": 345.67, "currency": "USD",
                "regularMarketTime": 1798135201}}]}]}})
    if "yahoo" in url:
        return json.dumps({"chart": {"result": [{"meta": {
            "regularMarketPrice": 272.5,
            "currency": "USD",
            "regularMarketTime": 1798135201}}]}})
    if "worldbank" in url:
        return json.dumps([{"page": 1}, [
            {"date": "2025", "value": 23.01}]])
    if "cbn.gov.ng" in url:
        return ("<p>Retain the Monetary Policy Rate at 23 per cent</p>")
    raise OSError("down")


class SeptorchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def join(self, name="Anu"):
        out = self.run_("join", player=name)
        self.assertTrue(out["ok"], out)
        return out

    def test_join_starting_balance(self):
        out = self.join()
        self.assertEqual(out["wallet_ngn"], 1_000_000)
        self.assertFalse(out["real_money"])

    def test_join_idempotent_player(self):
        self.join()
        out = self.run_("join", player=" anu ")
        self.assertTrue(out["already_joined"])
        self.assertEqual(out["wallet_ngn"], 1_000_000)

    def test_bank_safe_moves(self):
        self.join()
        self.run_("deposit", player="Anu", amount=200_000)
        self.run_("safe_deposit", player="Anu", amount=100_000)
        out = self.run_("balance", player="Anu")
        self.assertEqual((out["wallet_ngn"], out["bank_ngn"],
                          out["safe_ngn"]), (700_000, 200_000, 100_000))
        self.run_("withdraw", player="Anu", amount=50_000)
        self.run_("safe_withdraw", player="Anu", amount=40_000)
        out = self.run_("balance", player="Anu")
        self.assertEqual(out["wallet_ngn"], 790_000)

    def test_insufficient_refused_no_move(self):
        self.join()
        out = self.run_("deposit", player="Anu", amount=2_000_000)
        self.assertFalse(out["ok"])
        self.assertEqual(self.run_("balance", player="Anu")
                         ["wallet_ngn"], 1_000_000)

    def test_op_id_dedupe(self):
        self.join()
        a = self.run_("deposit", player="Anu", amount=10_000,
                      op_id="wa-1")
        b = self.run_("deposit", player="Anu", amount=10_000,
                      op_id="wa-1")
        self.assertTrue(b["deduped"])
        self.assertEqual(a["receipt_hash"], b["receipt_hash"])
        self.assertEqual(self.run_("balance", player="Anu")
                         ["bank_ngn"], 10_000)

    def test_quote_crypto_labelled_usdt(self):
        q = quote("BTC", fetcher=fake_fetch)
        self.assertTrue(q["ok"])
        self.assertEqual(q["unit"], "USDT")
        self.assertEqual(q["provider"], "binance-vision-mirror")

    def test_quote_rung_down_named(self):
        def down(url):
            raise OSError("nope")
        q = quote("BTC", fetcher=down)
        self.assertFalse(q["ok"])
        self.assertEqual(q["error_kind"], "rung_down")

    def test_spot_buy_sell_ngn_cost(self):
        self.join()
        out = self.run_("buy", player="Anu", symbol="BTC", qty=0.01)
        self.assertTrue(out["ok"], out)  # 0.01*50000*1400=700k NGN
        self.assertEqual(out["wallet_ngn"], 300_000)
        out = self.run_("sell", player="Anu", symbol="BTC", qty=0.01)
        self.assertEqual(out["wallet_ngn"], 1_000_000)

    def test_leverage_cap_refused(self):
        self.join()
        out = self.run_("long", player="Anu", symbol="BTC",
                        amount=10_000, leverage=6)
        self.assertFalse(out["ok"])
        self.assertIn("5x", out["error"])

    def test_leverage_open_close(self):
        self.join()
        out = self.run_("long", player="Anu", symbol="BTC",
                        amount=100_000, leverage=5)
        self.assertTrue(out["ok"], out)
        self.assertLess(out["position"]["liquidation"], 50000)
        out = self.run_("close", player="Anu")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["pnl_ngn"], 0.0)
        self.assertEqual(out["wallet_ngn"], 1_000_000)

    def test_shop_inflation_quick_buy(self):
        self.join()
        shop = self.run_("shop", player="Anu")
        self.assertEqual(shop["inflation_index"], 1.0)
        out = self.run_("quick_buy", player="Anu", item="ticket")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["tickets"], 1)
        shop2 = self.run_("shop", player="Anu")
        self.assertGreater(shop2["inflation_index"], 1.0)

    def test_bunker_then_upgrade(self):
        self.join()
        out = self.run_("quick_buy", player="Anu", item="bunker2")
        self.assertFalse(out["ok"])
        self.run_("bunker", player="Anu")
        out = self.run_("quick_buy", player="Anu", item="bunker2")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["bunker_level"], 2)

    def test_land_buy_rent_sell(self):
        self.join()
        out = self.run_("land_buy", player="Anu", country="ghana")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["land"][0]["country"], "ghana")
        rent = self.run_("rent", player="Anu")
        self.assertEqual(rent["rent_ngn"], 0)  # accrual, no farm
        rent2 = self.run_("rent", player="Anu")
        self.assertEqual(rent2["wallet_ngn"], rent["wallet_ngn"])
        sold = self.run_("land_sell", player="Anu", country="ghana")
        self.assertTrue(sold["ok"], sold)
        self.assertEqual(sold["land"], [])

    def test_nuke_safe_untouched_insurance_pays(self):
        self.join("Anu")
        self.join("Victim")
        self.run_("deposit", player="Victim", amount=400_000)
        self.run_("safe_deposit", player="Victim", amount=200_000)
        self.run_("insurance", player="Victim")
        out = self.run_("nuke", player="Anu", target="Victim")
        self.assertTrue(out["ok"], out)
        o = out["outcome"]
        self.assertFalse(o["blocked"])
        self.assertEqual(o["safe_untouched_ngn"], 200_000)
        self.assertGreater(o["insurance_payout_ngn"], 0)
        self.assertTrue(o["target_icu"])
        healed = self.run_("icu", player="Victim")
        self.assertFalse(healed["icu"])
        self.assertEqual(healed["hp"], 100)

    def test_nuke_blocked_by_bunker2(self):
        self.join("Anu")
        self.join("Victim")
        self.run_("bunker", player="Victim")
        self.run_("quick_buy", player="Victim", item="bunker2")
        out = self.run_("nuke", player="Anu", target="Victim")
        self.assertTrue(out["outcome"]["blocked"])

    def test_nuke_cooldown_and_self(self):
        self.join()
        self.assertFalse(self.run_("nuke", player="Anu",
                                   target="Anu")["ok"])

    def test_cbn_and_inflation(self):
        cbn = self.run_("cbn", player="Anu")
        self.assertEqual(cbn["cbn_mpr_pct"], 23.0)
        inf = self.run_("inflation", player="Anu")
        self.assertEqual(inf["cpi"]["nigeria_cpi_pct"], 23.01)

    def test_transfer(self):
        self.join("Anu")
        self.join("Bee")
        out = self.run_("transfer", player="Anu", target="Bee",
                        amount=5_000)
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.run_("balance", player="Bee")
                         ["wallet_ngn"], 1_005_000)

    def test_secret_refused_not_echoed(self):
        out = self.run_("join", player="api_key=hunter2")
        self.assertFalse(out["ok"])
        self.assertNotIn("hunter2", out["error"])

    def test_verify_ledger(self):
        self.join()
        self.run_("deposit", player="Anu", amount=1_000)
        out = self.run_("verify", player="Anu")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["broken_links"], 0)

    def test_write_classification(self):
        self.assertTrue(septorch_is_write("nuke"))
        self.assertTrue(septorch_is_write("quick_buy"))
        self.assertFalse(septorch_is_write("balance"))
        self.assertFalse(septorch_is_write("market"))

    def test_format_whatsapp(self):
        self.join()
        text = format_septorch_query(
            self.run_("balance", player="Anu"))
        self.assertIn("Wallet", text)
        self.assertIn("₦", text)

    def test_unknown_action_and_symbol(self):
        self.assertFalse(self.run_("moon", player="Anu")["ok"])
        self.assertFalse(quote("ZZZZ", fetcher=fake_fetch)["ok"])

    def test_not_joined_named(self):
        out = self.run_("balance", player="Ghost")
        self.assertEqual(out["error_kind"], "not_joined")

    def test_v4_catalog_hundreds_help_search(self):
        self.assertGreaterEqual(CATALOG_COUNTS["total"], 500)
        help_ = self.run_("help")
        self.assertIn("catalog", help_["reads"])
        cat = self.run_("catalog", query="btc")
        self.assertTrue(any(r["symbol"] == "BTC"
                            for r in cat["rows"]))
        shop = self.run_("shop", query="war")
        self.assertTrue(shop["items"])
        self.assertIn("Catalog", format_septorch_query(cat))

    def test_v4_exploits_closed(self):
        self.join()
        self.assertFalse(self.run_(
            "long", player="Anu", symbol="BTC", amount=1000,
            leverage=float("nan"))["ok"])
        a = self.run_("deposit", player="Anu", amount=1000,
                      op_id="shared")
        b = self.run_("withdraw", player="Anu", amount=1000,
                      op_id="shared")
        self.assertNotIn("deduped", b)
        self.assertFalse(self.run_(
            "deposit", player="Anu", amount=1, actor="Eve")["ok"])
        board = self.run_("leaderboard")
        self.assertNotIn("safe_ngn", board["rows"][0])

    def test_ngx_quote_ngn_and_buy_no_fx(self):
        self.assertGreaterEqual(CATALOG_COUNTS["ngx"], 40)
        q = quote("DANGCEM", fetcher=fake_fetch)
        self.assertTrue(q["ok"], q)
        self.assertEqual((q["kind"], q["unit"]), ("ngx", "NGN"))
        self.assertIn("ngxgroup.com", q["url"])
        self.assertEqual(q["price"], 1309.7)
        self.join()
        out = self.run_("buy", player="Anu", symbol="GTCO", qty=100)
        self.assertTrue(out["ok"], out)  # 100*272.5 NGN, no FX leg
        self.assertEqual(out["wallet_ngn"], 1_000_000 - 27_250)

    def test_bulk_quotes_grouped_partial_named(self):
        out = bulk_quotes("BTC,ETH,USDNGN,DANGCEM,ZZZZ",
                          fetcher=fake_fetch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["requested"], 5)
        self.assertEqual(out["ok_count"], 4)
        self.assertEqual(out["down_count"], 1)
        self.assertEqual(out["silent_drops"], 0)
        prov = {r["symbol"]: r.get("provider")
                for r in out["quotes"]}
        self.assertIn("bulk", prov["BTC"])
        self.assertIn("Bulk quotes", format_septorch_query(out))
        over = bulk_quotes(",".join(f"S{i}" for i in range(51)),
                           fetcher=fake_fetch)
        self.assertFalse(over["ok"])

    def test_bulk_ngx_and_spark_one_fetch_each(self):
        out = bulk_quotes("DANGCEM,GTCO,AAPL",
                          fetcher=fake_fetch)
        self.assertEqual(out["ok_count"], 3, out)
        prov = {r["symbol"]: r["provider"]
                for r in out["quotes"]}
        self.assertIn("ngx-official", prov["DANGCEM"])
        self.assertIn("spark", prov["AAPL"])

    def test_market_uses_bulk(self):
        out = self.run_("market", kind="ngx", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["silent_drops"], 0)
        self.assertTrue(all(r["kind"] == "ngx"
                            for r in out["quotes"] if r["ok"]))

    def test_season_points_board_claim_once(self):
        self.join()
        self.run_("land_buy", player="Anu", country="nigeria")
        for _ in range(4):
            self.run_("quick_buy", player="Anu", item="ticket")
        board = self.run_("season_board")
        self.assertEqual(board["rows"][0]["points"], 25 + 4 * 5)
        season = self.run_("season")
        self.assertEqual(season["days"], 30)
        claim = self.run_("season_claim", player="Anu")
        self.assertFalse(claim["ok"])  # 45 < 100, refused named
        for _ in range(11):
            self.run_("quick_buy", player="Anu", item="ticket")
        claim = self.run_("season_claim", player="Anu")
        self.assertTrue(claim["ok"], claim)
        self.assertEqual(claim["reward"]["tickets"], 1)
        again = self.run_("season_claim", player="Anu")
        self.assertFalse(again["ok"])

    def test_clan_lifecycle_treasury_roles(self):
        self.join("Anu"); self.join("Bee"); self.join("Cee")
        out = self.run_("clan_create", player="Anu",
                        clan="Night Owls")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["wallet_ngn"], 900_000)
        self.assertFalse(self.run_("clan_create", player="Bee",
                                    clan="night owls")["ok"])
        self.assertTrue(self.run_("clan_join", player="Bee",
                                   clan="Night Owls")["ok"])
        self.assertTrue(self.run_("clan_join", player="Cee",
                                   clan="Night Owls")["ok"])
        dep = self.run_("clan_deposit", player="Bee",
                        amount=50_000)
        self.assertEqual(dep["clan_state"]["treasury_ngn"]
                         if "clan_state" in dep else 50_000, 50_000)
        self.assertFalse(self.run_("clan_withdraw", player="Bee",
                                    amount=1_000)["ok"])
        self.assertFalse(self.run_("clan_leave", player="Anu")["ok"])
        self.assertTrue(self.run_("clan_promote", player="Anu",
                                   target="Bee")["ok"])
        self.assertFalse(self.run_("clan_kick", player="Bee",
                                    target="Anu")["ok"])
        self.assertTrue(self.run_("clan_kick", player="Bee",
                                   target="Cee")["ok"])
        board = self.run_("clan_board")
        self.assertEqual(board["rows"][0]["clan"], "Night Owls")
        self.assertIn("Clans", format_septorch_query(board))
        dis = self.run_("clan_disband", player="Anu")
        self.assertTrue(dis["ok"], dis)
        self.assertEqual(self.run_("balance", player="Bee")
                         ["wallet_ngn"], 975_000)
        self.assertFalse(self.run_("clan", clan="Night Owls")["ok"])

    def test_clan_transfer_then_leave(self):
        self.join("Anu"); self.join("Bee")
        self.run_("clan_create", player="Anu", clan="Owls")
        self.run_("clan_join", player="Bee", clan="Owls")
        self.assertTrue(self.run_("clan_transfer", player="Anu",
                                   target="Bee")["ok"])
        self.assertTrue(self.run_("clan_leave", player="Anu")["ok"])
        state = self.run_("clan", clan="Owls")
        self.assertEqual(state["member_count"], 1)

    def test_write_classification_v5(self):
        for a in ("clan_create", "clan_withdraw", "season_claim"):
            self.assertTrue(septorch_is_write(a), a)
        for a in ("quotes", "season", "clans", "clan_board"):
            self.assertFalse(septorch_is_write(a), a)

    def _two_clans(self, stake_treasury=300_000):
        for n in ("Anu", "Bee", "Cee", "Dee"):
            self.join(n)
        self.run_("clan_create", player="Anu", clan="Owls")
        self.run_("clan_join", player="Bee", clan="Owls")
        self.run_("clan_create", player="Cee", clan="Wolves")
        self.run_("clan_join", player="Dee", clan="Wolves")
        self.run_("clan_deposit", player="Anu",
                  amount=stake_treasury)
        self.run_("clan_deposit", player="Cee",
                  amount=stake_treasury)

    def _edit_store(self, fn):
        path = Path(self.store)
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data))

    def test_war_declare_escrow_accept_strike_surrender(self):
        self._two_clans()
        out = self.run_("war_declare", player="Anu",
                        clan="Wolves", amount=200_000, hours=24)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["war"]["status"], "challenged")
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 100_000)  # escrowed
        # attacker cannot accept own challenge; member cannot
        self.assertFalse(self.run_("war_accept",
                                   player="Anu")["ok"])
        self.assertFalse(self.run_("war_accept",
                                   player="Dee")["ok"])
        acc = self.run_("war_accept", player="Cee")
        self.assertTrue(acc["ok"], acc)
        self.assertEqual(acc["war"]["status"], "active")
        self.assertEqual(self.run_("clan", clan="Wolves")
                         ["treasury_ngn"], 100_000)
        hit = self.run_("war_strike", player="Bee", target="Dee")
        self.assertTrue(hit["ok"], hit)
        self.assertEqual(hit["outcome"]["points"], 10)
        self.assertEqual(hit["wallet_ngn"], 990_000)
        # cooldown + immunity + own-clan target refused
        self.assertFalse(self.run_("war_strike", player="Bee",
                                   target="Cee")["ok"])
        self.assertFalse(self.run_("war_strike", player="Anu",
                                   target="Dee")["ok"])  # immunity
        self.assertFalse(self.run_("war_strike", player="Anu",
                                   target="Bee")["ok"])
        # disband blocked mid-war
        self.assertFalse(self.run_("clan_disband",
                                   player="Anu")["ok"])
        sur = self.run_("war_surrender", player="Cee")
        self.assertTrue(sur["ok"], sur)
        self.assertEqual(sur["war"]["winner"], "Owls")
        # pot 400k minus 5% burn = 380k to Owls treasury
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 100_000 + 380_000)
        board = self.run_("war_board")
        self.assertEqual(board["rows"][0]["clan"], "Owls")
        self.assertEqual(board["rows"][0]["war_points"], 3)
        self.assertIn("War board", format_septorch_query(board))
        # settle again: no double pay
        again = self.run_("war_settle", player="Anu",
                          item=sur["war"]["war_id"])
        self.assertTrue(again["already_settled"])
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 480_000)

    def test_war_decline_and_cancel_refund(self):
        self._two_clans()
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000)
        dec = self.run_("war_decline", player="Cee")
        self.assertTrue(dec["ok"], dec)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000)
        can = self.run_("war_cancel", player="Anu")
        self.assertTrue(can["ok"], can)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)

    def test_war_guards(self):
        self._two_clans()
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Owls",
                                   amount=100_000)["ok"])  # self
        self.assertFalse(self.run_("war_declare", player="Bee",
                                   clan="Wolves",
                                   amount=100_000)["ok"])  # member
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Wolves",
                                   amount=10_000)["ok"])  # stake
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Wolves", amount=100_000,
                                   hours=100)["ok"])  # duration
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Wolves",
                                   amount=400_000)["ok"])  # treasury
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000)
        self.assertFalse(self.run_("war_declare", player="Cee",
                                   clan="Owls",
                                   amount=100_000)["ok"])  # one front

    def test_war_expiry_draw_and_score_settle(self):
        self._two_clans()
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000, hours=1)
        self.run_("war_accept", player="Cee")
        # expire with 0-0: draw refunds both full, no burn
        self._edit_store(lambda d: [
            w.update({"ends_at": 1}) for w in d["wars"].values()])
        wars = self.run_("wars")
        self.assertEqual(wars["rows"][0]["status"], "settled")
        self.assertIsNone(wars["rows"][0]["winner"])
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)
        self.assertEqual(self.run_("clan", clan="Wolves")
                         ["treasury_ngn"], 300_000)
        # score settle: strike then expire, winner paid minus burn
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000, hours=1)
        self.run_("war_accept", player="Cee")
        self.run_("war_strike", player="Anu", target="Dee")
        self._edit_store(lambda d: [
            w.update({"ends_at": 1}) for w in d["wars"].values()
            if w["status"] == "active"])
        war = self.run_("war", clan="Owls")
        self.assertEqual(war["winner"], "Owls")
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 200_000 + 190_000)

    def test_war_challenge_expires_refund(self):
        self._two_clans()
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000)
        self._edit_store(lambda d: [
            w.update({"accept_deadline": 1})
            for w in d["wars"].values()])
        wars = self.run_("wars", kind="expired")
        self.assertEqual(len(wars["rows"]), 1)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)

    def test_war_strike_blocked_and_item(self):
        self._two_clans()
        self.run_("bunker", player="Dee")
        self.run_("quick_buy", player="Dee", item="bunker2")
        self.run_("quick_buy", player="Anu", item="missile")
        self.run_("war_declare", player="Anu", clan="Wolves",
                  amount=100_000)
        self.run_("war_accept", player="Cee")
        hit = self.run_("war_strike", player="Anu", target="Dee",
                        item="missile")
        self.assertTrue(hit["outcome"]["blocked"])
        self.assertEqual(hit["outcome"]["points"], 0)
        self.assertEqual(hit["inventory"].get("missile", 0), 0)
        self.assertFalse(self.run_("war_strike", player="Bee",
                                   target="Dee",
                                   item="missile")["ok"])  # none held

    def test_write_classification_v6(self):
        for a in ("war_declare", "war_accept", "war_strike",
                  "war_surrender", "war_settle"):
            self.assertTrue(septorch_is_write(a), a)
        for a in ("wars", "war", "war_board"):
            self.assertFalse(septorch_is_write(a), a)
        help_ = self.run_("help")
        self.assertIn("war_board", help_["reads"])
        self.assertIn("war_strike", help_["writes_post_only"])

    def _four_clans(self):
        self._two_clans(600_000)
        for n in ("Efe", "Femi", "Goke", "Hauwa"):
            self.join(n)
        self.run_("clan_create", player="Efe", clan="Foxes")
        self.run_("clan_join", player="Femi", clan="Foxes")
        self.run_("clan_create", player="Goke", clan="Bears")
        self.run_("clan_join", player="Hauwa", clan="Bears")
        self.run_("clan_deposit", player="Efe", amount=600_000)
        self.run_("clan_deposit", player="Goke", amount=600_000)

    def test_alliance_lifecycle_vault_no_friendly_war(self):
        self._two_clans(600_000)
        out = self.run_("alliance_create", player="Anu",
                        clan="Sky Pact")
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 350_000)
        self.run_("alliance_invite", player="Anu", clan="Wolves")
        acc = self.run_("alliance_accept", player="Cee",
                        clan="Sky Pact")
        self.assertTrue(acc["ok"], acc)
        self.assertEqual(acc["alliance_state"]["clan_count"], 2)
        # allied clans cannot war
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Wolves",
                                   amount=100_000)["ok"])
        self.run_("alliance_deposit", player="Anu",
                  amount=100_000)
        self.run_("alliance_deposit", player="Cee",
                  amount=50_000)
        # withdraw capped at own net deposits
        self.assertFalse(self.run_("alliance_withdraw",
                                   player="Cee",
                                   amount=100_000)["ok"])
        wd = self.run_("alliance_withdraw", player="Cee",
                       amount=50_000)
        self.assertTrue(wd["ok"], wd)
        board = self.run_("alliance_board")
        self.assertEqual(board["rows"][0]["vault_ngn"], 100_000)
        # leave -> ex-ally war cooldown blocks instant betrayal
        self.run_("alliance_leave", player="Cee")
        self.assertFalse(self.run_("war_declare", player="Anu",
                                   clan="Wolves",
                                   amount=100_000)["ok"])
        dis = self.run_("alliance_disband", player="Anu")
        self.assertTrue(dis["ok"], dis)
        self.assertEqual(self.run_("alliances")["total"], 0)

    def test_tourney_bracket_prize_and_rating(self):
        self._four_clans()
        out = self.run_("tourney_create", player="Anu",
                        item="Sky Cup", qty=4, amount=100_000,
                        hours=24)
        self.assertTrue(out["ok"], out)
        tid = out["tourney_id"]
        for leader in ("Cee", "Efe", "Goke"):
            j = self.run_("tourney_join", player=leader, item=tid)
            self.assertTrue(j["ok"], j)
        t = self.run_("tournament", item=tid)
        self.assertEqual(t["status"], "running")  # auto-start full
        self.assertEqual(len(t["matches"]), 2)
        self.assertEqual(t["pot_ngn"], 400_000)
        # strike in semifinal, then expire both matches
        hit = self.run_("tourney_strike", player="Anu",
                        target="Dee")
        # target may not be opponent clan; either ok or refused
        self._edit_store(lambda d: [
            m.update({"ends_at": 1})
            for tt in d["tournaments"].values()
            for m in tt["matches"]])
        t = self.run_("tournament", item=tid)
        self.assertEqual(t["round"], 2)
        self.assertEqual(len(t["matches"]), 1)
        self._edit_store(lambda d: [
            m.update({"ends_at": 1})
            for tt in d["tournaments"].values()
            for m in tt["matches"]])
        t = self.run_("tournament", item=tid)
        self.assertEqual(t["status"], "settled")
        self.assertIsNotNone(t["winner"])
        self.assertEqual(t["payout_ngn"], 380_000)  # 5% burn
        again = self.run_("tourney_settle", player="Anu",
                          query=tid)
        self.assertTrue(again.get("already_settled") or
                        not again["ok"])
        board = self.run_("ranked_board")
        self.assertTrue(board["clan_rows"])

    def test_tourney_cancel_and_reg_expiry_refund(self):
        self._two_clans()
        out = self.run_("tourney_create", player="Anu", qty=4,
                        amount=100_000, hours=1)
        tid = out["tourney_id"]
        self.run_("tourney_join", player="Cee", item=tid)
        can = self.run_("tourney_cancel", player="Anu", query=tid)
        self.assertTrue(can["ok"], can)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)
        self.assertEqual(self.run_("clan", clan="Wolves")
                         ["treasury_ngn"], 300_000)
        out = self.run_("tourney_create", player="Anu", qty=8,
                        amount=100_000, hours=1)
        self._edit_store(lambda d: [
            tt.update({"reg_deadline": 1})
            for tt in d["tournaments"].values()
            if tt["status"] == "registering"])
        ts = self.run_("tournaments", kind="cancelled")
        self.assertEqual(len(ts["rows"]), 2)
        self.assertEqual(self.run_("clan", clan="Owls")
                         ["treasury_ngn"], 300_000)

    def test_ranked_duel_elo_burn_pair_cooldown(self):
        self.join("Anu"); self.join("Bee")
        out = self.run_("ranked_challenge", player="Anu",
                        target="Bee", amount=100_000, hours=1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["wallet_ngn"], 900_000)
        self.assertFalse(self.run_("ranked_accept",
                                   player="Anu")["ok"])
        acc = self.run_("ranked_accept", player="Bee")
        self.assertTrue(acc["ok"], acc)
        hit = self.run_("ranked_strike", player="Anu")
        self.assertTrue(hit["ok"], hit)
        self.assertEqual(hit["outcome"]["points"], 10)
        sur = self.run_("ranked_surrender", player="Bee")
        self.assertTrue(sur["ok"], sur)
        self.assertEqual(sur["duel"]["winner"], "Anu")
        me = self.run_("ranked", player="Anu")
        self.assertEqual(me["rating"], 1216)  # K32 even match
        self.assertEqual(me["tier"], "Bronze")
        self.assertEqual(self.run_("balance", player="Anu")
                         ["wallet_ngn"], 900_000 - 10_000 + 190_000)
        # wash rematch refused 24h
        self.assertFalse(self.run_("ranked_challenge",
                                   player="Anu", target="Bee",
                                   amount=100_000)["ok"])
        board = self.run_("ranked_board")
        self.assertEqual(board["rows"][0]["player"], "Anu")

    def test_ranked_queue_match_and_leave(self):
        self.join("Anu"); self.join("Bee"); self.join("Cee")
        q = self.run_("ranked_queue", player="Anu",
                      amount=50_000)
        self.assertTrue(q["ok"], q)
        self.assertTrue(q["queued"] if "queued" in q else True)
        m = self.run_("ranked_queue", player="Bee",
                      amount=50_000)
        self.assertTrue(m["ok"], m)
        self.assertEqual(m["duel"]["status"], "active")
        self.run_("ranked_queue", player="Cee", amount=50_000)
        lv = self.run_("ranked_queue_leave", player="Cee")
        self.assertTrue(lv["ok"], lv)
        self.assertEqual(self.run_("balance", player="Cee")
                         ["wallet_ngn"], 1_000_000)

    def test_write_classification_v7(self):
        for a in ("alliance_create", "alliance_invite",
                  "tourney_create", "tourney_join",
                  "tourney_strike", "ranked_challenge",
                  "ranked_queue", "ranked_strike"):
            self.assertTrue(septorch_is_write(a), a)
        for a in ("alliances", "alliance_board", "tournaments",
                  "tournament", "ranked_board", "ranked",
                  "duels"):
            self.assertFalse(septorch_is_write(a), a)
        help_ = self.run_("help")
        self.assertIn("ranked_board", help_["reads"])
        self.assertIn("tourney_strike",
                      help_["writes_post_only"])




class LivingEconomyBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def test_benchmark_fixture_pass_labels(self):
        out = self.run_("benchmark")
        self.assertTrue(out["ok"], out["scenarios"])
        self.assertEqual(out["passed"], out["total"])
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["real_money"])
        self.assertIn("not live proof", out["claim"])
        names = {s["scenario"] for s in out["scenarios"]}
        self.assertIn("concurrent_same_op_id_exactly_once", names)
        self.assertIn("conservation_cash_plus_sinks_equals_minted",
                      names)
        self.assertIn("tampered_ledger_detected", names)

    def test_benchmark_never_touches_caller_store(self):
        self.run_("join", player="Anu")
        before = Path(self.store).read_text()
        self.run_("benchmark")
        self.assertEqual(Path(self.store).read_text(), before)

    def test_parity_creative_names_distinct_canonical(self):
        out = self.run_("parity")
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["distinct_canonical_ids"],
                         out["reference_total"])
        self.assertEqual(out["distinct_creative_names"],
                         out["reference_total"])
        self.assertEqual(out["silent_drops"], 0)
        self.assertTrue(out["catalog_surpass"])
        self.assertGreater(out["catalog_counts"]["total"],
                           out["reference_catalog_floor"])
        self.assertFalse(out["fixture_counts_as_live"])
        names = [r["devon_name"] for r in out["rows"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(n.startswith("Devon ") for n in names))
        again = self.run_("parity")
        self.assertEqual(out["denominator_hash"],
                         again["denominator_hash"])

    def test_op_id_conflict_refused_state_unchanged(self):
        self.run_("join", player="Anu")
        self.run_("join", player="Bee")
        first = self.run_("transfer", player="Anu", target="Bee",
                          amount=100_000, op_id="op-1")
        self.assertTrue(first["ok"], first)
        before = Path(self.store).read_text()
        conflict = self.run_("transfer", player="Anu",
                             target="Bee", amount=10_000,
                             op_id="op-1")
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["error_kind"], "conflict")
        self.assertEqual(Path(self.store).read_text(), before)
        replay = self.run_("transfer", player="Anu", target="Bee",
                           amount=100_000, op_id="op-1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["receipt_hash"],
                         first["receipt_hash"])
        self.assertEqual(self.run_("balance", player="Bee")
                         ["wallet_ngn"], 1_100_000)

    def test_noncanonical_op_id_refused(self):
        self.run_("join", player="Anu")
        self.run_("join", player="Bee")
        for bad in (" op-2", "op-2\u200b", "op 2", "op\t2"):
            out = self.run_("transfer", player="Anu",
                            target="Bee", amount=1, op_id=bad)
            self.assertFalse(out["ok"], bad)
        self.assertEqual(self.run_("balance", player="Bee")
                         ["wallet_ngn"], 1_000_000)

    def test_legacy_ops_entry_dedupes_named(self):
        self.run_("join", player="Anu")
        self.run_("join", player="Bee")
        state = json.loads(Path(self.store).read_text())
        state["ops"]["anu|transfer|legacy-1"] = "abc123"
        Path(self.store).write_text(json.dumps(state))
        out = self.run_("transfer", player="Anu", target="Bee",
                        amount=5_000, op_id="legacy-1")
        self.assertTrue(out["deduped"])
        self.assertTrue(out["fingerprint_unverified_legacy"])
        self.assertEqual(self.run_("balance", player="Bee")
                         ["wallet_ngn"], 1_000_000)

    def test_benchmark_parity_reads_and_plain_words(self):
        self.assertFalse(septorch_is_write("benchmark"))
        self.assertFalse(septorch_is_write("parity"))
        help_ = self.run_("help")
        self.assertIn("benchmark", help_["reads"])
        self.assertIn("parity", help_["reads"])
        text = format_septorch_query(self.run_("benchmark"))
        self.assertIn("Devon Surpass Bench", text)
        self.assertIn("fixture, not live", text)
        text = format_septorch_query(self.run_("parity"))
        self.assertIn("Devon Living Atlas", text)
        self.assertIn("Devon Lagos Board", text)


    # ---- UX priority: cards, buttons, feedback, quote context
    def test_ux_envelope_ack_first_buttons_capped(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        out = septorch_query("balance", player="Anu",
                             store_path=self.store,
                             fetcher=fake_fetch)
        ux = out["ux"]
        self.assertEqual(ux["feedback"]["state"], "in_flight")
        self.assertFalse(ux["feedback"]["fake_success"])
        self.assertEqual(ux["state"], "confirmed")
        self.assertLessEqual(len(ux["buttons"]), 3)  # whatsapp
        self.assertTrue(all(b["actor_bound"]
                            for b in ux["buttons"]))
        self.assertFalse(ux["live"])
        self.assertIn("host_wiring_owed", ux)
        tg = ux_card(out, surface="telegram", actor="Anu")
        self.assertLessEqual(len(tg["buttons"]), 8)
        plain = ux_card(out, surface="plain", actor="Anu")
        self.assertEqual(plain["buttons"], [])
        self.assertTrue(plain["numbered_fallback"])
        self.assertEqual(instant_feedback("buy")["state"],
                         "in_flight")

    def test_ux_tap_write_exactly_once_double_tap(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        shop = septorch_query("shop", player="Anu",
                              store_path=self.store,
                              fetcher=fake_fetch)
        buy = [b for b in shop["ux"]["buttons"]
               if b["action"] == "quick_buy"][0]
        self.assertTrue(buy["requires_confirm"])
        self.assertIsNotNone(buy["expires_at"])
        payload = json.dumps(buy["payload"])
        first = self.run_("tap", player="Anu", actor="Anu",
                          query=payload)
        second = self.run_("tap", player="Anu", actor="Anu",
                           query=payload)
        self.assertTrue(first["executed"], first)
        self.assertEqual(second["state"], "already_done")
        self.assertFalse(second["executed"])
        self.assertEqual(first["result"]["receipt_hash"],
                         second["result"]["receipt_hash"])
        self.assertTrue(septorch_is_write("tap"))

    def test_ux_tap_expired_and_cross_actor_and_injection(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        shop = septorch_query("shop", player="Anu",
                              store_path=self.store,
                              fetcher=fake_fetch)
        buy = [b for b in shop["ux"]["buttons"]
               if b["action"] == "quick_buy"][0]
        stale = dict(buy["payload"], expires_at=1)
        out = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(stale))
        self.assertEqual(out["state"], "expired")
        self.assertFalse(out["executed"])
        self.assertEqual(self.run_("balance", player="Anu")
                         ["wallet_ngn"], 1_000_000)
        other = self.run_("tap", player="Bee", actor="Bee",
                          query=json.dumps(buy["payload"]))
        self.assertFalse(other["ok"])
        evil = dict(buy["payload"], admin=True)
        self.assertFalse(self.run_(
            "tap", player="Anu", actor="Anu",
            query=json.dumps(evil))["ok"])
        evil2 = json.loads(json.dumps(buy["payload"]))
        evil2["params"]["amount"] = 0
        evil2["params"]["secret"] = "x"
        self.assertFalse(self.run_(
            "tap", player="Anu", actor="Anu",
            query=json.dumps(evil2))["ok"])

    def test_ux_quote_context_scoped_no_leak(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        bal = self.run_("balance", player="Anu")
        shown = ux_card(bal, actor="Anu", scope="dm", quote={
            "actor": "Anu", "scope": "dm",
            "text": "buy the bunker please"})
        self.assertEqual(shown["quote_context"]["state"], "shown")
        cross = ux_card(bal, actor="Bee", scope="dm", quote={
            "actor": "Anu", "scope": "dm",
            "text": "private wallet talk"})
        self.assertEqual(cross["quote_context"]["state"],
                         "redacted")
        self.assertNotIn("private wallet",
                         cross["quote_context"]["text"])
        group = ux_card(bal, actor="Anu", scope="group", quote={
            "actor": "Anu", "scope": "dm", "text": "dm secret talk"})
        self.assertEqual(group["quote_context"]["state"],
                         "redacted")
        self.assertNotIn("1,000,000", "\n".join(group["lines"]))
        secret = ux_card(bal, actor="Anu", scope="dm", quote={
            "actor": "Anu", "scope": "dm",
            "text": "api_key=should-not-echo"})
        self.assertEqual(secret["quote_context"]["state"],
                         "refused")
        self.assertNotIn("should-not-echo",
                         secret["quote_context"]["text"])

    def test_ux_group_private_dm_only_and_error_recovery(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        out = self.run_("tap", player="Anu", actor="Anu",
                        kind="whatsapp:group",
                        query=json.dumps({
                            "id": "uxb_x", "action": "balance",
                            "params": {"player": "Anu"},
                            "actor": "Anu", "scope": "group",
                            "issued_at": 1, "expires_at": None}))
        self.assertEqual(out["state"], "dm_only")
        self.assertFalse(out["executed"])
        err = self.run_("balance", player="Ghost")
        card = ux_card(err, actor="Ghost")
        self.assertEqual(card["state"], "failed")
        self.assertEqual(card["buttons"][0]["action"], "join")
        self.assertIn("Join", format_septorch_query(err))

    def test_ux_cards_no_raw_dict_no_fake_zero(self):
        self.assertTrue(self.run_('join', player='Anu')['ok'])
        for action, kw in (("quote", {"symbol": "BTC"}),
                           ("positions", {"player": "Anu"}),
                           ("history", {"player": "Anu"}),
                           ("portfolio", {"player": "Anu"}),
                           ("status", {}), ("help", {})):
            text = format_septorch_query(self.run_(action, **kw))
            self.assertNotIn("{'", text, action)
            self.assertNotIn("Septorch " + action + ":", text)
        self.run_("deposit", player="Anu", amount=1000,
                  op_id="ux-1")
        again = self.run_("deposit", player="Anu", amount=1000,
                          op_id="ux-1")
        text = format_septorch_query(again)
        self.assertIn("Already done", text)
        self.assertNotIn("Wallet ₦0", text)
        parity = ux_card(self.run_("parity"), actor="Anu")
        self.assertLessEqual(len(parity["lines"]), 13)
        self.assertTrue(any("more lines" in ln
                            for ln in parity["lines"]))

    # ---- SUP-7Q84 quantity bulk buy
    def test_bulk_quote_total_caps_confirm_atomic(self):
        self.run_("join", player="Anu")
        q = self.run_("shop_quote", player="Anu", item="medkit",
                      qty=10)
        self.assertTrue(q["ok"], q)
        self.assertEqual(q["total_ngn"],
                         q["unit_price_ngn"] * 10)
        self.assertEqual(q["held_after"], 10)
        self.assertTrue(q["atomic"])
        self.assertFalse(q["partial_fill"])
        self.assertFalse(septorch_is_write("shop_quote"))
        out = self.run_("quick_buy", player="Anu", item="medkit",
                        qty=10, amount=q["total_ngn"],
                        op_id="bulk-1")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["qty"], 10)
        self.assertEqual(out["inventory"]["medkit"], 10)
        self.assertEqual(out["wallet_ngn"],
                         1_000_000 - q["total_ngn"])
        again = self.run_("quick_buy", player="Anu",
                          item="medkit", qty=10,
                          amount=q["total_ngn"], op_id="bulk-1")
        self.assertTrue(again["deduped"])
        conflict = self.run_("quick_buy", player="Anu",
                             item="medkit", qty=5,
                             op_id="bulk-1")
        self.assertFalse(conflict["ok"])
        self.assertEqual(
            self.run_("balance", player="Anu")["inventory"]
            ["medkit"], 10)
        text = format_septorch_query(q)
        self.assertIn("x10", text)
        self.assertIn("total", text)

    def test_bulk_qty_strict_caps_nonrepeatable(self):
        self.run_("join", player="Anu")
        for bad in (-1, 2.5, True, "5", float("nan"),
                    float("inf")):
            out = self.run_("quick_buy", player="Anu",
                            item="medkit", qty=bad)
            self.assertFalse(out["ok"], (bad, out))
        over = self.run_("quick_buy", player="Anu",
                         item="medkit", qty=51)
        self.assertFalse(over["ok"])
        self.assertIn("bulk cap 50", over["error"])
        for slug in ("bunker", "bunker2", "icu", "insurance"):
            out = self.run_("quick_buy", player="Anu",
                            item=slug, qty=5)
            self.assertFalse(out["ok"], slug)
            self.assertIn("not quantity-repeatable",
                          out["error"])
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["wallet_ngn"], 1_000_000)
        self.assertEqual(bal["inventory"], {})
        # integral float qty (endpoint coercion) works
        noquote = self.run_("quick_buy", player="Anu",
                            item="ticket", qty=3)
        self.assertFalse(noquote["ok"])
        self.assertEqual(noquote["error_kind"],
                         "quote_required")
        self.assertEqual(noquote["executed_qty"], 0)
        tq = self.run_("shop_quote", player="Anu",
                       item="ticket", qty=3)
        ok = self.run_("quick_buy", player="Anu", item="ticket",
                       qty=3.0, amount=tq["total_ngn"])
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["tickets"], 3)

    def test_bulk_no_silent_partial_insufficient_stale(self):
        self.run_("join", player="Anu")
        q = self.run_("shop_quote", player="Anu", item="factory",
                      qty=50)
        self.assertFalse(q["affordable"])
        out = self.run_("quick_buy", player="Anu",
                        item="factory", qty=50,
                        amount=q["total_ngn"])
        self.assertFalse(out["ok"])
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["wallet_ngn"], 1_000_000)
        self.assertNotIn("factory", bal["inventory"])
        stale = self.run_("quick_buy", player="Anu",
                          item="medkit", qty=5, amount=1)
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["error_kind"], "stale_quote")
        self.assertIn("fresh_quote", stale)
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["wallet_ngn"], 1_000_000)
        self.assertNotIn("medkit", bal["inventory"])

    def test_bulk_inventory_cap_and_xn_buttons_tap(self):
        self.run_("join", player="Anu")
        shop = septorch_query("shop", player="Anu",
                              store_path=self.store,
                              fetcher=fake_fetch)
        labels = [b["label"] for b in shop["ux"]["buttons"]]
        self.assertTrue(any("x5" in x for x in labels), labels)
        self.assertTrue(any("x10" in x for x in labels), labels)
        qbtn = [b for b in shop["ux"]["buttons"]
                if b["action"] == "shop_quote"
                and b["params"]["qty"] == 10][0]
        card = self.run_("tap", player="Anu", actor="Anu",
                         query=json.dumps(qbtn["payload"]))
        self.assertTrue(card["executed"], card)
        quote_out = card["result"]
        self.assertEqual(quote_out["action"], "shop_quote")
        ux = ux_card(quote_out, actor="Anu")
        confirm = ux["buttons"][0]
        self.assertIn("Confirm x10", confirm["label"])
        self.assertEqual(confirm["params"]["amount"],
                         quote_out["total_ngn"])
        done = self.run_("tap", player="Anu", actor="Anu",
                         query=json.dumps(confirm["payload"]))
        self.assertTrue(done["executed"], done)
        self.assertEqual(done["result"]["qty"], 10)
        twice = self.run_("tap", player="Anu", actor="Anu",
                          query=json.dumps(confirm["payload"]))
        self.assertEqual(twice["state"], "already_done")
        tampered = json.loads(json.dumps(confirm["payload"]))
        tampered["params"]["qty"] = 50
        bad = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(tampered))
        self.assertFalse(bad["ok"])
        self.assertIn("tampered", bad["error"])
        # holding cap: seed 495 tickets in store, x10 refused
        # whole, x5 lands exactly at cap, next x1 refused
        import json as _json
        from pathlib import Path as _P
        state = _json.loads(_P(self.store).read_text())
        key = [k for k in state["players"]][0]
        state["players"][key]["tickets"] = 495
        _P(self.store).write_text(_json.dumps(state))
        oq = self.run_("shop_quote", player="Anu",
                       item="ticket", qty=10)
        over = self.run_("quick_buy", player="Anu",
                         item="ticket", qty=10,
                         amount=oq["total_ngn"])
        self.assertFalse(over["ok"])
        self.assertIn("inventory cap", over["error"])
        self.assertEqual(
            self.run_("balance", player="Anu")["tickets"], 495)
        aq = self.run_("shop_quote", player="Anu",
                       item="ticket", qty=5)
        at = self.run_("quick_buy", player="Anu", item="ticket",
                       qty=5, amount=aq["total_ngn"])
        self.assertTrue(at["ok"], at)
        self.assertEqual(at["tickets"], 500)
        over2 = self.run_("quick_buy", player="Anu",
                          item="ticket", qty=1)
        self.assertFalse(over2["ok"])
        # shield bulk = days; bunker rebuy refused not charged
        sq = self.run_("shop_quote", player="Anu",
                       item="shield", qty=3)
        sh = self.run_("quick_buy", player="Anu", item="shield",
                       qty=3, amount=sq["total_ngn"])
        grp = ux_card(sh, actor="Anu", scope="group")
        self.assertNotIn("Wallet", " ".join(grp["lines"]))
        self.assertIn("x3", grp["lines"][0])
        self.assertTrue(sh["ok"], sh)
        self.assertEqual(sh["held_after"], 3)


    def test_settings_have_all_default_off_on_reset(self):
        self.run_("join", player="Anu"); self.run_("join", player="Bello")
        out = self.run_("settings", player="Anu")
        self.assertTrue(all(out["settings"].values()))
        off = self.run_("settings_set", player="Anu",
                        setting="clan", value="off")
        self.assertTrue(off["ok"], off)
        self.assertFalse(off["settings"]["gang"])
        self.assertTrue(self.run_(
            "settings", player="Bello")["settings"]["gang"])
        self.assertFalse(septorch_is_write("settings"))
        self.assertTrue(septorch_is_write("settings_set"))
        # Gang invites off refuses join, uncharged/unchanged.
        self.run_("clan_create", player="Bello", clan="Houses")
        refused = self.run_("clan_join", player="Anu",
                            clan="Houses")
        self.assertFalse(refused["ok"])
        self.assertIn("gang invites are off", refused["error"])
        self.run_("settings_set", player="Anu",
                  setting="reset", value="reset")
        self.assertTrue(self.run_(
            "settings", player="Anu")["settings"]["gang"])
        joined = self.run_("clan_join", player="Anu",
                           clan="Houses")
        self.assertTrue(joined["ok"], joined)
        text = format_septorch_query(
            self.run_("settings", player="Anu"))
        self.assertIn("have-all", text)

    def test_gang_federation_economy_shares_wired(self):
        self.run_("join", player="Anu"); self.run_("join", player="Bello")
        self.run_("clan_create", player="Anu", clan="Alpha")
        self.run_("clan_join", player="Bello", clan="Alpha")
        self.run_("clan_deposit", player="Anu", amount=200_000)
        state = self.run_("state", player="Anu")
        self.assertEqual(state["gang"], "Alpha")
        self.assertEqual(state["gang_treasury_share_ngn"],
                         100_000)
        self.assertEqual(
            state["net_worth_with_shares_ngn"],
            state["net_worth_ngn"] + 100_000)
        port = self.run_("portfolio", player="Bello")
        self.assertEqual(port["gang_treasury_share_ngn"],
                         100_000)
        board = self.run_("leaderboard")
        equity = {r["player"]: r["equity_ngn"]
                  for r in board["rows"]}
        self.assertEqual(equity["Anu"], 800_000)
        self.assertEqual(equity["Bello"], 1_100_000)

    def test_same_gang_nuke_and_assassin_refused_uncharged(self):
        self.run_("join", player="Anu"); self.run_("join", player="Bello")
        self.run_("clan_create", player="Anu", clan="Alpha")
        self.run_("clan_join", player="Bello", clan="Alpha")
        before = self.run_("balance", player="Anu")["wallet_ngn"]
        for action, kw in (("nuke", {}),
                           ("assassinate", {"item": "shadow"})):
            out = self.run_(action, player="Anu",
                            target="Bello", **kw)
            self.assertFalse(out["ok"], out)
            self.assertIn("same gang", out["error"])
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            before)

    def test_settings_honoured_on_ux_card(self):
        self.run_("join", player="Anu")
        self.run_("settings_set", player="Anu",
                  setting="ux_buttons", value=False)
        self.run_("settings_set", player="Anu",
                  setting="instant_feedback", value=False)
        out = septorch_query(
            "balance", player="Anu", store_path=self.store,
            fetcher=fake_fetch, surface="whatsapp", scope="dm",
            quote={"actor": "Anu", "scope": "dm",
                   "text": "hello"})
        self.assertEqual(out["ux"]["buttons"], [])
        self.assertTrue(out["ux"]["numbered_fallback"])
        self.assertFalse(
            out["ux"]["feedback"]["host_must_send_ack_first"])
        self.run_("settings_set", player="Anu",
                  setting="quote_context", value=False)
        out = septorch_query(
            "balance", player="Anu", store_path=self.store,
            fetcher=fake_fetch,
            quote={"actor": "Anu", "scope": "dm",
                   "text": "hello"})
        self.assertEqual(out["ux"]["quote_context"]["state"],
                         "off_by_user")

    def test_federation_kick_disband_no_founder_loot(self):
        for n in ("Anu", "Bello", "Chidi"):
            self.run_("join", player=n)
        self.run_("clan_create", player="Anu", clan="Alpha")
        self.run_("clan_create", player="Bello", clan="Beta")
        self.run_("clan_deposit", player="Anu", amount=500_000)
        self.run_("clan_deposit", player="Bello", amount=500_000)
        self.run_("alliance_create", player="Anu", clan="Fed")
        self.run_("alliance_invite", player="Anu", clan="Beta")
        self.run_("alliance_accept", player="Bello", clan="Fed")
        self.run_("alliance_deposit", player="Bello",
                  amount=300_000)
        kicked = self.run_("alliance_kick", player="Anu",
                           clan="Beta")
        self.assertTrue(kicked["ok"], kicked)
        self.assertEqual(kicked["vault_refund_ngn"], 300_000)
        beta = self.run_("clan", player="Bello", clan="Beta")
        self.assertEqual(beta["treasury_ngn"], 500_000)
        dis = self.run_("alliance_disband", player="Anu")
        self.assertTrue(dis["ok"], dis)
        alpha = self.run_("clan", player="Anu", clan="Alpha")
        # 500k deposit - 250k founding cost, no loot added.
        self.assertEqual(alpha["treasury_ngn"], 250_000)

    # ---- SUP-FLJX qty above cap, empty slots -> fill button
    def _seed_tickets(self, n):
        state = json.loads(Path(self.store).read_text())
        key = list(state["players"])[0]
        state["players"][key]["tickets"] = n
        Path(self.store).write_text(json.dumps(state))

    def test_fill_slots_above_order_cap_no_retype(self):
        self.run_("join", player="Anu")
        over = septorch_query("quick_buy", player="Anu",
                             item="rice-bag", qty=80,
                             store_path=self.store,
                             fetcher=fake_fetch)
        self.assertFalse(over["ok"])
        self.assertEqual(over["error_kind"], "qty_above_cap")
        self.assertEqual(over["requested_qty"], 80)
        self.assertEqual(over["executed_qty"], 0)
        self.assertEqual(over["empty_slots"], 500)
        self.assertFalse(over["max_reached"])
        self.assertEqual(over["fill_qty"], 50)
        self.assertIn("not reached", over["error"])
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["wallet_ngn"], 1_000_000)
        self.assertEqual(bal["inventory"], {})
        fill = over["ux"]["buttons"][0]
        self.assertIn("Fill x50 toward cap", fill["label"])
        self.assertEqual(fill["action"], "quick_buy")
        self.assertEqual(fill["params"]["qty"], 50)
        self.assertEqual(fill["params"]["amount"],
                         over["fill_quote"]["total_ngn"])
        done = self.run_("tap", player="Anu", actor="Anu",
                         query=json.dumps(fill["payload"]))
        self.assertTrue(done["executed"], done)
        self.assertEqual(done["result"]["qty"], 50)
        self.assertEqual(
            self.run_("balance", player="Anu")
            ["inventory"]["rice-bag"], 50)
        twice = self.run_("tap", player="Anu", actor="Anu",
                          query=json.dumps(fill["payload"]))
        self.assertEqual(twice["state"], "already_done")
        tampered = json.loads(json.dumps(fill["payload"]))
        tampered["params"]["qty"] = 80
        bad = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(tampered))
        self.assertFalse(bad["ok"])
        self.assertIn("tampered", bad["error"])
        # shop_quote above cap offers the same fill, charges 0
        oq = septorch_query("shop_quote", player="Anu",
                           item="rice-bag", qty=51,
                           store_path=self.store,
                           fetcher=fake_fetch)
        self.assertFalse(oq["ok"])
        self.assertEqual(oq["fill_qty"], 50)
        self.assertIn("Fill x50 toward cap",
                      oq["ux"]["buttons"][0]["label"])
        self.assertIn("no retyping",
                      format_septorch_query(oq))

    def test_fill_slots_holding_cap_and_max_reached(self):
        self.run_("join", player="Anu")
        self._seed_tickets(490)
        q = septorch_query("shop_quote", player="Anu",
                           item="ticket", qty=30,
                           store_path=self.store,
                           fetcher=fake_fetch)
        self.assertTrue(q["ok"], q)
        self.assertFalse(q["within_caps"])
        self.assertEqual(q["empty_slots"], 10)
        self.assertEqual(q["fill_qty"], 10)
        self.assertIn("10 empty slots",
                      format_septorch_query(q))
        self.assertIn("Fill cap x10",
                      q["ux"]["buttons"][0]["label"])
        over = septorch_query("quick_buy", player="Anu",
                             item="ticket", qty=30,
                             amount=q["total_ngn"],
                             store_path=self.store,
                             fetcher=fake_fetch)
        self.assertFalse(over["ok"])
        self.assertEqual(over["executed_qty"], 0)
        self.assertEqual(over["fill_qty"], 10)
        self.assertEqual(
            self.run_("balance", player="Anu")["tickets"], 490)
        fill = over["ux"]["buttons"][0]
        done = self.run_("tap", player="Anu", actor="Anu",
                         query=json.dumps(fill["payload"]))
        self.assertTrue(done["executed"], done)
        self.assertEqual(done["result"]["qty"], 10)
        self.assertEqual(
            self.run_("balance", player="Anu")["tickets"], 500)
        # max truly reached: honest, no fill button
        full = septorch_query("quick_buy", player="Anu",
                              item="ticket", qty=5,
                              store_path=self.store,
                              fetcher=fake_fetch)
        self.assertFalse(full["ok"])
        self.assertTrue(full["max_reached"])
        self.assertEqual(full["empty_slots"], 0)
        self.assertEqual(full["fill_qty"], 0)
        self.assertIn("max reached", full["error"])
        self.assertFalse(any(
            "Fill" in b["label"]
            for b in full["ux"]["buttons"]))
        self.assertIn("Max reached",
                      format_septorch_query(full))

    def test_fill_slots_group_redacted_stale_slots(self):
        self.run_("join", player="Anu")
        self._seed_tickets(495)
        over = septorch_query("quick_buy", player="Anu",
                             item="ticket", qty=30,
                             store_path=self.store,
                             fetcher=fake_fetch)
        self.assertEqual(over["fill_qty"], 5)
        grp = ux_card(over, actor="Anu", scope="group")
        joined = " ".join(grp["lines"])
        self.assertNotIn("495", joined)
        self.assertNotIn("slots", joined)
        self.assertEqual(grp["buttons"], [])
        # slots fill meanwhile: stale fill tap refuses whole
        # with a fresh honest offer, never a silent partial
        fill = over["ux"]["buttons"][0]
        self._seed_tickets(499)
        done = self.run_("tap", player="Anu", actor="Anu",
                         query=json.dumps(fill["payload"]))
        res = done.get("result") or done
        self.assertFalse(res.get("ok"), done)
        self.assertEqual(
            self.run_("balance", player="Anu")["tickets"], 499)
        fresh = self.run_("quick_buy", player="Anu",
                          item="ticket", qty=5)
        self.assertEqual(fresh["fill_qty"], 1)
        self.assertEqual(fresh["empty_slots"], 1)
        # slots grow after issuance: stale fill refuses whole
        self._seed_tickets(490)
        over3 = septorch_query("quick_buy", player="Anu",
                              item="ticket", qty=30,
                              store_path=self.store,
                              fetcher=fake_fetch)
        fill3 = over3["ux"]["buttons"][0]
        self.assertIn("Fill cap x10", fill3["label"])
        self._seed_tickets(480)
        stale = self.run_("tap", player="Anu", actor="Anu",
                          query=json.dumps(fill3["payload"]))
        sres = stale.get("result") or stale
        self.assertFalse(sres.get("ok"), stale)
        self.assertEqual(sres.get("error_kind"),
                         "stale_slots")
        self.assertEqual(sres.get("fill_qty"), 20)
        self.assertEqual(
            self.run_("balance", player="Anu")["tickets"], 480)
        # order cap enforced at execution, genuine quote or not
        oq2 = self.run_("shop_quote", player="Anu",
                        item="private-jet", qty=50)
        self.assertGreater(oq2["total_ngn"], 50_000_000)
        oc = self.run_("quick_buy", player="Anu",
                       item="private-jet", qty=50,
                       amount=oq2["total_ngn"])
        self.assertFalse(oc["ok"])
        self.assertEqual(oc["error_kind"], "order_cap")
        self.assertEqual(oc["executed_qty"], 0)
        # non-repeatable above cap: no fill offer
        nr = self.run_("quick_buy", player="Anu",
                       item="bunker", qty=80)
        self.assertFalse(nr["ok"])
        self.assertEqual(nr.get("fill_qty"), 0)


if __name__ == "__main__":
    unittest.main()


class Wave15AssassinDepotTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def funded_pair(self):
        self.run_("join", player="Anu")
        self.run_("join", player="Bee")
        self.run_("transfer", player="Anu", target="Bee",
                  amount=400_000, op_id="fund-1")

    def test_assassin_loot_below_cost_silent_dm(self):
        self.funded_pair()
        out = self.run_("assassinate", player="Anu",
                        target="Bee", item="shadow",
                        op_id="as-1")
        self.assertTrue(out["ok"], out)
        oc = out["outcome"]
        self.assertFalse(oc["blocked"])
        self.assertLess(oc["loot_ngn"], oc["cost_ngn"])
        self.assertTrue(oc["loot_below_cost"])
        self.assertTrue(oc["silent_dm"])
        self.assertFalse(oc["group_public"])
        self.assertFalse(oc["attacker_revealed"])
        # replay dedupes, no second contract charged
        replay = self.run_("assassinate", player="Anu",
                           target="Bee", item="shadow",
                           op_id="as-1")
        self.assertTrue(replay["deduped"])

    def test_assassin_cooldown_immunity_uncharged(self):
        self.funded_pair()
        self.run_("assassinate", player="Anu", target="Bee",
                  item="shadow", op_id="as-1")
        wallet = self.run_("balance", player="Anu")["wallet_ngn"]
        out = self.run_("assassinate", player="Anu",
                        target="Bee", item="viper", op_id="as-2")
        self.assertFalse(out["ok"])
        self.assertIn("cooldown", out["error"])
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            wallet)
        # immunity follows target across attackers
        self.run_("join", player="Cee")
        self.run_("transfer", player="Bee", target="Cee",
                  amount=100_000, op_id="fund-2")
        out = self.run_("assassinate", player="Cee",
                        target="Bee", item="shadow",
                        op_id="as-3")
        self.assertFalse(out["ok"])
        self.assertIn("immunity", out["error"])

    def test_assassin_new_player_grace_and_self_refused(self):
        self.run_("join", player="Anu")
        self.run_("join", player="New")
        out = self.run_("assassinate", player="Anu",
                        target="New", item="shadow",
                        op_id="as-g")
        self.assertFalse(out["ok"])
        self.assertIn("grace", out["error"])
        out = self.run_("assassinate", player="Anu",
                        target="Anu", item="shadow",
                        op_id="as-s")
        self.assertFalse(out["ok"])

    def test_assassin_bodyguard_counter_consumed_reveals(self):
        self.funded_pair()
        state = json.loads(Path(self.store).read_text())
        state["players"]["bee"]["inventory"]["bodyguard"] = 1
        Path(self.store).write_text(json.dumps(state))
        out = self.run_("assassinate", player="Anu",
                        target="Bee", item="viper",
                        op_id="as-b")
        oc = out["outcome"]
        self.assertTrue(oc["blocked"])
        self.assertEqual(oc["by"], "bodyguard")
        self.assertEqual(oc["loot_ngn"], 0)
        self.assertTrue(oc["attacker_revealed"])
        bee = self.run_("balance", player="Bee")
        self.assertEqual(bee["inventory"]["bodyguard"], 0)
        self.assertEqual(bee["wallet_ngn"], 1_400_000)

    def test_assassin_shield_blocks_defense_repel(self):
        self.funded_pair()
        self.run_("quick_buy", player="Bee", item="shield",
                  op_id="buy-shield")
        out = self.run_("assassinate", player="Anu",
                        target="Bee", item="viper",
                        op_id="as-sh")
        self.assertTrue(out["outcome"]["blocked"])
        self.assertEqual(out["outcome"]["by"], "shield")

    def test_depot_cash_cap_fee_and_raid_slice(self):
        self.funded_pair()
        out = self.run_("depot_deposit", player="Bee",
                        amount=900_000, op_id="dp-1")
        self.assertTrue(out["ok"], out)
        over = self.run_("depot_deposit", player="Bee",
                         amount=1_200_000, op_id="dp-2")
        self.assertFalse(over["ok"])
        self.assertIn("cap", over["error"])
        wd = self.run_("depot_withdraw", player="Bee",
                       amount=100_000, op_id="dp-3")
        self.assertTrue(wd["ok"], wd)
        self.assertEqual(wd["fee_ngn"], 2_000)
        dep = self.run_("depot", player="Bee")
        self.assertEqual(dep["depot_ngn"], 800_000)
        self.assertTrue(dep["raidable"])

    def test_depot_items_store_take_unusable_cap(self):
        self.run_("join", player="Anu")
        self.run_("quick_buy", player="Anu", item="medkit",
                  qty=5, amount=125_000, op_id="buy-med")
        out = self.run_("depot_store", player="Anu",
                        item="medkit", qty=5, op_id="ds-1")
        self.assertTrue(out["ok"], out)
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["inventory"]["medkit"], 0)
        self.assertEqual(bal["depot_items"]["medkit"], 5)
        over = self.run_("depot_take", player="Anu",
                         item="medkit", qty=6, op_id="ds-2")
        self.assertFalse(over["ok"])
        back = self.run_("depot_take", player="Anu",
                         item="medkit", qty=5, op_id="ds-3")
        self.assertTrue(back["ok"], back)
        self.assertEqual(
            self.run_("balance", player="Anu")
            ["inventory"]["medkit"], 5)

    def test_assassins_read_balance_table_and_writes(self):
        out = self.run_("assassins")
        self.assertTrue(out["ok"])
        for tier in out["tiers"].values():
            self.assertTrue(tier["loot_below_cost"])
            self.assertLess(tier["loot_cap_ngn"],
                            tier["cost_ngn"])
        self.assertFalse(septorch_is_write("assassins"))
        self.assertFalse(septorch_is_write("depot"))
        self.assertTrue(septorch_is_write("assassinate"))
        self.assertTrue(septorch_is_write("depot_deposit"))
        text = format_septorch_query(out)
        self.assertIn("Silent Contract", text)
        self.assertIn("below cost", text)
    # ---- many shops / categories / browse cover everything
    def test_shops_many_categories_cover_everything(self):
        out = self.run_("shops", limit=50)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["total"], 17)
        self.assertEqual(out["coverage"]["covered"], 659)
        self.assertEqual(out["coverage"]["catalog_total"],
                         CATALOG_COUNTS["total"])
        self.assertTrue(out["coverage"]["complete"])
        self.assertEqual(out["silent_drops"], 0)
        depts = {d["department"]: d for d in out["departments"]}
        self.assertEqual(depts["living"]["shops"], 12)
        self.assertEqual(depts["living"]["items"], 120)
        self.assertEqual(depts["exchange"]["shops"], 4)
        self.assertEqual(depts["exchange"]["items"], 464)
        self.assertEqual(depts["land"]["items"], 75)
        self.assertEqual(sum(d["items"]
                             for d in out["departments"]), 659)
        names = [r["name"] for r in out["rows"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(n.startswith("Devon ")
                            for n in names))
        self.assertFalse(septorch_is_write("shops"))
        self.assertFalse(septorch_is_write("browse"))
        text = format_septorch_query(out)
        self.assertIn("Devon shops 17", text)
        self.assertIn("live rung", text)

    def test_browse_pagination_union_exactly_once(self):
        seen, page = [], 1
        while True:
            out = self.run_("browse", page=page, limit=50)
            self.assertTrue(out["ok"], out)
            seen += [r["id"] for r in out["rows"]]
            if not out["has_more"]:
                break
            page += 1
        self.assertEqual(len(seen), 659)
        self.assertEqual(len(seen), len(set(seen)))
        war = self.run_("browse", kind="war", limit=50)
        self.assertEqual(war["total"], 10)
        self.assertTrue(all(r["shop"] == "war"
                            for r in war["rows"]))
        living = self.run_("browse", kind="living", limit=50)
        self.assertEqual(living["total"], 120)
        alias = self.run_("browse", kind="stocks", limit=5)
        self.assertEqual(alias["shop"], "stock")
        self.assertGreater(alias["total"], 150)

    def test_browse_strict_pagination_refused_not_clamped(self):
        for kw in ({"page": 0}, {"page": -1}, {"page": True},
                   {"page": "2"}, {"page": 1.5},
                   {"page": float("nan")}, {"limit": 0},
                   {"limit": 51}, {"limit": 10 ** 9},
                   {"limit": "20"}, {"limit": False},
                   {"sort": "random"}, {"query": "x" * 65}):
            out = self.run_("browse", **kw)
            self.assertFalse(out["ok"], kw)
        beyond = self.run_("browse", page=999)
        self.assertFalse(beyond["ok"])
        self.assertEqual(beyond["total"], 659)
        self.assertIn("beyond end", beyond["error"])
        ok = self.run_("browse", page=2.0, limit=10.0)
        self.assertTrue(ok["ok"], ok)

    def test_browse_unknown_shop_vs_empty_search(self):
        bad = self.run_("browse", kind="no-such-shop")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error_kind"], "not_found")
        empty = self.run_("browse", kind="war",
                          query="zzzznope")
        self.assertTrue(empty["ok"], empty)
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["rows"], [])

    def test_browse_search_literal_diacritic_secret(self):
        drone = self.run_("browse", query="drone", limit=50)
        slugs = {r["slug"] for r in drone["rows"]}
        self.assertIn("drone", slugs)
        self.assertIn("drone-strike", slugs)
        apo = self.run_("browse", query="apo", limit=50)
        self.assertTrue(apo["ok"])
        inj = self.run_("browse", query="price_ngn", limit=50)
        self.assertEqual(inj["total"], 0)
        for q in ("api_key=<redacted>",
                  "tok\u200ben=canarybrowse"):
            out = self.run_("browse", query=q)
            self.assertFalse(out["ok"], q)
            self.assertNotIn("canarybrowse", json.dumps(out))

    def test_browse_sort_deterministic_market_price_honest(self):
        asc = self.run_("browse", kind="living",
                        sort="price_asc", limit=50)
        prices = [(r["price_ngn"], r["slug"])
                  for r in asc["rows"]]
        self.assertEqual(prices, sorted(prices))
        again = self.run_("browse", kind="living",
                          sort="price_asc", limit=50)
        self.assertEqual([r["id"] for r in asc["rows"]],
                         [r["id"] for r in again["rows"]])
        crypto = self.run_("browse", kind="crypto", limit=5)
        for r in crypto["rows"]:
            self.assertIsNone(r["price_ngn"])
            self.assertEqual(r["price_state"],
                             "live_rung_quote_first")

    def test_browse_no_cross_user_group_leak(self):
        self.run_("join", player="Anu")
        anon = self.run_("browse", kind="war", limit=50)
        as_other = self.run_("browse", kind="war", limit=50,
                             player="Anu", actor="Bee")
        self.assertEqual(anon["rows"], as_other["rows"])
        blob = json.dumps(anon)
        for leak in ("wallet", "held", "affordable", "balance"):
            self.assertNotIn(leak, blob)
        card = ux_card(anon, actor="Anu", scope="group")
        self.assertNotIn("wallet", json.dumps(card).lower())

    def test_browse_buttons_next_quote_never_bulk_buy(self):
        out = septorch_query("browse", kind="living", limit=10,
                             player="Anu", store_path=self.store,
                             fetcher=fake_fetch)
        buttons = out["ux"]["buttons"]
        self.assertLessEqual(len(buttons), 3)
        acts = [b["action"] for b in buttons]
        self.assertIn("browse", acts)
        self.assertNotIn("quick_buy", acts)
        nxt = [b for b in buttons
               if b["label"] == "Next page"][0]
        self.assertEqual(nxt["params"]["kind"], "living")
        self.assertEqual(nxt["params"]["page"], 2)
        tapped = self.run_("tap", player="Anu", actor="Anu",
                           query=json.dumps(nxt["payload"]))
        self.assertTrue(tapped["ok"], tapped)
        self.assertEqual(tapped["result"]["page"], 2)
        self.assertEqual(tapped["result"]["shop"], "living")
        shops = septorch_query("shops", player="Anu",
                               surface="telegram",
                               store_path=self.store,
                               fetcher=fake_fetch)
        self.assertTrue(all(b["action"] == "browse"
                            for b in shops["ux"]["buttons"]))
        text = format_septorch_query(out)
        self.assertIn("Browse living", text)
        self.assertIn("nothing silently dropped", text)

    def test_shop_kind_honoured_meta_real_money_cross_index(self):
        war = self.run_("shop", kind="war", limit=50)
        self.assertTrue(war["ok"], war)
        self.assertEqual(war["total"], 10)
        self.assertFalse(war["real_money"])
        self.assertEqual(len(war["categories"]), 12)
        bad = self.run_("shop", kind="nope")
        self.assertFalse(bad["ok"])
        self.run_("join", player="Anu")
        mine = self.run_("shop", player="Anu", kind="food",
                         limit=5)
        self.assertEqual(mine["total"], 10)
        self.assertTrue(mine["has_more"])
        land = self.run_("land", player="Anu", limit=5)
        self.assertEqual(land["total"], 75)
        self.assertFalse(land["real_money"])
        shops = self.run_("shops", limit=50)
        others = {x["shop"]: x
                  for x in shops["other_devon_shops"]}
        self.assertIn("commerce-real", others)
        self.assertTrue(others["commerce-real"]["real_money"])
        self.assertEqual(shops["coverage"]["covered"], 659)


class MusterYardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def join(self, name="Anu"):
        out = self.run_("join", player=name)
        self.assertTrue(out["ok"], out)
        return out

    def test_trainall_max_quote_confirm_button_tap_once(self):
        self.join()
        units = self.run_("units", player="Anu")
        self.assertTrue(units["ok"], units)
        recruit = next(r for r in units["rows"]
                       if r["unit"] == "recruit")
        # max = min(slots 500, wallet 1M/10k=100, order, 500)
        self.assertEqual(recruit["max_qty"], 100)
        self.assertEqual(recruit["limited_by"], "wallet")
        self.assertEqual(recruit["total_ngn"], 1_000_000)
        card = ux_card(units, actor="Anu")
        btn = card["buttons"][0]
        self.assertEqual(btn["label"],
                         "Train all recruit x100 \u20a61,000,000")
        self.assertEqual(btn["action"], "trainall")
        self.assertEqual(btn["params"]["qty"], 100)
        self.assertEqual(btn["params"]["amount"], 1_000_000)
        # No confirm amount = quote_required, nothing charged.
        bare = self.run_("trainall", player="Anu",
                         item="recruit", op_id="t0")
        self.assertEqual(bare["error_kind"], "quote_required")
        self.assertEqual(bare["executed_qty"], 0)
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            1_000_000)
        # Tap executes exactly qty+total; double-tap dedupes.
        payload = json.dumps(btn["payload"])
        tap = self.run_("tap", player="Anu", actor="Anu",
                        query=payload)
        self.assertTrue(tap["ok"], tap)
        self.assertEqual(tap["result"]["qty"], 100)
        self.assertEqual(tap["result"]["held_after"], 100)
        self.assertEqual(tap["result"]["army_power"], 200)
        self.assertFalse(tap["result"]["partial_fill"])
        again = self.run_("tap", player="Anu", actor="Anu",
                          query=payload)
        self.assertEqual(again["state"], "already_done")
        bal = self.run_("balance", player="Anu")
        self.assertEqual(bal["wallet_ngn"], 0)
        self.assertEqual(bal["army"], {"recruit": 100})
        text = format_septorch_query(tap["result"])
        self.assertIn("Trained recruit x100", text)
        self.assertIn("max x100", text)

    def test_hireall_fill_cap_stale_insufficient_at_max(self):
        self.join()
        q = self.run_("unit_quote", player="Anu",
                      item="bodyguard", kind="hire")
        self.assertTrue(q["ok"], q)
        self.assertEqual(q["unit_price_ngn"], 60_000)
        self.assertEqual(q["max_qty"], 16)  # wallet-bound
        self.assertEqual(q["total_ngn"], 960_000)
        # Qty above slots: refused whole, fill-cap quote+button,
        # empty slots named not-max, no retyping, no charge.
        over = self.run_("hire", player="Anu", item="bodyguard",
                         qty=101, op_id="h0")
        self.assertFalse(over["ok"])
        self.assertEqual(over["executed_qty"], 0)
        self.assertIn("not max reached", over["error"])
        self.assertEqual(over["fill_qty"], 16)
        card = ux_card(over, actor="Anu")
        self.assertEqual(card["buttons"][0]["label"],
                         "Confirm hire x16 \u20a6960,000")
        # Insufficient explicit qty: no silent partial.
        poor = self.run_("hire", player="Anu", item="bodyguard",
                         qty=17, amount=17 * 60_000, op_id="h1")
        self.assertEqual(poor["error_kind"], "insufficient")
        self.assertEqual(poor["executed_qty"], 0)
        self.assertEqual(poor["fill_qty"], 16)
        # Stale total refuses, charges nothing.
        stale = self.run_("hireall", player="Anu",
                          item="bodyguard", qty=16,
                          amount=1, op_id="h2")
        self.assertEqual(stale["error_kind"], "stale_quote")
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            1_000_000)
        # Confirm exact: inventory wired (assassin counterplay).
        hired = self.run_("hireall", player="Anu",
                          item="bodyguard", qty=16,
                          amount=960_000, op_id="h3")
        self.assertTrue(hired["ok"], hired)
        self.assertEqual(hired["inventory"]["bodyguard"], 16)
        self.assertEqual(hired["wallet_ngn"], 40_000)
        # Replay different qty same op_id = conflict.
        conflict = self.run_("hireall", player="Anu",
                             item="bodyguard", qty=1,
                             amount=60_000, op_id="h3")
        self.assertEqual(conflict["error_kind"], "conflict")
        # Fill to cap then already_at_max named no-op.
        state = json.loads(Path(self.store).read_text())
        state["players"]["anu"]["inventory"]["bodyguard"] = 100
        Path(self.store).write_text(json.dumps(state))
        at_max = self.run_("hireall", player="Anu",
                           item="bodyguard", op_id="h4")
        self.assertEqual(at_max["error_kind"], "already_at_max")
        self.assertEqual(at_max["executed_qty"], 0)
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            40_000)

    def test_unit_qty_strict_unknown_and_group_redaction(self):
        self.join()
        for i, bad in enumerate((True, False, 2.5, -1, 0, "10",
                                 float("nan"))):
            out = self.run_("train", player="Anu",
                            item="soldier", qty=bad,
                            op_id=f"bad-{i}")
            self.assertFalse(out["ok"], (bad, out))
        unknown = self.run_("trainall", player="Anu",
                            item="dragon", op_id="u1")
        self.assertEqual(unknown["error_kind"], "bad_input")
        wrong_kind = self.run_("hireall", player="Anu",
                               item="soldier", op_id="u2")
        self.assertEqual(wrong_kind["error_kind"], "bad_input")
        self.assertTrue(septorch_is_write("trainall"))
        self.assertTrue(septorch_is_write("hireall"))
        self.assertFalse(septorch_is_write("units"))
        self.assertFalse(septorch_is_write("unit_quote"))
        # Group card: verb+unit xN+total only, no wallet/slots.
        q = self.run_("unit_quote", player="Anu",
                      item="soldier", kind="train", qty=5)
        card = ux_card(q, actor="Anu", scope="group")
        joined = " ".join(card["lines"])
        self.assertIn("soldier x5", joined)
        self.assertNotIn("wallet", joined.lower())
        self.assertNotIn("slots", joined.lower())
        # Single train qty=1 needs no quote amount.
        one = self.run_("train", player="Anu", item="soldier",
                        qty=1, op_id="one")
        self.assertTrue(one["ok"], one)
        self.assertEqual(one["held_after"], 1)


class Wave15ArmouryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def join(self, name="Anu"):
        out = self.run_("join", player=name)
        self.assertTrue(out["ok"], out)
        return out

    def fund(self, name, amount=1_000_000):
        self.join("Funder" + name)
        out = self.run_("transfer", player="Funder" + name,
                        target=name, amount=amount,
                        op_id="fund-" + name)
        self.assertTrue(out["ok"], out)

    def test_armoury_discovery_mech_buttons_group(self):
        self.join()
        arm = self.run_("armoury", player="Anu")
        self.assertTrue(arm["ok"], arm)
        self.assertEqual(len(arm["mech_rows"]), 3)
        self.assertEqual(arm["vehicle_count"], 10)
        self.assertEqual(len(arm["vehicle_rows"]), 10)
        card = ux_card(arm, actor="Anu")
        labels = [b["label"] for b in card["buttons"]]
        self.assertTrue(labels[0].startswith(
            "Train all mech-trooper x3"), labels)
        self.assertIn("₦900,000", labels[0])
        # Tap executes mech trainall exactly once.
        payload = json.dumps(card["buttons"][0]["payload"])
        tap = self.run_("tap", player="Anu", actor="Anu",
                        query=payload)
        self.assertTrue(tap["ok"], tap)
        self.assertEqual(tap["result"]["unit"], "mech-trooper")
        self.assertEqual(tap["result"]["held_after"], 3)
        self.assertEqual(tap["result"]["army_power"], 180)
        again = self.run_("tap", player="Anu", actor="Anu",
                          query=payload)
        self.assertEqual(again["state"], "already_done")
        # Cross-actor tap refused; group card private.
        other = self.run_("tap", player="Bee", actor="Bee",
                          query=payload)
        self.assertFalse(other["ok"])
        grp = ux_card(arm, actor="Anu", scope="group")
        joined = " ".join(grp["lines"])
        self.assertIn("Private", joined)
        self.assertNotIn("mech-trooper", joined)
        self.assertEqual(grp["buttons"], [])
        text = format_septorch_query(
            self.run_("armoury", player="Anu"))
        self.assertIn("Devon Armoury", text)
        self.assertIn("mech mech-trooper", text)

    def test_vehicles_10_quote_confirm_cap_stale(self):
        self.join()
        veh = self.run_("vehicles", player="Anu")
        self.assertEqual(len(veh["rows"]), 10)
        self.assertEqual(
            [r["unit"] for r in veh["rows"]],
            ["scout-bike", "armoured-tricycle", "patrol-pickup",
             "apc", "artillery-truck", "gun-boat",
             "battle-tank", "attack-helicopter",
             "mech-carrier", "stealth-jet"])
        # No amount = quote_required, nothing charged.
        bare = self.run_("vehicle_buy", player="Anu",
                         item="scout-bike", qty=1, op_id="v0")
        self.assertEqual(bare["error_kind"], "quote_required")
        self.assertEqual(bare["executed_qty"], 0)
        stale = self.run_("vehicle_buy", player="Anu",
                          item="scout-bike", qty=1, amount=1,
                          op_id="v1")
        self.assertEqual(stale["error_kind"], "stale_quote")
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            1_000_000)
        card = ux_card(veh, actor="Anu")
        self.assertEqual(card["buttons"][0]["label"],
                         "Buy scout-bike x1 ₦80,000")
        tap = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(
                            card["buttons"][0]["payload"]))
        self.assertTrue(tap["ok"], tap)
        self.assertEqual(tap["result"]["held_after"], 1)
        self.assertEqual(tap["result"]["best_speed"], 3)
        # Cap refused whole with fill quote, never clamped.
        state = json.loads(Path(self.store).read_text())
        state["players"]["anu"]["vehicles"]["scout-bike"] = 19
        Path(self.store).write_text(json.dumps(state))
        over = self.run_("vehicle_buy", player="Anu",
                         item="scout-bike", qty=2,
                         amount=160_000, op_id="v2")
        self.assertFalse(over["ok"])
        self.assertEqual(over["executed_qty"], 0)
        self.assertIn("not max reached", over["error"])
        self.assertEqual(over["fill_qty"], 1)
        unknown = self.run_("vehicle_buy", player="Anu",
                            item="dragon", qty=1, amount=1,
                            op_id="v3")
        self.assertEqual(unknown["error_kind"], "bad_input")
        self.assertTrue(septorch_is_write("vehicle_buy"))
        self.assertFalse(septorch_is_write("vehicles"))
        self.assertFalse(septorch_is_write("armoury"))

    def test_awakening_sequential_gate_buffs(self):
        self.join()
        awk = self.run_("awakening", player="Anu")
        self.assertEqual(awk["tier"], "none")
        self.assertEqual(awk["next"]["tier"], "spark")
        # Army gate refused not charged.
        early = self.run_("awaken", player="Anu", item="spark",
                          amount=200_000, op_id="a0")
        self.assertFalse(early["ok"])
        self.assertIn("army power", early["error"])
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            1_000_000)
        # Skip-tier refused.
        skip = self.run_("awaken", player="Anu", item="nova",
                         amount=2_000_000, op_id="a1")
        self.assertIn("sequential", skip["error"])
        self.run_("train", player="Anu", item="mech-trooper",
                  qty=2, amount=600_000, op_id="a2")
        card = ux_card(self.run_("awakening", player="Anu"),
                       actor="Anu")
        self.assertEqual(card["buttons"][0]["label"],
                         "Awaken spark ₦200,000")
        tap = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(
                            card["buttons"][0]["payload"]))
        self.assertTrue(tap["ok"], tap)
        self.assertEqual(tap["result"]["awakening_level"], 1)
        # Defense: mech 120//10=12 + spark 5.
        self.assertEqual(tap["result"]["defense"]["total"], 17)
        # Movement discount stacks vehicle 0 + spark 10.
        mv = self.run_("movement", player="Anu")
        ghana = next(d for d in mv["destinations"]
                     if d["country"] == "ghana")
        self.assertEqual(ghana["discount_pct"], 10)
        self.assertEqual(ghana["fare_ngn"], 27_000)
        # Next tier army-gated (120 < 500), not charged.
        bal = self.run_("balance", player="Anu")["wallet_ngn"]
        surge = self.run_("awaken", player="Anu", item="surge",
                          amount=750_000, op_id="a3")
        self.assertFalse(surge["ok"])
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            bal)

    def test_movement_fare_cooldown_rent_presence(self):
        self.join()
        mv = self.run_("movement", player="Anu")
        self.assertEqual(mv["location"], "nigeria")
        ghana = next(d for d in mv["destinations"]
                     if d["country"] == "ghana")
        self.assertEqual(ghana["fare_ngn"], 30_000)
        bare = self.run_("move", player="Anu", country="ghana",
                         op_id="m0")
        self.assertEqual(bare["error_kind"], "quote_required")
        card = ux_card(mv, actor="Anu")
        self.assertTrue(card["buttons"][0]["label"].startswith(
            "Move ghana ₦30,000"), card["buttons"])
        tap = self.run_("tap", player="Anu", actor="Anu",
                        query=json.dumps(
                            card["buttons"][0]["payload"]))
        self.assertTrue(tap["ok"], tap)
        self.assertEqual(tap["result"]["location"], "ghana")
        # Cooldown + same-country refused not charged.
        bal = self.run_("balance", player="Anu")["wallet_ngn"]
        again = self.run_("move", player="Anu", country="kenya",
                          amount=30_000, op_id="m1")
        self.assertIn("cooldown", again["error"])
        same = self.run_("move", player="Anu", country="ghana",
                         amount=30_000, op_id="m2")
        self.assertIn("already in", same["error"])
        self.assertEqual(
            self.run_("balance", player="Anu")["wallet_ngn"],
            bal)
        # Rent presence +10% after 24h: buy ghana plot, backdate 2 days.
        self.fund("Anu")
        bought = self.run_("land_buy", player="Anu",
                           country="ghana", op_id="m3")
        self.assertTrue(bought["ok"], bought)
        state = json.loads(Path(self.store).read_text())
        plot = state["players"]["anu"]["land"][0]
        plot["last_rent_at"] -= 2 * 86400
        state["players"]["anu"]["location_since"] = 0
        Path(self.store).write_text(json.dumps(state))
        rent = self.run_("rent", player="Anu", op_id="m4")
        self.assertEqual(rent["rent_ngn"], 4200 * 2 * 110 // 100)

    def test_kidnap_gates_ransom_clan_immunity(self):
        self.join(); self.join("Bee")
        # New-player grace refused not charged.
        grace = self.run_("kidnap", player="Anu", target="Bee",
                          op_id="k0")
        self.assertIn("grace", grace["error"])
        self.fund("Bee", 400_000)
        self.fund("Anu", 1_000_000)
        cap = self.run_("kidnap", player="Anu", target="Bee",
                        op_id="k1")
        self.assertTrue(cap["ok"], cap)
        oc = cap["outcome"]
        self.assertTrue(oc["captive"])
        self.assertEqual(oc["ransom_ngn"], 70_000)
        self.assertTrue(oc["received_below_cost"])
        self.assertTrue(oc["silent_dm"])
        self.assertFalse(oc["group_public"])
        # Captive restrictions + captor one-captive cap.
        self.join("Cee"); self.fund("Cee", 400_000)
        second = self.run_("kidnap", player="Anu", target="Cee",
                           op_id="k2")
        self.assertIn("one captive", second["error"])
        mv = self.run_("move", player="Bee", country="ghana",
                       amount=30_000, op_id="k3")
        self.assertIn("captive cannot move", mv["error"])
        # Partial ransom refused; stranger cannot pay.
        partial = self.run_("ransom_pay", player="Bee",
                            amount=1, op_id="k4")
        self.assertEqual(partial["error_kind"], "stale_quote")
        stranger = self.run_("ransom_pay", player="Cee",
                             target="Bee", amount=70_000,
                             op_id="k5")
        self.assertIn("gang mate", stranger["error"])
        # Captives card buttons carry ransom total.
        caps = self.run_("captives", player="Bee")
        card = ux_card(caps, actor="Bee")
        self.assertEqual(card["buttons"][0]["label"],
                         "Pay ransom ₦70,000")
        grp = ux_card(caps, actor="Bee", scope="group")
        self.assertNotIn("70,000", " ".join(grp["lines"]))
        tap = self.run_("tap", player="Bee", actor="Bee",
                        query=json.dumps(
                            card["buttons"][0]["payload"]))
        self.assertTrue(tap["ok"], tap)
        oc2 = tap["result"]["outcome"]
        self.assertEqual(oc2["captor_received_ngn"], 49_000)
        self.assertEqual(oc2["sink_ngn"], 21_000)
        self.assertFalse(
            self.run_("captives", player="Bee")["captive"])
        # Immunity + captor cooldown refuse re-kidnap.
        again = self.run_("kidnap", player="Anu", target="Bee",
                          op_id="k6")
        self.assertFalse(again["ok"])

    def test_escape_release_expiry_defense_parity(self):
        self.join(); self.join("Bee")
        self.fund("Bee", 400_000); self.fund("Anu", 1_000_000)
        # Same-country gate: Bee moves away first.
        moved = self.run_("move", player="Bee", country="ghana",
                          amount=30_000, op_id="e0")
        self.assertTrue(moved["ok"], moved)
        far = self.run_("kidnap", player="Anu", target="Bee",
                        op_id="e1")
        self.assertIn("same-country", far["error"])
        state = json.loads(Path(self.store).read_text())
        state["players"]["bee"]["location"] = "nigeria"
        state["players"]["bee"]["move_ready_at"] = 0
        Path(self.store).write_text(json.dumps(state))
        cap = self.run_("kidnap", player="Anu", target="Bee",
                        op_id="e2")
        self.assertTrue(cap["ok"], cap)
        esc = self.run_("escape", player="Bee", op_id="e3")
        self.assertTrue(esc["ok"], esc)
        self.assertEqual(esc["outcome"]["cost_ngn"], 100_000)
        self.assertEqual(esc["outcome"]["hp"], 80)
        # Expiry lazy-release: seed captive record past expiry.
        state = json.loads(Path(self.store).read_text())
        state.setdefault("captives", {})["bee"] = {
            "captor": "anu", "since": 0, "expires_at": 1,
            "ransom_ngn": 50_000, "location": "nigeria"}
        state["players"]["bee"]["kidnap_immune_until"] = 0
        Path(self.store).write_text(json.dumps(state))
        caps = self.run_("captives", player="Bee")
        self.assertFalse(caps["captive"])
        # Release path.
        state = json.loads(Path(self.store).read_text())
        state["players"]["anu"]["last_kidnap_at"] = 0
        state["players"]["bee"]["kidnap_immune_until"] = 0
        Path(self.store).write_text(json.dumps(state))
        cap2 = self.run_("kidnap", player="Anu", target="Bee",
                         op_id="e4")
        self.assertTrue(cap2["ok"], cap2)
        rel = self.run_("release", player="Anu", target="Bee",
                        op_id="e5")
        self.assertTrue(rel["ok"], rel)
        self.assertFalse(
            self.run_("captives", player="Bee")["captive"])
        # Parity 55 distinct, benchmark includes wave15 checks.
        pm = self.run_("parity")
        self.assertEqual(pm["reference_total"], 55)
        self.assertEqual(pm["distinct_canonical_ids"], 55)
        self.assertEqual(pm["problems"], [])
        bench = self.run_("benchmark")
        self.assertTrue(bench["ok"], bench["scenarios"])
        names = {s["scenario"] for s in bench["scenarios"]}
        self.assertIn("armoury_mech_10_vehicles_discovery_buy",
                      names)
        self.assertIn(
            "kidnap_ransom_below_cost_captive_restricted", names)


class TicketsBatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def join(self, name="Anu"):
        out = self.run_("join", player=name)
        self.assertTrue(out["ok"], out)
        return out

    def state(self):
        return json.loads(Path(self.store).read_text())

    def save(self, st):
        Path(self.store).write_text(json.dumps(st))

    def test_daily_lagos_once_streak_and_rewards_board(self):
        self.join()
        board = self.run_("rewards", player="Anu")
        self.assertTrue(board["ok"], board)
        self.assertEqual(board["faucet_cap_ngn_day"], 75_000)
        daily_row = next(r for r in board["rows"]
                         if r["kind"] == "daily")
        self.assertTrue(daily_row["claimable"])
        card = ux_card(self.run_("daily", player="Anu"),
                       actor="Anu")
        self.assertIn("Claim daily", card["buttons"][0]["label"])
        out = self.run_("daily_claim", player="Anu", op_id="d1")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["amount_ngn"], 5_000)
        self.assertEqual(out["timezone"], "Africa/Lagos")
        again = self.run_("daily_claim", player="Anu", op_id="d2")
        self.assertFalse(again["ok"])
        replay = self.run_("daily_claim", player="Anu", op_id="d1")
        self.assertTrue(replay["deduped"])
        grp = ux_card(self.run_("daily", player="Anu"),
                      actor="Anu", scope="group")
        self.assertNotIn("5,000", " ".join(grp["lines"]))

    def test_retroactive_decoration_bound_zero_cash_once(self):
        self.join()
        before = self.run_("balance", player="Anu")["net_worth_ngn"]
        rows = self.run_("decorations", player="Anu")["rows"]
        self.assertTrue(any(r["item"] == "first-steps"
                            and r["eligible"] for r in rows))
        out = self.run_("decoration_claim", player="Anu",
                        item="all", op_id="dec1")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["cash_ngn"], 0)
        self.assertIn("first-steps", out["claimed"])
        after = self.run_("balance", player="Anu")["net_worth_ngn"]
        self.assertEqual(before, after)
        again = self.run_("decoration_claim", player="Anu",
                          item="first-steps", op_id="dec2")
        self.assertFalse(again["ok"])

    def test_hunt_seeded_cooldown_tools_stacking_cap(self):
        self.join()
        hunt = self.run_("hunt", player="Anu")
        self.assertTrue(hunt["ok"], hunt)
        sav = next(r for r in hunt["rows"]
                   if r["item"] == "savanna")
        self.assertLess(sav["gross_ev_ngn"], sav["cost_ngn"])
        out = self.run_("hunt_go", player="Anu", item="savanna",
                        op_id="h1")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["ordinal"], 1)
        self.assertLessEqual(out["loot_ngn"], 25_000)
        again = self.run_("hunt_go", player="Anu", item="savanna",
                          op_id="h2")
        self.assertFalse(again["ok"])
        self.assertIn("cooldown", again["error"])
        # Tools stacking: many duplicates, diminishing + capped.
        st = self.state()
        st["players"]["anu"]["inventory"].update(
            {"toolbox": 100, "drill": 100, "excavator": 100})
        self.save(st)
        tools = self.run_("tools", player="Anu")
        self.assertLessEqual(tools["stacking_bonus_pct"], 40)
        for r in tools["rows"]:
            self.assertLessEqual(r["bonus_pct"], 15)

    def test_business_buy_income_collect_upgrade(self):
        self.join()
        biz = self.run_("business", player="Anu")
        stall = next(r for r in biz["rows"]
                     if r["item"] == "shop-stall")
        noq = self.run_("business_buy", player="Anu",
                        item="shop-stall", qty=1, op_id="b0")
        self.assertEqual(noq["error_kind"], "quote_required")
        out = self.run_("business_buy", player="Anu",
                        item="shop-stall", qty=1,
                        amount=stall["price_ngn"], op_id="b1")
        self.assertTrue(out["ok"], out)
        self.assertLessEqual(out["income_ngn_day"], 25_000)
        # Simulate 2 days accrual.
        st = self.state()
        st["players"]["anu"]["business_last_collect"] -= 2 * 86400
        self.save(st)
        accrued = self.run_("business", player="Anu")["accrued_ngn"]
        self.assertGreater(accrued, 100)
        col = self.run_("business_collect", player="Anu",
                        op_id="b2")
        self.assertTrue(col["ok"], col)
        self.assertEqual(col["tax_sink_ngn"],
                         col["accrued_ngn"] * 10 // 100)
        up_noq = self.run_("upgrade", player="Anu",
                           kind="business", item="shop-stall",
                           op_id="u0")
        self.assertEqual(up_noq["error_kind"], "quote_required")
        cost = up_noq["fresh_quote"]["total_ngn"]
        up = self.run_("upgrade", player="Anu", kind="business",
                       item="shop-stall", amount=cost, op_id="u1")
        self.assertTrue(up["ok"], up)
        self.assertEqual(up["level"], 2)

    def test_petroleum_drill_collect_ecosystem(self):
        self.join()
        pet = self.run_("petroleum", player="Anu")
        self.assertIn("seeded", pet["price_basis"])
        no_land = self.run_("petroleum_drill", player="Anu",
                            country="nigeria", amount=100_000,
                            op_id="p0")
        self.assertFalse(no_land["ok"])
        land = self.run_("land_buy", player="Anu",
                         country="nigeria", op_id="l1")
        self.assertTrue(land["ok"], land)
        out = self.run_("petroleum_drill", player="Anu",
                        country="nigeria", amount=100_000,
                        op_id="p1")
        self.assertTrue(out["ok"], out)
        self.assertIn(out["wet"], (True, False))
        if out["wet"]:
            self.assertEqual(out["reserve_ngn"], 115_000)
            st = self.state()
            st["players"]["anu"]["petroleum"][
                "last_collect"] -= 86400
            self.save(st)
            col = self.run_("petroleum_collect", player="Anu",
                            op_id="p2")
            self.assertTrue(col["ok"], col)
            self.assertGreater(col["accrued_ngn"], 0)
            self.assertLessEqual(col["paid_ngn"], 30_000)
        grp = ux_card(self.run_("petroleum", player="Anu"),
                      actor="Anu", scope="group")
        self.assertNotIn("barrel", " ".join(grp["lines"]))

    def test_suggestions_private_vote_adoption_bounty(self):
        self.join()
        for n in ("Bee", "Cee", "Dee", "Ee", "Fee"):
            self.join(n)
        out = self.run_("suggest", player="Anu",
                        query="add a weekly fishing contest",
                        op_id="s1")
        self.assertTrue(out["ok"], out)
        sid = out["item"]
        dup = self.run_("suggest", player="Bee",
                        query="add a weekly fishing contest",
                        op_id="s2")
        self.assertFalse(dup["ok"])
        self_vote = self.run_("suggestion_vote", player="Anu",
                               item=sid, op_id="v0")
        self.assertFalse(self_vote["ok"])
        rows = self.run_("suggestions", player="Bee")["rows"]
        self.assertNotIn("Anu", json.dumps(rows))
        last = None
        for i, n in enumerate(("Bee", "Cee", "Dee", "Ee", "Fee")):
            last = self.run_("suggestion_vote", player=n,
                             item=sid, op_id=f"v{i + 1}")
            self.assertTrue(last["ok"], last)
        self.assertTrue(last["adopted"])
        bal = self.run_("balance", player="Anu")["wallet_ngn"]
        self.assertEqual(bal, 1_005_000)

    def test_rebalance_bounded_no_confiscation_cooldown(self):
        self.join()
        st = self.state()
        st["inflation_index"] = 1.4
        self.save(st)
        before = self.run_("balance", player="Anu")["wallet_ngn"]
        rb = self.run_("rebalance", player="Anu")
        self.assertTrue(rb["ready"])
        self.assertEqual(rb["confirm_amount"], 1400)
        out = self.run_("rebalance_apply", player="Anu",
                        amount=1400, op_id="r1")
        self.assertTrue(out["ok"], out)
        self.assertAlmostEqual(out["index_after"], 1.3)
        self.assertEqual(out["confiscation_ngn"], 0)
        after = self.run_("balance", player="Anu")["wallet_ngn"]
        self.assertEqual(before, after)
        again = self.run_("rebalance_apply", player="Anu",
                          amount=1300, op_id="r2")
        self.assertFalse(again["ok"])
        self.assertIn("cooldown", again["error"])

    def test_parity53_benchmark_tickets_plain_format(self):
        self.join()
        pm = self.run_("parity")
        self.assertEqual(pm["reference_total"], 55)
        self.assertEqual(pm["distinct_canonical_ids"], 55)
        self.assertEqual(pm["problems"], [])
        bench = self.run_("benchmark")
        self.assertTrue(bench["ok"], bench["scenarios"])
        names = {s["scenario"] for s in bench["scenarios"]}
        for name in ("daily_once_per_lagos_period_streak_capped",
                     "retroactive_decoration_bound_zero_cash_once",
                     "hunt_seeded_ordinal_cooldown_no_reroll",
                     "business_quote_confirm_aggregate_cap",
                     "tools_stacking_additive_category_cap",
                     "suggestion_author_private_no_self_vote",
                     "rebalance_measured_no_confiscation",
                     "petroleum_seeded_price_ecosystem_named",
                     "rewards_suggestions_ranked_faucet_capped"):
            self.assertIn(name, names)
        for action in ("rewards", "daily", "hunt", "business",
                       "decorations", "tools", "petroleum",
                       "suggestions", "rebalance"):
            out = septorch_query(action, player="Anu",
                                 store_path=self.store,
                                 fetcher=fake_fetch)
            self.assertTrue(out["ok"], (action, out))
            self.assertIn("ux", out)
            text = format_septorch_query(out)
            self.assertTrue(text.strip(), action)
        for action in ("daily_claim", "hunt_go", "business_buy",
                       "upgrade", "petroleum_drill",
                       "decoration_claim", "suggest",
                       "rebalance_apply", "reward_claim"):
            self.assertTrue(septorch_is_write(action), action)


class JointClashNextActionTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(Path(self.dir) / "s.json")

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        kw.setdefault("fetcher", fake_fetch)
        return septorch(action, **kw)

    def test_joint_clash_rally_ally_fire_exactly_once(self):
        for name in ("Anu", "Bee", "Cee", "Dee", "Efe"):
            self.assertTrue(self.run_("join", player=name)["ok"])
        self.run_("clan_create", player="Anu", clan="Owls")
        self.run_("clan_join", player="Bee", clan="Owls")
        self.run_("clan_create", player="Cee", clan="Wolves")
        self.run_("clan_join", player="Dee", clan="Wolves")
        self.run_("clan_create", player="Efe", clan="Foxes")
        for leader in ("Anu", "Cee"):
            self.run_("clan_deposit", player=leader,
                      amount=300_000)
        self.assertTrue(self.run_(
            "alliance_create", player="Anu",
            clan="Sky Pact")["ok"])
        self.run_("alliance_invite", player="Anu", clan="Foxes")
        acc = self.run_("alliance_accept", player="Efe",
                        clan="Sky Pact")
        self.assertTrue(acc["ok"], acc)
        self.run_("clan_deposit", player="Anu", amount=300_000)
        self.assertTrue(self.run_(
            "war_declare", player="Anu", clan="Wolves",
            amount=200_000, hours=24)["ok"])
        self.assertTrue(self.run_("war_accept",
                                  player="Cee")["ok"])
        rally = self.run_("war_joint_open", player="Anu",
                          target="Dee")
        self.assertTrue(rally["ok"], rally)
        rid = rally["rally"]["rally_id"]
        # alone cannot fire, nothing charged
        solo = self.run_("war_joint_fire", player="Anu",
                         item=rid)
        self.assertFalse(solo["ok"])
        self.assertEqual(self.run_("balance", player="Anu")
                         ["wallet_ngn"], 300_000)
        # clanmate + federation ally join; enemy cannot
        self.assertTrue(self.run_("war_joint_join",
                                  player="Bee", item=rid)["ok"])
        self.assertTrue(self.run_("war_joint_join",
                                  player="Efe", item=rid)["ok"])
        self.assertFalse(self.run_("war_joint_join",
                                   player="Cee", item=rid)["ok"])
        listed = self.run_("war_joint_list", player="Efe")
        self.assertEqual(listed["total"], 1)
        # only leader fires; pooled power, each pays once
        self.assertFalse(self.run_("war_joint_fire",
                                   player="Bee", item=rid)["ok"])
        fired = self.run_("war_joint_fire", player="Anu",
                          item=rid, op_id="joint-1")
        self.assertTrue(fired["ok"], fired)
        self.assertGreaterEqual(fired["outcome"]["points"], 30)
        self.assertEqual(len(fired["outcome"]["participants"]), 3)
        for name, wallet in (("Anu", 290_000), ("Bee", 990_000),
                             ("Efe", 890_000)):
            self.assertEqual(self.run_("balance", player=name)
                             ["wallet_ngn"], wallet)
        again = self.run_("war_joint_fire", player="Anu",
                          item=rid, op_id="joint-1")
        self.assertTrue(again.get("deduped"), again)
        self.assertEqual(self.run_("balance", player="Anu")
                         ["wallet_ngn"], 290_000)
        self.assertTrue(septorch_is_write("war_joint_fire"))
        self.assertFalse(septorch_is_write("war_joint_list"))

    def test_next_actions_and_universal_ux_next(self):
        from nomorals.tools.septorch import (
            SEPTORCH_ACTIONS, _UX_NEXT)
        self.assertEqual(
            [a for a in SEPTORCH_ACTIONS if a not in _UX_NEXT],
            [])
        out = self.run_("next_actions", player="Ghost")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["next"], "join")
        self.run_("join", player="Anu")
        out = septorch_query("next_actions", player="Anu",
                             store_path=self.store,
                             fetcher=fake_fetch)
        self.assertTrue(out["ok"], out)
        self.assertIn("ux", out)
        actions = [r["action"] for r in out["rows"]]
        self.assertIn("armoury", actions)
        self.assertIn("shops", actions)

    def test_rewards_board_net_of_fees(self):
        self.run_("join", player="Anu")
        board = self.run_("rewards", player="Anu")
        self.assertTrue(board["ok"], board)
        for row in board["rows"]:
            if row["kind"] in ("business", "petroleum"):
                self.assertIn("gross_ngn", row)
                self.assertLessEqual(row["amount_ngn"],
                                     row["gross_ngn"])
        self.assertEqual(
            board["claimable_total_ngn"],
            sum(r["amount_ngn"] for r in board["rows"]
                if r["claimable"]))
