"""Read-door flock snapshots + hung-holder bound (live=False)."""
import fcntl
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools import septorch as sx
from nomorals.tools.septorch import (
    format_septorch_query, septorch, septorch_query)

HOST = "whatsapp:234800"


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        septorch("join", player="ada", store_path=self.store)

    def _state(self):
        return json.loads(self.real.read_text())

    def _hold_flock(self):
        """External holder: raw flock on the lock file."""
        fh = open(str(self.real) + ".lock", "r+")
        fcntl.flock(fh, fcntl.LOCK_EX)
        return fh

    def _release(self, fh):
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()

    # --- read doors take the flock (snapshot), not _LOCK only
    def test_read_doors_wait_for_flock_writer(self):
        # While an external writer holds flock and swaps state,
        # read doors must observe the post-writer state, never
        # a torn/pre-writer read.
        fh = self._hold_flock()
        results = {}

        def read(action, **kw):
            results[action] = septorch(
                action, store_path=self.store, **kw)

        threads = [threading.Thread(target=read, args=(a,),
                                     kwargs=kw)
                   for a, kw in (("shops", {}),
                                 ("browse", {}),
                                 ("next_actions",
                                  {"player": "ada"}),
                                 ("inflation", {}),
                                 ("leaderboard", {}),
                                 ("shop", {}),
                                 ("land", {}))]
        for t in threads:
            t.start()
        time.sleep(0.3)
        st = self._state()
        st["inflation_index"] = 2.5
        self.real.write_text(json.dumps(st))
        self._release(fh)
        for t in threads:
            t.join(10)
            self.assertFalse(t.is_alive())
        self.assertEqual(
            results["inflation"]["shop_inflation_index"], 2.5)
        self.assertTrue(results["shops"]["ok"],
                        results["shops"])
        self.assertEqual(results["browse"]["inflation_index"],
                         2.5)
        self.assertTrue(results["browse"]["ok"],
                        results["browse"])
        self.assertTrue(results["next_actions"]["ok"],
                        results["next_actions"])
        self.assertTrue(results["leaderboard"]["ok"])
        self.assertEqual(results["shop"]["inflation_index"],
                         2.5)
        self.assertTrue(results["land"]["ok"])

    def test_read_door_not_wedged_by_thread_lock(self):
        # A thread holding only _LOCK (no flock) must not wedge
        # read doors: they snapshot under flock alone.
        got = threading.Event()
        release = threading.Event()

        def hold():
            with sx._LOCK:
                got.set()
                release.wait(10)

        t = threading.Thread(target=hold)
        t.start()
        self.assertTrue(got.wait(5))
        try:
            out = septorch("shops", store_path=self.store)
            self.assertTrue(out["ok"], out)
        finally:
            release.set()
            t.join(10)

    def test_next_actions_linked_host_actor(self):
        st = self._state()
        st["identity_links"] = {
            HOST: {"canonical": "ada", "host": HOST}}
        self.real.write_text(json.dumps(st))
        out = septorch("next_actions", player=HOST,
                       store_path=self.store)
        self.assertTrue(out["ok"], out)
        actions = [r["action"] for r in out["rows"]]
        self.assertNotIn("join", actions)

    def test_inflation_corrupt_named(self):
        self.real.write_text("{nope")
        out = septorch("inflation", store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "store_corrupt")

    # --- hung holder: bounded refusal, retryable, no charge
    def test_hung_flock_holder_times_out_read_and_write(self):
        fh = self._hold_flock()
        try:
            with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
                t0 = time.monotonic()
                out = septorch("shops", store_path=self.store)
                elapsed = time.monotonic() - t0
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"],
                             "store_lock_timeout")
            self.assertFalse(out["live"])
            self.assertLess(elapsed, 5)
            before = self._state()
            with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
                out = septorch("daily_claim", player="ada",
                               op_id="hung1",
                               store_path=self.store)
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"],
                             "store_lock_timeout")
            self.assertEqual(self._state(), before)
        finally:
            self._release(fh)
        # Holder gone: doors work again, op not consumed.
        out = septorch("shops", store_path=self.store)
        self.assertTrue(out["ok"], out)

    def test_hung_thread_lock_holder_times_out_writer(self):
        got = threading.Event()
        release = threading.Event()

        def hold():
            with sx._LOCK:
                got.set()
                release.wait(10)

        t = threading.Thread(target=hold)
        t.start()
        self.assertTrue(got.wait(5))
        try:
            with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
                t0 = time.monotonic()
                out = septorch("daily_claim", player="ada",
                               op_id="hung2",
                               store_path=self.store)
                elapsed = time.monotonic() - t0
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"],
                             "store_lock_timeout")
            self.assertLess(elapsed, 5)
        finally:
            release.set()
            t.join(10)

    def test_lock_timeout_env_override_and_invalid(self):
        fh = self._hold_flock()
        try:
            with mock.patch.dict(
                    os.environ,
                    {"NM_SEPTORCH_LOCK_TIMEOUT_S": "0.3"}):
                out = septorch("shops", store_path=self.store)
            self.assertEqual(out["error_kind"],
                             "store_lock_timeout")
        finally:
            self._release(fh)
        for bad in ("abc", "-1", "0", "601", "nan", "inf", "", " ", " 30", "3_0", "1e2", "0.01"):
            with mock.patch.dict(
                    os.environ,
                    {"NM_SEPTORCH_LOCK_TIMEOUT_S": bad}):
                out = septorch("shops", store_path=self.store)
            self.assertFalse(out["ok"], (bad, out))
            self.assertEqual(
                out["error_kind"],
                "store_lock_timeout_invalid", bad)
            self.assertFalse(out["live"])

    def test_reentrant_thread_lock_immediate(self):
        # Nested writer doors (tap execute -> dispatch) reenter
        # _LOCK on the same thread: bounded acquire must not
        # self-time-out.
        with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
            with sx._thread_lock():
                with sx._thread_lock():
                    out = septorch("balance", player="ada",
                                   store_path=self.store)
        self.assertTrue(out["ok"], out)

    def test_query_prefs_snapshot_under_flock(self):
        # septorch_query prefs read must not tear: while flock
        # held it waits (bounded), then renders with prefs.
        st = self._state()
        st["players"]["ada"]["settings"] = {"ux_buttons": False}
        self.real.write_text(json.dumps(st))
        out = septorch_query("shops", player="ada", actor="ada",
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        self.assertTrue(out["ok"], out)
        self.assertIn("ux", out)

    def test_corrupt_each_snapshotted_door(self):
        self.real.write_text("{nope")
        for action, kw in (("shops", {}), ("browse", {}),
                           ("shop", {}), ("land", {}),
                           ("leaderboard", {}),
                           ("next_actions", {"player": "ada"}),
                           ("link_status", {"player": "ada"})):
            out = septorch(action, store_path=self.store, **kw)
            self.assertFalse(out["ok"], (action, out))
            self.assertEqual(out["error_kind"],
                             "store_corrupt", action)

    def test_door_total_one_budget_alias_plus_read(self):
        fh = self._hold_flock()
        try:
            with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
                t0 = time.monotonic()
                out = septorch("shops", player=HOST, actor=HOST,
                               store_path=self.store)
                elapsed = time.monotonic() - t0
            self.assertEqual(out["error_kind"],
                             "store_lock_timeout")
            self.assertTrue(out["retryable"])
            self.assertLess(elapsed, 0.55)
            self.assertIn("retry", format_septorch_query(out))
        finally:
            self._release(fh)

    def test_alias_timeout_propagates_named(self):
        fh = self._hold_flock()
        try:
            with mock.patch.object(sx, "_LOCK_TIMEOUT_S", 0.3):
                with self.assertRaises(sx._StorePathError):
                    sx._alias_resolved(self.store, HOST)
        finally:
            self._release(fh)

    def test_nested_writer_refused_immediately(self):
        with sx._store_lock(Path(self.store)):
            t0 = time.monotonic()
            with self.assertRaises(sx._StorePathError):
                with sx._store_lock(Path(self.store)):
                    pass
            self.assertLess(time.monotonic() - t0, 1)
            # Snapshot read under held flock still works.
            self.assertIn("players",
                          sx._locked_snapshot(self.store))


if __name__ == "__main__":
    unittest.main()
