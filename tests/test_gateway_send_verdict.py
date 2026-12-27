"""Gateway minting gate PR-A: structured SendVerdict.

ok=True iff fresh delivered; already_delivered stand-down,
unknown/queued/escalated/in_flight/exhausted never ok, never
stamp, never mint.  PR-B (gateway/producers) still owed —
these tests cover base/send_retry/ledger/outbox/probe only.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.api.probe_runners import _classify_probe_send
from nomorals.social.chat.base import (
    ChatRef, SendResult, SendVerdict, normalize_send_result)
from nomorals.social.chat.notification_ledger import (
    STATE_SUPPRESSED, NotificationLedger, deliver_pending_sparks)
from nomorals.social.chat.outbox import Outbox
from nomorals.social.chat.send_retry import (
    classify_send_error, classify_send_outcome, send_with_retry)
from nomorals.storage.db import Database


def _result(**kw):
    kw.setdefault("platform", "telegram")
    return SendResult(**kw)


class VerdictInvariantTests(unittest.TestCase):
    def test_fresh_ok_stamps_delivered_mintable(self):
        r = _result(ok=True, message_id="m1")
        self.assertEqual(r.verdict, "delivered")
        self.assertTrue(r.mintable)
        self.assertEqual(r.to_dict()["verdict"], "delivered")

    def test_already_delivered_ok_false_stand_down(self):
        r = _result(ok=True, message_id="real-id",
                    verdict="already_delivered")
        self.assertFalse(r.ok)
        self.assertTrue(r.stand_down)
        self.assertFalse(r.mintable)
        self.assertTrue(r.non_retryable)
        self.assertEqual(r.suppressed_reason, "already_delivered")
        self.assertEqual(r.message_id, "real-id")

    def test_ok_plus_unknown_demotes(self):
        r = _result(ok=True, delivery_unknown=True)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict, "delivery_unknown")
        self.assertTrue(r.unresolved)

    def test_ok_plus_queued_demotes(self):
        r = _result(ok=True, queued=True)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict, "queued")

    def test_escalated_verdicts_carry_flags(self):
        r = _result(ok=True,
                    verdict="delivery_unknown_escalated")
        self.assertFalse(r.ok)
        self.assertTrue(r.delivery_unknown)
        self.assertTrue(r.escalated)

    def test_suppressed_reason_becomes_verdict(self):
        r = _result(ok=True, suppressed_reason="in_flight")
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict, "in_flight")

    def test_normalize_duck_object(self):
        duck = SimpleNamespace(ok=True, verdict="exhausted",
                               suppressed_reason="",
                               delivery_unknown=False, queued=False,
                               escalated=False)
        normalize_send_result(duck)
        self.assertFalse(duck.ok)

    def test_enum_values(self):
        self.assertEqual(SendVerdict.DELIVERED.value, "delivered")
        self.assertEqual(
            SendVerdict.ALREADY_DELIVERED.value,
            "already_delivered")


class ClassifyTests(unittest.TestCase):
    def test_verdict_beats_ok(self):
        self.assertEqual(classify_send_outcome(
            _result(ok=True, verdict="already_delivered")),
            "already_delivered")
        self.assertEqual(classify_send_outcome(
            SimpleNamespace(ok=True, verdict="delivered",
                            delivery_unknown=True)),
            "delivery_unknown")

    def test_string_only_shapes_named(self):
        for error, want in (
                ("deduped:queued_escalated — withheld",
                 "queued_escalated"),
                ("deduped:already_delivered", "already_delivered"),
                ("deduped:in_flight", "in_flight"),
                ("deduped:exhausted", "exhausted"),
                ("deduped:mystery", "delivery_unknown"),
                ("queued for retry", "queued")):
            self.assertEqual(
                classify_send_outcome(
                    SimpleNamespace(ok=False, error=error)),
                want, error)
            self.assertEqual(classify_send_error(error),
                             "terminal", error)

    def test_unknown_suppression_fails_closed(self):
        self.assertEqual(classify_send_outcome(
            SimpleNamespace(ok=True, suppressed_reason="weird")),
            "delivery_unknown")

    def test_retry_stops_on_stand_down_one_attempt(self):
        calls = []

        def send():
            calls.append(1)
            return _result(ok=True, verdict="already_delivered",
                           message_id="real")

        result, attempts = send_with_retry(
            send, platform="telegram", sleep=lambda _s: None)
        self.assertEqual(attempts, 1)
        self.assertFalse(result.ok)
        self.assertEqual(len(calls), 1)

    def test_retry_duck_carries_verdict(self):
        def send():
            return SimpleNamespace(
                ok=True, message_id="x", error="",
                verdict="already_delivered",
                suppressed_reason="already_delivered",
                delivery_unknown=False, queued=False)

        result, attempts = send_with_retry(
            send, platform="telegram", sleep=lambda _s: None)
        self.assertEqual(attempts, 1)
        self.assertEqual(result.verdict, "already_delivered")
        self.assertFalse(result.ok)


class LedgerVerdictTests(unittest.TestCase):
    def test_deliver_once_ok_unknown_parks_not_stamps(self):
        ledger = NotificationLedger(None)
        result = ledger.deliver_once(
            person="owner", event_key="e1",
            surfaces=[("telegram", "telegram:1",
                       lambda: _result(
                           ok=True, delivery_unknown=True,
                           message_id="maybe"))])
        self.assertFalse(result.delivered)
        self.assertTrue(result.suppressed)
        self.assertEqual(result.verdict, "delivery_unknown")
        claim = ledger.claim(person="owner", event_key="e1")
        self.assertFalse(claim.claimed)
        self.assertEqual(claim.verdict, "delivery_unknown")

    def test_deliver_once_nested_already_retires_suppressed(self):
        ledger = NotificationLedger(None)
        result = ledger.deliver_once(
            person="owner", event_key="e2",
            surfaces=[("telegram", "telegram:1",
                       lambda: _result(
                           ok=True, message_id="winner",
                           verdict="already_delivered"))])
        self.assertFalse(result.delivered)
        self.assertTrue(result.suppressed)
        self.assertEqual(result.state, STATE_SUPPRESSED)
        self.assertEqual(result.verdict, "already_delivered")
        # Never re-claimable, never stamped delivered.
        claim = ledger.claim(person="owner", event_key="e2")
        self.assertFalse(claim.claimed)
        self.assertEqual(claim.reason, "already_delivered")
        self.assertEqual(claim.state, STATE_SUPPRESSED)

    def test_claim_escalated_now_alarm_not_eaten(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        claim = ledger.claim(person="owner", event_key="e3",
                             now=t0)
        ledger.mark_delivery_unknown(
            claim, error="ack lost", now=t0)
        loser = ledger.claim(person="owner", event_key="e3",
                             now=t0 + 10_000)
        self.assertFalse(loser.claimed)
        self.assertTrue(loser.escalated_now)
        self.assertTrue(loser.escalated)
        self.assertEqual(
            loser.verdict, "delivery_unknown_escalated")
        # Sweep afterwards finds nothing new — the claim caller
        # already owns the notice via escalated_now.
        self.assertEqual(
            ledger.escalate_stale_delivery_unknown(
                now=t0 + 10_000), [])

    def test_wave82_retired_for_sparks_escalates(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        claim = ledger.claim(
            person="owner", event_key="e4",
            notification_class="sparks", now=t0)
        ledger.mark_unknown(claim, error="ack lost", now=t0)
        # Past wave-82 deadline: no reconciliation claim for
        # sparks — escalated stand-down instead.
        loser = ledger.claim(
            person="owner", event_key="e4",
            notification_class="sparks", now=t0 + 100_000)
        self.assertFalse(loser.claimed)
        self.assertTrue(loser.escalated)

    def test_pending_partial_unknown_holds_whole_card(self):
        ledger = NotificationLedger(None)
        t0 = 1_700_000_000.0
        # One event already in flight elsewhere.
        ledger.claim(person="economy:g:p1", event_key="ev-a",
                     notification_class="sparks", now=t0)
        ledger.queue_pending(
            person_key="p1", dm_id="42", group_scope="g",
            event_keys=["ev-a", "ev-b"], text="card",
            event_lines=[{"event_key": "ev-a", "text": "A"},
                         {"event_key": "ev-b", "text": "B"}],
            now=t0)
        sent = []
        out = deliver_pending_sparks(
            ledger, dm_id="42",
            send=lambda *a, **k: sent.append(a) or True,
            now=t0 + 1)
        self.assertEqual(sent, [])
        self.assertEqual(out["held"], 1)
        self.assertEqual(out["delivered"], 0)


class OutboxVerdictTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.outbox = Outbox(self.db)
        self.chat = ChatRef(platform="telegram", chat_id="1",
                            kind="dm")

    def _submit(self, key="k1"):
        return self.outbox.submit_receipt(
            platform="telegram", chat=self.chat, text="hi",
            idempotency_key=key)

    def test_submit_receipt_replay_stand_down(self):
        first = self._submit()
        self.assertFalse(first["replayed"])
        outcomes = self.outbox.deliver_chat(
            self.chat.key, "telegram",
            lambda payload: _result(ok=True, message_id="m1"))
        self.assertEqual(outcomes[0]["verdict"], "delivered")
        stored = self.outbox.job_result(first["job_id"])
        self.assertTrue(stored["ok"])
        self.assertEqual(stored["verdict"], "delivered")
        replay = self._submit()
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["verdict"], "already_delivered")
        self.assertFalse(replay["ok"])

    def test_ok_unknown_handoff_not_sent(self):
        receipt = self._submit("k2")
        outcomes = self.outbox.deliver_chat(
            self.chat.key, "telegram",
            lambda payload: _result(
                ok=True, delivery_unknown=True, message_id="m"))
        self.assertFalse(outcomes[0]["ok"])
        self.assertEqual(outcomes[0]["verdict"],
                         "delivery_unknown")
        stored = self.outbox.job_result(receipt["job_id"])
        self.assertFalse(stored["ok"])
        self.assertEqual(stored["verdict"], "delivery_unknown")

    def test_ack_persist_failure_is_unknown(self):
        self._submit("k3")
        real_complete = self.outbox.queue.complete
        self.outbox.queue.complete = lambda *a, **k: False
        try:
            outcomes = self.outbox.deliver_chat(
                self.chat.key, "telegram",
                lambda payload: _result(ok=True, message_id="m"))
        finally:
            self.outbox.queue.complete = real_complete
        self.assertFalse(outcomes[0]["ok"])
        self.assertEqual(outcomes[0]["error"],
                         "ack_persist_failed")
        self.assertEqual(outcomes[0]["verdict"],
                         "delivery_unknown")

    def test_legacy_done_no_verdict_unknown(self):
        receipt = self._submit("k4")
        job = self.outbox.queue.lease(
            f"chat_outbox:telegram:{self.chat.key}",
            self.outbox.worker, batch=1)[0]
        self.outbox.queue.complete(
            job.id, result={"message_id": "old"},
            lease_token=job.lease_token)
        stored = self.outbox.job_result(receipt["job_id"])
        self.assertFalse(stored["ok"])
        self.assertEqual(stored["verdict"], "delivery_unknown")
        self.assertEqual(stored["error"],
                         "legacy_done_no_verdict")


class ProbeVerdictTests(unittest.TestCase):
    def test_already_with_real_id_is_stand_down(self):
        result = _result(ok=True, message_id="real-id",
                         verdict="already_delivered")
        self.assertEqual(_classify_probe_send(result),
                         "suppressed:already_delivered")

    def test_delivered_verdict(self):
        self.assertEqual(_classify_probe_send(
            _result(ok=True, message_id="m")),
            "delivered")

    def test_escalated_is_unresolved_shape(self):
        self.assertEqual(_classify_probe_send(
            _result(ok=False,
                    verdict="queued_escalated")), "queued")


class ContradictoryShapeTests(unittest.TestCase):
    """Breaker 8099493137: delivered+suppressed/escalated/
    deduped must fail closed in normalize, classify and probe
    — never ok, never mintable, never delivered."""

    # (kwargs, expected verdict/outcome) — every shape claims
    # a fresh delivery (ok and/or verdict="delivered") while
    # carrying a contradicting marker.
    CASES = (
        (dict(verdict="delivered",
              suppressed_reason="already_delivered"),
         "already_delivered"),
        (dict(verdict="delivered", suppressed_reason="in_flight"),
         "in_flight"),
        (dict(verdict="delivered", suppressed_reason="exhausted"),
         "exhausted"),
        (dict(verdict="delivered", suppressed_reason="queued"),
         "queued"),
        (dict(verdict="delivered",
              suppressed_reason="delivery_unknown"),
         "delivery_unknown"),
        (dict(verdict="delivered", suppressed_reason="weird"),
         "delivery_unknown"),
        (dict(verdict="delivered", suppressed_reason="delivered"),
         "delivery_unknown"),
        (dict(verdict="delivered", escalated=True),
         "delivery_unknown_escalated"),
        (dict(verdict="delivered",
              error="deduped:already_delivered"),
         "already_delivered"),
        (dict(verdict="delivered", error="deduped:in_flight"),
         "in_flight"),
        (dict(verdict="delivered", error="deduped:mystery"),
         "delivery_unknown"),
        (dict(verdict="delivered", error="deduped:delivered"),
         "delivery_unknown"),
        (dict(verdict="delivered",
              message_id="deduped:already_delivered"),
         "already_delivered"),
        (dict(verdict="delivered", delivery_unknown=True,
              escalated=True),
         "delivery_unknown_escalated"),
        (dict(verdict="delivered", queued=True, escalated=True),
         "queued_escalated"),
        (dict(verdict="delivered", error="boom"),
         "delivery_unknown"),
        (dict(suppressed_reason="already_delivered"),
         "already_delivered"),
        (dict(escalated=True), "delivery_unknown_escalated"),
        (dict(error="deduped:already_delivered"),
         "already_delivered"),
        (dict(message_id="deduped:already_delivered"),
         "already_delivered"),
        (dict(error="boom"), "delivery_unknown"),
        (dict(verdict="mystery"), "delivery_unknown"),
        (dict(verdict="already_delivered",
              suppressed_reason="exhausted"),
         "delivery_unknown"),
        (dict(verdict="already_delivered", escalated=True),
         "delivery_unknown_escalated"),
        (dict(verdict="delivered",
              suppressed_reason="already_delivered",
              error="deduped:exhausted"),
         "delivery_unknown"),
    )

    def test_contradictions_fail_closed_everywhere(self):
        for kw, want in self.CASES:
            kw.setdefault("ok", True)
            kw.setdefault("message_id", "real")
            with self.subTest(kw=kw):
                result = _result(**kw)
                self.assertFalse(result.ok)
                self.assertFalse(result.mintable)
                self.assertEqual(result.verdict, want)
                self.assertEqual(
                    classify_send_outcome(result), want)
                probe = _classify_probe_send(result)
                self.assertNotEqual(probe, "delivered")
                if want == "already_delivered":
                    self.assertEqual(
                        probe, "suppressed:already_delivered")
                # Duck/dict shapes bypassing normalize must
                # fail closed in the classifiers themselves.
                duck = SimpleNamespace(**{
                    "delivery_unknown": False, "queued": False,
                    "escalated": False, "suppressed_reason": "",
                    "verdict": "", "error": "", **kw})
                self.assertEqual(
                    classify_send_outcome(duck), want)
                self.assertNotEqual(
                    _classify_probe_send(duck), "delivered")
                self.assertNotEqual(
                    _classify_probe_send(dict(vars(duck))),
                    "delivered")

    def test_structured_delivered_needs_ok_and_message_id(self):
        for kw in (dict(ok=False, verdict="delivered",
                        message_id="real"),
                   dict(ok=True, verdict="delivered",
                        message_id="")):
            result = _result(**kw)
            self.assertFalse(result.ok)
            self.assertFalse(result.mintable)
            self.assertEqual(result.verdict, "delivery_unknown")
            # Classify is retry/ledger: ok=False delivered is
            # unknown; empty-id delivered is the legacy stamp
            # (delivery, not mint evidence — probe above and
            # mintable fail closed on it).
            self.assertEqual(classify_send_outcome(
                SimpleNamespace(
                    delivery_unknown=False, queued=False,
                    escalated=False, suppressed_reason="",
                    error="", **kw)),
                "delivery_unknown" if not kw["ok"]
                else "delivered")
            self.assertEqual(_classify_probe_send(result),
                             "delivery_unknown")

    def test_closed_delivered_still_delivered_everywhere(self):
        result = _result(ok=True, verdict="delivered",
                         message_id="real")
        self.assertTrue(result.ok)
        self.assertTrue(result.mintable)
        self.assertEqual(classify_send_outcome(result),
                         "delivered")
        self.assertEqual(_classify_probe_send(result),
                         "delivered")

    def test_mutated_after_construction_cannot_mint(self):
        result = _result(ok=True, message_id="real")
        self.assertTrue(result.mintable)
        result.suppressed_reason = "already_delivered"
        self.assertFalse(result.mintable)
        result.suppressed_reason = ""
        result.escalated = True
        self.assertFalse(result.mintable)
        result.escalated = False
        result.error = "deduped:already_delivered"
        self.assertFalse(result.mintable)

    def test_legacy_shapes_are_not_minting_evidence(self):
        # Bare True / ok with no verdict and no message_id:
        # legacy delivery for retry/ledger classify only.
        self.assertEqual(classify_send_outcome(True),
                         "delivered")
        self.assertEqual(_classify_probe_send(True),
                         "delivery_unknown")
        legacy = _result(ok=True, message_id="")
        self.assertTrue(legacy.ok)
        self.assertEqual(legacy.verdict, "delivered")
        self.assertFalse(legacy.mintable)
        self.assertEqual(classify_send_outcome(legacy),
                         "delivered")
        self.assertEqual(_classify_probe_send(legacy),
                         "delivery_unknown")

    def test_stored_outbox_contradiction_never_reads_sent(self):
        db = Database(":memory:")
        db.migrate()
        outbox = Outbox(db)
        chat = ChatRef(platform="telegram", chat_id="1",
                       kind="dm")
        for key, stored, want in (
                ("c1", {"message_id": "real", "state": "sent",
                        "verdict": "delivered",
                        "suppressed_reason":
                            "already_delivered"},
                 "already_delivered"),
                ("c2", {"message_id": "real", "state": "sent",
                        "verdict": "delivered",
                        "escalated": True},
                 "delivery_unknown_escalated"),
                ("c3", {"message_id": "real", "state": "sent",
                        "verdict": "delivered",
                        "error": "deduped:in_flight"},
                 "in_flight")):
            receipt = outbox.submit_receipt(
                platform="telegram", chat=chat, text="hi",
                idempotency_key=key)
            job = outbox.queue.lease(
                f"chat_outbox:telegram:{chat.key}",
                outbox.worker, batch=1)[0]
            outbox.queue.complete(
                job.id, result=stored,
                lease_token=job.lease_token)
            got = outbox.job_result(receipt["job_id"])
            self.assertFalse(got["ok"], stored)
            self.assertEqual(got["verdict"], want, stored)
            replay = outbox.submit_receipt(
                platform="telegram", chat=chat, text="hi",
                idempotency_key=key)
            self.assertTrue(replay["replayed"])
            self.assertFalse(replay["ok"])
            self.assertEqual(replay["verdict"], want, stored)


class GatewayProducerPrBTests(unittest.TestCase):
    """PR-B: gateway never drops a stored verdict and
    re-stamps delivered from ok/message_id alone."""

    def test_replayed_delivered_is_stand_down_not_mintable(self):
        from nomorals.social.chat.gateway import _stored_send_result
        result = _stored_send_result(
            "telegram",
            {"ok": True, "state": "sent", "verdict": "delivered",
             "message_id": "winner-1"}, replayed=True)
        self.assertFalse(result.ok)
        self.assertTrue(result.stand_down)
        self.assertFalse(result.mintable)
        self.assertEqual(result.message_id, "winner-1")

    def test_fresh_delivered_still_mintable(self):
        from nomorals.social.chat.gateway import _stored_send_result
        result = _stored_send_result(
            "telegram",
            {"ok": True, "state": "sent", "verdict": "delivered",
             "message_id": "fresh-1"})
        self.assertTrue(result.ok)
        self.assertTrue(result.mintable)

    def test_stuck_verdict_and_escalation_propagate(self):
        from nomorals.social.chat.gateway import _stored_send_result
        result = _stored_send_result(
            "telegram",
            {"ok": False, "verdict": "queued_escalated",
             "message_id": "job-1", "queued": True,
             "escalated": True, "age_s": 900.0,
             "escalate_at": 123.0})
        self.assertEqual(result.verdict, "queued_escalated")
        self.assertTrue(result.unresolved)
        self.assertTrue(result.non_retryable)
        self.assertFalse(result.mintable)
        self.assertEqual(result.age_s, 900.0)

    def test_garbage_stored_fields_bad_input_no_echo(self):
        from nomorals.social.chat.gateway import _stored_send_result
        for data, field in (
                ({"verdict": "sekrit-value"}, "verdict"),
                ({"verdict": "queued", "age_s": "sekrit"}, "age_s"),
                ("sekrit", "stored_result")):
            result = _stored_send_result("telegram", data)
            self.assertFalse(result.ok)
            self.assertEqual(result.verdict, "delivery_unknown")
            self.assertEqual(result.error, f"bad_input: {field}")
            self.assertNotIn("sekrit", result.error)
            self.assertFalse(result.mintable)

    def test_gateway_producer_shapes_wired(self):
        # Source census: every PR-B producer door carries its
        # verdict; replay truth rides submit_receipt (D7/D2).
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1]
               / "nomorals/social/chat/gateway.py").read_text()
        for marker in ("submit_receipt", "SendVerdict.SKIPPED",
                       "SendVerdict.DRY_RUN",
                       "SendVerdict.QUEUED",
                       "escalate_stale_notifications",
                       "resolve_notification_unknown",
                       "_stored_send_result"):
            self.assertIn(marker, src)
        self.assertNotIn(
            "ok=True, platform=platform, message_id=job_id", src)

class ResidualVerdictMigrationTests(unittest.TestCase):
    """Gateway residuals: aggregates/callers read verdict first."""

    def test_bucket_suppressed_unresolved_never_failed_or_sent(self):
        from nomorals.social.chat.gateway import _send_verdict_bucket
        cases = [
            (_result(ok=True, message_id="m"), "sent"),
            (_result(ok=False, verdict="already_delivered",
                     message_id="winner"), "suppressed"),
            (_result(ok=False, verdict="skipped"), "suppressed"),
            (_result(ok=False, verdict="refused"), "suppressed"),
            (_result(ok=False, verdict="queued"), "unresolved"),
            (_result(ok=False, verdict="delivery_unknown"),
             "unresolved"),
            (_result(ok=False, verdict="sekrit-garbage"),
             "unresolved"),
            (_result(ok=False, verdict="exhausted"), "failed"),
            (_result(ok=False, error="boom"), "failed"),
        ]
        for result, want in cases:
            self.assertEqual(_send_verdict_bucket(result), want,
                             result.verdict)
            if want != "sent":
                self.assertFalse(result.ok)
                self.assertFalse(result.mintable)

    def test_no_adapter_bad_input_no_echo(self):
        from nomorals.social.chat.gateway import _no_adapter_result
        result = _no_adapter_result("sekrit-platform-value")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "bad_input: platform")
        self.assertNotIn("sekrit", result.error)
        self.assertEqual(result.verdict, "refused")
        self.assertFalse(result.mintable)

    def test_broadcast_aggregate_verdicts_wired(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        gateway = (root / "nomorals/social/chat/gateway.py").read_text()
        notifier = (root / "nomorals/agents/notifier.py").read_text()
        economy = (root / "nomorals/community/economy_jobs.py").read_text()
        broadcast = (root / "nomorals/social/chat/group_broadcast.py").read_text()
        for marker in ("_send_verdict_bucket", '"suppressed": suppressed',
                       '"unresolved": unresolved',
                       "_no_adapter_result"):
            self.assertIn(marker, gateway)
        self.assertNotIn("no adapter for {platform", gateway)
        self.assertIn('== "already_delivered"', notifier)
        self.assertIn("mark_suppressed", notifier)
        self.assertIn('verdict == "already_delivered"', economy)
        self.assertIn("_sverdict", economy)
        self.assertIn('"suppressed": suppressed', broadcast)
        self.assertIn('"unresolved": unresolved', broadcast)

    def test_group_broadcast_aggregate_counts_buckets(self):
        from nomorals.social.chat.group_broadcast import (
            run_owner_broadcast)

        class _Store:
            data = {"telegram:-1": {"title": "Room"}}

        class _Surface:
            store = _Store()

            def system_output_allowed(self, key):
                return True

            def is_channel(self, key):
                return False

        class _Gateway:
            def broadcast(self, platform, chats, text, pace_seconds=0):
                return {"sent": 0, "failed": 0, "suppressed": 1,
                        "unresolved": 1, "aborted": False,
                        "results": [
                            {"chat": "telegram:-1", "ok": False,
                             "verdict": "already_delivered",
                             "bucket": "suppressed", "error": ""},
                            {"chat": "telegram:-2", "ok": False,
                             "verdict": "queued",
                             "bucket": "unresolved", "error": ""}]}

        out = run_owner_broadcast(
            surface=_Surface(), gateway=_Gateway(), text="hi",
            pace_seconds=3.0)
        self.assertEqual(out["sent"], 0)
        self.assertEqual(out["failed"], 0)
        self.assertEqual(out["suppressed"], 1)
        self.assertEqual(out["unresolved"], 1)
        self.assertFalse(any(r["ok"] for r in out["results"]))


if __name__ == "__main__":
    unittest.main()
