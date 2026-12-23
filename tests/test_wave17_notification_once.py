"""Wave 17: exactly-once notifications (owner report 2026-12-23).

Stephanie's report: one sparks claim arrived on all three Telegram
surfaces plus the group (4 copies); a double-send duplicated/quoted
itself; Devon replied "say that again? i spaced" to her own system
notification.

Root causes pinned here:
* ``Notifier._deliver`` sent to EVERY resolved owner target (explicit
  ``platform:id`` targets passed the single-sender collapse untouched).
* No shared ledger existed, so surfaces/paths/processes could not see
  each other's deliveries.
* Own notifications echoed inbound as the owner account, bypassed the
  machine-chatter filter via the owner exemption, and reached the
  brain as conversation.

The contract: canonical event id / content fingerprint + atomic ledger
claim, exactly once per person+event, one preferred surface (owner
preference per class), one failover only on real failure, groups get
at most an aggregate summary (never the personal copy), and
``is_own_system_notification`` keeps Devon from answering herself.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from nomorals.agents.notifier import Notifier
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.notification_ledger import (
    NotificationLedger,
    canonical_event_key,
    classify_notification,
    content_fingerprint,
    is_own_system_notification,
    mark_system_notification,
    surface_preference,
)
from nomorals.storage.db import Database

OWNER_ID = "111"
GROUP_ID = "-100999"
SURFACES = ("telegram-personal", "telegram-bot", "telegram")


def _result(ok=True, name="x"):
    return SimpleNamespace(
        ok=ok, message_id=f"m-{name}" if ok else "",
        error="" if ok else "surface down")


class _Recorder:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def fn(self, name):
        def _send():
            self.calls.append(name)
            return _result(self.ok, name)
        return _send


class LedgerExactlyOnceTests(unittest.TestCase):
    def test_four_surfaces_one_event_one_delivery(self):
        ledger = NotificationLedger(None)
        rec = _Recorder()
        result = ledger.deliver_once(
            person=OWNER_ID, event_key="id:claim-1",
            notification_class="sparks",
            surfaces=[
                ("telegram", f"telegram:{OWNER_ID}", rec.fn("userbot")),
                ("telegram-bot", f"telegram-bot:{OWNER_ID}",
                 rec.fn("public")),
                ("telegram-personal", f"telegram-personal:{OWNER_ID}",
                 rec.fn("personal")),
                ("telegram-bot", f"telegram-bot:{GROUP_ID}",
                 rec.fn("group")),
            ])
        self.assertTrue(result.delivered)
        # Preferred surface only; group never got the personal copy.
        self.assertEqual(rec.calls, ["personal"])
        self.assertEqual(result.surface, "telegram-personal")
        skipped = [a for a in result.attempts if a["state"] == "skipped"]
        self.assertTrue(any("group" in a["error"] for a in skipped))
        self.assertTrue(any("already-delivered" in a["error"]
                            for a in skipped))

    def test_second_path_same_event_suppressed_not_retried(self):
        ledger = NotificationLedger(None)
        rec = _Recorder()
        key = canonical_event_key(event_id="claim-42",
                                  notification_class="sparks")
        first = ledger.deliver_once(
            person=OWNER_ID, event_key=key, notification_class="sparks",
            surfaces=[("telegram-personal",
                       f"telegram-personal:{OWNER_ID}", rec.fn("a"))])
        second = ledger.deliver_once(
            person=OWNER_ID, event_key=key, notification_class="sparks",
            surfaces=[("telegram", f"telegram:{OWNER_ID}", rec.fn("b")),
                      ("telegram-bot", f"telegram-bot:{GROUP_ID}",
                       rec.fn("group"))])
        self.assertTrue(first.delivered)
        self.assertFalse(second.delivered)
        self.assertTrue(second.suppressed)
        self.assertEqual(rec.calls, ["a"])

    def test_failure_failover_exactly_once(self):
        ledger = NotificationLedger(None)
        calls = []

        def fail(name):
            def _send():
                calls.append(name)
                return _result(False, name)
            return _send

        def ok(name):
            def _send():
                calls.append(name)
                return _result(True, name)
            return _send

        result = ledger.deliver_once(
            person=OWNER_ID, event_key="id:mine-1",
            notification_class="mining",
            surfaces=[
                ("telegram-personal", f"telegram-personal:{OWNER_ID}",
                 fail("personal")),
                ("telegram-bot", f"telegram-bot:{OWNER_ID}", ok("public")),
                ("telegram", f"telegram:{OWNER_ID}", ok("userbot")),
            ])
        self.assertTrue(result.delivered)
        self.assertEqual(calls, ["personal", "public"])

    def test_two_failures_exhaust_no_third_copy(self):
        ledger = NotificationLedger(None)
        calls = []

        def fail(name):
            def _send():
                calls.append(name)
                return _result(False, name)
            return _send

        result = ledger.deliver_once(
            person=OWNER_ID, event_key="id:mine-2",
            notification_class="mining",
            surfaces=[
                ("telegram-personal", f"telegram-personal:{OWNER_ID}",
                 fail("personal")),
                ("telegram-bot", f"telegram-bot:{OWNER_ID}",
                 fail("public")),
                ("telegram", f"telegram:{OWNER_ID}", fail("userbot")),
            ])
        self.assertFalse(result.delivered)
        self.assertEqual(calls, ["personal", "public"])
        # A later pass inside the backoff is still suppressed...
        retry = ledger.deliver_once(
            person=OWNER_ID, event_key="id:mine-2",
            notification_class="mining",
            surfaces=[("telegram", f"telegram:{OWNER_ID}",
                       fail("userbot"))])
        self.assertFalse(retry.delivered)
        self.assertEqual(calls, ["personal", "public"])
        # ...but after the backoff a fresh redelivery pass may claim.
        later = ledger.claim(
            person=OWNER_ID, event_key="id:mine-2",
            notification_class="mining", surface="telegram",
            now=time.time() + 3600)
        self.assertTrue(later.claimed)

    def test_concurrent_claims_elect_one_sender(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.db")
            ledgers = [NotificationLedger(path) for _ in range(8)]
            results = []
            barrier = threading.Barrier(8)

            def claim(ledger, surface):
                barrier.wait()
                results.append(ledger.claim(
                    person=OWNER_ID, event_key="id:race-1",
                    notification_class="sparks", surface=surface))

            threads = [
                threading.Thread(target=claim,
                                 args=(ledgers[i], SURFACES[i % 3]))
                for i in range(8)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            winners = [r for r in results if r.claimed]
            self.assertEqual(len(winners), 1)
            self.assertTrue(all(
                r.reason in ("in_flight", "already_delivered")
                for r in results if not r.claimed))

    def test_restart_ledger_still_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.db")
            rec = _Recorder()
            first = NotificationLedger(path).deliver_once(
                person=OWNER_ID, event_key="id:claim-restart",
                notification_class="sparks",
                surfaces=[("telegram-personal",
                           f"telegram-personal:{OWNER_ID}", rec.fn("a"))])
            self.assertTrue(first.delivered)
            # A brand-new ledger instance over the same file = restart
            # (or another process): still suppressed.
            second = NotificationLedger(path).deliver_once(
                person=OWNER_ID, event_key="id:claim-restart",
                notification_class="sparks",
                surfaces=[("telegram", f"telegram:{OWNER_ID}",
                           rec.fn("b"))])
            self.assertTrue(second.suppressed)
            self.assertEqual(rec.calls, ["a"])

    def test_fingerprint_window_and_quoted_resend(self):
        ledger = NotificationLedger(None)
        text = "🔔 **Daily claim**\n+50 sparks · balance 1,250"
        quoted = "> 🔔 **Daily claim**\n> +50 sparks · balance 1,250"
        self.assertEqual(content_fingerprint(text),
                         content_fingerprint(quoted))
        first = ledger.claim_outbound(scope=OWNER_ID, text=text,
                                      surface="telegram-personal")
        self.assertTrue(first.claimed)
        ledger.mark_delivered(first, message_id="m1")
        dup = ledger.claim_outbound(scope=OWNER_ID, text=quoted,
                                    surface="telegram")
        self.assertFalse(dup.claimed)
        self.assertEqual(dup.reason, "already_delivered")
        # After the window the same content is a new event.
        later = ledger.claim_outbound(
            scope=OWNER_ID, text=text, surface="telegram-personal",
            now=time.time() + 3600)
        self.assertTrue(later.claimed)

    def test_group_summary_separate_scope_once(self):
        ledger = NotificationLedger(None)
        personal = ledger.claim(
            person=OWNER_ID, event_key="id:claim-7",
            notification_class="sparks", surface="telegram-personal")
        self.assertTrue(personal.claimed)
        ledger.mark_delivered(personal, message_id="m1")
        summary = ledger.claim_group_summary(
            group_key=f"telegram-bot:{GROUP_ID}", event_key="id:claim-7",
            notification_class="sparks", surface="telegram-bot")
        self.assertTrue(summary.claimed)
        ledger.mark_delivered(summary, message_id="g1")
        again = ledger.claim_group_summary(
            group_key=f"telegram:{GROUP_ID}", event_key="id:claim-7",
            notification_class="sparks", surface="telegram")
        self.assertFalse(again.claimed)
        self.assertEqual(again.reason, "already_delivered")

    def test_owner_preference_per_class(self):
        prefs = {"mining": ["telegram-bot", "telegram-personal"],
                 "*": ["telegram-personal", "telegram-bot", "telegram"]}
        self.assertEqual(surface_preference("mining", prefs)[0],
                         "telegram-bot")
        self.assertEqual(surface_preference("sparks", prefs)[0],
                         "telegram-personal")
        ledger = NotificationLedger(None)
        rec = _Recorder()
        result = ledger.deliver_once(
            person=OWNER_ID, event_key="id:mine-pref",
            notification_class="mining", preferences=prefs,
            surfaces=[
                ("telegram-personal", f"telegram-personal:{OWNER_ID}",
                 rec.fn("personal")),
                ("telegram-bot", f"telegram-bot:{OWNER_ID}",
                 rec.fn("public")),
            ])
        self.assertEqual(result.surface, "telegram-bot")
        self.assertEqual(rec.calls, ["public"])

    def test_classification_of_audited_families(self):
        self.assertEqual(classify_notification("pulse", "Morning pulse"),
                         "pulse")
        self.assertEqual(
            classify_notification("system", "❌ job failed"), "failure")
        self.assertEqual(
            classify_notification("game", "⛏️ Mining claim"), "mining")
        self.assertEqual(
            classify_notification("game", "Daily claim +50 sparks"),
            "sparks")


class _FakeGateway:
    """Notifier-facing gateway double: 3 Telegram surfaces + group."""

    def __init__(self, fail_platforms=()):
        self.sent = []
        self.fail_platforms = set(fail_platforms)
        self.owner_sender_ids = {OWNER_ID}
        self.adapters = {}
        self.bot_first = False
        self.userbot_fallback = True

    def status(self):
        return {name: {"running_in_session": True} for name in SURFACES}

    def platforms_for_chat_id(self, chat_id):
        return list(SURFACES)

    def send(self, platform, chat, text, **kw):
        self.sent.append((platform, chat.chat_id, text, kw))
        if platform in self.fail_platforms:
            return SimpleNamespace(ok=False, message_id="",
                                   error="surface down")
        return SimpleNamespace(ok=True, message_id=f"m-{platform}",
                               error="")


def _notifier(gateway, db=None):
    if db is None:
        db = Database(":memory:")
        db.migrate()
    partner = SimpleNamespace(
        owner_chats=(
            f"telegram-personal:{OWNER_ID},telegram-bot:{OWNER_ID},"
            f"telegram:{OWNER_ID},telegram-bot:{GROUP_ID}"),
        owner_sender_ids=OWNER_ID)
    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(partner=partner), extras={})
    notifier = Notifier(ctx, gateway=gateway)
    notifier.observe_candidates = False
    return notifier, db


class NotifierExactlyOnceTests(unittest.TestCase):
    def test_claim_arrives_once_not_four_times(self):
        gateway = _FakeGateway()
        notifier, _db = _notifier(gateway)
        result = notifier.publish(
            "game", "Daily claim", "+50 sparks · balance 1,250",
            event_id="claim:2026-12-23:111", notification_class="sparks")
        self.assertTrue(result["delivered"])
        self.assertEqual(len(gateway.sent), 1)
        platform, chat_id, _text, kw = gateway.sent[0]
        self.assertEqual(platform, "telegram-personal")
        self.assertEqual(chat_id, OWNER_ID)
        # Marked as our own system notification on the way out.
        self.assertTrue(kw.get("system_notification"))
        self.assertTrue(kw.get("notification_event_id"))
        states = [a["state"] for a in result["attempts"]]
        self.assertEqual(states.count("sent"), 1)
        self.assertTrue(any(
            "group" in (a.get("error") or "")
            for a in result["attempts"]))
        self.assertTrue(any(
            "already-delivered" in (a.get("error") or "")
            for a in result["attempts"]))

    def test_same_event_second_publish_suppressed(self):
        gateway = _FakeGateway()
        notifier, db = _notifier(gateway)
        notifier.publish("game", "Daily claim", "+50 sparks",
                         event_id="claim:dup", notification_class="sparks")
        # A fresh Notifier instance (another path/process shape) over
        # the same database fires the same event again.
        other, _ = _notifier(gateway, db=db)
        result = other.publish(
            "game", "Daily claim", "+50 sparks",
            event_id="claim:dup", notification_class="sparks")
        self.assertTrue(result.get("deduped"))
        self.assertEqual(result["delivery_state"], "deduped")
        self.assertEqual(len(gateway.sent), 1)

    def test_preferred_failure_fails_over_once(self):
        gateway = _FakeGateway(fail_platforms={"telegram-personal"})
        notifier, _db = _notifier(gateway)
        result = notifier.publish(
            "game", "Mining claim", "⛏️ mined 12 sparks",
            event_id="mine:failover", notification_class="mining")
        self.assertTrue(result["delivered"])
        self.assertEqual([s[0] for s in gateway.sent],
                         ["telegram-personal", "telegram-bot"])

    def test_two_failures_no_third_surface(self):
        gateway = _FakeGateway(
            fail_platforms={"telegram-personal", "telegram-bot"})
        notifier, _db = _notifier(gateway)
        result = notifier.publish(
            "pulse", "Morning pulse", "your day at a glance",
            event_id="pulse:fail", notification_class="pulse")
        self.assertFalse(result["delivered"])
        self.assertEqual([s[0] for s in gateway.sent],
                         ["telegram-personal", "telegram-bot"])


class _FakeAdapter(ChatAdapter):
    def __init__(self, name):
        self.name = name
        self.sent = []
        self._me_id = "999000"

    def run(self, handler):
        pass

    def send(self, chat, text, *, reply_to="", **kw):
        self.sent.append((chat.chat_id, text))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m-{self.name}")


def _gateway(adapters=None, db=None):
    adapters = adapters or {name: _FakeAdapter(name) for name in SURFACES}
    return ChatGateway(adapters, db=db, durable_outbox=False,
                       owner_sender_ids={OWNER_ID})


def _inbound(text, *, platform="telegram", sender_id=OWNER_ID, meta=None):
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=OWNER_ID,
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="Stephanie",
        sender_id=sender_id, meta=dict(meta or {}))


class GatewayExactlyOnceTests(unittest.TestCase):
    def test_outbound_double_send_across_surfaces_suppressed(self):
        adapters = {name: _FakeAdapter(name) for name in SURFACES}
        gw = _gateway(adapters)
        text = "🔔 **Daily claim**\n+50 sparks · balance 1,250"
        first = gw.send("telegram-personal",
                        ChatRef("telegram-personal", OWNER_ID), text,
                        system_notification=True,
                        notification_class="sparks")
        second = gw.send("telegram-bot",
                         ChatRef("telegram-bot", OWNER_ID), text,
                         system_notification=True,
                         notification_class="sparks")
        quoted = gw.send("telegram", ChatRef("telegram", OWNER_ID),
                         "> " + text.replace("\n", "\n> "),
                         system_notification=True,
                         notification_class="sparks")
        self.assertTrue(first.ok)
        self.assertTrue(second.ok)  # already has it: success, no copy
        self.assertTrue(str(second.message_id).startswith("deduped")
                        or second.message_id == first.message_id)
        total_sent = sum(len(a.sent) for a in adapters.values())
        self.assertEqual(total_sent, 1)
        self.assertEqual(gw.stats["outbound_duplicates_suppressed"], 2)
        self.assertTrue(quoted.ok)

    def test_conversational_reply_never_deduped(self):
        adapters = {name: _FakeAdapter(name) for name in SURFACES}
        gw = _gateway(adapters)
        for _ in range(2):
            result = gw.send("telegram-personal",
                             ChatRef("telegram-personal", OWNER_ID),
                             "same words, real conversation",
                             fresh=True)
            self.assertTrue(result.ok)
        self.assertEqual(
            len(adapters["telegram-personal"].sent), 2)

    def test_own_notification_inbound_never_reaches_brain(self):
        gw = _gateway()
        seen = []
        gw._inbound = seen.append
        # The userbot copy: sender reads as the owner account, which
        # used to bypass every filter and become a "turn".
        gw._on_inbound(_inbound(
            "🔔 **Daily claim**\n+50 sparks · balance 1,250"))
        self.assertEqual(seen, [])
        self.assertEqual(
            gw.stats["own_system_notifications_ignored"], 1)
        # Stephanie's own words about sparks are still conversation.
        gw._on_inbound(_inbound("claimed 50 sparks, why so low?"))
        self.assertEqual(len(seen), 1)

    def test_broadcast_same_group_two_surfaces_once(self):
        adapters = {name: _FakeAdapter(name) for name in SURFACES}
        gw = _gateway(adapters)
        result = gw.broadcast(
            "telegram-bot",
            [ChatRef("telegram-bot", GROUP_ID, kind=ChatKind.GROUP),
             ChatRef("telegram", GROUP_ID, kind=ChatKind.GROUP)],
            "group summary: 12 claims today",
            pace_seconds=0, system_notification=True,
            notification_class="sparks")
        self.assertEqual(result["sent"], 1)
        total_sent = sum(len(a.sent) for a in adapters.values())
        self.assertEqual(total_sent, 1)


class OwnNotificationPredicateTests(unittest.TestCase):
    def test_meta_stamped(self):
        msg = _inbound("anything at all")
        mark_system_notification(msg, event_key="id:claim-1",
                                 notification_class="sparks")
        self.assertTrue(is_own_system_notification(msg))

    def test_economy_template_from_bot(self):
        msg = _inbound("⛏️ Mined 50 sparks · balance 1,250",
                       platform="telegram-bot", sender_id="999000",
                       meta={"sender_is_bot": True})
        self.assertTrue(is_own_system_notification(msg))

    def test_failure_banner_and_pulse(self):
        self.assertTrue(is_own_system_notification(
            _inbound("🚨 **Job failed**\nbackup exited 1",
                     meta={"own_message": True})))
        self.assertTrue(is_own_system_notification(
            _inbound("🌅 **Morning pulse**\nyour day",
                     meta={"sender_is_bot": True})))

    def test_human_words_stay_conversation(self):
        self.assertFalse(is_own_system_notification(
            _inbound("claimed 50 sparks, why so low?")))
        self.assertFalse(is_own_system_notification(
            _inbound("did the morning pulse send?")))
        self.assertFalse(is_own_system_notification(
            _inbound("say that again? i spaced")))

    def test_ledger_fingerprint_recognition(self):
        ledger = NotificationLedger(None)
        claim = ledger.claim_outbound(
            scope=OWNER_ID, text="+50 sparks · balance 1,250",
            surface="telegram-personal")
        ledger.mark_delivered(claim, message_id="m1")
        msg = _inbound("+50 sparks · balance 1,250")
        self.assertTrue(is_own_system_notification(msg, ledger=ledger))


if __name__ == "__main__":
    unittest.main()
