"""Alias pre-flock revalidation + host-door err dicts (live=False)."""
import copy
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
    septorch, septorch_query, ux_activation, ux_host_plan)

HOST = "whatsapp:234800"
CHAT = "whatsapp:ada"


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        septorch("join", player="ada", store_path=self.store)

    def _envelope(self, actor="ada"):
        out = septorch_query("shop", player=actor, actor=actor,
                             surface="whatsapp", scope="dm",
                             store_path=self.store)
        return out["ux"]

    def _active_card(self):
        plan = ux_host_plan("ada", "ada",
                            json.dumps(self._envelope()),
                            "whatsapp", "dm", self.store,
                            chat_key=CHAT)
        self.assertTrue(plan["ok"], plan)
        act = ux_activation(
            "ada", "ada",
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key=CHAT,
            activate=True)
        self.assertTrue(act["ok"], act)
        return plan

    def _state(self):
        return json.loads(self.real.read_text())

    def _stale_linked(self):
        st = copy.deepcopy(self._state())
        st["identity_links"] = {
            HOST: {"canonical": "ada", "host": HOST}}
        return st

    # --- host doors: err dicts, never raises ---
    def test_host_plan_hardlinked_store_err_dict(self):
        alias = self.dir / "alias.json"
        os.link(self.real, alias)
        out = ux_host_plan("ada", "ada",
                           json.dumps(self._envelope()),
                           "whatsapp", "dm", str(alias),
                           chat_key=CHAT)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "store_hardlinked")
        self.assertFalse(out["live"])
        self.assertEqual(self._state().get("ux_buttons"), {})

    def test_host_activation_lock_symlink_err_dict(self):
        plan = self._active_card()
        lock = Path(str(self.real) + ".lock")
        lock.unlink()
        lock.symlink_to("/dev/null")
        out = ux_activation(
            "ada", "ada",
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key=CHAT,
            activate=False)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"],
                         "store_lock_refused")
        self.assertFalse(out["live"])

    def test_host_plan_symlink_loop_err_dict(self):
        loop = self.dir / "loop.json"
        loop.symlink_to(loop)
        out = ux_host_plan("ada", "ada",
                           json.dumps(self._envelope()),
                           "whatsapp", "dm", str(loop),
                           chat_key=CHAT)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"],
                         "store_path_unresolvable")

    def test_dispatch_store_raise_maps_to_err_dict(self):
        # Lock planted between preflight and save raises inside
        # dispatch; the wrapper maps the named class only.
        with mock.patch.object(
                sx, "_ux_plan",
                side_effect=sx._StorePathError(
                    "store_lock_lost: lock file replaced "
                    "mid-hold; commit aborted")):
            out = septorch("ux_plan", player="ada", actor="ada",
                           query="{}", surface="whatsapp",
                           scope="dm", store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "store_lock_lost")
        self.assertFalse(out["live"])

    # --- alias pre-flock: authoritative revalidation ---
    def test_tap_claim_revalidates_alias_under_flock(self):
        plan = self._active_card()
        bid = plan["shown_button_ids"][0]
        payload = self._state()["ux_buttons"][bid]["payload"]
        nonce, why = sx._ux_tap_claim(
            self.store, bid, payload, bound="ada",
            tapper=HOST, chat_key=CHAT)
        self.assertIsNone(nonce)
        self.assertEqual(why, "actor_mismatch")
        self.assertEqual(
            self._state()["ux_buttons"][bid]["state"], "active")

    def test_tap_claim_revalidates_chat_under_flock(self):
        plan = self._active_card()
        bid = plan["shown_button_ids"][0]
        payload = self._state()["ux_buttons"][bid]["payload"]
        nonce, why = sx._ux_tap_claim(
            self.store, bid, payload, bound="ada",
            tapper="ada", chat_key="whatsapp:other")
        self.assertIsNone(nonce)
        self.assertEqual(why, "wrong_chat")
        self.assertEqual(
            self._state()["ux_buttons"][bid]["state"], "active")

    def test_tap_stale_linked_snapshot_refused_at_claim(self):
        # Pre-checks see a stale linked snapshot (unlink landed
        # in another process after the snapshot); the claim
        # revalidates on real state and refuses, no execution.
        plan = self._active_card()
        bid = plan["shown_button_ids"][0]
        stale = self._stale_linked()
        with mock.patch.object(sx, "_locked_snapshot",
                               return_value=stale):
            out = septorch("ux_tap_host", player=HOST,
                           actor=HOST, query=bid, scope="dm",
                           store_path=self.store,
                           chat_key=CHAT)
        self.assertFalse(out["ok"], out)
        self.assertEqual(
            self._state()["ux_buttons"][bid]["state"], "active")

    def test_plan_stale_linked_snapshot_registers_nothing(self):
        env = self._envelope()
        stale = self._stale_linked()
        with mock.patch.object(sx, "_locked_snapshot",
                               return_value=stale):
            out = ux_host_plan(HOST, HOST, json.dumps(env),
                               "whatsapp", "dm", self.store,
                               chat_key=CHAT)
        self.assertFalse(out["ok"], out)
        self.assertEqual(self._state().get("ux_buttons"), {})

    def test_linked_plan_and_tap_still_work(self):
        begin = septorch("link_begin", player="ada",
                         actor="ada", target=HOST, scope="dm",
                         store_path=self.store)
        ok = septorch("link_redeem", player=HOST, actor=HOST,
                      target="ada", query=begin["code"],
                      scope="dm", store_path=self.store)
        self.assertTrue(ok["ok"], ok)
        plan = ux_host_plan(HOST, HOST,
                            json.dumps(self._envelope()),
                            "whatsapp", "dm", self.store,
                            chat_key=CHAT)
        self.assertTrue(plan["ok"], plan)
        act = ux_activation(
            HOST, HOST,
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key=CHAT,
            activate=True)
        self.assertTrue(act["ok"], act)
        bid = plan["shown_button_ids"][0]
        tap = septorch("ux_tap_host", player=HOST, actor=HOST,
                       query=bid, scope="dm",
                       store_path=self.store, chat_key=CHAT)
        self.assertTrue(tap["ok"], tap)

    # --- locked snapshot semantics ---
    def test_locked_snapshot_blocks_behind_flock(self):
        entered = threading.Event()
        done = threading.Event()

        def grab():
            with sx._store_lock(sx._store_path(self.store)):
                entered.set()
                time.sleep(0.6)

        def snap():
            sx._locked_snapshot(self.store)
            done.set()

        t = threading.Thread(target=grab, daemon=True)
        t.start()
        self.assertTrue(entered.wait(2))
        t2 = threading.Thread(target=snap, daemon=True)
        t2.start()
        self.assertFalse(done.wait(0.25))
        self.assertTrue(done.wait(3))
        t.join(3)
        t2.join(3)

    def test_alias_inside_held_flock_no_deadlock(self):
        with sx._LOCK, sx._store_lock(
                sx._store_path(self.store)):
            self.assertEqual(
                sx._alias_resolved(self.store, "ada"), "ada")
            st = sx._locked_snapshot(self.store)
            self.assertIn("ada", st["players"])

    # --- breaker incorporation ---
    def test_catalog_colon_actor_never_flocks(self):
        fresh = self.dir / "fresh.json"
        out = septorch("catalog", player=HOST, actor=HOST,
                       store_path=str(fresh))
        self.assertTrue(out["ok"], out)
        self.assertFalse(
            Path(str(fresh) + ".lock").exists())
        self.assertFalse(fresh.exists())

    def test_plain_no_colon_plan_never_flocks(self):
        fresh = self.dir / "fresh2.json"
        septorch("join", player="ada", store_path=str(fresh))
        lock = Path(str(fresh) + ".lock")
        out = septorch_query("shop", player="ada", actor="ada",
                             surface="plain", scope="dm",
                             store_path=str(fresh))
        lock.unlink()
        plan = septorch("ux_plan", player="ada", actor="ada",
                        query=json.dumps(out["ux"]),
                        surface="plain", scope="dm",
                        store_path=str(fresh))
        self.assertTrue(plan["ok"], plan)
        self.assertFalse(lock.exists())

    def test_dispatch_identity_changed_refused_in_flock(self):
        # Snapshot says HOST is linked to ada; real store is
        # not (unlink landed while queued). The write must
        # refuse inside the main flock, nothing charged.
        stale = self._stale_linked()
        with mock.patch.object(sx, "_locked_snapshot",
                               return_value=stale):
            out = septorch("deposit", player=HOST, actor=HOST,
                           amount=100, store_path=self.store)
        self.assertFalse(out["ok"], out)
        self.assertIn("identity link changed", out["error"])
        bal = septorch("balance", player="ada", actor="ada",
                       store_path=self.store)
        self.assertEqual(bal["wallet_ngn"], 1000000)

    def test_tap_explicit_empty_chat_key_refused(self):
        plan = self._active_card()
        bid = plan["shown_button_ids"][0]
        payload = self._state()["ux_buttons"][bid]["payload"]
        out = septorch("tap", player="ada", actor="ada",
                       query=json.dumps(payload), scope="dm",
                       store_path=self.store, chat_key="")
        self.assertFalse(out["ok"], out)
        self.assertEqual(
            self._state()["ux_buttons"][bid]["state"], "active")
        out2 = septorch("tap", player="ada", actor="ada",
                        query=json.dumps(payload), scope="dm",
                        store_path=self.store,
                        chat_key="whatsapp:other")
        self.assertFalse(out2["ok"], out2)

    def test_malformed_identity_links_never_crash(self):
        st = self._state()
        st["identity_links"] = {HOST: "ada"}
        self.real.write_text(json.dumps(st))
        self.assertEqual(
            sx._alias_resolved(self.store, HOST), HOST)
        out = septorch("ux_tap_host", player=HOST, actor=HOST,
                       query="uxb_nope", scope="dm",
                       store_path=self.store, chat_key=CHAT)
        self.assertFalse(out["ok"], out)

    def test_corrupt_store_named_on_plan_and_tap(self):
        env = self._envelope()
        self.real.write_text("{corrupt")
        # colon actor forces the snapshot path
        plan = septorch("ux_plan", player=HOST, actor=HOST,
                        query=json.dumps(env),
                        surface="whatsapp", scope="dm",
                        store_path=self.store)
        self.assertEqual(plan["error_kind"], "store_corrupt")

    def test_nonstring_store_path_err_dict(self):
        out = ux_host_plan("ada", "ada", "{}", "whatsapp",
                           "dm", 123, chat_key=CHAT)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "bad_input")
        out2 = septorch("join", player="efe", store_path=123)
        self.assertFalse(out2["ok"], out2)
        self.assertEqual(out2["error_kind"], "bad_input")

    def test_stale_held_lock_snapshot_queues_on_live(self):
        # Hold flock, replace lock file, another thread takes
        # the live lock: a snapshot carrying the stale held
        # entry must queue on the live lock, not read unlocked.
        path = sx._store_path(self.store)
        lock_path = Path(str(path) + ".lock")
        grabbed = threading.Event()
        release = threading.Event()
        done = threading.Event()

        def other():
            with sx._store_lock(path):
                grabbed.set()
                release.wait(3)

        with sx._store_lock(path):
            held = list(getattr(sx._HELD_LOCKS, "stack", []))
            lock_path.unlink()
            lock_path.write_text("")
            t = threading.Thread(target=other, daemon=True)
            t.start()
            self.assertTrue(grabbed.wait(2))

            def snap():
                sx._HELD_LOCKS.stack = held
                sx._locked_snapshot(self.store)
                done.set()

            t2 = threading.Thread(target=snap, daemon=True)
            t2.start()
            self.assertFalse(done.wait(0.3))
            release.set()
            self.assertTrue(done.wait(3))
            t.join(3)
            t2.join(3)


if __name__ == "__main__":
    unittest.main()
