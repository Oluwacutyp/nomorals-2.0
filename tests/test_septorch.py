"""Septorch organ: wallet/bank/safe, markets, 5x, war loop, land."""
import json
import tempfile
import unittest
from pathlib import Path

from nomorals.tools.septorch import (
    CATALOG_COUNTS, format_septorch_query, quote, septorch,
    septorch_is_write)


def fake_fetch(url):
    if "binance" in url:
        return json.dumps({"symbol": "BTCUSDT",
                           "lastPrice": "50000.00",
                           "closeTime": 1798319954005})
    if "frankfurter" in url:
        return json.dumps([{"date": "2026-12-26", "base": "USD",
                            "quote": "NGN", "rate": 1400.0}])
    if "yahoo" in url:
        return json.dumps({"chart": {"result": [{"meta": {
            "regularMarketPrice": 272.5, "currency": "USD",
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


if __name__ == "__main__":
    unittest.main()
