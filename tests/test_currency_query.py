"""Wave-96 currency parity: currency_query table/currencies
paging, status, honest errors. Fake FX organ — no network."""
import unittest

from nomorals.finance.fx_rates import (Conversion, FxUnavailable,
                                       RatesTable)
from nomorals.tools.currency import (currency_query,
                                     format_currency_query)


class FakeFx:
    def convert(self, amount, frm, to):
        if to == "XXX":
            raise FxUnavailable(
                f"no rate for {frm} -> {to}: {to} is not "
                "listed by the rate sources")
        return Conversion(amount=amount, from_code=frm,
                          to_code=to, result=amount * 1500.0,
                          rate=1500.0, source="ExchangeRate-API",
                          rate_date="25 Dec 2026")

    def rate(self, frm, to):
        return self.convert(1.0, frm, to)

    def rates_for(self, base, target=None):
        if base == "ZZZ":
            raise FxUnavailable(
                "exchange rates unavailable for ZZZ right now")
        rates = {f"C{i:02d}X"[:3] + chr(65 + i % 26): float(i + 1)
                 for i in range(30)}
        rates = {f"{chr(65 + i // 26)}{chr(65 + i % 26)}Z":
                 float(i + 1) for i in range(30)}
        return RatesTable(base=base, rates=rates,
                          source="ExchangeRate-API",
                          rate_date="25 Dec 2026"), False

    def list_currencies(self):
        return [f"{chr(65 + i // 26)}{chr(65 + i % 26)}Z"
                for i in range(30)]


class CurrencyQueryTests(unittest.TestCase):
    def test_convert_and_rate_provenance(self):
        out = currency_query("convert", amount=100,
                             from_code="usd", to_code="ngn",
                             source=FakeFx())
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"], 150000.0)
        self.assertEqual(out["source"], "ExchangeRate-API")
        self.assertIn("25 Dec 2026", out["text"])
        out = currency_query("rate", source=FakeFx())
        self.assertEqual(out["rate"], 1500.0)
        self.assertAlmostEqual(out["inverse_rate"], 1 / 1500.0)

    def test_table_paging_never_repeats(self):
        pages = [currency_query("table", base="USD", limit=12,
                                offset=o, source=FakeFx())
                 for o in (0, 12, 24)]
        codes = [r["code"] for p in pages for r in p["rates"]]
        self.assertEqual(len(codes), 30)
        self.assertEqual(len(set(codes)), 30)
        self.assertEqual((pages[0]["count"], pages[0]["total"],
                          pages[0]["has_more"]), (12, 30, True))
        self.assertFalse(pages[2]["has_more"])
        self.assertIn("higher offset",
                      format_currency_query(pages[0]))

    def test_currencies_paging(self):
        out = currency_query("currencies", limit=10, offset=25,
                             source=FakeFx())
        self.assertEqual((out["count"], out["total"],
                          out["has_more"]), (5, 30, False))
        self.assertIn("Currencies:", out["text"])

    def test_status_no_fetch(self):
        class Boom:
            def __getattr__(self, name):
                raise AssertionError("no fetch")
        out = currency_query("status", source=Boom())
        self.assertTrue(out["ok"])
        self.assertIn("NGN", out["common"])
        self.assertIn("open.er-api", out["source"])

    def test_bad_input_before_fetch(self):
        class Boom:
            def __getattr__(self, name):
                raise AssertionError("no fetch")
        for kwargs in ({"action": "bogus"},
                       {"action": "convert", "amount": -1},
                       {"action": "convert", "amount": True},
                       {"action": "convert", "amount": "x"},
                       {"action": "convert", "from_code": "U1"},
                       {"action": "convert", "to_code": "HELLO"},
                       {"action": "table", "limit": True},
                       {"action": "table", "offset": -1}):
            out = currency_query(source=Boom(), **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input",
                             kwargs)

    def test_not_found_vs_upstream(self):
        out = currency_query("convert", to_code="XXX",
                             source=FakeFx())
        self.assertEqual(out["error_kind"], "not_found")
        out = currency_query("table", base="ZZZ",
                             source=FakeFx())
        self.assertEqual(out["error_kind"], "upstream")

    def test_long_crypto_code_accepted(self):
        out = currency_query("convert", amount=2,
                             from_code="USDT", to_code="NGN",
                             source=FakeFx())
        self.assertTrue(out["ok"])
        self.assertEqual(out["from"], "USDT")
