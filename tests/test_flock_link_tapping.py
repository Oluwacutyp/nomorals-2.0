"""Whole-state flock writers + link/unlink tapping (live=False)."""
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
        self.store = str(self.dir / "s.json")
        septorch("join", player="ada", store_path=self.store)

    def _add_button(self, bid, actor, state="tapping",
                    claimed=None, payload=None):
        st = json.loads(Path(self.store).read_text())
        st.setdefault("ux_buttons", {})[bid] = {
            "payload": ({"actor": actor} if payload is None
                        else payload),
            "state": state,
            "tap_claimed_at": (int(time.time())
                               if claimed is None else claimed),
            "tap_claim_nonce": "n1", "host_chat": "c1",
            "expires_at": int(time.time()) + 3600}
        Path(self.store).write_text(json.dumps(st))

    def _buttons(self):
        st = json.loads(Path(self.store).read_text())
        return st.get("ux_buttons", {})

    def _begin(self):
        b = septorch("link_begin", player="ada", actor="ada",
                     target="whatsapp:234800", scope="dm",
                     store_path=self.store)
        self.assertTrue(b["ok"], b)
        return b

    def _redeem(self, code):
        return septorch("link_redeem", player="whatsapp:234800",
                        actor="whatsapp:234800", target="ada",
                        query=code, scope="dm",
                        store_path=self.store)

    def test_save_unique_tmp_sentinel_untouched(self):
        sentinel = self.dir / "s.tmp"
        sentinel.write_text("other-writer")
        with sx._store_lock(sx._store_path(self.store)):
            sx._save(Path(self.store),
                     {"players": {}, "x": 1})
        self.assertEqual(sentinel.read_text(), "other-writer")
        self.assertEqual(
            json.loads(Path(self.store).read_text())["x"], 1)
        leftovers = [p.name for p in self.dir.glob("*.tmp")
                     if p.name != "s.tmp"]
        self.assertEqual(leftovers, [])

    def test_save_serialize_failure_leaves_no_tmp(self):
        with self.assertRaises(TypeError):
            sx._save(Path(self.store),
                     {"players": {}, "bad": object()})
        self.assertEqual(
            [p.name for p in self.dir.glob("*.tmp")], [])

    def test_board_writer_waits_on_store_flock(self):
        lock = open(self.store + ".lock", "a+")
        fcntl.flock(lock, fcntl.LOCK_EX)
        out = {}
        t = threading.Thread(
            target=lambda: out.update(septorch(
                "season", player="ada",
                store_path=self.store)), daemon=True)
        t.start()
        t.join(0.6)
        blocked = t.is_alive()
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
        t.join(5)
        self.assertTrue(blocked, "board writer ignored flock")
        self.assertFalse(t.is_alive())
        self.assertTrue(out.get("ok"), out)

    def test_redeem_fresh_tapping_refuses_code_kept(self):
        b = self._begin()
        self._add_button("uxb_1", "ada")
        out = self._redeem(b["code"])
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "conflict")
        self.assertIn("uxb_1", self._buttons())
        st = septorch("link_status", player="whatsapp:234800",
                      store_path=self.store)
        self.assertFalse(st["linked"], st)
        # Stale still refuses: age does not prove the tap died
        # (flock queueing can starve its heartbeat).
        self._add_button("uxb_1", "ada",
                         claimed=int(time.time()) - 1000)
        out = self._redeem(b["code"])
        self.assertFalse(out["ok"], out)
        # Named escape: claim cleared (host-deactivate stale),
        # same code redeems, button deleted by the link.
        self._add_button("uxb_1", "ada", state="inactive")
        ok = self._redeem(b["code"])
        self.assertTrue(ok["ok"], ok)
        self.assertNotIn("uxb_1", self._buttons())

    def test_redeem_host_actor_tapping_refuses(self):
        b = self._begin()
        self._add_button("uxb_2", "whatsapp:234800")
        out = self._redeem(b["code"])
        self.assertFalse(out["ok"], out)
        self.assertIn("uxb_2", self._buttons())

    def test_unlink_fresh_tapping_refuses_link_intact(self):
        b = self._begin()
        self.assertTrue(self._redeem(b["code"])["ok"])
        self._add_button("uxb_3", "ada")
        out = septorch("link_unlink", player="whatsapp:234800",
                       actor="whatsapp:234800", target="ada",
                       scope="dm", store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "conflict")
        self.assertIn("uxb_3", self._buttons())
        st = septorch("link_status", player="whatsapp:234800",
                      store_path=self.store)
        self.assertEqual(st.get("canonical_key"), "ada", st)
        self._add_button("uxb_3", "ada",
                         claimed=int(time.time()) - 1000)
        out = septorch("link_unlink", player="whatsapp:234800",
                       actor="whatsapp:234800", target="ada",
                       scope="dm", store_path=self.store)
        self.assertFalse(out["ok"], out)
        self._add_button("uxb_3", "ada", state="inactive")
        ok = septorch("link_unlink", player="whatsapp:234800",
                      actor="whatsapp:234800", target="ada",
                      scope="dm", store_path=self.store)
        self.assertTrue(ok["ok"], ok)
        self.assertNotIn("uxb_3", self._buttons())

    def test_garbage_payload_button_never_crashes_link(self):
        b = self._begin()
        self._add_button("uxb_4", "ada", payload="garbage")
        ok = self._redeem(b["code"])
        self.assertTrue(ok["ok"], ok)
        # Unprovable actor: not deleted, not blocking.
        self.assertIn("uxb_4", self._buttons())
        un = septorch("link_unlink", player="whatsapp:234800",
                      actor="whatsapp:234800", target="ada",
                      scope="dm", store_path=self.store)
        self.assertTrue(un["ok"], un)


    def test_heartbeat_extends_own_claim_only(self):
        self._add_button("uxb_5", "ada",
                         claimed=int(time.time()) - 1000)
        stop = threading.Event()
        t = threading.Thread(
            target=sx._ux_tap_heartbeat,
            args=(self.store, "uxb_5", "n1", stop, 0.05),
            daemon=True)
        t.start()
        time.sleep(0.3)
        stop.set(); t.join(5)
        entry = self._buttons()["uxb_5"]
        self.assertGreater(entry["tap_claimed_at"],
                           int(time.time()) - 10)

    def test_eviction_never_evicts_tapping(self):
        from nomorals.tools.septorch import (
            septorch_query, ux_card, ux_host_plan)
        st = json.loads(Path(self.store).read_text())
        reg = {}
        for i in range(999):
            reg[f"uxb_old{i}"] = {
                "payload": {"actor": "other"}, "state": "active",
                "host_chat": "c", "expires_at": 1}
        reg["uxb_tap"] = {
            "payload": {"actor": "other"}, "state": "tapping",
            "tap_claimed_at": int(time.time()),
            "tap_claim_nonce": "n", "host_chat": "c",
            "expires_at": 1}
        st["ux_buttons"] = reg
        Path(self.store).write_text(json.dumps(st))
        out = septorch_query("shop", player="ada", actor="ada",
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        env = ux_card(out, surface="whatsapp", actor="ada",
                      scope="dm")
        plan = ux_host_plan("ada", "ada", json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key="whatsapp:1")
        self.assertTrue(plan["ok"], plan)
        self.assertIn("uxb_tap", self._buttons())

    def test_season_roll_persisted_by_board(self):
        st = json.loads(Path(self.store).read_text())
        st["season_id"] = sx._season_id() - 1
        st["players"]["ada"]["season_points"] = 50
        Path(self.store).write_text(json.dumps(st))
        out = septorch("season", player="ada",
                       store_path=self.store)
        self.assertTrue(out["ok"], out)
        st2 = json.loads(Path(self.store).read_text())
        self.assertEqual(st2["season_id"], sx._season_id())
        self.assertEqual(
            st2["players"]["ada"]["season_points"], 0)
        self.assertEqual(len(st2["season_archive"]), 1)


if __name__ == "__main__":
    unittest.main()
