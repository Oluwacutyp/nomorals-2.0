"""Path-alias flock + clock skew (live=False)."""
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
from nomorals.tools.septorch import septorch


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "real.json"
        self.store = str(self.real)
        septorch("join", player="ada", store_path=self.store)

    def test_symlink_store_saves_through_link_survives(self):
        link = self.dir / "link.json"
        link.symlink_to(self.real)
        out = septorch("join", player="bola",
                       store_path=str(link))
        self.assertTrue(out["ok"], out)
        self.assertTrue(link.is_symlink())
        st = json.loads(self.real.read_text())
        self.assertIn("bola", st["players"])
        self.assertFalse((self.dir / "link.json.lock").exists())

    def test_symlink_and_real_share_one_flock(self):
        link = self.dir / "link.json"
        link.symlink_to(self.real)
        entered = threading.Event()

        def grab():
            with sx._store_lock(sx._store_path(str(link))):
                entered.set()
                time.sleep(0.8)

        t = threading.Thread(target=grab, daemon=True)
        t.start()
        self.assertTrue(entered.wait(2))
        # Same lock via the real spelling: nonblocking flock on
        # the canonical lock file must fail while held.
        fh = open(str(self.real) + ".lock", "a+")
        try:
            with self.assertRaises(OSError):
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            fh.close()
        t.join(3)
        self.assertFalse(t.is_alive())

    def test_relative_dotdot_tilde_canonical(self):
        sub = self.dir / "sub"
        sub.mkdir()
        alias = sub / ".." / "real.json"
        self.assertEqual(sx._store_path(str(alias)),
                         self.real.resolve())
        with mock.patch.dict(os.environ,
                             {"HOME": str(self.dir)}):
            self.assertEqual(
                sx._store_path("~/real.json"),
                self.real.resolve())
        cwd = os.getcwd()
        try:
            os.chdir(self.dir)
            self.assertEqual(sx._store_path("real.json"),
                             self.real.resolve())
        finally:
            os.chdir(cwd)

    def test_dangling_symlink_creates_target(self):
        target = self.dir / "made.json"
        link = self.dir / "dangle.json"
        link.symlink_to(target)
        out = septorch("join", player="chidi",
                       store_path=str(link))
        self.assertTrue(out["ok"], out)
        self.assertTrue(link.is_symlink())
        self.assertIn("chidi",
                      json.loads(target.read_text())["players"])

    def test_dir_symlink_alias_same_store(self):
        dlink = self.dir / "dlink"
        dlink.symlink_to(self.dir, target_is_directory=True)
        out = septorch("join", player="dara",
                       store_path=str(dlink / "real.json"))
        self.assertTrue(out["ok"], out)
        self.assertIn("dara", json.loads(
            self.real.read_text())["players"])

    def test_lock_replaced_while_waiting_retries_live(self):
        lock_path = Path(str(self.real) + ".lock")
        holder = open(lock_path, "a+")
        fcntl.flock(holder, fcntl.LOCK_EX)
        entered = threading.Event()
        release = threading.Event()

        def grab():
            with sx._store_lock(self.real):
                entered.set()
                release.wait(3)

        t = threading.Thread(target=grab, daemon=True)
        t.start()
        time.sleep(0.4)  # waiter queued on the old inode
        lock_path.unlink()          # stale-lock cleanup race
        lock_path.write_text("")    # new live lock file
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()
        self.assertTrue(entered.wait(3))
        # Waiter must hold the LIVE lock file, not the orphan.
        fh = open(lock_path, "a+")
        try:
            with self.assertRaises(OSError):
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            fh.close()
            release.set()
        t.join(3)
        self.assertFalse(t.is_alive())

    def test_hardlink_alias_refused_by_name(self):
        alias = self.dir / "alias.json"
        os.link(self.real, alias)
        out = septorch("join", player="efe",
                       store_path=str(alias))
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "store_hardlinked")
        self.assertNotIn("efe", json.loads(
            self.real.read_text())["players"])

    def test_symlink_loop_fails_closed_not_raises(self):
        loop = self.dir / "loop.json"
        loop.symlink_to(loop)
        with self.assertRaises(sx._StorePathError):
            sx._store_path(str(loop))
        out = septorch("join", player="efe",
                       store_path=str(loop))
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"],
                         "store_path_unresolvable")

    def test_claim_fresh_clock_skew(self):
        now = 1_000_000.0
        skew = sx.UX_CLOCK_SKEW_S
        ttl = sx.UX_TAP_CLAIM_TTL_S
        fresh = lambda c: sx._ux_claim_fresh(
            {"tap_claimed_at": c}, now)
        self.assertTrue(fresh(now))                 # same clock
        self.assertTrue(fresh(now + skew - 1))      # writer ahead
        self.assertTrue(fresh(now - skew - ttl + 1))  # behind
        self.assertFalse(fresh(now + skew + 60))    # beyond budget
        self.assertFalse(fresh(now - skew - ttl - 1))  # crashed
        self.assertFalse(fresh("garbage"))
        self.assertFalse(fresh(float("nan")))

    def test_pending_expiry_clock_skew(self):
        now = 1_000_000.0
        skew = sx.UX_CLOCK_SKEW_S
        exp = lambda r: sx._ux_pending_expired(
            {"registered_at": r}, now)
        self.assertFalse(exp(now + skew - 1))       # ahead writer
        self.assertFalse(exp(now - skew))           # behind writer
        self.assertTrue(exp(now + skew + 60))       # garbage future
        self.assertTrue(exp(now - skew
                            - sx.UX_PENDING_TTL_S - 1))
        self.assertTrue(exp(None))

    def test_lock_symlink_refused(self):
        lock = Path(str(self.real) + ".lock")
        if lock.exists():
            lock.unlink()
        lock.symlink_to("/dev/null")
        out = septorch("join", player="efe",
                       store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"],
                         "store_lock_refused")

    def test_nan_timestamps_fail_closed(self):
        now = time.time()
        self.assertTrue(sx._ux_pending_expired(
            {"registered_at": float("nan")}, now))
        self.assertIsNone(sx._finite_ts(float("inf")))
        self.assertIsNone(sx._finite_ts("123"))
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:234800", scope="dm",
                     store_path=self.store)
        self.assertTrue(b["ok"], b)
        st = json.loads(self.real.read_text())
        chal = next(iter(st["link_challenges"].values()))
        chal["expires_at"] = float("nan")
        chal["attempts"] = 4
        self.real.write_text(json.dumps(st))
        out = septorch("link_redeem",
                       player="whatsapp:234800",
                       actor="whatsapp:234800", target="ada",
                       query=b["code"], scope="dm",
                       store_path=self.store)
        self.assertFalse(out["ok"], out)
        st = json.loads(self.real.read_text())
        chal = next(iter(st["link_challenges"].values()))
        self.assertEqual(chal["attempts"], 4)  # cap preserved
        self.assertEqual(chal["hash"], "")

    def test_link_code_expiry_skew_grace(self):
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:234800", scope="dm",
                     store_path=self.store)
        self.assertTrue(b["ok"], b)
        st = json.loads(self.real.read_text())
        chal = next(iter(st["link_challenges"].values()))
        # Issuer clock behind: expiry already past by 100s of
        # reader time, inside the skew budget: still redeemable.
        chal["expires_at"] = time.time() - 100
        self.real.write_text(json.dumps(st))
        out = septorch("link_redeem",
                       player="whatsapp:234800",
                       actor="whatsapp:234800", target="ada",
                       query=b["code"], scope="dm",
                       store_path=self.store)
        self.assertTrue(out["ok"], out)

    def test_link_code_beyond_skew_expired(self):
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:234800", scope="dm",
                     store_path=self.store)
        self.assertTrue(b["ok"], b)
        st = json.loads(self.real.read_text())
        chal = next(iter(st["link_challenges"].values()))
        chal["expires_at"] = time.time() \
            - sx.UX_CLOCK_SKEW_S - 60
        self.real.write_text(json.dumps(st))
        out = septorch("link_redeem",
                       player="whatsapp:234800",
                       actor="whatsapp:234800", target="ada",
                       query=b["code"], scope="dm",
                       store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertIn("expired", out["error"])


if __name__ == "__main__":
    unittest.main()
