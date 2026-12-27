"""Quote age revalidated at commit (live=False)."""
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

    def fetcher(self, url):
        self.calls.append(url)
        if "binance" in url:
            return json.dumps({
                "lastPrice": "100000",
                "closeTime": int(time.time() * 1000)})
        if "frankfurter" in url:
            day = time.strftime("%Y-%m-%d", time.gmtime())
            return json.dumps([{"rate": 1500, "date": day}])
        raise AssertionError(url)

    def state(self):
        return json.loads(self.real.read_text())

    def wallet(self):
        return self.state()["players"]["ada"]["wallet_kobo"]

    def shift_registry(self, fn, times=1):
        """Patch _receipt to age registered quotes mid-hold,
        simulating delay between serve and commit."""
        orig = sx._receipt
        left = [times]

        def patched(*a, **kw):
            if left[0] > 0:
                left[0] -= 1
                reg = sx._COMMIT_QUOTES.get() or []
                sx._COMMIT_QUOTES.set([fn(e) for e in reg])
            return orig(*a, **kw)
        sx._receipt = patched
        self.addCleanup(setattr, sx, "_receipt", orig)

    def test_verdict_fetch_age_crossing_retries(self):
        tok = sx._COMMIT_QUOTES.set(
            [("BTC", "crypto", _iso(time.time()),
              time.monotonic() - 21)])
        try:
            err, ages = sx._commit_quote_verdict()
        finally:
            sx._COMMIT_QUOTES.reset(tok)
        self.assertEqual(err["error_kind"], "stale_quote")
        self.assertTrue(err["_prefetch_stale"])
        self.assertFalse(err["live"])
        self.assertGreater(err["quote_age_s"], 20)

    def test_verdict_as_of_crossing_no_retry(self):
        tok = sx._COMMIT_QUOTES.set(
            [("BTC", "crypto", _iso(time.time() - 601),
              time.monotonic())])
        try:
            err, ages = sx._commit_quote_verdict()
        finally:
            sx._COMMIT_QUOTES.reset(tok)
        self.assertEqual(err["error_kind"], "stale_quote")
        self.assertNotIn("_prefetch_stale", err)
        self.assertIn("at commit", err["error"])

    def test_verdict_fresh_ages(self):
        tok = sx._COMMIT_QUOTES.set(
            [("BTC", "crypto", _iso(time.time() - 30),
              time.monotonic() - 2)])
        try:
            err, ages = sx._commit_quote_verdict()
        finally:
            sx._COMMIT_QUOTES.reset(tok)
        self.assertIsNone(err)
        self.assertGreaterEqual(ages[0][0], 2)
        self.assertGreaterEqual(ages[0][1], 29)

    def test_verdict_as_of_beats_fetch_retry(self):
        tok = sx._COMMIT_QUOTES.set([
            ("BTC", "crypto", _iso(time.time()),
             time.monotonic() - 21),
            ("USDNGN", "forex",
             time.strftime("%Y-%m-%d", time.gmtime(
                 time.time() - 30 * 86400)),
             time.monotonic())])
        try:
            err, ages = sx._commit_quote_verdict()
        finally:
            sx._COMMIT_QUOTES.reset(tok)
        self.assertEqual(err["error_kind"], "stale_quote")
        self.assertNotIn("_prefetch_stale", err)

    def test_buy_crossing_at_save_retries_exactly_once(self):
        before = self.wallet()
        # Age primary+FX past bound during receipt/save:
        # _save guard aborts pre-replace, door retries
        # fresh, exactly one charge lands.
        self.shift_registry(
            lambda e: (e[0], e[1], e[2], e[3] - 21), times=1)
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     op_id="op-commit-1",
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertNotIn("_prefetch_stale", r)
        # two prefetch pairs: aborted attempt + retry
        self.assertEqual(len(self.calls), 4)
        st = self.state()
        buys = [e for e in st["ledger"]
                if e["action"] == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertLess(self.wallet(), before)
        held = st["players"]["ada"]["holdings"]
        self.assertEqual(
            list(held.values())[0]["units"], 0.001)

    def test_buy_as_of_crossing_at_commit_no_retry(self):
        before = self.wallet()
        self.shift_registry(
            lambda e: (e[0], e[1],
                       _iso(time.time() - 86400)
                       if e[1] == "crypto" else e[2], e[3]),
            times=99)
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertNotIn("_prefetch_stale", r)
        self.assertEqual(len(self.calls), 2)  # no retry burn
        self.assertEqual(self.wallet(), before)
        self.assertEqual(
            [e for e in self.state()["ledger"]
             if e["action"] == "buy"], [])

    def test_fx_crossing_at_commit_retries(self):
        # Only FX (second registered) crosses.
        orig = sx._receipt
        left = [1]

        def patched(*a, **kw):
            if left[0]:
                left[0] -= 1
                reg = list(sx._COMMIT_QUOTES.get() or [])
                self.assertEqual(len(reg), 2, reg)
                reg[1] = (reg[1][0], reg[1][1], reg[1][2],
                          reg[1][3] - 21)
                sx._COMMIT_QUOTES.set(reg)
            return orig(*a, **kw)
        sx._receipt = patched
        self.addCleanup(setattr, sx, "_receipt", orig)
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(self.calls), 4)

    def test_close_crossing_every_attempt_position_kept(self):
        r = septorch("long", player="ada", symbol="BTC",
                     amount=10000, leverage=2,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        before = self.wallet()
        self.shift_registry(
            lambda e: (e[0], e[1], e[2], e[3] - 21), times=99)
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "stale_quote", r)
        self.assertNotIn("_prefetch_stale", r)  # door pops it
        st = self.state()
        self.assertEqual(
            len(st["players"]["ada"]["positions"]), 1)
        self.assertEqual(self.wallet(), before)

    def test_receipt_ages_are_finish_ages_with_fx(self):
        # Shift before finish (first _ngn in detail
        # construction): receipt ages must be the
        # finish/commit ages, not serve ages.
        orig = sx._ngn
        left = [1]

        def patched(*a, **kw):
            if left[0]:
                left[0] -= 1
                reg = sx._COMMIT_QUOTES.get() or []
                sx._COMMIT_QUOTES.set(
                    [(e[0], e[1], e[2], e[3] - 5)
                     for e in reg])
            return orig(*a, **kw)
        sx._ngn = patched
        self.addCleanup(setattr, sx, "_ngn", orig)
        r = septorch("buy", player="ada", symbol="BTC",
                     qty=0.001, store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertGreaterEqual(r["quote_age_s"], 5)
        detail = [e for e in self.state()["ledger"]
                  if e["action"] == "buy"][0]["detail"]
        self.assertGreaterEqual(detail["quote_age_s"], 5)
        self.assertIn("fx_quote_age_s", detail)
        self.assertGreaterEqual(detail["fx_quote_age_s"], 5)
        self.assertIn("fx_as_of_age_s", detail)

    def test_registry_cleared_and_prior_restored(self):
        self.assertIsNone(sx._COMMIT_QUOTES.get())
        r = sx._septorch_dispatch(
            "buy", player="ada", symbol="BTC", qty=0.001,
            store_path=self.store,
            fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertIsNone(sx._COMMIT_QUOTES.get())
        sentinel = [("BTC", "crypto", _iso(time.time()),
                     time.monotonic())]
        tok = sx._COMMIT_QUOTES.set(sentinel)
        try:
            r = sx._septorch_dispatch(
                "buy", player="ada", symbol="BTC", qty=0.001,
                store_path=self.store,
                fetcher=lambda u: self.fetcher(u))
            self.assertTrue(r.get("ok"), r)
            self.assertIs(sx._COMMIT_QUOTES.get(), sentinel)
        finally:
            sx._COMMIT_QUOTES.reset(tok)

    def test_long_crossing_at_commit_retries(self):
        self.shift_registry(
            lambda e: (e[0], e[1], e[2], e[3] - 21), times=1)
        r = septorch("long", player="ada", symbol="BTC",
                     amount=10000, leverage=2,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        st = self.state()
        self.assertEqual(
            len(st["players"]["ada"]["positions"]), 1)
        self.assertEqual(
            len([e for e in st["ledger"]
                 if e["action"] == "long"]), 1)


if __name__ == "__main__":
    unittest.main()
