"""Wave 81 breaker slice C: stuck delivery_unknown expiry/escalation.

Ack-lost must not sit unnamed forever, must not be silently
dropped, and must not be blind-resent when a lease/window expires:
it gets a named state with age+reason, a named escalation to the
owner after a bounded wait, and an owner/reconciler resolution.
Honest delivered/failed verdicts are preserved throughout.
"""

from __future__ import annotations

import json
import time
import unittest
from types import SimpleNamespace

from nomorals.social.chat.base import ChatRef, SendResult
from nomorals.social.chat.notification_ledger import (
    STATE_DELIVERY_UNKNOWN,
    STATE_DELIVERY_UNKNOWN_ESCALATED,
    STATE_QUEUED,
    NotificationLedger,
    deliver_pending_sparks,
)
from nomorals.social.chat.outbox import Outbox
from nomorals.social.chat.send_retry import (
    DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS,
    classify_send_outcome,
    send_with_retry,
)
from nomorals.storage.db import Database

UNKNOWN_ERROR = ("bridge ack unconfirmed after dispatch — held, "
                 "not re-sent (a duplicate is worse than a held send)")
QUEUED_ERROR = "bridge down — queued for delivery on reconnect"


def _unknown_result():
    return SendResult(ok=False, platform="whatsapp",
                      error=UNKNOWN_ERROR, delivery_unknown=True)


def _queued_result():
    return SendResult(ok=False, platform="whatsapp",
                      error=QUEUED_ERROR, queued=True,
                      message_id="wa-queued-1")


class LedgerUnknownTests(unittest.TestCase):
    def test_ack_lost_named_never_takeover_then_escalates_once(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        calls = []

        def send_unknown():
            calls.append("wa")
            return _unknown_result()

        def send_failover():
            calls.append("failover")
            return SendResult(ok=True, platform="telegram",
                              message_id="m2")

        result = ledger.deliver_once(
            person="owner", event_key="id:evt-1",
            notification_class="sparks",
            surfaces=[("whatsapp", "whatsapp:1", send_unknown),
                      ("telegram-bot", "telegram-bot:2",
                       send_failover)],
            preferences=["whatsapp", "telegram-bot"], now=t0)
        self.assertFalse(result.delivered)
        self.assertTrue(result.delivery_unknown)
        self.assertEqual(result.state, STATE_DELIVERY_UNKNOWN)
        self.assertEqual(calls, ["wa"])  # no failover copy

        # Lease expiry (120s) is NOT reconciliation: a later claim
        # must not take over and blind-resend a maybe-live send.
        later = ledger.claim(
            person="owner", event_key="id:evt-1",
            surface="telegram-bot", now=t0 + 121)
        self.assertFalse(later.claimed)
        self.assertEqual(later.reason, STATE_DELIVERY_UNKNOWN)
        self.assertEqual(later.state, STATE_DELIVERY_UNKNOWN)
        self.assertIn("ack unconfirmed", later.error)
        self.assertGreaterEqual(later.age_s, 121)
        self.assertEqual(
            later.escalate_at,
            t0 + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS)

        # Named stuck surface: age + reason, before escalation.
        stuck = ledger.stuck_deliveries(now=t0 + 121)
        self.assertEqual(len(stuck), 1)
        self.assertEqual(stuck[0]["state"], STATE_DELIVERY_UNKNOWN)
        self.assertIn("ack unconfirmed", stuck[0]["reason"])
        self.assertGreaterEqual(stuck[0]["age_s"], 121)
        self.assertFalse(stuck[0]["escalated"])

        # Expiry escalates to the owner exactly once (the sweep is
        # the notify-once list); it never frees a resend.
        due = t0 + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS + 1
        escalated = ledger.escalate_stale_delivery_unknown(now=due)
        self.assertEqual(len(escalated), 1)
        self.assertEqual(escalated[0]["state"],
                         STATE_DELIVERY_UNKNOWN_ESCALATED)
        self.assertTrue(escalated[0]["escalated"])
        self.assertEqual(
            ledger.escalate_stale_delivery_unknown(now=due + 60), [])
        after = ledger.claim(
            person="owner", event_key="id:evt-1",
            surface="telegram-bot", now=due + 3600)
        self.assertFalse(after.claimed)
        self.assertEqual(after.reason,
                         STATE_DELIVERY_UNKNOWN_ESCALATED)
        self.assertEqual(calls, ["wa"])

        # Owner/reconciler verdict: it did land -> delivered,
        # honestly and terminally.
        self.assertEqual(
            ledger.resolve_delivery_unknown(
                "owner", "id:evt-1", delivered=True,
                message_id="m-orig", now=due + 3700),
            "delivered")
        final = ledger.claim(
            person="owner", event_key="id:evt-1",
            surface="telegram-bot", now=due + 3800)
        self.assertFalse(final.claimed)
        self.assertEqual(final.reason, "already_delivered")
        self.assertEqual(final.message_id, "m-orig")
        self.assertEqual(ledger.stuck_deliveries(now=due + 3800), [])

    def test_resolve_not_delivered_opens_exactly_one_failover(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        ledger.deliver_once(
            person="owner", event_key="id:evt-2",
            surfaces=[("whatsapp", "whatsapp:1", _unknown_result)],
            now=t0)
        self.assertEqual(
            ledger.resolve_delivery_unknown(
                "owner", "id:evt-2", delivered=False, now=t0 + 400),
            "failed")
        claim = ledger.claim(person="owner", event_key="id:evt-2",
                             surface="telegram-bot", now=t0 + 401)
        self.assertTrue(claim.claimed)
        self.assertTrue(claim.failover)
        # The failover claim itself is exclusive.
        rival = ledger.claim(person="owner", event_key="id:evt-2",
                             surface="whatsapp", now=t0 + 402)
        self.assertFalse(rival.claimed)
        self.assertEqual(rival.reason, "in_flight")

    def test_queued_named_and_fingerprint_expiry_never_resends(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        result = ledger.deliver_once(
            person="owner", event_key="fp:abc123",
            surfaces=[("whatsapp", "whatsapp:1", _queued_result)],
            window_seconds=180.0, now=t0)
        self.assertTrue(result.queued)
        self.assertEqual(result.state, STATE_QUEUED)
        # Fingerprint window passing must not reclassify a queued
        # (bridge-down, will land once) send as a fresh event.
        later = ledger.claim(
            person="owner", event_key="fp:abc123",
            surface="telegram-bot", window_seconds=180.0,
            now=t0 + 10_000)
        self.assertFalse(later.claimed)
        self.assertIn(later.reason,
                      ("queued_escalated", STATE_QUEUED))
        # Prune must not silently drop the stuck row either.
        ledger.prune(now=t0 + 90 * 86400)
        still = ledger.claim(
            person="owner", event_key="fp:abc123",
            surface="telegram-bot", window_seconds=180.0,
            now=t0 + 90 * 86400)
        self.assertFalse(still.claimed)
        self.assertEqual(
            len(ledger.stuck_deliveries(now=t0 + 90 * 86400)), 1)

    def test_raised_unknown_withholds_failover(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        calls = []

        class _AckLost(Exception):
            delivery_unknown = True

        def boom():
            calls.append("wa")
            raise _AckLost(UNKNOWN_ERROR)

        def failover():
            calls.append("failover")
            return SendResult(ok=True, platform="telegram")

        result = ledger.deliver_once(
            person="owner", event_key="id:evt-3",
            surfaces=[("whatsapp", "whatsapp:1", boom),
                      ("telegram-bot", "telegram-bot:2", failover)],
            preferences=["whatsapp", "telegram-bot"], now=t0)
        self.assertTrue(result.delivery_unknown)
        self.assertEqual(calls, ["wa"])

    def test_honest_delivered_and_failed_preserved(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        ok = ledger.deliver_once(
            person="owner", event_key="id:ok",
            surfaces=[("whatsapp", "whatsapp:1",
                       lambda: SendResult(ok=True, platform="whatsapp",
                                          message_id="m1"))],
            now=t0)
        self.assertTrue(ok.delivered)
        self.assertEqual(ok.state, "delivered")
        again = ledger.claim(person="owner", event_key="id:ok",
                             surface="telegram-bot",
                             now=t0 + 100_000)
        self.assertEqual(again.reason, "already_delivered")

        calls = []

        def fail():
            calls.append(1)
            return SendResult(ok=False, platform="whatsapp",
                              error="400 chat not found")

        def failover():
            calls.append(2)
            return SendResult(ok=True, platform="telegram",
                              message_id="m2")

        failed_then = ledger.deliver_once(
            person="owner", event_key="id:fail",
            surfaces=[("whatsapp", "whatsapp:1", fail),
                      ("telegram-bot", "telegram-bot:2", failover)],
            preferences=["whatsapp", "telegram-bot"], now=t0)
        self.assertTrue(failed_then.delivered)
        self.assertEqual(calls, [1, 2])  # one real failover, as before
        self.assertEqual(ledger.stuck_deliveries(now=t0), [])


    def test_pending_sparks_ack_lost_not_released_for_resend(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        ledger.queue_pending(
            person_key="7", dm_id="42", group_scope="g1",
            event_keys=["id:sparks-1"], text="sparks ready",
            now=t0)
        calls = []

        def send(platform, chat, text, **_kw):
            calls.append(text)
            return _unknown_result()

        first = deliver_pending_sparks(
            ledger, dm_id="42", send=send, now=t0)
        self.assertEqual(first["held"], 1)
        self.assertEqual(first["delivered"], 0)
        # Next Start, long past every lease: still no resend.
        second = deliver_pending_sparks(
            ledger, dm_id="42", send=send, now=t0 + 100_000)
        self.assertEqual(second["held"], 1)
        self.assertEqual(len(calls), 1)
        stuck = ledger.stuck_deliveries(now=t0 + 100_000)
        self.assertEqual(len(stuck), 1)
        self.assertIn(stuck[0]["state"],
                      (STATE_DELIVERY_UNKNOWN,
                       STATE_DELIVERY_UNKNOWN_ESCALATED))


class OutboxUnknownTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.outbox = Outbox(self.db)
        self.chat = ChatRef(platform="whatsapp", chat_id="1")

    def test_receipt_names_unknown_age_reason_and_escalation(self):
        job_id = self.outbox.submit(
            platform="whatsapp", chat=self.chat, text="sparks",
            idempotency_key="k-unknown")
        t0 = time.time()
        calls = []

        def send(payload):
            calls.append(payload["text"])
            return _unknown_result()

        outcomes = self.outbox.deliver_chat(
            self.chat.key, "whatsapp", send, now=t0)
        self.assertEqual(outcomes[0]["state"], "delivery_unknown")
        self.assertEqual(outcomes[0]["escalate_at"],
                         t0 + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS)

        # Receipt must not lie "sent" for a handed-off unknown.
        rows = self.outbox.receipts(chat_key=self.chat.key,
                                    now=t0 + 60)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["state"], "delivery_unknown")
        self.assertTrue(rows[0]["delivery_unknown"])
        self.assertIn("ack unconfirmed", rows[0]["error"])
        self.assertIn("ack unconfirmed", rows[0]["reason"])
        self.assertGreaterEqual(rows[0]["age_s"], 60)
        self.assertFalse(rows[0]["escalated"])

        stored = self.outbox.job_result(job_id, now=t0 + 60)
        self.assertFalse(stored["ok"])
        self.assertEqual(stored["state"], "delivery_unknown")
        self.assertGreaterEqual(stored["age_s"], 60)

        # Retry/resubmit + restart resume: same row, no second send.
        restarted = Outbox(self.db)
        self.assertEqual(
            restarted.submit(platform="whatsapp", chat=self.chat,
                             text="sparks",
                             idempotency_key="k-unknown"),
            job_id)
        self.assertEqual(
            restarted.deliver_chat(self.chat.key, "whatsapp", send,
                                   now=t0 + 120), [])
        self.assertEqual(calls, ["sparks"])

        # Expiry: escalate exactly once, surfaced with age/reason;
        # still never resent or dropped.
        due = t0 + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS + 5
        escalated = restarted.escalate_stale_delivery_unknown(now=due)
        self.assertEqual([r["id"] for r in escalated], [job_id])
        self.assertEqual(escalated[0]["state"],
                         "delivery_unknown_escalated")
        self.assertTrue(escalated[0]["escalated"])
        self.assertEqual(
            restarted.escalate_stale_delivery_unknown(now=due + 60),
            [])
        stuck = restarted.stuck_deliveries(now=due + 60)
        self.assertEqual([r["id"] for r in stuck], [job_id])
        self.assertEqual(
            restarted.deliver_chat(self.chat.key, "whatsapp", send,
                                   now=due + 60), [])
        self.assertEqual(calls, ["sparks"])

        # Resolution is honest and terminal.
        resolved = restarted.resolve_delivery_unknown(
            job_id, delivered=True, message_id="m-orig", now=due + 70)
        self.assertEqual(resolved["state"], "sent")
        self.assertTrue(restarted.job_result(job_id)["ok"])
        self.assertEqual(restarted.stuck_deliveries(now=due + 70), [])
        self.assertEqual(
            restarted.receipts(chat_key=self.chat.key,
                               now=due + 70)[0]["state"], "sent")

    def test_bridge_down_queued_copy_exactly_once_and_escalates(self):
        job_id = self.outbox.submit(
            platform="whatsapp", chat=self.chat, text="hello",
            idempotency_key="k-queued")
        t0 = time.time()
        calls = []

        def send(payload):
            calls.append(payload["text"])
            return _queued_result()

        self.outbox.deliver_chat(self.chat.key, "whatsapp", send,
                                 now=t0)
        # Retry layers re-entering: same key, same row, one dispatch
        # into the adapter outbox — no bridge-down twin.
        for _ in range(3):
            self.assertEqual(
                self.outbox.submit(platform="whatsapp",
                                   chat=self.chat, text="hello",
                                   idempotency_key="k-queued"),
                job_id)
            self.outbox.deliver_chat(self.chat.key, "whatsapp", send,
                                     now=t0 + 10)
        self.assertEqual(calls, ["hello"])
        row = self.outbox.receipts(chat_key=self.chat.key,
                                   now=t0 + 10)[0]
        self.assertEqual(row["state"], "queued")
        self.assertTrue(row["queued"])
        due = t0 + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS + 1
        escalated = self.outbox.escalate_stale_delivery_unknown(
            now=due)
        self.assertEqual(escalated[0]["state"], "queued_escalated")
        # Owner confirms it never landed: honest failed, no resend.
        resolved = self.outbox.resolve_delivery_unknown(
            job_id, delivered=False, now=due + 1)
        self.assertEqual(resolved["state"], "failed_terminal")
        self.assertFalse(self.outbox.job_result(job_id)["ok"])
        self.assertEqual(calls, ["hello"])

    def test_flag_stripped_unknown_string_not_failed_terminal(self):
        # A string-only caller lost the flag; the named error must
        # still park as delivery_unknown, not dead-letter as a
        # clean terminal failure (which would invite a resend).
        self.outbox.submit(platform="whatsapp", chat=self.chat,
                           text="ping", idempotency_key="k-string")
        t0 = time.time()
        outcomes = self.outbox.deliver_chat(
            self.chat.key, "whatsapp",
            lambda payload: SendResult(ok=False, platform="whatsapp",
                                       error=UNKNOWN_ERROR),
            now=t0)
        self.assertEqual(outcomes[0]["state"], "delivery_unknown")
        self.assertTrue(outcomes[0]["delivery_unknown"])
        row = self.outbox.receipts(chat_key=self.chat.key, now=t0)[0]
        self.assertEqual(row["state"], "delivery_unknown")

    def test_legacy_unknown_row_escalates_from_updated_at(self):
        job_id = self.outbox.submit(
            platform="whatsapp", chat=self.chat, text="old",
            idempotency_key="k-legacy")
        t0 = time.time()
        self.outbox.deliver_chat(
            self.chat.key, "whatsapp",
            lambda payload: _unknown_result(), now=t0)
        # Simulate a pre-slice-C row: flags+state only, no
        # unknown_since/escalate_at, updated long ago.
        legacy = {"message_id": "", "state": "delivery_unknown",
                  "delivery_unknown": True, "queued": False,
                  "error": UNKNOWN_ERROR}
        self.db.execute(
            "UPDATE work_queue SET result = ?, updated_at = ? "
            "WHERE id = ?",
            (json.dumps(legacy), t0 - 10_000, job_id))
        escalated = self.outbox.escalate_stale_delivery_unknown(
            now=t0)
        self.assertEqual([r["id"] for r in escalated], [job_id])
        self.assertGreaterEqual(escalated[0]["age_s"], 10_000)

    def test_honest_sent_and_failed_receipts_unchanged(self):
        self.outbox.submit(platform="whatsapp", chat=self.chat,
                           text="ok", idempotency_key="k-ok")
        t0 = time.time()
        self.outbox.deliver_chat(
            self.chat.key, "whatsapp",
            lambda p: SendResult(ok=True, platform="whatsapp",
                                 message_id="m1"), now=t0)
        chat2 = ChatRef(platform="whatsapp", chat_id="2")
        self.outbox.submit(platform="whatsapp", chat=chat2,
                           text="bad", idempotency_key="k-bad")
        self.outbox.deliver_chat(
            chat2.key, "whatsapp",
            lambda p: SendResult(ok=False, platform="whatsapp",
                                 error="400 chat not found"),
            now=time.time())
        rows = {r["chat_key"]: r for r in
                self.outbox.receipts(now=t0 + 100_000)}
        self.assertEqual(rows[self.chat.key]["state"], "sent")
        self.assertEqual(rows[chat2.key]["state"], "failed_terminal")
        self.assertEqual(self.outbox.stuck_deliveries(
            now=t0 + 100_000), [])
        self.assertEqual(self.outbox.escalate_stale_delivery_unknown(
            now=t0 + 100_000), [])


class SendRetryOutcomeTests(unittest.TestCase):
    def test_named_outcome_classification(self):
        self.assertEqual(classify_send_outcome(_unknown_result()),
                         "delivery_unknown")
        self.assertEqual(classify_send_outcome(_queued_result()),
                         "queued")
        self.assertEqual(classify_send_outcome(UNKNOWN_ERROR),
                         "delivery_unknown")
        self.assertEqual(classify_send_outcome(QUEUED_ERROR),
                         "queued")
        self.assertEqual(
            classify_send_outcome(SendResult(
                ok=True, platform="whatsapp", message_id="m")),
            "delivered")
        self.assertEqual(classify_send_outcome("400 chat not found"),
                         "failed_terminal")
        self.assertEqual(classify_send_outcome("503 unavailable"),
                         "failed_transient")

    def test_duck_typed_unknown_result_not_retried(self):
        calls = []

        def send():
            calls.append(1)
            return SimpleNamespace(
                ok=False, error=UNKNOWN_ERROR,
                delivery_unknown=True, queued=False, message_id="")

        result, attempts = send_with_retry(
            send, platform="whatsapp", sleep=lambda _s: None)
        self.assertEqual((attempts, len(calls)), (1, 1))
        self.assertTrue(result.delivery_unknown)


if __name__ == "__main__":
    unittest.main()
