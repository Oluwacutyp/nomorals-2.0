"""Quote as_of bound + direct-dispatch cache (live=False)."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools import septorch as sx
from nomorals.tools.septorch import septorch


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        septorch("join", player="ada", store_path=self.store)
        self.calls = []

    def fetcher(self, url, close_age_s=0, fx_age_days=0):
        self.calls.append(url)
        if "binance" in url:
            return json.dumps({
                "lastPrice": "100000",
                "closeTime": int((time.time() - close_age_s)
                                 * 1000)})
        if "frankfurter" in url:
            day = time.strftime(
                "%Y-%m-%d",
                time.gmtime(time.time() - fx_age_days * 86400))
            return json.dumps([{"rate": 1500, "date": day}])
        raise AssertionError(url)

    def wallet(self):
        st = json.loads(self.real.read_text())
        return st["players"]["ada"]["wallet_kobo"]

    def test_ancient_crypto_as_of_refused_uncharged_no_retry(self):
        before = self.wallet()
        r = septorch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u, close_age_s=86400))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertTrue(r.get("retryable"))
        self.assertNotIn("_prefetch_stale", r)
        self.assertFalse(r.get("live", False))
        self.assertGreater(r["as_of_age_s"], 80000)
        # one prefetch pair only: no door retry loop
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.wallet(), before)

    def test_fresh_quote_carries_as_of_age(self):
        q = sx.quote("BTC", fetcher=lambda u: self.fetcher(u))
        self.assertTrue(q.get("ok"), q)
        self.assertLessEqual(q["as_of_age_s"], 5)
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertIn("as_of_age_s", r)
        self.assertLessEqual(r["as_of_age_s"],
                             sx.MAX_AS_OF_AGE_S["crypto"])

    def test_future_crypto_as_of_refused(self):
        q = sx.quote(
            "BTC",
            fetcher=lambda u: self.fetcher(u, close_age_s=-3600))
        self.assertEqual(q.get("error_kind"), "stale_quote", q)
        self.assertLess(q["as_of_age_s"], -3000)

    def test_unparseable_as_of_refused(self):
        def bad(url):
            return json.dumps({"lastPrice": "100",
                               "closeTime": "soon"})
        # int("soon") raises in rung parse -> rung_down
        q = sx.quote("BTC", fetcher=bad)
        self.assertFalse(q.get("ok"), q)
        age, err = sx._as_of_verdict("crypto", "BTC", "")
        self.assertIsNone(age)
        self.assertEqual(err["error_kind"], "stale_quote")
        age, err = sx._as_of_verdict("crypto", "BTC", "yesterday")
        self.assertIsNotNone(err)

    def test_forex_weekend_age_trades_ancient_refuses(self):
        # Friday ECB date on Monday: ~3d old, inside bound.
        r = septorch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u, fx_age_days=3))
        self.assertTrue(r.get("ok"), r)
        before = self.wallet()
        r = septorch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u, fx_age_days=30))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertEqual(self.wallet(), before)

    def test_stock_and_ngx_bounds(self):
        now = time.time()
        age, err = sx._as_of_verdict(
            "stock", "AAPL", _iso(now - 3 * 86400))
        self.assertIsNone(err)  # weekend last trade
        age, err = sx._as_of_verdict(
            "stock", "AAPL", _iso(now - 30 * 86400))
        self.assertIsNotNone(err)  # halted
        day = time.strftime("%Y-%m-%d",
                            time.gmtime(now - 4 * 86400))
        age, err = sx._as_of_verdict("ngx", "DANGCEM", day)
        self.assertIsNone(err)
        day = time.strftime("%Y-%m-%d",
                            time.gmtime(now - 60 * 86400))
        age, err = sx._as_of_verdict("ngx", "DANGCEM", day)
        self.assertIsNotNone(err)

    def test_bulk_ancient_row_named_not_ok(self):
        def bulk_fetcher(url):
            self.calls.append(url)
            if "symbols=" in url:
                return json.dumps([{
                    "symbol": "BTCUSDT", "lastPrice": "100",
                    "closeTime": int((time.time() - 86400)
                                     * 1000)}])
            return self.fetcher(url, close_age_s=86400)
        out = sx.bulk_quotes(["BTC"], fetcher=bulk_fetcher)
        self.assertTrue(out.get("ok"), out)
        row = out["quotes"][0]
        self.assertFalse(row.get("ok"), row)
        self.assertEqual(row["error_kind"], "stale_quote")
        self.assertEqual(out["silent_drops"], 0)
        self.assertEqual(out["down_count"], 1)

    def test_direct_dispatch_leaves_no_cache(self):
        self.assertIsNone(sx._PREFETCHED_QUOTES.get())
        r = sx._septorch_dispatch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertIsNone(sx._PREFETCHED_QUOTES.get())
        # Later direct quote fetches fresh, not cache miss.
        self.calls.clear()
        q = sx.quote("BTC", fetcher=lambda u: self.fetcher(u))
        self.assertTrue(q.get("ok"), q)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("prefetched_outside_flock", q)

    def test_direct_dispatch_restores_prior_cache(self):
        sentinel = {("BTC", False): (0.0, {"ok": False})}
        tok = sx._PREFETCHED_QUOTES.set(sentinel)
        try:
            r = sx._septorch_dispatch(
                "buy", player="ada", symbol="BTC", qty=0.001,
                store_path=self.store,
                fetcher=lambda u: self.fetcher(u))
            self.assertTrue(r.get("ok"), r)
            self.assertIs(sx._PREFETCHED_QUOTES.get(), sentinel)
        finally:
            sx._PREFETCHED_QUOTES.reset(tok)

    def test_direct_dispatch_refusal_also_cleans_cache(self):
        r = sx._septorch_dispatch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u, close_age_s=86400))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertIsNone(sx._PREFETCHED_QUOTES.get())

    def test_planted_ancient_cache_refused_at_serve(self):
        entry = {"ok": True, "symbol": "BTC", "kind": "crypto",
                 "price": 1.0, "unit": "USDT",
                 "provider": "planted",
                 "as_of": _iso(time.time() - 86400),
                 "live": True, "real_money": False}
        tok = sx._PREFETCHED_QUOTES.set(
            {("BTC", False): (time.monotonic(), entry)})
        try:
            q = sx.quote("BTC", fetcher=lambda u: self.fetcher(u))
        finally:
            sx._PREFETCHED_QUOTES.reset(tok)
        self.assertEqual(q.get("error_kind"), "stale_quote", q)
        self.assertNotIn("_prefetch_stale", q)

    def test_close_ancient_as_of_position_kept(self):
        r = septorch("long", player="ada", symbol="BTC",
                     amount=10000, leverage=2,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertIn("as_of_age_s", r)
        self.assertNotIn("as_of_age_s", r["position"])
        r = septorch(
            "close", player="ada", store_path=self.store,
            fetcher=lambda u: self.fetcher(u, close_age_s=86400))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        st = json.loads(self.real.read_text())
        self.assertEqual(
            len(st["players"]["ada"]["positions"]), 1)


if __name__ == "__main__":
    unittest.main()
