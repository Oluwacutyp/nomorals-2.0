"""Wave 86 slice B: Sparks verdict/identity seams (breaker §3).

Gateway suppression preserves the ledger verdict (F1), lane retry
never consumes the one failover or manufactures success (F2),
producer event/intent identity survives notifier redelivery,
pending delivery and the durable outbox drain (F3/F4/F6/F10),
ephemeral ack-loss never falls through to DM (F8), queued rows
are a queued verdict not a clean failure (F11), and the
start-gate lives at the gateway choke point (F16).
"""
from __future__ import annotations

import time
from types import SimpleNamespace

from nomorals.agents.notifier import DeliveryOutcome, Notifier
from nomorals.core.retry import BackoffPolicy
from nomorals.social.chat.base import ChatAdapter, ChatKind, ChatRef, SendResult
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.notification_ledger import (
    NotificationLedger,
    deliver_pending_sparks,
    destination_scope,
    ephemeral_outcome_unknown,
)
from nomorals.social.chat.outbox import Outbox
from nomorals.storage.db import Database

FAST = BackoffPolicy(base=0.001, cap=0.001, jitter=False)


class _Adapter(ChatAdapter):
    def __init__(self, name, *, error=""):
        super().__init__()
        self.name = name
        self.error = error
        self.sent = []
        self.intents = []

    def run(self, handler):
        pass

    def send(self, chat, text, *, reply_to="", intent_id="", **kw):
        self.sent.append((chat.chat_id, text))
        self.intents.append(intent_id)
        if self.error:
            return SendResult(ok=False, platform=self.name,
                              error=self.error)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m-{len(self.sent)}")


def _gateway(adapters, **kw):
    gw = ChatGateway(adapters, durable_outbox=False,
                     retry_policy=FAST, **kw)
    gw.notification_ledger = NotificationLedger(None)
    return gw


def _send_event(gw, platform="telegram-bot", chat_id="111",
                event="evt-1", **kw):
    return gw.send(
        platform, ChatRef(platform, chat_id, kind=ChatKind.DM),
        "✨ +50 sparks", system_notification=True,
        notification_event_id=event, notification_class="sparks",
        **kw)


def _seed(gw, state, event="evt-1"):
    ledger = gw.notification_ledger
    scope = destination_scope("telegram-bot", "111")
    claim = ledger.claim_outbound(
        scope=scope, text="✨ +50 sparks", surface="telegram-bot",
        chat_key="telegram-bot:111", event_id=event)
    assert claim.claimed
    if state == "delivered":
        ledger.mark_delivered(claim, message_id="m-orig")
    elif state == "unknown":
        ledger.mark_delivery_unknown(claim, error="ack lost")
    elif state == "exhausted":
        ledger.mark_failed(claim, error="down")
        claim2 = ledger.claim_outbound(
            scope=scope, text="✨ +50 sparks",
            surface="telegram-personal",
            chat_key="telegram-personal:111", event_id=event)
        assert claim2.claimed  # the one failover
        ledger.mark_failed(claim2, error="down too")
    return ledger


def test_gateway_suppression_preserves_verdict():
    # already_delivered is the ONLY ok=True suppression.
    gw = _gateway({"telegram-bot": _Adapter("telegram-bot")})
    _seed(gw, "delivered")
    result = _send_event(gw)
    assert result.ok and result.message_id == "m-orig"

    # in_flight: winner may still fail — withheld unknown.
    gw = _gateway({"telegram-bot": _Adapter("telegram-bot")})
    _seed(gw, "in_flight")
    result = _send_event(gw)
    assert not result.ok and result.delivery_unknown
    assert result.error.startswith("deduped:in_flight")

    # delivery_unknown: may already be live — never ok.
    gw = _gateway({"telegram-bot": _Adapter("telegram-bot")})
    _seed(gw, "unknown")
    result = _send_event(gw)
    assert not result.ok and result.delivery_unknown

    # exhausted: nobody has it — clean failure, not success.
    adapter = _Adapter("telegram-bot")
    gw = _gateway({"telegram-bot": adapter})
    _seed(gw, "exhausted")
    result = _send_event(gw)
    assert not result.ok and not result.delivery_unknown
    assert not result.queued
    assert result.error.startswith("deduped:exhausted")
    assert adapter.sent == []


def test_lane_retry_never_manufactures_success_or_eats_failover():
    failing = _Adapter("telegram-bot", error="503 server error")
    backup = _Adapter("telegram-personal")
    gw = _gateway({"telegram-bot": failing,
                   "telegram-personal": backup})
    result = _send_event(gw)
    # Honest failure (old lane: round3 exhausted suppression
    # returned ok=True for a never-delivered card).
    assert not result.ok
    # The ONE failover is still available to another surface.
    result2 = _send_event(gw, platform="telegram-personal")
    assert result2.ok and len(backup.sent) == 1


def test_gateway_start_gate_own_account_dm():
    wa = _Adapter("whatsapp")
    gw = _gateway({"whatsapp": wa})
    result = _send_event(gw, platform="whatsapp",
                         chat_id="234801@s.whatsapp.net")
    assert not result.ok and "start-gate" in result.error
    assert wa.sent == []
    # Explicit per-group opt-in passes the gate.
    result = _send_event(gw, platform="whatsapp",
                         chat_id="234801@s.whatsapp.net",
                         event="evt-2", allow_own_account_dm=True)
    assert result.ok and len(wa.sent) == 1
    # Owner's own chat is exempt (notifier-to-self is not bulk).
    gw2 = _gateway({"whatsapp": wa},
                   owner_chats={"whatsapp:234802@s.whatsapp.net"})
    result = _send_event(gw2, platform="whatsapp",
                         chat_id="234802@s.whatsapp.net",
                         event="evt-3")
    assert result.ok


def test_outbox_intent_identity_survives_drain():
    db = Database(":memory:")
    db.migrate()
    outbox = Outbox(db)
    chat = ChatRef("whatsapp", "234801@s.whatsapp.net",
                   kind=ChatKind.DM)
    outbox.submit(platform="whatsapp", chat=chat, text="card",
                  system_notification=True,
                  notification_event_id="evt-9",
                  notification_class="sparks",
                  intent_id="evt-9:0/1",
                  idempotency_key="intent:evt-9:0/1")
    seen = []
    outbox.deliver_chat(
        chat.key, "whatsapp",
        lambda payload: seen.append(payload) or
        (SendResult(ok=True, platform="whatsapp",
                    message_id="m1"), 1))
    assert seen and seen[0]["intent_id"] == "evt-9:0/1"
    assert outbox.receipts()[0]["intent_id"] == "evt-9:0/1"

    # Drain forwards intent to the adapter (WA offline dedupe).
    wa = _Adapter("whatsapp")
    gw = _gateway({"whatsapp": wa})
    result, _ = gw._deliver_outbox_payload({
        "platform": "whatsapp", "chat_key": chat.key,
        "chat_id": chat.chat_id, "chat_kind": "dm",
        "text": "card", "intent_id": "evt-9:0/1"})
    assert result.ok and wa.intents == ["evt-9:0/1"]


def test_ephemeral_ack_loss_is_unknown_not_dm_fallback():
    assert ephemeral_outcome_unknown(
        {"ok": False, "error": "timed out"})
    assert ephemeral_outcome_unknown(
        {"ok": False, "error": "connection reset"})
    assert ephemeral_outcome_unknown(
        {"ok": False, "delivery_unknown": True, "error": "x"})
    assert ephemeral_outcome_unknown({"ok": False, "error": ""})
    # Clean terminal refusal earns the DM fallback.
    assert not ephemeral_outcome_unknown(
        {"ok": False, "error": "400 Bad Request: chat not found"})
    assert not ephemeral_outcome_unknown({"ok": True})
    assert not ephemeral_outcome_unknown(None)


def test_pending_sparks_threads_event_identity():
    ledger = NotificationLedger(None)
    now = time.time()
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e1"],
        text="card", now=now)
    calls = []

    def send(platform, chat, text, **kw):
        calls.append(kw)
        return SendResult(ok=True, platform=platform,
                          message_id="m1")

    out = deliver_pending_sparks(ledger, dm_id="111", send=send,
                                 now=now + 10)
    assert out["delivered"] == 1
    assert calls[0]["notification_event_id"].startswith(
        "pending-sparks:")


def test_notifier_identity_persists_and_redelivers_same_event():
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(partner=None))
    notifier = Notifier(ctx, gateway=SimpleNamespace())
    stored = notifier._store(
        "alert", "Title", "Body", delivered=0,
        delivery_state="failed", event_key="id:evt-77",
        person_key="person-9", notification_class="sparks")
    row = db.query_one(
        "SELECT * FROM notifications WHERE id = ?",
        (stored["id"],))
    assert row["event_key"] == "id:evt-77"
    assert row["person_key"] == "person-9"

    captured = {}

    def fake_deliver(kind, title, body, **kw):
        captured.update(kw)
        outcome = DeliveryOutcome(attempts=[{
            "platform": "telegram-bot", "chat_id": "111",
            "state": "sent", "message_id": "m1", "error": ""}])
        return outcome

    notifier._deliver = fake_deliver
    assert notifier._redeliver_row(
        dict(row), time.time(), consume_attempt=True)
    assert captured["event_key"] == "id:evt-77"
    assert captured["person"] == "person-9"
    assert captured["notification_class"] == "sparks"
