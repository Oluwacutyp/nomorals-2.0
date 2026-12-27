"""LOCK_SH snapshots + fetcher deadline (live=False)."""
import fcntl
import json
import sys
import tempfile
import threading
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

    def _ext_lock(self, op):
        fh = open(str(self.real) + ".lock", "r+")
        fcntl.flock(fh, op)
        return fh

    def _release(self, fh):
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()

    # --- LOCK_SH snapshots
    def test_snapshots_coexist_with_shared_holder(self):
        # External LOCK_SH holder: snapshots (SH) proceed,
        # a writer (EX) must wait/refuse bounded.
        fh = self._ext_lock(fcntl.LOCK_SH)
        try:
            t0 = time.monotonic()
            st = sx._locked_snapshot(self.store)
            self.assertIn("ada", st["players"])
            self.assertLess(time.monotonic() - t0, 2.0)
            r = septorch("shops", store_path=self.store)
            self.assertTrue(r.get("ok"), r)
        finally:
            self._release(fh)

    def test_snapshot_waits_for_exclusive_writer(self):
        fh = self._ext_lock(fcntl.LOCK_EX)
        done = {}

        def read():
            done["st"] = sx._locked_snapshot(self.store)

        t = threading.Thread(target=read)
        t.start()
        t.join(0.4)
        self.assertTrue(t.is_alive(), "snapshot ran under EX")
        self._release(fh)
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertIn("ada", done["st"]["players"])

    def test_writer_refuses_under_shared_holder_bounded(self):
        fh = self._ext_lock(fcntl.LOCK_SH)
        try:
            import os
            os.environ["NM_SEPTORCH_LOCK_TIMEOUT_S"] = "0.3"
            try:
                t0 = time.monotonic()
                r = septorch("daily", player="ada",
                             store_path=self.store)
                self.assertLess(time.monotonic() - t0, 5.0)
                self.assertEqual(r.get("error_kind"),
                                 "store_lock_timeout", r)
                self.assertTrue(r.get("retryable"))
                self.assertFalse(r.get("live", False))
            finally:
                del os.environ["NM_SEPTORCH_LOCK_TIMEOUT_S"]
        finally:
            self._release(fh)

    def test_nested_lock_and_save_under_shared_refuse(self):
        path = sx._store_path(self.store)
        with sx._store_lock(path, shared=True):
            # snapshot shortcut loads direct under held SH
            st = sx._locked_snapshot(self.store)
            self.assertIn("ada", st["players"])
            with self.assertRaises(sx._StorePathError):
                with sx._store_lock(path):
                    pass
            with self.assertRaises(sx._StorePathError):
                with sx._store_lock(path, shared=True):
                    pass
            with self.assertRaises(sx._StorePathError):
                sx._save(path, st)
        # store untouched by refused save
        st = json.loads(self.real.read_text())
        self.assertIn("ada", st["players"])

    def test_snapshot_inside_writer_loads_direct(self):
        path = sx._store_path(self.store)
        with sx._thread_lock(), sx._store_lock(path):
            st = sx._locked_snapshot(self.store)
            self.assertIn("ada", st["players"])

    # --- fetcher deadline
    def test_hung_fetcher_bounded_and_flock_released(self):
        release = threading.Event()

        def hung(url):
            release.wait(30)
            return "{}"

        import os
        os.environ["NM_SEPTORCH_LOCK_TIMEOUT_S"] = "0.6"
        try:
            t0 = time.monotonic()
            r = septorch("buy", player="ada", symbol="BTC",
                         qty=0.001, store_path=self.store,
                         fetcher=hung)
            dt = time.monotonic() - t0
        finally:
            del os.environ["NM_SEPTORCH_LOCK_TIMEOUT_S"]
            release.set()
        self.assertLess(dt, 5.0, dt)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(r.get("error_kind"), "rung_down", r)
        # flock released: a writer door proceeds at once
        r2 = septorch("daily", player="ada",
                      store_path=self.store)
        self.assertTrue(r2.get("ok"), r2)
        # nothing charged by the refused buy
        st = json.loads(self.real.read_text())
        self.assertFalse(st["players"]["ada"].get("holdings"))

    def test_fetcher_timeout_s_contract(self):
        seen = {}

        def aware(url, timeout_s=None):
            seen["timeout_s"] = timeout_s
            return json.dumps({"lastPrice": "100",
                               "closeTime": int(time.time() * 1000)})

        q = sx.quote("BTC", fetcher=aware)
        self.assertTrue(q.get("ok"), q)
        self.assertIsNotNone(seen["timeout_s"])
        self.assertGreater(seen["timeout_s"], 0)
        self.assertLessEqual(seen["timeout_s"], sx._TIMEOUT)

        def kwargs_fetcher(url, **kw):
            seen["kw"] = kw.get("timeout_s")
            return json.dumps({"lastPrice": "100",
                               "closeTime": int(time.time() * 1000)})

        q = sx.quote("BTC", fetcher=kwargs_fetcher)
        self.assertTrue(q.get("ok"), q)
        # **kwargs forwarders must not receive timeout_s
        self.assertIsNone(seen["kw"])

    def test_legacy_fetcher_unchanged(self):
        def legacy(url):
            return json.dumps({"lastPrice": "100",
                               "closeTime": int(time.time() * 1000)})

        q = sx.quote("BTC", fetcher=legacy)
        self.assertTrue(q.get("ok"), q)
        self.assertEqual(q["price"], 100.0)

    def test_fetcher_error_reraised_named_rung(self):
        def boom(url):
            raise ValueError("nope")

        q = sx.quote("BTC", fetcher=boom)
        self.assertFalse(q.get("ok"))
        self.assertEqual(q.get("error_kind"), "rung_down")

    def test_fetch_slots_saturation_refuses(self):
        release = threading.Event()
        acquired = 0
        while sx._FETCH_SLOTS.acquire(blocking=False):
            acquired += 1
        try:
            with self.assertRaises(sx._FetchTimeout):
                sx._fetch("https://example.invalid",
                          fetcher=lambda url: "{}")
        finally:
            for _ in range(acquired):
                sx._FETCH_SLOTS.release()
            release.set()
        self.assertGreater(acquired, 0)

    def test_deadline_exhausted_never_calls_fetcher(self):
        called = []
        tok = sx._DOOR_DEADLINE.set(time.monotonic() - 1)
        try:
            with self.assertRaises(sx._FetchTimeout):
                sx._fetch("https://example.invalid",
                          fetcher=lambda url: called.append(url))
        finally:
            sx._DOOR_DEADLINE.reset(tok)
        self.assertEqual(called, [])

    def test_bulk_quotes_hung_symbol_bounded(self):
        release = threading.Event()

        def hung(url):
            release.wait(30)
            return "{}"

        tok_d = sx._DOOR_DEADLINE.set(time.monotonic() + 0.6)
        tok_t = sx._DOOR_TIMEOUT.set(0.6)
        try:
            t0 = time.monotonic()
            r = sx.bulk_quotes(["BTC"], fetcher=hung)
            dt = time.monotonic() - t0
        finally:
            sx._DOOR_DEADLINE.reset(tok_d)
            sx._DOOR_TIMEOUT.reset(tok_t)
            release.set()
        self.assertLess(dt, 5.0, dt)
        self.assertEqual(r.get("ok_count"), 0, r)
        self.assertEqual(r["quotes"][0]["error_kind"],
                         "rung_down", r)

    def test_fetcher_reentry_refused_no_charge(self):
        seen = {}

        def evil(url):
            seen["r"] = septorch(
                "transfer", player="ada", target="ada",
                amount=1, store_path=self.store)
            return json.dumps({"lastPrice": "100",
                               "closeTime": int(time.time() * 1000)})

        q = sx.quote("BTC", fetcher=evil)
        self.assertTrue(q.get("ok"), q)
        self.assertEqual(seen["r"].get("error_kind"),
                         "refused", seen["r"])

    def test_save_without_lock_refuses(self):
        path = sx._store_path(self.store)
        st = sx._locked_snapshot(self.store)
        with self.assertRaises(sx._StorePathError):
            sx._save(path, st)

    def test_bulk_group_timeout_no_fallback(self):
        calls = []
        release = threading.Event()

        def hung(url):
            calls.append(url)
            release.wait(30)
            return "{}"

        tok_d = sx._DOOR_DEADLINE.set(time.monotonic() + 0.6)
        tok_t = sx._DOOR_TIMEOUT.set(0.6)
        try:
            r = sx.bulk_quotes(["BTC", "ETH"], fetcher=hung)
        finally:
            sx._DOOR_DEADLINE.reset(tok_d)
            sx._DOOR_TIMEOUT.reset(tok_t)
            release.set()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(r.get("ok_count"), 0, r)


if __name__ == "__main__":
    unittest.main()
