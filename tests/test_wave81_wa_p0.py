"""Wave 81 WhatsApp P0 fixes.

Pins, each against the live failure shape it ends:

1. Nav render off the reader thread — a socketpair bridge: the
   reader delivers a nav tap, the render's send waits for an ack
   only the reader can deliver, and a following inbound message
   still reaches the handler BEFORE that ack is sent.
2. Default list nav for >3 buttons (4-10 one whole list, >10
   list pages of nine + Next/Back; native only on explicit
   env), plus a tap-depth census: every help/arena-home item
   is at most two row-taps deep.
3. Bridge-down queued sends are non-retryable and the WA outbox
   dedupes identical pending rows — exactly one row/delivery
   however many retry layers re-enter.
4. ``SendResult.delivery_unknown`` is set at every unconfirmed
   site, stops send_retry at one attempt, and gateway/economy
   claim ledgers leave the claim in flight (no mark_failed
   failover copy).
P1: page-session store is lock-atomic with a bool save (a failed
save mints no key), and a definitively failed page render falls
through to the handler instead of swallowing the tap.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from nomorals.social.chat.base import (
    ChatAdapter, ChatKind, ChatMessage, ChatRef, MediaRef,
    SendResult)
from nomorals.social.chat.button_pagination import (
    button_nav_form_from_env, flatten_buttons, plan_pages)
from nomorals.social.chat.send_retry import (
    classify_send_error, send_with_retry)
from nomorals.social.chat.whatsapp import (
    UNCONFIRMED_SEND_ERROR, Outbox, WhatsAppAdapter)

JID = "234801@s.whatsapp.net"


def _chat() -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=JID,
                   kind=ChatKind.DM)


def _keyboard(count: int) -> list:
    return [[(f"B{i}", f"cmd {i}")] for i in range(count)]


def _adapter(tmp: str, *, connected: bool = True):
    adapter = WhatsAppAdapter(
        outbox_dir=str(Path(tmp) / "outbox"))
    calls: list = []

    def fake_send_cmd(cmd, timeout=25.0):
        calls.append(dict(cmd))
        style = cmd.get("buttons_style")
        return {"ok": True, "message_id": "M1",
                "buttons_form": style if style in ("list", "text")
                else "interactive"}

    adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
    if connected:
        adapter.connected.set()
    return adapter, calls


class _EnvClean(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)


class NavOffReaderThreadTests(_EnvClean):
    def test_socketpair_nav_render_does_not_block_reader(self):
        adapter, _calls = _adapter(self._tmp.name)
        key = adapter._open_button_page_session(
            _chat(), "shop", _keyboard(44), "list")
        self.assertTrue(key)
        del adapter._send_cmd  # real wire path over the socketpair
        ours, bridge = socket.socketpair()
        ours.settimeout(0.5)
        bridge.settimeout(5.0)
        adapter._sock = ours
        delivered: list = []
        got_normal = threading.Event()

        def handler(message):
            delivered.append(message)
            if message.text == "hello there":
                got_normal.set()

        reader = threading.Thread(
            target=adapter._reader_loop, args=(handler,),
            name="test-wa-reader", daemon=True)
        reader.start()
        peer = bridge.makefile("rwb", buffering=0)
        try:
            def frame(mid, text):
                return (json.dumps({
                    "type": "message", "id": mid,
                    "chat": {"id": JID, "kind": "dm"},
                    "from": {"id": JID, "name": "Ada"},
                    "text": text,
                    "ts": int(time.time() * 1000)}) + "\n").encode()

            # Nav tap immediately followed by an ordinary message.
            bridge.sendall(frame("n1", f"/wa_page {key} 2")
                           + frame("n2", "hello there"))
            # The render's send reaches the bridge (nav lane)...
            cmd = json.loads(peer.readline().decode())
            self.assertEqual(cmd["cmd"], "send")
            self.assertEqual(cmd["buttons_style"], "list")
            page2 = [pair for row in cmd["buttons"] for pair in row]
            self.assertEqual(page2[0], ["‹ Back", f"wa_page {key} 1"])
            self.assertIn(["B9", "cmd 9"], page2)
            self.assertEqual(page2[-1],
                             ["Next ›", f"wa_page {key} 3"])
            # ...and the reader is FREE: the ordinary message is
            # delivered while the render still waits for its ack.
            # (Inline rendering deadlocked exactly here until the
            # ack timed out ambiguous.)
            self.assertTrue(got_normal.wait(timeout=3.0),
                            "reader blocked behind nav render")
            self.assertEqual([m.text for m in delivered],
                             ["hello there"])
            # Now ack the render; it completes exactly once.
            bridge.sendall((json.dumps({
                "type": "response", "id": cmd["id"], "ok": True,
                "message_id": "M2", "buttons_form": "list"})
                + "\n").encode())
            self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
            self.assertEqual([m.text for m in delivered],
                             ["hello there"])
        finally:
            adapter.stop()
            bridge.close()
            ours.close()
            reader.join(timeout=3.0)

    def test_failed_page_render_falls_through_to_handler(self):
        adapter, calls = _adapter(self._tmp.name)
        self.assertTrue(adapter.send(
            _chat(), "shop", buttons=_keyboard(44)).ok)
        key = next(iter(adapter._load_button_pages()))
        # Bridge definitively refuses the page render.
        adapter._send_cmd = (  # type: ignore[method-assign]
            lambda cmd, timeout=25.0: {
                "ok": False, "error": "bridge rejected send"})
        delivered: list = []
        adapter._deliver(delivered.append, ChatMessage(
            chat=_chat(), incoming=True,
            text=f"/wa_page {key} 2"))
        self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
        # Not swallowed: the tap reaches the handler honestly.
        self.assertEqual(len(delivered), 1)
        self.assertFalse(adapter._send_button_page(_chat(), key, 2))


class DefaultListNavTests(_EnvClean):
    def test_more_than_three_buttons_default_to_list(self):
        adapter, calls = _adapter(self._tmp.name)
        # 4-10: one whole list, every row, no session.
        self.assertTrue(adapter.send(
            _chat(), "menu", buttons=_keyboard(4)).ok)
        self.assertEqual(calls[-1].get("buttons_style"), "list")
        self.assertEqual(
            [d for row in calls[-1]["buttons"] for _l, d in row],
            [f"cmd {i}" for i in range(4)])
        self.assertEqual(adapter._load_button_pages(), {})
        # >10: list nav pages — nine rows + Next on page 1.
        self.assertTrue(adapter.send(
            _chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(calls[-1].get("buttons_style"), "list")
        self.assertEqual(calls[-1].get("buttons_page_size"), 10)
        page1 = [pair for row in calls[-1]["buttons"]
                 for pair in row]
        self.assertEqual(len(page1), 10)
        self.assertEqual(page1[0], ["B0", "cmd 0"])
        self.assertEqual(page1[8], ["B8", "cmd 8"])
        self.assertTrue(page1[9][1].startswith("wa_page "))
        session = next(iter(
            adapter._load_button_pages().values()))
        self.assertEqual(session["form"], "list")
        # <=3 stays native, byte-identical shape.
        self.assertTrue(adapter.send(
            _chat(), "small", buttons=_keyboard(3)).ok)
        self.assertNotIn("buttons_style", calls[-1])

    def test_native_nav_only_on_explicit_env(self):
        self.assertEqual(button_nav_form_from_env({}), "list")
        self.assertEqual(button_nav_form_from_env(
            {"NM_WA_BUTTON_NAV_FORM": "native"}), "native")
        with mock.patch.dict(os.environ,
                             {"NM_WA_BUTTON_NAV_FORM": "native"}):
            adapter, calls = _adapter(self._tmp.name)
            self.assertTrue(adapter.send(
                _chat(), "shop", buttons=_keyboard(44)).ok)
            self.assertNotIn("buttons_style", calls[-1])
            self.assertEqual(len(calls[-1]["buttons"][0]), 3)

    def test_help_and_arena_tap_depth_census(self):
        """Every help/arena-home item <=2 row-taps deep under
        the default form (page 1 = 1 tap, page 2 = Next + item).
        No reorder needed: help's last category and arena's
        passport door both land on page 2 at depth 2, and arena
        home (10 doors) is one whole list at depth 1."""
        from nomorals.arena.menus import MENUS
        from nomorals.social.chat.tgbot_buttons import (
            personal_buttons_for)

        form = button_nav_form_from_env({})
        self.assertEqual(form, "list")
        adapter, _calls = _adapter(self._tmp.name)
        keyboards = {
            "help": personal_buttons_for("help", "help"),
            "arena_home": [[(a.label, a.command)]
                           for a in MENUS["home"]["actions"]],
            "arena_play": [[(a.label, a.command)] for a in
                           MENUS["play_menu"]["actions"]],
            "arena_world": [[(a.label, a.command)] for a in
                            MENUS["world_menu"]["actions"]],
        }
        for name, keyboard in keyboards.items():
            flat = flatten_buttons(keyboard)
            self.assertTrue(flat, name)
            self.assertEqual(
                adapter._buttons_requested_form(keyboard), "list",
                name)
            pages = plan_pages(keyboard, form, overflow="paginate",
                               nav=True, nav_key="census")
            depth = {}
            for page in pages:
                for _label, data in page.buttons:
                    if not data.startswith("wa_page"):
                        # Taps to reach this item: one Next per
                        # page walked past, plus the item tap.
                        depth[data] = page.index
            self.assertEqual(set(depth), {d for _l, d in flat},
                             name)
            self.assertLessEqual(max(depth.values()), 2,
                                 f"{name}: {depth}")


class QueuedExactlyOnceTests(_EnvClean):
    def test_bridge_down_queued_non_retryable_exactly_one(self):
        adapter, _calls = _adapter(self._tmp.name, connected=False)
        first = adapter.send(_chat(), "hello", buttons=[])
        self.assertFalse(first.ok)
        self.assertTrue(first.queued)
        self.assertTrue(first.non_retryable)
        self.assertEqual(len(adapter.outbox.pending()), 1)
        # Retry layers re-entering the identical send: same
        # queued handle, still exactly one row.
        for _ in range(3):
            again = adapter.send(_chat(), "hello", buttons=[])
            self.assertTrue(again.queued)
            self.assertEqual(again.message_id, first.message_id)
        self.assertEqual(len(adapter.outbox.pending()), 1)
        # send_with_retry stops at exactly one attempt.
        result, attempts = send_with_retry(
            lambda: adapter.send(_chat(), "hello", buttons=[]),
            platform="whatsapp", sleep=lambda _s: None)
        self.assertEqual(attempts, 1)
        self.assertTrue(result.queued)
        self.assertEqual(len(adapter.outbox.pending()), 1)
        self.assertEqual(classify_send_error(first.error),
                         "terminal")
        # A different send still queues; flush delivers each once.
        adapter.send(_chat(), "other", buttons=[])
        self.assertEqual(len(adapter.outbox.pending()), 2)
        sent: list = []
        report = adapter.outbox.flush(
            lambda entry: sent.append(entry["text"]) or True)
        self.assertEqual(report["sent"], 2)
        self.assertEqual(sorted(sent), ["hello", "other"])
        self.assertEqual(adapter.outbox.pending(), [])

    def test_outbox_enqueue_dedupes_pending_identical(self):
        box = Outbox(str(Path(self._tmp.name) / "box.jsonl"))
        entry = {"kind": "text", "chat_id": JID, "text": "hi"}
        self.assertEqual(box.enqueue_once(entry), "queued")
        self.assertEqual(box.enqueue_once(dict(entry)), "deduped")
        self.assertFalse(box.enqueue(dict(entry)))
        self.assertEqual(box.pending_count(), 1)
        self.assertEqual(
            box.enqueue_once({**entry, "text": "yo"}), "queued")
        self.assertEqual(box.pending_count(), 2)


class DeliveryUnknownTests(_EnvClean):
    def test_unconfirmed_text_and_media_flagged(self):
        adapter, _calls = _adapter(self._tmp.name)
        adapter._send_cmd = (  # type: ignore[method-assign]
            lambda cmd, timeout=25.0: {
                "ok": False, "ambiguous": True,
                "error": "bridge response timeout"})
        text = adapter.send(_chat(), "ping", buttons=[])
        self.assertFalse(text.ok)
        self.assertTrue(text.delivery_unknown)
        self.assertEqual(text.error, UNCONFIRMED_SEND_ERROR)
        # Guarded repeat: still unknown, never re-dispatched.
        repeat = adapter.send(_chat(), "ping", buttons=[])
        self.assertTrue(repeat.delivery_unknown)
        image = Path(self._tmp.name) / "card.png"
        image.write_bytes(b"\x89PNG")
        media = adapter.send_media(
            _chat(), MediaRef(path=str(image), kind="image"),
            caption="card", buttons=[])
        self.assertTrue(media.delivery_unknown)
        # send_retry: exactly one attempt for unknown outcomes.
        calls = {"n": 0}

        def unknown():
            calls["n"] += 1
            return SendResult(
                ok=False, platform="whatsapp",
                error=UNCONFIRMED_SEND_ERROR,
                delivery_unknown=True)

        _result, attempts = send_with_retry(
            unknown, platform="whatsapp", sleep=lambda _s: None)
        self.assertEqual((attempts, calls["n"]), (1, 1))
        self.assertEqual(
            classify_send_error(UNCONFIRMED_SEND_ERROR),
            "terminal")

    def test_gateway_claim_left_in_flight(self):
        from nomorals.social.chat.gateway import ChatGateway
        from nomorals.social.chat.notification_ledger import (
            NotificationLedger)

        for flag in ("delivery_unknown", "queued"):
            with self.subTest(flag=flag):
                calls = {"n": 0}

                class _Adapter(ChatAdapter):
                    name = "whatsapp"

                    def run(self, handler):
                        pass

                    def send(self, chat, text, *, reply_to="",
                             buttons=None):
                        calls["n"] += 1
                        return SendResult(
                            ok=False, platform=self.name,
                            error="bridge ack unconfirmed",
                            **{flag: True})

                gw = ChatGateway(
                    adapters={"whatsapp": _Adapter()},
                    durable_outbox=False)
                gw.notification_ledger = NotificationLedger(None)
                chat = _chat()
                first = gw.send(
                    "whatsapp", chat, "✨ sparks ready",
                    system_notification=True,
                    notification_event_id=f"evt-{flag}",
                    notification_class="sparks")
                self.assertFalse(first.ok)
                self.assertTrue(getattr(first, flag))
                # Claim in flight: the identical notification is
                # suppressed, not failover-sent a second time.
                second = gw.send(
                    "whatsapp", chat, "✨ sparks ready",
                    system_notification=True,
                    notification_event_id=f"evt-{flag}",
                    notification_class="sparks")
                self.assertTrue(second.ok)
                self.assertTrue(
                    second.message_id.startswith("deduped:"))
                self.assertEqual(calls["n"], 1)

    def test_economy_claim_left_in_flight(self):
        from nomorals.community.economy_jobs import (
            run_economy_claim_tick_once)
        from nomorals.social.chat.group_surface import (
            GroupStore, GroupSurface)
        from nomorals.social.chat.notification_ledger import (
            NotificationLedger)

        now = time.time() - (time.time() % 86400) + 12 * 3600
        group = "telegram-bot:-100111"
        surface = GroupSurface(
            GroupStore(Path(self._tmp.name) / "g.json").load())
        surface.update_settings(group, economy_enabled=True)
        entry = surface.store.group(group)
        entry["members"]["7"] = {"user_id": "7", "name": "Ada",
                                 "username": "ada"}
        surface.store.save()
        econ = surface.economy
        econ.verify_member(group, "7")
        for _ in range(3):
            econ.record_activity(
                group, "7", "helpful_answer", now=now)
        sent: list = []

        def send(platform, chat, text, **_kw):
            sent.append(text)
            return SendResult(
                ok=False, platform=platform,
                error=UNCONFIRMED_SEND_ERROR,
                delivery_unknown=True)

        ledger = NotificationLedger(None)
        first = run_economy_claim_tick_once(
            surface=surface, now=now, send=send,
            notification_ledger=ledger)
        self.assertEqual(first.get("dm_in_flight"), 1)
        self.assertEqual(first["dm_failed"], 0)
        self.assertEqual(len(sent), 1)  # no aggregate duplicate
        # Second pass inside the claim lease: suppressed, the
        # card is not sent again on any surface.
        run_economy_claim_tick_once(
            surface=surface, now=now + 60, send=send,
            notification_ledger=ledger)
        self.assertEqual(len(sent), 1)


class PageSessionAtomicTests(_EnvClean):
    def test_save_bool_and_failed_save_mints_no_key(self):
        adapter, _calls = _adapter(self._tmp.name)
        self.assertTrue(adapter._save_button_pages({}))
        with mock.patch(
                "nomorals.social.chat.whatsapp.os.replace",
                side_effect=OSError("disk full")):
            self.assertFalse(adapter._save_button_pages({}))
            key = adapter._open_button_page_session(
                _chat(), "shop", _keyboard(44), "list")
            self.assertEqual(key, "")

    def test_concurrent_opens_keep_every_session(self):
        adapter, _calls = _adapter(self._tmp.name)
        keys: list = []
        lock = threading.Lock()

        def open_one(i):
            chat = ChatRef(
                platform="whatsapp",
                chat_id=f"23480{i}@s.whatsapp.net",
                kind=ChatKind.DM)
            key = adapter._open_button_page_session(
                chat, f"menu {i}", _keyboard(20), "list")
            with lock:
                keys.append(key)

        threads = [threading.Thread(target=open_one, args=(i,))
                   for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
        self.assertTrue(all(keys))
        self.assertEqual(len(set(keys)), 16)
        self.assertEqual(len(adapter._load_button_pages()), 16)


if __name__ == "__main__":
    unittest.main()
