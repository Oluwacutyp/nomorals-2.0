"""Currency conversion: /fx, currency_convert, nm fx (2026-12-12 round).

Endpoint responses are mocked at ``nomorals.finance.fx_rates._http_json``
— no live network in these tests. The live probe result is recorded in
``docs/FX_CONVERT.md`` instead.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import time
import types
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.registry_census import (CONTROL_COMMAND_CENSUS,
                                   PUBLIC_COMMAND_CENSUS, TOOL_CENSUS)
from nomorals.finance import fx_rates as fx
from nomorals.finance.commands import control_fx

# Fixture dates are relative to "now" (UTC), not hardcoded: the primary
# tables must read as today's rates (fresh, not approximate) and the
# fawazahmed0 table as yesterday's (a day old, approximate) whenever the
# suite runs. Hardcoded Dec 12 dates rotted the moment UTC crossed
# midnight into Dec 13 and flipped both behaviours.
_NOW_UTC = datetime.now(timezone.utc)
_TODAY = _NOW_UTC.strftime("%d %b %Y")
_TODAY_ISO = _NOW_UTC.strftime("%Y-%m-%d")
_YESTERDAY = (_NOW_UTC - timedelta(days=1)).strftime("%d %b %Y")
_YESTERDAY_ISO = (_NOW_UTC - timedelta(days=1)).strftime("%Y-%m-%d")
_TODAY_0002 = _NOW_UTC.replace(hour=0, minute=2, second=32, microsecond=0)
_TOMORROW_0035 = _TODAY_0002 + timedelta(days=1, minutes=33)
_ER_FMT = "%a, %d %b %Y %H:%M:%S +0000"

ER_API_USD = {
    "result": "success", "base_code": "USD",
    "time_last_update_utc": _TODAY_0002.strftime(_ER_FMT),
    "time_next_update_utc": _TOMORROW_0035.strftime(_ER_FMT),
    "rates": {"NGN": 1384.4373, "EUR": 0.9239, "GBP": 0.8123, "USD": 1.0},
}
V4_USD = {
    "base": "USD", "date": _TODAY_ISO,
    "time_last_updated": int(_TODAY_0002.timestamp()),
    "rates": {"NGN": 1384.44, "EUR": 0.924, "GBP": 0.812, "USD": 1.0},
}
FAWAZ_USD = {
    "date": _YESTERDAY_ISO,
    "usd": {"ngn": 1371.82722823, "eur": 0.92, "btc": 0.0000105,
            "eth": 0.00031, "usd": 1.0},
}
FUN_USD = {"timestamp": int(_TODAY_0002.timestamp()), "base": "USD",
           "rates": {"NGN": 1368.37, "USD": 1.0}}


def _http_error(url: str, code: int = 429) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "Too Many Requests", {}, None)


def _router(primary: str = "ok", v4: str = "ok", fawaz: str = "ok",
            fun: str = "ok"):
    """_http_json fake: per-endpoint 'ok' | 'fail' behaviour."""
    def fake(url: str, timeout: float):
        if "open.er-api.com" in url:
            if primary == "fail":
                raise _http_error(url)
            if primary == "down":
                raise urllib.error.URLError("conn refused")
            return dict(ER_API_USD)
        if "api.exchangerate-api.com" in url:
            if v4 == "fail":
                raise _http_error(url)
            return dict(V4_USD)
        if "jsdelivr" in url or "pages.dev" in url:
            if fawaz == "fail":
                raise _http_error(url)
            return json.loads(json.dumps(FAWAZ_USD))
        if "exchangerate.fun" in url:
            if fun == "fail":
                raise _http_error(url)
            return dict(FUN_USD)
        raise AssertionError(f"unexpected FX url: {url}")
    return fake


class _TempCache(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = pathlib.Path(self._tmp.name) / "fx_cache.json"

    def tearDown(self):
        self._tmp.cleanup()

    def source(self, **kw):
        return fx.FxRates(cache_path=self.cache, **kw)


class TestPrimaryAndFallbacks(_TempCache):
    def test_primary_ok(self):
        with mock.patch.object(fx, "_http_json", _router()):
            conv = self.source().convert(100, "USD", "NGN")
        self.assertAlmostEqual(conv.result, 138443.73, places=2)
        self.assertEqual(conv.source, "ExchangeRate-API")
        self.assertEqual(conv.rate_date, _TODAY)
        self.assertFalse(conv.approximate)
        self.assertFalse(conv.cached)
        self.assertIn("138,443.73", conv.to_dict()["text"])
        self.assertIn(f"ExchangeRate-API, {_TODAY}",
                      conv.to_dict()["text"])

    def test_primary_429_falls_back_to_v4(self):
        with mock.patch.object(fx, "_http_json",
                               _router(primary="fail")):
            conv = self.source().convert(100, "USD", "NGN")
        self.assertAlmostEqual(conv.result, 138444.0, places=2)
        self.assertEqual(conv.source, "ExchangeRate-API (v4)")
        self.assertFalse(conv.cached)

    def test_primary_and_v4_down_falls_to_fawaz(self):
        with mock.patch.object(
                fx, "_http_json",
                _router(primary="down", v4="fail")):
            conv = self.source().convert(100, "USD", "NGN")
        self.assertAlmostEqual(conv.result, 137182.72, places=2)
        self.assertEqual(conv.source, "fawazahmed0 currency-api")
        self.assertTrue(conv.approximate)  # a day old — labelled, not hidden
        self.assertIn("approximate", conv.to_dict()["text"])

    def test_crypto_falls_through_to_fawaz(self):
        # er-api's USD table has no BTC; the chain must keep going.
        with mock.patch.object(fx, "_http_json", _router()):
            conv = self.source().convert(1, "USD", "BTC")
        self.assertAlmostEqual(conv.result, 0.0000105, places=8)
        self.assertEqual(conv.source, "fawazahmed0 currency-api")
        self.assertTrue(conv.approximate)

    def test_all_endpoints_down_uses_stale_cache(self):
        stale = fx.RatesTable(
            base="USD", rates={"NGN": 1384.44, "USD": 1.0},
            source="ExchangeRate-API", rate_date=_YESTERDAY,
            fetched_at=time.time() - 25 * 3600)
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps(
            {"tables": {"USD": stale.to_dict()}}), encoding="utf-8")

        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        with mock.patch.object(fx, "_http_json", _down):
            conv = self.source().convert(100, "USD", "NGN")
        self.assertAlmostEqual(conv.result, 138444.0, places=2)
        self.assertTrue(conv.cached)
        self.assertTrue(conv.approximate)
        self.assertEqual(conv.cached_date, _YESTERDAY)
        self.assertIn("approximate", conv.to_dict()["text"])
        self.assertIn(_YESTERDAY, conv.to_dict()["text"])

    def test_all_down_no_cache_is_honest_failure(self):
        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        with mock.patch.object(fx, "_http_json", _down):
            with self.assertRaises(fx.FxUnavailable):
                self.source().convert(100, "USD", "NGN")

    def test_fresh_cache_is_not_refetched(self):
        calls = {"n": 0}

        def _counting(url: str, timeout: float):
            calls["n"] += 1
            return _router()(url, timeout)

        src = self.source()
        with mock.patch.object(fx, "_http_json", _counting):
            src.convert(100, "USD", "NGN")
            src.convert(50, "USD", "EUR")
        self.assertEqual(calls["n"], 1)  # one base fetch, two conversions

    def test_same_currency_is_identity(self):
        with mock.patch.object(fx, "_http_json", _router()):
            conv = self.source().convert(50, "USD", "USD")
        self.assertEqual(conv.result, 50)
        self.assertEqual(conv.rate, 1.0)

    def test_currency_list_from_live_table(self):
        with mock.patch.object(fx, "_http_json", _router()):
            codes = self.source().list_currencies()
        self.assertEqual(codes, ["EUR", "GBP", "NGN", "USD"])

    def test_currency_list_without_any_table(self):
        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        with mock.patch.object(fx, "_http_json", _down):
            self.assertEqual(self.source().list_currencies(),
                             sorted(fx.COMMON_CURRENCIES))


class TestParsing(unittest.TestCase):
    def test_amount_suffixes(self):
        self.assertEqual(fx.parse_amount("5k"), 5000.0)
        self.assertEqual(fx.parse_amount("3.2m"), 3_200_000.0)
        self.assertEqual(fx.parse_amount("2b"), 2_000_000_000.0)
        self.assertEqual(fx.parse_amount("1,000"), 1000.0)
        self.assertIsNone(fx.parse_amount("abc"))
        self.assertIsNone(fx.parse_amount("0"))

    def test_tail_variants(self):
        self.assertEqual(fx.parse_fx_tail("100 USD to NGN"),
                         {"amount": 100.0, "from": "USD", "to": "NGN"})
        self.assertEqual(fx.parse_fx_tail("100 USD NGN"),
                         {"amount": 100.0, "from": "USD", "to": "NGN"})
        self.assertEqual(fx.parse_fx_tail("5k usd to ngn"),
                         {"amount": 5000.0, "from": "USD", "to": "NGN"})
        self.assertEqual(fx.parse_fx_tail("USD NGN"),
                         {"amount": None, "from": "USD", "to": "NGN"})
        self.assertEqual(fx.parse_fx_tail("usd ngn"),
                         {"amount": None, "from": "USD", "to": "NGN"})
        self.assertEqual(fx.parse_fx_tail("list"), {"list": True})
        self.assertIsNone(fx.parse_fx_tail(""))
        self.assertIsNone(fx.parse_fx_tail("hello world"))
        self.assertIsNone(fx.parse_fx_tail("100 USD"))

    def test_format_money(self):
        self.assertEqual(fx.format_money(138443.73, "NGN"), "₦138,443.73")
        self.assertEqual(fx.format_money(100, "USD"), "$100")
        self.assertEqual(fx.format_money(0.0000105, "BTC"), "₿0.0000105")


class TestChatHandler(_TempCache):
    def _ctx(self):
        return types.SimpleNamespace(
            settings=types.SimpleNamespace(home_path=self._tmp.name))

    def test_convert_reply(self):
        with mock.patch.object(fx, "_http_json", _router()):
            out = control_fx("100 USD to NGN", self._ctx())
        self.assertIn("$100 = ₦138,443.73", out)
        self.assertIn("1 USD = ₦1,384.44", out)
        self.assertIn(f"ExchangeRate-API, {_TODAY}", out)

    def test_rate_only_reply(self):
        with mock.patch.object(fx, "_http_json", _router()):
            out = control_fx("USD NGN", self._ctx())
        self.assertIn("1 USD = ₦1,384.44", out)
        self.assertIn("1 NGN =", out)

    def test_list_reply(self):
        with mock.patch.object(fx, "_http_json", _router()):
            out = control_fx("list", self._ctx())
        self.assertIn("NGN", out)
        self.assertIn("/fx 100 USD to NGN", out)

    def test_usage_on_empty_or_garbage(self):
        out = control_fx("", self._ctx())
        self.assertIn("usage: /fx", out)
        out = control_fx("hello world", self._ctx())
        self.assertIn("usage: /fx", out)

    def test_honest_failure_when_rates_unavailable(self):
        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        with mock.patch.object(fx, "_http_json", _down):
            out = control_fx("100 USD to NGN", self._ctx())
        self.assertIn("couldn't convert USD → NGN", out)
        self.assertIn("rates unavailable", out.lower())

    def test_cached_answer_labelled_approximate(self):
        stale = fx.RatesTable(
            base="USD", rates={"NGN": 1384.44, "USD": 1.0},
            source="ExchangeRate-API", rate_date=_YESTERDAY,
            fetched_at=time.time() - 25 * 3600)
        finance_dir = pathlib.Path(self._tmp.name) / "finance"
        finance_dir.mkdir(parents=True, exist_ok=True)
        (finance_dir / "fx_cache.json").write_text(json.dumps(
            {"tables": {"USD": stale.to_dict()}}), encoding="utf-8")

        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        with mock.patch.object(fx, "_http_json", _down):
            out = control_fx("100 USD to NGN", self._ctx())
        self.assertIn("approximate", out)
        self.assertIn(_YESTERDAY, out)


class TestExplicitFallbackRate(unittest.TestCase):
    def test_get_fx_rate_info_flags_fallback(self):
        from nomorals.integrations import naija_shopping as ns

        ns.clear_fx_cache()
        with mock.patch.object(ns, "_fetch_fx_rate_info",
                               side_effect=RuntimeError("down")):
            info = ns.get_fx_rate_info("USD", "NGN")
        self.assertEqual(info["rate"], 1550.0)
        self.assertTrue(info["approximate"])
        self.assertEqual(info["source"], "fallback")
        ns.clear_fx_cache()

    def test_get_fx_rate_info_live_is_not_approximate(self):
        from nomorals.integrations import naija_shopping as ns

        ns.clear_fx_cache()
        with mock.patch.object(ns, "_fetch_fx_rate_info",
                               return_value=(1384.44, "12 Dec 2026")):
            info = ns.get_fx_rate_info("USD", "NGN")
        self.assertEqual(info["rate"], 1384.44)
        self.assertFalse(info["approximate"])
        self.assertEqual(info["source"], "live")
        self.assertEqual(info["rate_date"], "12 Dec 2026")
        ns.clear_fx_cache()

    def test_get_fx_rate_still_returns_plain_float(self):
        from nomorals.integrations import naija_shopping as ns

        ns.clear_fx_cache()
        with mock.patch.object(ns, "_fetch_fx_rate_info",
                               return_value=(1384.44, "12 Dec 2026")):
            self.assertEqual(ns.get_fx_rate("USD", "NGN"), 1384.44)
        ns.clear_fx_cache()


class TestBrainToolAndRegistry(unittest.TestCase):
    def test_currency_convert_tool_registered_and_converting(self):
        from nomorals.tools.finance import register as register_finance

        seen: dict[str, object] = {}

        class _Reg:
            context = None

            def register(self, name, fn=None, **meta):
                if fn is None:
                    def _deco(f):
                        seen[name] = f
                        return f
                    return _deco
                seen[name] = fn
                return fn

        register_finance(_Reg())
        self.assertIn("currency_convert", seen)
        with tempfile.TemporaryDirectory() as tmp:
            src = fx.FxRates(cache_path=pathlib.Path(tmp) / "fx_cache.json")
            with mock.patch.object(fx, "default_source",
                                   return_value=src), mock.patch.object(
                    fx, "_http_json", _router()):
                out = seen["currency_convert"](100, "USD", "NGN")
        self.assertAlmostEqual(out["result"], 138443.73, places=2)
        self.assertEqual(out["source"], "ExchangeRate-API")
        self.assertIn("text", out)

    def test_currency_convert_tool_honest_on_failure(self):
        from nomorals.tools.finance import register as register_finance

        seen: dict[str, object] = {}

        class _Reg:
            context = None

            def register(self, name, fn=None, **meta):
                if fn is None:
                    def _deco(f):
                        seen[name] = f
                        return f
                    return _deco
                seen[name] = fn
                return fn

        register_finance(_Reg())

        def _down(url: str, timeout: float):
            raise urllib.error.URLError("conn refused")

        # The tool converts through the process-global default source,
        # whose disk cache may hold a fresh table from the previous
        # test — point it at an empty temp cache so "all endpoints
        # down" is really all-down with nothing cached.
        with tempfile.TemporaryDirectory() as tmp:
            empty = fx.FxRates(
                cache_path=pathlib.Path(tmp) / "fx_cache.json")
            with mock.patch.object(fx, "default_source",
                                   return_value=empty), mock.patch.object(
                    fx, "_http_json", _down):
                out = seen["currency_convert"](100, "USD", "NGN")
        self.assertIn("error", out)
        self.assertIn("unavailable", out["error"])

    def test_command_registry_holds_fx(self):
        from nomorals.social.chat.control import (
            CONTROL_COMMANDS, LIST_ONELINERS, PUBLIC_COMMANDS,
            detailed_help, list_catalog)
        from tests.registry_census import (CONTROL_COMMAND_CENSUS,
                                           PUBLIC_COMMAND_CENSUS)

        self.assertIn("fx", CONTROL_COMMANDS)
        self.assertIn("fx", PUBLIC_COMMANDS)
        self.assertIn("fx", LIST_ONELINERS)
        self.assertEqual(len(CONTROL_COMMANDS), CONTROL_COMMAND_CENSUS)
        self.assertEqual(len(PUBLIC_COMMANDS), PUBLIC_COMMAND_CENSUS)
        self.assertIn("/fx", list_catalog())
        page = detailed_help("fx")
        self.assertIn("/fx 100 USD to NGN", page)
        self.assertIn("try:", page)
        self.assertIn("related:", page)

    def test_tool_census_moved_by_one(self):
        # The pin lives in tests/registry_census.py; this just proves
        # the live registry agrees with it (needs numpy/Pillow).
        from nomorals.tools.registry import ToolRegistry

        self.assertEqual(len(ToolRegistry().register_builtins()._tools),
                         TOOL_CENSUS)


class TestCliFx(_TempCache):
    def _patch_cache(self):
        # _cmd_fx builds a default FxRates(): point its disk cache at
        # the temp dir so tests never touch the real ~/.nomorals home.
        return mock.patch.object(
            fx, "default_cache_path", lambda: self.cache)

    def test_nm_fx_convert(self):
        import argparse
        from nomorals.cmdline.commands.fx import _cmd_fx

        args = argparse.Namespace(task=["100", "USD", "to", "NGN"],
                                  json=False)
        with self._patch_cache(), mock.patch.object(
                fx, "_http_json", _router()):
            self.assertEqual(_cmd_fx(args, None), 0)

    def test_nm_fx_list(self):
        import argparse
        from nomorals.cmdline.commands.fx import _cmd_fx

        args = argparse.Namespace(task=["list"], json=False)
        with self._patch_cache(), mock.patch.object(
                fx, "_http_json", _router()):
            self.assertEqual(_cmd_fx(args, None), 0)

    def test_nm_fx_usage_error(self):
        import argparse
        from nomorals.cmdline.commands.fx import _cmd_fx

        args = argparse.Namespace(task=[], json=False)
        self.assertEqual(_cmd_fx(args, None), 1)


if __name__ == "__main__":
    unittest.main()
