"""Fetch-outside-flock + freshness revalidation (live=False)."""
import fcntl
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
        self.calls = []
        self.flock_free = []

    def fetcher(self, url):
        self.calls.append(url)
        # Probe: can an external fd take LOCK_SH right now?
        # Yes = no writer holds the main flock (SH probes
        # coexist with each other under parallel fetch).
        fh = open(str(self.real) + ".lock", "r+")
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.flock_free.append(True)
            fcntl.flock(fh, fcntl.LOCK_UN)
        except OSError:
            self.flock_free.append(False)
        finally:
            fh.close()
        if "binance" in url:
            return json.dumps({"lastPrice": "100000",
                               "closeTime": int(time.time() * 1000)})
        if "frankfurter" in url:
            return json.dumps([{"rate": 1500,
                                "date": time.strftime("%Y-%m-%d", time.gmtime())}])
        raise AssertionError(url)

    def wallet(self):
        st = json.loads(self.real.read_text())
        return st["players"]["ada"]["wallet_kobo"]

    def test_buy_fetches_outside_flock(self):
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=self.fetcher)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(self.calls), 2)  # BTC + USDNGN
        self.assertEqual(self.flock_free, [True, True])
        self.assertTrue(r.get("prefetched_outside_flock"))
        self.assertLessEqual(r.get("quote_age_s"),
                             sx.MAX_PREFETCH_AGE_S)

    def test_long_skips_fx_fetch(self):
        r = septorch("long", player="ada", symbol="BTC",
                     amount=10000, leverage=2,
                     store_path=self.store,
                     fetcher=self.fetcher)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.flock_free, [True])
        self.assertTrue(r["prefetched_outside_flock"])
        self.assertNotIn("quote_age_s", r["position"])

    def test_sell_fetches_outside_flock(self):
        septorch("buy", player="ada", symbol="BTC",
                 qty=0.001, store_path=self.store,
                 fetcher=self.fetcher)
        self.calls.clear(); self.flock_free.clear()
        r = septorch("sell", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=self.fetcher)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(self.flock_free, [True, True])

    def test_close_prefetches_outside_flock(self):
        septorch("long", player="ada", symbol="BTC",
                 amount=10000, leverage=2,
                 store_path=self.store,
                 fetcher=self.fetcher)
        self.calls.clear(); self.flock_free.clear()
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=self.fetcher)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.flock_free, [True])
        self.assertIn("quote_age_s", r)

    def test_stale_prefetch_retries_fresh_charged_once(self):
        old = sx.MAX_PREFETCH_AGE_S
        sx.MAX_PREFETCH_AGE_S = 0.05
        state = {"n": 0}

        def slow_first(url):
            state["n"] += 1
            if state["n"] <= 2:
                time.sleep(0.2)
            return self.fetcher(url)

        try:
            before = self.wallet()
            r = septorch("buy", player="ada", symbol="BTC",
                         qty=0.001, store_path=self.store,
                         fetcher=slow_first)
        finally:
            sx.MAX_PREFETCH_AGE_S = old
        self.assertTrue(r.get("ok"), r)
        # first attempt stale (2 fetches), retry fresh (2)
        self.assertEqual(state["n"], 4)
        cost = int(round(0.001 * 100000 * 1500 * 100))
        self.assertEqual(before - self.wallet(), cost)

    def test_stale_exhausted_named_uncharged(self):
        old = sx.MAX_PREFETCH_AGE_S
        sx.MAX_PREFETCH_AGE_S = 0.05

        def always_slow(url):
            time.sleep(0.2)
            return self.fetcher(url)

        try:
            before = self.wallet()
            r = septorch("buy", player="ada", symbol="BTC",
                         qty=0.001, store_path=self.store,
                         fetcher=always_slow)
        finally:
            sx.MAX_PREFETCH_AGE_S = old
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertTrue(r.get("retryable"))
        self.assertFalse(r.get("live", False))
        self.assertEqual(self.wallet(), before)
        # bounded attempts; symbol+fx prefetched each time
        # (age judged inside the flock)
        self.assertEqual(len(self.calls),
                         2 * sx._PREFETCH_ATTEMPTS)

    def test_position_swapped_while_fetching_retries(self):
        septorch("long", player="ada", symbol="BTC",
                 amount=10000, leverage=2,
                 store_path=self.store,
                 fetcher=self.fetcher)
        self.calls.clear()
        swapped = {"done": False}

        def swapping(url):
            if not swapped["done"]:
                swapped["done"] = True
                st = json.loads(self.real.read_text())
                pos = st["players"]["ada"]["positions"][0]
                pos["id"] = "swapped00001"
                pos["symbol"] = "ETH"
                pos["entry"] = 3000.0
                self.real.write_text(json.dumps(st))
            if "binance" in url and "ETH" in url:
                self.calls.append(url)
                return json.dumps(
                    {"lastPrice": "3000",
                     "closeTime": int(time.time() * 1000)})
            return self.fetcher(url)

        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=swapping)
        # Intent bound to the BTC position id at first
        # snapshot; it was swapped away while fetching,
        # so close refuses by name and never substitutes
        # the swapped-in ETH position (close-intent).
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("no other position was closed",
                      r.get("error", ""))
        st = json.loads(self.real.read_text())
        self.assertEqual(
            [p["id"] for p in
             st["players"]["ada"]["positions"]],
            ["swapped00001"])

    def test_deduped_op_wins_over_rung_down_prefetch(self):
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, op_id="op-1",
                     store_path=self.store,
                     fetcher=self.fetcher)
        self.assertTrue(r.get("ok"), r)

        def down(url):
            self.calls.append(url)
            raise OSError("down")

        self.calls.clear()
        r2 = septorch("buy", player="ada", symbol="BTC",
                      qty=0.001, op_id="op-1",
                      store_path=self.store, fetcher=down)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(self.calls, [])

    def test_not_joined_wins_over_rung_down(self):
        def down(url):
            self.calls.append(url)
            raise OSError("down")

        r = septorch("buy", player="ghost", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=down)
        self.assertEqual(r.get("error_kind"), "not_joined", r)
        self.assertEqual(self.calls, [])

    def test_rung_down_named_uncharged_no_retry(self):
        def down(url):
            self.calls.append(url)
            raise OSError("down")

        before = self.wallet()
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=down)
        self.assertEqual(r.get("error_kind"), "rung_down", r)
        self.assertEqual(len(self.calls), 2)  # symbol+fx
        self.assertEqual(self.wallet(), before)

    def test_balance_revalidated_inside_flock(self):
        # Wallet drained while the price is fetched: the
        # in-flock spend check must refuse, never overdraw
        # on prefetched-price arithmetic.
        drained = {"done": False}

        def draining(url):
            if not drained["done"]:
                drained["done"] = True
                st = json.loads(self.real.read_text())
                st["players"]["ada"]["wallet_kobo"] = 100
                self.real.write_text(json.dumps(st))
            return self.fetcher(url)

        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=draining)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(self.wallet(), 100)

    def test_direct_quote_unaffected_and_cache_cleared(self):
        septorch("buy", player="ada", symbol="BTC",
                 qty=0.001, store_path=self.store,
                 fetcher=self.fetcher)
        self.calls.clear()
        q = sx.quote("BTC", fetcher=self.fetcher)
        self.assertTrue(q.get("ok"), q)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("prefetched_outside_flock", q)
        self.assertIsNone(sx._PREFETCHED_QUOTES.get())

    def test_bad_qty_and_leverage_fetch_nothing(self):
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=-5, store_path=self.store,
                     fetcher=self.fetcher)
        self.assertEqual(r.get("error_kind"), "refused", r)
        r = septorch("long", player="ada", symbol="BTC",
                     amount=1000, leverage=99,
                     store_path=self.store,
                     fetcher=self.fetcher)
        self.assertEqual(r.get("error_kind"), "refused", r)
        self.assertEqual(self.calls, [])

    def test_aged_rung_down_stays_rung_down(self):
        old = sx.MAX_PREFETCH_AGE_S
        sx.MAX_PREFETCH_AGE_S = 0.05

        def slow_down(url):
            self.calls.append(url)
            time.sleep(0.2)
            raise OSError("down")

        try:
            r = septorch("buy", player="ada", symbol="BTC",
                         qty=0.001, store_path=self.store,
                         fetcher=slow_down)
        finally:
            sx.MAX_PREFETCH_AGE_S = old
        self.assertEqual(r.get("error_kind"), "rung_down", r)
        # symbol+fx parallel once, no stale refetch loop
        self.assertEqual(len(self.calls), 2)

    def test_malformed_positions_close_named_not_crash(self):
        st = json.loads(self.real.read_text())
        st["players"]["ada"]["positions"] = {"x": 1}
        self.real.write_text(json.dumps(st))
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=self.fetcher)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(self.calls, [])

    def test_parallel_fetch_slow_pair_within_age(self):
        # Sequential 0.3+0.3 would age past a 0.45 bound;
        # parallel pair ages ~0.3 and trades.
        old = sx.MAX_PREFETCH_AGE_S
        sx.MAX_PREFETCH_AGE_S = 0.45

        def slow(url):
            time.sleep(0.3)
            return self.fetcher(url)

        try:
            r = septorch("buy", player="ada", symbol="BTC",
                         qty=0.001, store_path=self.store,
                         fetcher=slow)
        finally:
            sx.MAX_PREFETCH_AGE_S = old
        self.assertTrue(r.get("ok"), r)


if __name__ == "__main__":
    unittest.main()
