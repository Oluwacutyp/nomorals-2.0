"""Sell/bulk first-item intent binding (live=False).

land_sell sold the first plot in a country with no way
to name a plot; sell/bulk doors silently ignored a
conflicting item/symbol name. Named item wins exactly
or refuses; unnamed land_sell names intent_source.
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools import septorch as sx
from nomorals.tools.septorch import septorch


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        septorch("join", player="ada", store_path=self.store)

    def fetcher(self, url):
        if "frankfurter" in url:
            return json.dumps([{
                "rate": 1500.0,
                "date": time.strftime(
                    "%Y-%m-%d", time.gmtime())}])
        if "binance" in url:
            return json.dumps({
                "lastPrice": "100000",
                "closeTime": int(time.time() * 1000)})
        raise AssertionError(url)

    def state(self):
        return json.loads(self.real.read_text())

    def land(self):
        return self.state()["players"]["ada"]["land"]

    def wallet(self):
        return self.state()["players"]["ada"]["wallet_kobo"]

    def buy_two_plots(self):
        ids = []
        for _ in range(2):
            r = septorch("land_buy", player="ada",
                         country="ghana",
                         store_path=self.store)
            self.assertTrue(r.get("ok"), r)
            ids.append(self.land()[-1]["plot"])
        self.assertEqual([x["plot"] for x in self.land()],
                         ids)
        return ids

    def test_land_sell_named_second_plot(self):
        a, b = self.buy_two_plots()
        r = septorch("land_sell", player="ada", item=b,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["plot"], b)
        self.assertEqual(r["intent_source"], "named")
        self.assertEqual([x["plot"] for x in self.land()],
                         [a])

    def test_land_sell_unnamed_first_named_as_first(self):
        a, b = self.buy_two_plots()
        r = septorch("land_sell", player="ada",
                     country="ghana",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["plot"], a)
        self.assertEqual(r["intent_source"], "first")
        self.assertEqual([x["plot"] for x in self.land()],
                         [b])

    def test_land_sell_legacy_item_country(self):
        a, b = self.buy_two_plots()
        r = septorch("land_sell", player="ada", item="ghana",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["plot"], a)
        self.assertEqual(r["intent_source"],
                         "legacy_country_first")
        # country/item country conflict refuses
        r = septorch("land_sell", player="ada",
                     country="ghana", item="kenya",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(len(self.land()), 1)

    def test_land_sell_named_missing_no_substitute(self):
        a, b = self.buy_two_plots()
        before = self.wallet()
        r = septorch("land_sell", player="ada",
                     item="ghana-999",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("no other plot was sold",
                      r.get("error", ""))
        self.assertEqual(len(self.land()), 2)
        self.assertEqual(self.wallet(), before)

    def test_land_sell_named_wrong_country_refused(self):
        a, b = self.buy_two_plots()
        before = self.wallet()
        r = septorch("land_sell", player="ada", item=b,
                     country="kenya",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(len(self.land()), 2)
        self.assertEqual(self.wallet(), before)

    def test_land_sell_malformed_duplicate_named(self):
        a, b = self.buy_two_plots()
        st = self.state()
        st["players"]["ada"]["land"][1] = dict(
            st["players"]["ada"]["land"][0])
        self.real.write_text(json.dumps(st))
        r = septorch("land_sell", player="ada",
                     country="ghana",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        st = self.state()
        st["players"]["ada"]["land"][0] = "junk"
        self.real.write_text(json.dumps(st))
        r = septorch("land_sell", player="ada", item=b,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_land_sell_owner_record_disagrees(self):
        a, b = self.buy_two_plots()
        st = self.state()
        st["land_owners"][a]["owner"] = "mallory"
        self.real.write_text(json.dumps(st))
        before = self.wallet()
        r = septorch("land_sell", player="ada",
                     country="ghana",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        self.assertEqual(len(self.land()), 2)
        self.assertEqual(self.wallet(), before)

    def test_land_sell_button_must_name_plot(self):
        for params in ({}, {"country": "ghana"},
                       {"item": "ghana"}):
            payload = json.dumps({
                "action": "land_sell", "params": params,
                "actor": "ada"})
            r = sx._ux_tap("ada", "ada", payload, "dm", "",
                           self.store, None)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", r)
            self.assertIn("name its plot",
                          r.get("error", ""))

    def test_sell_item_conflict_refused_matching_ok(self):
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=1, store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        # Wallet may not cover 1 BTC; seed holdings direct.
        st = self.state()
        st["players"]["ada"]["holdings"] = {
            "BTC": {"units": 2.0}}
        self.real.write_text(json.dumps(st))
        r = septorch("sell", player="ada", symbol="BTC",
                     item="ETH", qty=1,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(
            self.state()["players"]["ada"]
            ["holdings"]["BTC"]["units"], 2.0)
        r = septorch("sell", player="ada", symbol="BTC",
                     item="BTC", qty=1,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(
            self.state()["players"]["ada"]
            ["holdings"]["BTC"]["units"], 1.0)

    def test_bulk_quick_buy_symbol_conflict(self):
        before = self.wallet()
        r = septorch("quick_buy", player="ada", item="medkit",
                     symbol="shield", qty=1,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("bunker", player="ada", item="bunker2",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("shop_quote", player="ada",
                     item="medkit", symbol="shield", qty=1,
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_bulk_trainall_item_symbol_conflict(self):
        before = self.wallet()
        r = septorch("trainall", player="ada", item="recruit",
                     symbol="bodyguard",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertEqual(self.wallet(), before)
        r = septorch("trainall", player="ada", item="recruit",
                     kind="hire", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("unit_quote", player="ada",
                     item="recruit", symbol="bodyguard",
                     store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_land_item_country_pinning(self):
        a, b = self.buy_two_plots()
        for bad in (123,):
            r = septorch("land_sell", player="ada", item=bad,
                         store_path=self.store)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", r)
        self.assertEqual(len(self.land()), 2)


if __name__ == "__main__":
    unittest.main()
