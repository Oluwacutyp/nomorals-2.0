"""Wave 82 breaker root-fixes (fake legs only).

1. Nav isolation: a page session belongs to the member whose
   turn opened it — another member of the same group cannot
   walk/read it by tap or typed key; ownerless sessions are
   plain-word walkable in DM only, never claimed in a group.
2. Plain-word page movement: "next" / "back" / "page 3" typed
   in chat walk the owner's freshest session from its current
   page; stale sessions and out-of-range moves fall through as
   conversation.
3. delivery_unknown expiry/reconciliation: unknown is its own
   ledger state with a deadline — no lease takeover duplicate
   inside it, exactly one reconciliation claim after it, a
   second unknown exhausts, evidence reconciles early, and a
   sweep expires rows nobody re-claims.
4. Dedupe intent identity: producer intent names (not payload)
   key WA outbox + gateway lane/durable dedupe — distinct
   intents with identical payloads both deliver, one intent
   re-rendered dedupes.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from nomorals.social.chat.base import (
    ChatAdapter, ChatKind, ChatMessage, ChatRef, SendResult)
from nomorals.social.chat.button_pagination import parse_plain_nav
from nomorals.social.chat.notification_ledger import (
    STATE_UNKNOWN, NotificationLedger)
from nomorals.social.chat.whatsapp import Outbox, WhatsAppAdapter

GROUP = "120363@g.us"
ADA = "234801@s.whatsapp.net"
BOLA = "234802@s.whatsapp.net"


def _group() -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=GROUP,
                   kind=ChatKind.GROUP)


def _keyboard(count: int) -> list:
    return [[(f"B{i}", f"cmd {i}")] for i in range(count)]


class _EnvClean(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def adapter(self):
        adapter = WhatsAppAdapter(
            outbox_dir=str(Path(self._tmp.name) / "outbox"))
        calls: list = []

        def fake_send_cmd(cmd, timeout=25.0):
            calls.append(dict(cmd))
            style = cmd.get("buttons_style")
            return {"ok": True, "message_id": "M1",
                    "buttons_form": style if style in (
                        "list", "text") else "interactive"}

        adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
        adapter.connected.set()
        return adapter, calls

    def open_owned(self, adapter, chat, owner):
        adapter._last_sender[str(chat.chat_id)] = owner
        key = adapter._open_button_page_session(
            chat, "Ada shop\nbalance 50", _keyboard(44), "list")
        self.assertTrue(key)
        return key

    def message(self, chat, text, sender):
        return ChatMessage(chat=chat, incoming=True, text=text,
                           sender_id=sender)


class PlainNavParseTests(unittest.TestCase):
    def test_plain_words(self):
        self.assertEqual(parse_plain_nav("next"), ("next", 0))
        self.assertEqual(parse_plain_nav(" Next page! "),
                         ("next", 0))
        self.assertEqual(parse_plain_nav("/back"), ("back", 0))
        self.assertEqual(parse_plain_nav("previous"),
                         ("back", 0))
        self.assertEqual(parse_plain_nav("page 3"), ("page", 3))
        self.assertEqual(parse_plain_nav("go to page 12"),
                         ("page", 12))

    def test_conversation_is_not_navigation(self):
        for text in ("next week please", "back to work",
                     "page", "page 0", "the next one", ""):
            self.assertIsNone(parse_plain_nav(text), text)


class NavIsolationTests(_EnvClean):
    def test_other_member_cannot_walk_owned_session(self):
        adapter, calls = self.adapter()
        key = self.open_owned(adapter, _group(), ADA)
        # Typed/tapped key from Bola: refused, nothing rendered.
        self.assertFalse(adapter._send_button_page(
            _group(), key, 2, sender_id=BOLA))
        self.assertEqual(calls, [])
        # The owner walks it.
        self.assertTrue(adapter._send_button_page(
            _group(), key, 2, sender_id=ADA))
        self.assertEqual(len(calls), 1)
        session = adapter._load_button_pages()[key]
        self.assertEqual(session["current_page"], 2)
        self.assertEqual(session["owner_sender"], ADA)

    def test_plain_next_only_for_owner(self):
        adapter, calls = self.adapter()
        self.open_owned(adapter, _group(), ADA)
        handled: list = []
        # Bola typing "next" is conversation, not Ada's menu.
        self.assertFalse(adapter._handle_page_nav(
            self.message(_group(), "next", BOLA),
            handled.append))
        adapter._wait_nav_idle()
        self.assertEqual(calls, [])
        # Ada typing "next" walks to page 2, then "back" to 1,
        # then "page 3" absolute — current page tracked.
        for word, page in (("next", 2), ("next", 3),
                           ("back", 2), ("page 4", 4)):
            self.assertTrue(adapter._handle_page_nav(
                self.message(_group(), word, ADA),
                handled.append), word)
            self.assertTrue(adapter._wait_nav_idle())
            session = next(iter(
                adapter._load_button_pages().values()))
            self.assertEqual(session["current_page"], page, word)
        self.assertEqual(handled, [])

    def test_plain_next_out_of_range_and_stale_fall_through(self):
        adapter, calls = self.adapter()
        key = self.open_owned(adapter, _group(), ADA)
        # Back from page 1: nowhere to go — conversation.
        self.assertFalse(adapter._handle_page_nav(
            self.message(_group(), "back", ADA), lambda m: None))
        # Stale session (past the plain-word window): "next"
        # is conversation again even for the owner.
        sessions = adapter._load_button_pages()
        sessions[key]["updated"] = time.time() - 3600
        adapter._save_button_pages(sessions)
        self.assertFalse(adapter._handle_page_nav(
            self.message(_group(), "next", ADA), lambda m: None))
        adapter._wait_nav_idle()
        self.assertEqual(calls, [])

    def test_ownerless_group_session_not_plain_claimed(self):
        adapter, calls = self.adapter()
        adapter._last_sender.pop(GROUP, None)
        key = adapter._open_button_page_session(
            _group(), "group menu", _keyboard(44), "list")
        self.assertTrue(key)
        self.assertFalse(adapter._handle_page_nav(
            self.message(_group(), "next", ADA), lambda m: None))
        adapter._wait_nav_idle()
        self.assertEqual(calls, [])
        # DM ownerless: the chat itself is the isolation.
        dm = ChatRef(platform="whatsapp", chat_id=ADA,
                     kind=ChatKind.DM)
        adapter._last_sender.pop(ADA, None)
        self.assertTrue(adapter._open_button_page_session(
            dm, "dm menu", _keyboard(44), "list"))
        self.assertTrue(adapter._handle_page_nav(
            self.message(dm, "next", ADA), lambda m: None))
        self.assertTrue(adapter._wait_nav_idle())
        self.assertEqual(len(calls), 1)


class DeliveryUnknownLedgerTests(unittest.TestCase):
    def test_unknown_withholds_then_one_reconciliation(self):
        ledger = NotificationLedger(None)
        claim = ledger.claim(person="p", event_key="id:e1",
                             now=1000.0)
        self.assertEqual(
            ledger.mark_unknown(claim, error="ack lost",
                                now=1000.0), STATE_UNKNOWN)
        # Past the old 120s lease, still inside the unknown
        # deadline: NO takeover duplicate.
        again = ledger.claim(person="p", event_key="id:e1",
                             now=1000.0 + 300)
        self.assertFalse(again.claimed)
        self.assertEqual(again.reason, "delivery_unknown")
        # Past the deadline: exactly one reconciliation claim.
        recon = ledger.claim(person="p", event_key="id:e1",
                             now=1000.0 + 901)
        self.assertTrue(recon.claimed)
        self.assertTrue(recon.failover)
        self.assertEqual(recon.attempts, 2)
        # Second unknown expiry exhausts — never loops.
        ledger.mark_unknown(recon, now=2000.0)
        third = ledger.claim(person="p", event_key="id:e1",
                             now=2000.0 + 901)
        self.assertFalse(third.claimed)
        self.assertEqual(third.reason, "exhausted")

    def test_reconcile_from_evidence(self):
        ledger = NotificationLedger(None)
        claim = ledger.claim(person="p", event_key="id:e2",
                             now=1000.0)
        ledger.mark_unknown(claim, now=1000.0)
        self.assertEqual(ledger.reconcile_unknown(
            person="p", event_key="id:e2", delivered=True,
            message_id="M9", now=1100.0), "delivered")
        again = ledger.claim(person="p", event_key="id:e2",
                             now=1200.0)
        self.assertEqual(again.reason, "already_delivered")
        self.assertEqual(again.message_id, "M9")
        # No-trace evidence opens the one failover immediately.
        claim = ledger.claim(person="p", event_key="id:e3",
                             now=1000.0)
        ledger.mark_unknown(claim, now=1000.0)
        self.assertEqual(ledger.reconcile_unknown(
            person="p", event_key="id:e3", delivered=False,
            now=1100.0), "failed")
        self.assertTrue(ledger.claim(
            person="p", event_key="id:e3", now=1101.0).claimed)

    def test_sweep_expires_unreclaimed_unknown(self):
        ledger = NotificationLedger(None)
        claim = ledger.claim(person="p", event_key="id:e4",
                             now=1000.0)
        ledger.mark_unknown(claim, now=1000.0)
        self.assertEqual(
            ledger.sweep_expired_unknown(now=1500.0),
            {"failed": 0, "exhausted": 0})
        self.assertEqual(
            ledger.sweep_expired_unknown(now=1000.0 + 901),
            {"failed": 1, "exhausted": 0})
        # Failover claimable after the sweep.
        self.assertTrue(ledger.claim(
            person="p", event_key="id:e4", now=2000.0).claimed)

    def test_deliver_once_unknown_no_failover(self):
        ledger = NotificationLedger(None)
        sent: list = []

        def unknown_send():
            sent.append(1)
            return SendResult(ok=False, platform="whatsapp",
                              error="ack lost",
                              delivery_unknown=True)

        result = ledger.deliver_once(
            person="p", event_key="id:e5",
            surfaces=[("whatsapp", "whatsapp:1", unknown_send),
                        ("telegram", "telegram:2", unknown_send)])
        self.assertTrue(result.suppressed)
        self.assertEqual(len(sent), 1)  # second surface withheld
        row = ledger._row("p", "id:e5")
        self.assertEqual(row["state"], STATE_UNKNOWN)


class IntentDedupeTests(_EnvClean):
    def test_wa_outbox_intent_identity(self):
        box = Outbox(str(Path(self._tmp.name) / "wa.jsonl"))
        base = {"kind": "text", "chat_id": ADA, "text": "claim!"}
        # Distinct intents, identical payload: BOTH queue.
        self.assertEqual(box.enqueue_once(
            {**base, "intent_id": "evt-1"}), "queued")
        self.assertEqual(box.enqueue_once(
            {**base, "intent_id": "evt-2"}), "queued")
        # Same intent, re-rendered payload: dedupes.
        self.assertEqual(box.enqueue_once(
            {**base, "intent_id": "evt-1", "text": "claim ✨",
             "buttons_form": "list"}), "deduped")
        # No intent: payload identity still guards retries.
        self.assertEqual(box.enqueue_once(dict(base)), "queued")
        self.assertEqual(box.enqueue_once(dict(base)), "deduped")
        self.assertEqual(box.pending_count(), 3)

    def test_gateway_durable_intent_retry_no_twin(self):
        from nomorals.social.chat.gateway import ChatGateway
        from nomorals.storage.db import Database

        calls: list = []

        class _Adapter(ChatAdapter):
            name = "whatsapp"

            def run(self, handler):
                pass

            def send(self, chat, text, *, reply_to="",
                     buttons=None, intent_id=""):
                calls.append((text, intent_id))
                return SendResult(ok=True, platform=self.name,
                                  message_id="M1")

        db = Database(":memory:")
        db.migrate()
        gw = ChatGateway(adapters={"whatsapp": _Adapter()},
                         db=db, durable_outbox=True)
        chat = ChatRef(platform="whatsapp", chat_id=ADA,
                       kind=ChatKind.DM)
        first = gw.send("whatsapp", chat, "sparks ready",
                        system_notification=True,
                        notification_event_id="evt-9",
                        notification_class="sparks")
        self.assertTrue(first.ok, first.error)
        # Retry of the SAME intent (even re-rendered) returns
        # the stored verdict; the adapter is not re-entered.
        retry = gw.send("whatsapp", chat, "sparks ready ✨",
                        system_notification=True,
                        notification_event_id="evt-9",
                        notification_class="sparks")
        self.assertTrue(retry.ok)
        self.assertEqual(len(calls), 1)
        # A distinct intent with identical text delivers.
        other = gw.send("whatsapp", chat, "sparks ready",
                        system_notification=True,
                        notification_event_id="evt-10",
                        notification_class="sparks")
        self.assertTrue(other.ok, other.error)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
