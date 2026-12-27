"""Close-without-item intent binding (live=False).

First position resolved at first prefetch is the one
closed across snapshot/execution/stale-retry races;
a concurrent close of it refuses by name instead of
substituting the next position.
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
        self.calls = []

    def fetcher(self, url):
        self.calls.append(url)
        if "binance" in url:
            return json.dumps({
                "lastPrice": "100000",
                "closeTime": int(time.time() * 1000)})
        raise AssertionError(url)

    def state(self):
        return json.loads(self.real.read_text())

    def positions(self):
        return self.state()["players"]["ada"]["positions"]

    def wallet(self):
        return self.state()["players"]["ada"]["wallet_kobo"]

    def open_two(self):
        ids = []
        for amt in (10000, 20000):
            r = septorch("long", player="ada", symbol="BTC",
                         amount=amt, leverage=2,
                         store_path=self.store,
                         fetcher=lambda u: self.fetcher(u))
            self.assertTrue(r.get("ok"), r)
            ids.append(r["position"]["id"]
                       if isinstance(r.get("position"), dict)
                       else self.positions()[-1]["id"])
        self.assertEqual([p["id"] for p in self.positions()],
                         ids)
        return ids

    def drop_position(self, pid):
        st = self.state()
        st["players"]["ada"]["positions"] = [
            p for p in st["players"]["ada"]["positions"]
            if p["id"] != pid]
        self.real.write_text(json.dumps(st))

    def test_close_no_item_binds_first(self):
        a, b = self.open_two()
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["position"], a)
        self.assertEqual(r["intent_source"], "bound_first")
        self.assertEqual([p["id"] for p in self.positions()],
                         [b])

    def test_snapshot_execution_race_no_substitute(self):
        # Intended first closed between prefetch snapshot
        # and flock execution: refuse, next untouched.
        a, b = self.open_two()
        before = self.wallet()
        orig = sx._prefetch_trade_quotes

        def patched(*args, **kw):
            cache = orig(*args, **kw)
            self.drop_position(a)
            return cache
        sx._prefetch_trade_quotes = patched
        self.addCleanup(setattr, sx,
                        "_prefetch_trade_quotes", orig)
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertIn("no other position was closed",
                      r.get("error", ""))
        self.assertEqual([p["id"] for p in self.positions()],
                         [b])
        self.assertEqual(self.wallet(), before)

    def test_stale_retry_race_no_substitute(self):
        # Attempt 1 stale-aborts at commit; intended
        # position closed before attempt 2: retry must
        # refuse, not close the next position.
        a, b = self.open_two()
        before = self.wallet()
        orig_receipt = sx._receipt
        left = [1]

        def patched_receipt(*args, **kw):
            if left[0]:
                left[0] -= 1
                reg = sx._COMMIT_QUOTES.get() or []
                sx._COMMIT_QUOTES.set(
                    [(e[0], e[1], e[2], e[3] - 21)
                     for e in reg])
                self.drop_position(a)
            return orig_receipt(*args, **kw)
        sx._receipt = patched_receipt
        self.addCleanup(setattr, sx, "_receipt", orig_receipt)
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual([p["id"] for p in self.positions()],
                         [b])
        self.assertEqual(self.wallet(), before)

    def test_stale_retry_same_position_exactly_once(self):
        a, b = self.open_two()
        orig_receipt = sx._receipt
        left = [1]

        def patched_receipt(*args, **kw):
            if left[0]:
                left[0] -= 1
                reg = sx._COMMIT_QUOTES.get() or []
                sx._COMMIT_QUOTES.set(
                    [(e[0], e[1], e[2], e[3] - 21)
                     for e in reg])
            return orig_receipt(*args, **kw)
        sx._receipt = patched_receipt
        self.addCleanup(setattr, sx, "_receipt", orig_receipt)
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["position"], a)
        self.assertEqual([p["id"] for p in self.positions()],
                         [b])

    def test_named_close_unchanged(self):
        a, b = self.open_two()
        r = septorch("close", player="ada", item=b,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["position"], b)
        self.assertEqual(r["intent_source"], "named")
        self.assertEqual([p["id"] for p in self.positions()],
                         [a])

    def test_named_missing_no_substitute(self):
        a, b = self.open_two()
        r = septorch("close", player="ada", item="nope",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual(len(self.positions()), 2)

    def test_intent_not_leaked_to_next_call(self):
        a, b = self.open_two()
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertIsNone(sx._CLOSE_INTENT.get())
        # Next call binds the now-first position fresh.
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["position"], b)
        self.assertEqual(self.positions(), [])


    def test_malformed_and_duplicate_named(self):
        a, b = self.open_two()
        st = self.state()
        st["players"]["ada"]["positions"][1] = {"id": a,
                                                "symbol": "BTC"}
        self.real.write_text(json.dumps(st))
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        st = self.state()
        st["players"]["ada"]["positions"][0] = "junk"
        self.real.write_text(json.dumps(st))
        r = septorch("close", player="ada", item=b,
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_symbol_and_item_pinning(self):
        a, b = self.open_two()
        r = septorch("close", player="ada", symbol="ETH",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        for bad in (" ", 123):
            r = septorch("close", player="ada", item=bad,
                         store_path=self.store,
                         fetcher=lambda u: self.fetcher(u))
            self.assertEqual(r.get("error_kind"),
                             "bad_input", r)
        self.assertEqual(len(self.positions()), 2)

    def test_unnamed_close_button_refused(self):
        payload = json.dumps({"action": "close",
                              "params": {},
                              "actor": "ada"})
        r = sx._ux_tap("ada", "ada", payload, "dm", "",
                       self.store, None)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        self.assertIn("name its position", r.get("error", ""))

    def test_empty_after_bound_intent_not_found(self):
        a, b = self.open_two()
        orig = sx._prefetch_trade_quotes

        def patched(*args, **kw):
            cache = orig(*args, **kw)
            st = self.state()
            st["players"]["ada"]["positions"] = []
            self.real.write_text(json.dumps(st))
            return cache
        sx._prefetch_trade_quotes = patched
        self.addCleanup(setattr, sx,
                        "_prefetch_trade_quotes", orig)
        r = septorch("close", player="ada",
                     store_path=self.store,
                     fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "not_found", r)

    def test_direct_dispatch_race_no_substitute(self):
        a, b = self.open_two()
        orig = sx._prefetch_trade_quotes

        def patched(*args, **kw):
            cache = orig(*args, **kw)
            self.drop_position(a)
            return cache
        sx._prefetch_trade_quotes = patched
        self.addCleanup(setattr, sx,
                        "_prefetch_trade_quotes", orig)
        r = sx._septorch_dispatch(
            "close", player="ada", store_path=self.store,
            fetcher=lambda u: self.fetcher(u))
        self.assertEqual(r.get("error_kind"), "not_found", r)
        self.assertEqual([p["id"] for p in self.positions()],
                         [b])
        self.assertIsNone(sx._CLOSE_INTENT.get())


if __name__ == "__main__":
    unittest.main()
