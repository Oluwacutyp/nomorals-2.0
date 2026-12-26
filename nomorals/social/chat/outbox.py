"""Durable outbox for chat sends (G2 + G4).

Every durable send becomes a row before it becomes a network call.
The row is the unit of work; the row is also the receipt.

Storage is the existing :class:`WorkQueue` (``storage/queue.py``) —
lease / reclaim / backoff / dead-letter — not a new scheduler and not a
parallel table. One WorkQueue topic per chat
(``chat_outbox:<platform>:<chat_key>``) so that:

* ordering is per-chat: a chat's jobs drain in ``order_seq`` order and
  the head-of-line rule holds — a later job is never sent before an
  earlier job's outcome is known (a transiently-failed head blocks its
  chat; a terminally-failed head kills only its own logical message's
  remaining chunks);
* one dead platform cannot jam the queue: drain iterates topics and
  isolates failures per topic.

States (receipt view) map from WorkQueue statuses:

* ``ready`` → ``queued``, ``leased`` → ``sending``, ``done`` → ``sent``,
  ``cancelled`` → ``dropped``, ``dead`` → ``failed_terminal`` /
  ``failed_transient`` (classified from the stored error).

Idempotency: re-submitting with the same ``idempotency_key`` returns the
existing job id — including jobs that already completed, so a caller
retry after a timeout can never double-send. Without an explicit key,
each submit gets a unique key (no false dedup).

The gateway wraps ``gateway.send()`` with this outbox when durability
is enabled (on by default wherever a db is available; per-send
``durable=True`` overrides, ``durable_outbox=False`` opts out).
Typing indicators never go through the outbox — fire-and-forget.

Retry product (H-26): a logical message can be attempted up to
``inner × outer`` times — the inner classified retry inside one lease
(:func:`nomorals.social.chat.send_retry.send_with_retry`, up to 5
attempts for a transient error) multiplied by the outer WorkQueue
requeues (``Outbox.max_attempts``, default 3) — i.e. up to 15 send
attempts worst case before the message dead-letters. The inner layer
covers a flaky adapter call; the outer layer covers crashes and
inner-exhausted transients. Neither layer alone is the budget.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Callable

from ...core.ids import new_id
from ...core.logging_setup import get_logger
from ...storage.queue import WorkQueue
from .send_retry import (
    DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS,
    classify_send_error,
    classify_send_outcome,
)
from .base import normalize_send_result
from .failures import record_failure

__all__ = ["Outbox", "parse_since", "OUTBOX_TOPIC_PREFIX",
           "STUCK_STATES"]

#: Handed-off states that are neither delivered nor failed
#: (wave 81 breaker slice C). A row here is terminal for this
#: outbox — never retried (duplicate), never failed over (copy),
#: never silently dropped: receipts name it with age+reason, it
#: escalates to the owner after
#: DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS via
#: escalate_stale_delivery_unknown, and only
#: resolve_delivery_unknown (landed / proven not landed) moves it.
STUCK_STATES = ("delivery_unknown", "queued",
                "delivery_unknown_escalated", "queued_escalated")
_ESCALATED_FOR = {"delivery_unknown": "delivery_unknown_escalated",
                  "queued": "queued_escalated"}

_log = get_logger(__name__)


def _stored_send_outcome(stored: dict[str, Any]) -> str:
    """Closed-shape outcome for a stored outbox result dict.

    A stored ``state="sent"`` is the internal ok stamp, and a
    sent row with an empty message_id is a legacy stamp (old
    adapter, no id) — neither is re-litigated here.  Every
    contradiction riding on the stored shape (suppressed_reason,
    escalated, deduped marker, error, unknown/queued flags, a
    delivered verdict on a non-sent row) fails closed through
    ``classify_send_outcome`` instead of reading back ok/sent.
    """
    shape = dict(stored)
    state = str(shape.get("state") or "")
    shape["ok"] = bool(shape.get("ok")) or state == "sent"
    if state == "sent" and str(shape.get("verdict") or "") \
            == "delivered" and not str(
                shape.get("message_id") or "").strip():
        shape["message_id"] = "stored-sent"
    return classify_send_outcome(shape)

OUTBOX_TOPIC_PREFIX = "chat_outbox"

#: WorkQueue statuses → receipt states (dead is classified at read time).
_STATE_MAP: dict[str, str] = {
    "ready": "queued",
    "leased": "sending",
    "done": "sent",
    "cancelled": "dropped",
}

_SINCE_RELATIVE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhdwSMHDW])\s*$")
_SINCE_MULTIPLIER: dict[str, float] = {
    "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0, "w": 604800.0,
}


def parse_since(value: Any) -> float:
    """Parse a ``--since`` value to a unix timestamp.

    Accepts: relative durations (``30m``, ``1h``, ``7d``, ``1w`` — seconds
    back from now), ISO dates / datetimes (``2026-10-16``,
    ``2026-10-16T10:00:00``; naive values are local time), epoch seconds,
    or a number (passed through). Raises :class:`ValueError` on garbage.
    """
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise ValueError(f"cannot parse --since {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    match = _SINCE_RELATIVE.match(text)
    if match:
        amount = float(match.group(1))
        unit = match.group(2).lower()
        return time.time() - amount * _SINCE_MULTIPLIER[unit]
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"cannot parse --since {value!r} (want e.g. 1h, 7d, "
            "2026-10-16, 2026-10-16T10:00:00, or epoch seconds)"
        ) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed.timestamp()


def _topic_for(platform: str, chat_key: str) -> str:
    return f"{OUTBOX_TOPIC_PREFIX}:{platform}:{chat_key}"


def _split_topic(topic: str) -> tuple[str, str]:
    """``chat_outbox:<platform>:<chat_key>`` → ``(platform, chat_key)``."""
    parts = str(topic).split(":", 2)
    if len(parts) != 3 or parts[0] != OUTBOX_TOPIC_PREFIX:
        return "", ""
    return parts[1], parts[2]


def _parse_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


class Outbox:
    """Durable chat outbox backed by a :class:`WorkQueue`."""

    def __init__(
        self,
        db: Any,
        *,
        queue: WorkQueue | None = None,
        worker: str = "outbox",
        max_attempts: int = 3,
        bypass_noncritical_after: int = 3,
    ) -> None:
        self.db = db
        self.queue = queue if queue is not None else WorkQueue(db)
        self.worker = worker
        #: Unique to this Outbox instance. Auto-generated idempotency
        #: keys carry it (see :meth:`submit`): two instances over one
        #: database can compute the same ``order_seq`` for a topic (each
        #: scans before the other submits), and without the instance
        #: component their auto keys collide — WorkQueue.enqueue then
        #: returns the *first* job's id for the second submit and that
        #: message is silently never enqueued.
        self._instance = new_id("obx")
        #: Outer attempts per job (WorkQueue requeues). The *inner* retry
        #: (classified, backoff+jitter) happens inside one lease via
        #: send_with_retry; the outer layer only covers crashes and
        #: inner-exhausted transients. Total attempts per logical
        #: message are at most inner (<=5) x outer (max_attempts) —
        #: see the module docstring.
        self.max_attempts = int(max_attempts)
        #: Head-of-line bypass (H-26, both options): after this many
        #: transient failures of a NON-critical head message
        #: (``durable_kind == "chat"``), the head is skipped (dead-
        #: lettered with a ``skipped_after_attempts`` outcome) so later
        #: messages in the same chat are not blocked forever behind
        #: one undeliverable message. 0 = never bypass (the old
        #: head-of-line rule, strict ordering). Critical kinds
        #: (``report`` / ``digest`` / ``media``) are never bypassed.
        self.bypass_noncritical_after = int(bypass_noncritical_after)
        #: topic → highest order_seq submitted (scanned from the DB once
        #: per topic so a restarted worker resumes the sequence).
        self._seq_cache: dict[str, int] = {}
        self._seq_scanned: set[str] = set()

    # ── submission ─────────────────────────────────────────────────────
    def _next_seq(self, topic: str) -> int:
        if topic not in self._seq_scanned:
            highest = 0
            for row in self._rows_for_topic(topic):
                seq = _parse_json(row.get("payload")).get("order_seq")
                if isinstance(seq, (int, float)) and int(seq) > highest:
                    highest = int(seq)
            self._seq_cache[topic] = highest
            self._seq_scanned.add(topic)
        self._seq_cache[topic] = self._seq_cache.get(topic, 0) + 1
        return self._seq_cache[topic]

    def _find_by_key(self, topic: str, idempotency_key: str) -> str | None:
        """Job id for a prior submit with this key, in ANY status."""
        if not idempotency_key:
            return None
        for row in self._rows_for_topic(topic):
            payload = _parse_json(row.get("payload"))
            if payload.get("idempotency_key") == idempotency_key:
                return str(row.get("id") or "")
        return None

    def _submit_impl(
        self,
        *,
        platform: str,
        chat: Any,
        text: str = "",
        reply_to: str = "",
        buttons: Any = None,
        reply_keyboard: Any = None,
        parse_mode: str = "",
        kind: str = "chat_send",
        durable_kind: str = "chat",
        group_id: str = "",
        idempotency_key: str = "",
        media: dict[str, Any] | None = None,
        caption_rest: list[str] | None = None,
        fresh: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        origin_command: str | None = None,
        mentions: list[str] | None = None,
        system_notification: bool = False,
        notification_event_id: str = "",
        notification_class: str = "",
        intent_id: str = "",
    ) -> str:
        """Enqueue one send. Returns the job id (the receipt handle).

        Idempotent on ``idempotency_key``: a repeat submit returns the
        original job id without creating a second row.
        """
        chat_key = str(getattr(chat, "key", "") or chat or "")
        chat_id = str(getattr(chat, "chat_id", "") or "")
        chat_kind = str(getattr(chat, "kind", "") or "")
        thread_id = str(getattr(chat, "thread_id", "") or "")
        topic = _topic_for(platform, chat_key)
        if idempotency_key:
            existing = self._find_by_key(topic, idempotency_key)
            if existing:
                return existing, True
        order_seq = self._next_seq(topic)
        # Without an explicit key the queueing lock only has to be
        # unique per submit (never a false dedup) — the instance suffix
        # is what guarantees that across Outbox instances/processes
        # sharing one database (see __init__). Explicit keys keep their
        # exact cross-instance dedup semantics.
        key = idempotency_key or (
            f"seq:{platform}:{chat_key}:{order_seq}:{self._instance}")
        payload: dict[str, Any] = {
            "kind": kind,
            "platform": platform,
            "chat_key": chat_key,
            "chat_id": chat_id,
            "chat_kind": chat_kind,
            "thread_id": thread_id,
            "text": text or "",
            "reply_to": reply_to or "",
            "buttons": json.loads(json.dumps(buttons)) if buttons is not None else None,
            "reply_keyboard": reply_keyboard,
            "parse_mode": parse_mode or "",
            "durable_kind": durable_kind,
            "group_id": group_id or new_id("send"),
            "order_seq": order_seq,
            "idempotency_key": key,
        }
        if media is not None:
            payload["media"] = media
        if caption_rest:
            payload["caption_rest"] = list(caption_rest)
        if fresh:
            # First-dispatch mark for a live turn's reply (see
            # gateway.send): the drain forwards it to the adapter on
            # this row's first delivery attempt only.
            payload["fresh"] = True
        if output_kind is not None:
            # The producer's output classification (see gateway.send):
            # the drain forwards it so the adapter derives the same
            # content keyboard the direct path would.
            payload["output_kind"] = str(output_kind)
        if output_meta is not None:
            payload["output_meta"] = json.loads(json.dumps(output_meta))
        if origin_command is not None:
            # The command this reply answers (see gateway.send):
            # the drain forwards it so the adapter derives the same
            # keyboard the direct path would.
            payload["origin_command"] = str(origin_command)
        if mentions:
            # The ping list (see gateway.send): the drain forwards
            # it on the row's first delivery, like ``fresh``.
            payload["mentions"] = [str(m) for m in mentions if m]
        if system_notification or notification_event_id:
            # Wave 17 marking: this row is our own system/economy
            # notification, claimed exactly-once in the notification
            # ledger at submit time (gateway.send).  The marking
            # rides the durable row so receipts and any drain-side
            # consumer can tell it from conversation, and a retry of
            # this row is recognisably the same notification — never
            # a new conversational turn when it echoes back inbound.
            payload["system_notification"] = True
            if notification_event_id:
                payload["notification_event_id"] = str(
                    notification_event_id)
            if notification_class:
                payload["notification_class"] = str(notification_class)
        if intent_id:
            # Wave 86 (breaker F10): intent identity persisted
            # in the row, not only inside the idempotency key —
            # the drain forwards it to the adapter, whose
            # offline queue dedupes on it after a lost ack.
            payload["intent_id"] = str(intent_id)
        job_id = self.queue.enqueue(
            topic, payload,
            max_attempts=self.max_attempts,
            queueing_lock=key,
        )
        return job_id, False

    def submit(self, **kwargs: Any) -> str:
        """Enqueue one send; returns the job id (see
        :meth:`submit_receipt` for the replay-aware form)."""
        job_id, _replayed = self._submit_impl(**kwargs)
        return job_id

    def submit_receipt(self, **kwargs: Any) -> dict[str, Any]:
        """Submit with replay truth: a repeat idempotency key
        returns ``replayed=True`` and the stored verdict —
        ``already_delivered`` stand-down for a sent row, the
        stuck verdict verbatim, ``delivery_unknown`` for a
        legacy done row with no stored verdict (D3), never a
        second mintable delivered."""
        job_id, replayed = self._submit_impl(**kwargs)
        if not replayed:
            return {"job_id": job_id, "replayed": False,
                    "verdict": "queued", "state": "queued",
                    "ok": False}
        stored = self.job_result(job_id)
        if stored is None:
            job = self.queue.get(job_id)
            verdict = ("in_flight" if job is not None
                       and job.status == "leased" else "queued")
            return {"job_id": job_id, "replayed": True,
                    "verdict": verdict, "state": verdict,
                    "ok": False}
        verdict = str(stored.get("verdict") or "")
        if verdict == "delivered":
            verdict = "already_delivered"
        return {"job_id": job_id, "replayed": True,
                "verdict": verdict or "delivery_unknown",
                "state": str(stored.get("state") or ""),
                "ok": False,
                "message_id": str(stored.get("message_id") or ""),
                "suppressed_reason": (
                    "already_delivered"
                    if verdict == "already_delivered" else "")}

    def job_result(self, job_id: str, *,
                   now: float | None = None) -> dict[str, Any] | None:
        """Terminal outcome for ``job_id`` (None when not terminal).

        A handed-off unknown/queued row reports its named state
        with age/reason/escalation deadline — never ``ok`` and
        never a clean failure."""
        job = self.queue.get(job_id)
        if job is None:
            return None
        moment = time.time() if now is None else float(now)
        if job.status == "done":
            row = self.db.query_one(
                f"SELECT * FROM {self.queue.TABLE} WHERE id = ?",
                (job_id,),
            )
            stored = _parse_json((row or {}).get("result"))
            state = str(stored.get("state") or "")
            verdict = str(stored.get("verdict") or "")
            outcome = _stored_send_outcome(stored)
            if outcome == "delivered" and state in ("sent", ""):
                return {"ok": True, "state": "sent",
                        "verdict": "delivered",
                        "message_id": str(
                            stored.get("message_id") or ""),
                        "attempts": job.attempts, "error": ""}
            if (outcome in STUCK_STATES
                    or outcome in ("already_delivered",
                                   "exhausted", "in_flight")
                    or outcome.startswith("failed")
                    and (verdict or state)
                    or stored.get("delivery_unknown")
                    or stored.get("queued")
                    or state in STUCK_STATES
                    or verdict in STUCK_STATES
                    or state == "failed_terminal"):
                receipt = self._row_receipt(dict(row or {}), moment)
                return {"ok": False,
                        "state": receipt["state"],
                        "verdict": receipt["verdict"],
                        "suppressed_reason": receipt["verdict"],
                        "message_id": receipt["message_id"],
                        "attempts": job.attempts,
                        "error": receipt["error"],
                        "reason": receipt["reason"],
                        "delivery_unknown": receipt["delivery_unknown"],
                        "queued": receipt["queued"],
                        "unknown_since": receipt["unknown_since"],
                        "age_s": receipt["age_s"],
                        "escalate_at": receipt["escalate_at"],
                        "escalated": receipt["escalated"],
                        "escalation_due": receipt["escalation_due"]}
            # D3: legacy done row, no stored verdict — named
            # delivery_unknown, never default-sent.
            return {"ok": False, "state": "delivery_unknown",
                    "verdict": "delivery_unknown",
                    "suppressed_reason": "delivery_unknown",
                    "message_id": str(
                        stored.get("message_id") or ""),
                    "attempts": job.attempts,
                    "error": "legacy_done_no_verdict",
                    "reason": "legacy_done_no_verdict",
                    "delivery_unknown": True, "queued": False,
                    "unknown_since": float(
                        (row or {}).get("updated_at") or moment),
                    "age_s": max(0.0, moment - float(
                        (row or {}).get("updated_at") or moment)),
                    "escalate_at": float(
                        (row or {}).get("updated_at") or moment)
                    + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS,
                    "escalated": False,
                    "escalation_due": False}
        if job.status == "dead":
            row = self.db.query_one(
                f"SELECT error FROM {self.queue.TABLE} WHERE id = ?",
                (job_id,),
            )
            return {"ok": False, "state": "failed_terminal",
                    "verdict": "failed_terminal",
                    "message_id": "",
                    "attempts": job.attempts,
                    "error": str((row or {}).get("error") or "")}
        return None

    # ── draining ───────────────────────────────────────────────────────
    def _rows_for_topic(self, topic: str) -> list[dict[str, Any]]:
        try:
            return self.db.query(
                f"SELECT * FROM {self.queue.TABLE} WHERE topic = ? "
                "ORDER BY created_at, id",
                (topic,),
            )
        except Exception as exc:  # noqa: BLE001 - receipts/drain never crash the caller
            _log.debug("outbox: topic query failed for %s: %s", topic, exc)
            return []

    def _live_jobs(self, topic: str) -> list[dict[str, Any]]:
        """Live (ready/leased) rows for one chat, in send order."""
        rows = [
            r for r in self._rows_for_topic(topic)
            if str(r.get("status")) in ("ready", "leased")
        ]
        rows.sort(key=lambda r: (
            int(_parse_json(r.get("payload")).get("order_seq") or 0),
            float(r.get("created_at") or 0),
        ))
        return rows

    def _head(self, topic: str) -> dict[str, Any] | None:
        live = self._live_jobs(topic)
        return live[0] if live else None

    def deliver_chat(
        self,
        chat_key: str,
        platform: str,
        send_fn: Callable[[dict[str, Any]], Any],
        *,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Drain one chat's queue in order. Returns per-job outcomes.

        Stops at the first head that is leased elsewhere, in backoff, or
        transiently failed (its outcome is not yet known, so later jobs
        must wait). A terminally failed head kills only its own logical
        message's remaining chunks (same ``group_id``); later messages
        still drain.
        """
        topic = _topic_for(platform, chat_key)
        moment = time.time() if now is None else now
        outcomes: list[dict[str, Any]] = []
        try:
            self.queue.reclaim_expired()
        except Exception as exc:  # noqa: BLE001 - reclaim is best-effort
            _log.debug("outbox: reclaim failed: %s", exc)
        while True:
            head = self._head(topic)
            if head is None:
                break
            if str(head.get("status")) == "leased":
                break  # another worker owns the head — do not jump ahead
            if float(head.get("available_at") or 0) > moment:
                break  # head is in backoff — do not jump ahead
            try:
                leased = self.queue.lease(topic, self.worker, batch=1)
            except Exception as exc:  # noqa: BLE001 - per-chat isolation
                _log.warning("outbox: lease failed for %s: %s", topic, exc)
                break
            if not leased:
                break
            job = leased[0]
            # Belt-and-braces: the leased job must be the head. If a race
            # handed us a later job, put it back and stop.
            fresh_head = self._head(topic)
            if fresh_head is not None and str(fresh_head.get("id")) != str(job.id):
                try:
                    self.queue.requeue(job.id,
                                       lease_token=job.lease_token)
                except Exception as exc:  # noqa: BLE001 - best-effort
                    record_failure('outbox.Outbox.deliver_chat', exc)
                break
            payload = dict(job.payload or {})
            # The job's delivery-attempt count rides the payload copy
            # (never persisted back): send functions key first-attempt
            # semantics (the gateway's fresh mark) on it.
            payload["_attempts"] = int(getattr(job, "attempts", 0) or 0)
            try:
                raw = send_fn(payload)
            except Exception as exc:  # noqa: BLE001 - send_fn failure is a send failure
                raw = None
                send_error = f"{type(exc).__name__}: {exc}"
            else:
                send_error = ""
            if isinstance(raw, tuple):
                result, _inner_attempts = raw[0], raw[1] if len(raw) > 1 else 0
            else:
                result = raw
            if result is not None and not isinstance(result, bool):
                normalize_send_result(result)
            _outcome = classify_send_outcome(result) \
                if result is not None else \
                classify_send_outcome(error := send_error)
            ok = _outcome == "delivered"
            message_id = str(getattr(result, "message_id", "") or "")
            error = str(getattr(result, "error", "") or "") or send_error
            if _outcome == "already_delivered":
                # Stand-down: complete suppressed, never sent.
                try:
                    self.queue.complete(
                        job.id,
                        result={"message_id": message_id,
                                "state": "suppressed",
                                "verdict": "already_delivered",
                                "suppressed_reason":
                                    "already_delivered",
                                "error": error or
                                    "already_delivered"},
                        lease_token=job.lease_token)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("outbox: suppressed complete "
                                 "failed for %s: %s", job.id, exc)
                outcomes.append({
                    "job_id": job.id, "ok": False,
                    "state": "suppressed",
                    "verdict": "already_delivered",
                    "suppressed_reason": "already_delivered",
                    "attempts": job.attempts,
                    "message_id": message_id,
                    "error": error or "already_delivered"})
                continue
            if ok:
                try:
                    landed = self.queue.complete(
                        job.id, result={"message_id": message_id,
                                "state": "sent",
                                "verdict": "delivered"},
                        lease_token=job.lease_token)
                    if not landed:
                        # Our send happened, but the lease had been
                        # reclaimed — the current owner will deliver
                        # (at-least-once) and own the terminal state.
                        _log.warning(
                            "outbox: completion refused for %s "
                            "(lease moved on); the send still happened",
                            job.id)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("outbox: complete failed for %s: %s", job.id, exc)
                    landed = False
                if not landed:
                    # D4 ack-persist failure: the send may be
                    # live and the row may lease-reclaim — named
                    # delivery_unknown, never ok/sent.  Media
                    # slice3 consumes this verdict.
                    outcomes.append({
                        "job_id": job.id, "ok": False,
                        "state": "delivery_unknown",
                        "verdict": "delivery_unknown",
                        "suppressed_reason": "delivery_unknown",
                        "delivery_unknown": True, "queued": False,
                        "attempts": job.attempts,
                        "message_id": message_id,
                        "error": "ack_persist_failed",
                        "reason": "ack_persist_failed",
                        "unknown_since": moment,
                        "escalate_at": moment
                        + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS,
                        "escalated": False})
                    continue
                outcomes.append({"job_id": job.id, "ok": True, "state": "sent",
                                 "verdict": "delivered",
                                 "attempts": job.attempts,
                                 "message_id": message_id, "error": ""})
                continue
            if _outcome in (
                    "delivery_unknown", "delivery_unknown_escalated",
                    "queued", "queued_escalated", "in_flight",
                    "exhausted"):
                # Wave 81 exactly-once handoff: the adapter has
                # taken ownership — queued in its own durable
                # outbox for one delivery, or dispatched with a
                # lost ack (may already be live). This row must
                # neither retry (a duplicate) nor fail terminal
                # (a failover copy): complete it as handed off
                # and carry the flags to the caller.
                # Flags win; a flag-stripped named error string
                # parks the same way (never failed_terminal).
                queued = _outcome in ("queued", "queued_escalated")
                state = _outcome if _outcome in STUCK_STATES else (
                    "queued" if queued else "delivery_unknown")
                unknown_since = moment
                escalate_at = (unknown_since
                               + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS)
                _handoff_landed = True
                try:
                    _handoff_landed = bool(self.queue.complete(
                        job.id,
                        result={"message_id": message_id,
                                "state": state,
                                "verdict": state,
                                "suppressed_reason": state,
                                "delivery_unknown": not queued,
                                "queued": queued,
                                "error": error or state,
                                "reason": error or state,
                                "unknown_since": unknown_since,
                                "escalate_at": escalate_at},
                        lease_token=job.lease_token))
                except Exception as exc:  # noqa: BLE001
                    _handoff_landed = False
                    _log.warning(
                        "outbox: handoff complete failed for %s: %s",
                        job.id, exc)
                if not _handoff_landed:
                    # Row can lease-reclaim and resend: report
                    # ack-persist unknown, not parked-clean.
                    error = "ack_persist_failed"
                    state = "delivery_unknown"
                    queued = False
                _log.warning(
                    "outbox: %s for %s (%s) — escalates to owner "
                    "at +%.0fs if unresolved, never blind-resent",
                    state, topic, (error or state)[:120],
                    DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS)
                outcomes.append({
                    "job_id": job.id, "ok": False, "state": state,
                    "verdict": state, "suppressed_reason": state,
                    "attempts": job.attempts,
                    "message_id": message_id, "error": error,
                    "reason": error or state,
                    "delivery_unknown": not queued,
                    "queued": queued,
                    "unknown_since": unknown_since,
                    "escalate_at": escalate_at,
                    "escalated": False})
                continue
            kind = classify_send_error(error or "unknown")
            if kind == "terminal":
                try:
                    self.queue.fail(job.id, error, retry=False,
                                    lease_token=job.lease_token)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("outbox: fail failed for %s: %s", job.id, exc)
                outcomes.append({"job_id": job.id, "ok": False,
                                 "state": "failed_terminal",
                                 "verdict": "failed_terminal",
                                 "attempts": job.attempts,
                                 "message_id": "", "error": error})
                self._cancel_group(topic, str(payload.get("group_id") or ""),
                                   exclude_id=job.id)
                continue
            # Transient, inner retries exhausted: requeue with WorkQueue
            # backoff (or dead when outer attempts are spent), then stop —
            # later jobs wait for this head's outcome — UNLESS the
            # head-of-line bypass applies (H-26): a non-critical head
            # that has failed this many times is skipped so the chat
            # is not blocked forever behind one undeliverable message.
            _bypass_after = getattr(self, "bypass_noncritical_after", 0)
            _kind = str(payload.get("durable_kind") or "chat")
            if (_bypass_after and _kind == "chat"
                    and int(getattr(job, "attempts", 0) or 0) >= _bypass_after):
                try:
                    self.queue.fail(job.id, error, retry=False,
                                    lease_token=job.lease_token)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("outbox: bypass-fail failed for %s: %s", job.id, exc)
                _log.warning(
                    "outbox: skipping head %s for %s after %d attempts "
                    "(head-of-line bypass, non-critical)", job.id, topic,
                    int(getattr(job, "attempts", 0) or 0))
                outcomes.append({"job_id": job.id, "ok": False,
                                 "state": "skipped_after_attempts",
                                 "verdict": "failed_transient",
                                 "attempts": job.attempts,
                                 "message_id": "", "error": error})
                continue
            try:
                self.queue.fail(job.id, error, retry=True,
                                lease_token=job.lease_token)
            except Exception as exc:  # noqa: BLE001
                _log.warning("outbox: fail failed for %s: %s", job.id, exc)
            outcomes.append({"job_id": job.id, "ok": False,
                             "state": "failed_transient",
                             "verdict": "failed_transient",
                             "attempts": job.attempts,
                             "message_id": "", "error": error})
            break
        return outcomes

    def _cancel_group(self, topic: str, group_id: str, *, exclude_id: str) -> None:
        """Cancel a terminally-failed message's remaining chunks."""
        if not group_id:
            return
        for row in self._live_jobs(topic):
            if str(row.get("id")) == exclude_id:
                continue
            payload = _parse_json(row.get("payload"))
            if str(payload.get("group_id") or "") == group_id:
                try:
                    self.queue.cancel(str(row.get("id")))
                except Exception as exc:  # noqa: BLE001
                    _log.debug("outbox: cancel failed for %s: %s",
                               row.get("id"), exc)

    def topics(self) -> list[tuple[str, str, str]]:
        """(topic, platform, chat_key) for every outbox topic —
        the fan-out list for parallel draining (gateway lanes)."""
        try:
            rows = self.db.query(
                f"SELECT DISTINCT topic FROM {self.queue.TABLE} "
                f"WHERE topic LIKE ?",
                (f"{OUTBOX_TOPIC_PREFIX}:%",),
            )
        except Exception as exc:  # noqa: BLE001
            _log.warning("outbox: topic scan failed: %s", exc)
            return []
        out = []
        for row in rows:
            topic = str(row.get("topic") or "")
            platform, chat_key = _split_topic(topic)
            if platform and chat_key:
                out.append((topic, platform, chat_key))
        return sorted(out)

    def drain_all(
        self,
        send_fn: Callable[[dict[str, Any]], Any],
    ) -> dict[str, list[dict[str, Any]]]:
        """Drain every outbox topic. One dead platform cannot jam the
        queue: failures are isolated per topic and draining continues."""
        results: dict[str, list[dict[str, Any]]] = {}
        try:
            topics = [
                str(r.get("topic") or "")
                for r in self.db.query(
                    f"SELECT DISTINCT topic FROM {self.queue.TABLE} "
                    f"WHERE topic LIKE ?",
                    (f"{OUTBOX_TOPIC_PREFIX}:%",),
                )
            ]
        except Exception as exc:  # noqa: BLE001
            _log.warning("outbox: topic scan failed: %s", exc)
            return results
        for topic in sorted(topics):
            platform, chat_key = _split_topic(topic)
            if not platform or not chat_key:
                continue
            try:
                results[topic] = self.deliver_chat(chat_key, platform, send_fn)
            except Exception as exc:  # noqa: BLE001 - per-topic isolation
                _log.warning("outbox: drain failed for %s: %s", topic, exc)
                results[topic] = [{"job_id": "", "ok": False,
                                   "state": "failed_transient",
                                   "attempts": 0, "message_id": "",
                                   "error": f"{type(exc).__name__}: {exc}"}]
        return results

    # ── receipts (G4) ──────────────────────────────────────────────────
    def _row_receipt(self, row: dict[str, Any],
                     moment: float) -> dict[str, Any]:
        """One receipt dict. A handed-off unknown/queued row names
        its real state (never "sent") with age, reason and its
        escalation deadline; legacy rows without those fields
        derive them from ``updated_at``."""
        payload = _parse_json(row.get("payload"))
        stored = _parse_json(row.get("result"))
        status = str(row.get("status") or "")
        stored_state = str(stored.get("state") or "")
        outcome = _stored_send_outcome(stored)
        if status == "dead":
            error = str(row.get("error") or "")
            state = ("failed_terminal"
                     if classify_send_error(error) == "terminal"
                     else "failed_transient")
        elif outcome == "delivered" and status == "done" and \
                stored_state in ("sent", ""):
            state = "sent"
            error = ""
        elif outcome in STUCK_STATES and status == "done":
            # Includes contradictory stored sent/delivered
            # shapes demoted by the closed-shape classifier.
            state = outcome
            error = str(stored.get("error") or row.get("error")
                        or outcome)
        elif outcome in ("already_delivered", "exhausted",
                         "in_flight") and status == "done":
            state = "suppressed"
            error = str(stored.get("error") or row.get("error")
                        or outcome)
        elif outcome.startswith("failed") and status == "done" \
                and (stored_state in ("sent", "failed_terminal",
                                      "suppressed")
                     or str(stored.get("verdict") or "")
                     .startswith("failed")):
            state = outcome
            error = str(stored.get("error") or row.get("error") or "")
        elif stored_state in STUCK_STATES or (
                status == "done" and (stored.get("delivery_unknown")
                                      or stored.get("queued"))):
            state = stored_state if stored_state in STUCK_STATES else (
                "queued" if stored.get("queued")
                and not stored.get("delivery_unknown")
                else "delivery_unknown")
            error = str(stored.get("error") or row.get("error") or "")
        elif stored_state in ("failed_terminal", "suppressed"):
            state = stored_state
            error = str(stored.get("error") or row.get("error") or "")
        elif status == "done":
            # D3 legacy done, no stored verdict (or a stored
            # sent shape that failed the closed shape above).
            state = "delivery_unknown"
            error = str(stored.get("error")
                        or "legacy_done_no_verdict")
        else:
            state = _STATE_MAP.get(status, status or "unknown")
            error = str(row.get("error") or stored.get("error") or "")
        stuck = state in STUCK_STATES
        updated = float(row.get("updated_at") or 0)
        unknown_since = float(stored.get("unknown_since") or 0) or (
            updated if stuck else 0.0)
        escalate_at = float(stored.get("escalate_at") or 0) or (
            unknown_since + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS
            if stuck else 0.0)
        escalated = state in _ESCALATED_FOR.values()
        return {
            "id": str(row.get("id") or ""),
            "platform": str(payload.get("platform") or ""),
            "chat_key": str(payload.get("chat_key") or ""),
            "state": state,
            "verdict": (
                "delivered" if state == "sent"
                else outcome if state == "suppressed"
                and outcome in ("already_delivered", "exhausted",
                                "in_flight")
                else "already_delivered" if state == "suppressed"
                else state if state in STUCK_STATES
                or state.startswith("failed")
                else str(stored.get("verdict") or "")),
            "suppressed_reason": (
                outcome if state in STUCK_STATES
                or state == "suppressed" and outcome in (
                    "already_delivered", "exhausted", "in_flight")
                else str(stored.get("suppressed_reason") or (
                    "already_delivered"
                    if state == "suppressed" else ""))),
            "attempts": int(row.get("attempts") or 0),
            "message_id": str(stored.get("message_id") or ""),
            "error": error,
            "reason": str(stored.get("reason") or error),
            "delivery_unknown": bool(
                state.startswith("delivery_unknown")
                or stored.get("delivery_unknown")
                and state in STUCK_STATES),
            "queued": bool(
                state.startswith("queued")
                or stored.get("queued")
                and state in STUCK_STATES),
            "unknown_since": unknown_since,
            "age_s": (max(0.0, moment - unknown_since)
                      if unknown_since else 0.0),
            "escalate_at": escalate_at,
            "escalated": escalated,
            "escalation_due": bool(
                stuck and not escalated and escalate_at
                and moment >= escalate_at),
            "created_at": float(row.get("created_at") or 0),
            "updated_at": updated,
            "sent_at": updated,
            "durable_kind": str(payload.get("durable_kind") or ""),
            "system_notification": bool(
                payload.get("system_notification")),
            "notification_event_id": str(
                payload.get("notification_event_id") or ""),
            "notification_class": str(
                payload.get("notification_class") or ""),
            "intent_id": str(payload.get("intent_id") or ""),
            "text_preview": (str(payload.get("text") or "")[:120]),
        }

    def receipts(
        self,
        *,
        chat_key: str = "",
        platform: str = "",
        since: float = 0.0,
        limit: int = 200,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Delivery receipts, newest first.

        ``chat_key`` matches a full ``platform:chat_id`` key exactly, or a
        bare chat id (matched against the stored chat id). ``since`` is a
        unix timestamp; rows older than it are excluded. Unknown/
        queued rows name that state with age+reason (slice C)."""
        moment = time.time() if now is None else float(now)
        try:
            rows = self.db.query(
                f"SELECT * FROM {self.queue.TABLE} "
                f"WHERE topic LIKE ? ORDER BY created_at DESC LIMIT ?",
                (f"{OUTBOX_TOPIC_PREFIX}:%", max(int(limit) * 5, 200)),
            )
        except Exception as exc:  # noqa: BLE001 - receipts never crash the CLI
            _log.debug("outbox: receipts query failed: %s", exc)
            return []
        want_chat = (chat_key or "").strip()
        want_platform = (platform or "").strip().lower()
        out: list[dict[str, Any]] = []
        for row in rows:
            payload = _parse_json(row.get("payload"))
            row_platform = str(payload.get("platform") or "")
            row_chat_key = str(payload.get("chat_key") or "")
            row_chat_id = str(payload.get("chat_id") or "")
            if want_platform and row_platform.lower() != want_platform:
                continue
            if want_chat:
                if ":" in want_chat:
                    if row_chat_key != want_chat:
                        continue
                elif row_chat_id != want_chat and row_chat_key != want_chat:
                    continue
            created = float(row.get("created_at") or 0)
            if since and created < since:
                continue
            out.append(self._row_receipt(row, moment))
            if len(out) >= max(1, int(limit)):
                break
        return out

    # ── stuck unknown/queued: escalation + resolution (slice C) ───────
    def _stuck_rows(self) -> list[dict[str, Any]]:
        try:
            return self.db.query(
                f"SELECT * FROM {self.queue.TABLE} "
                "WHERE topic LIKE ? AND status = 'done' "
                "ORDER BY updated_at",
                (f"{OUTBOX_TOPIC_PREFIX}:%",))
        except Exception as exc:  # noqa: BLE001
            _log.debug("outbox: stuck scan failed: %s", exc)
            return []

    def stuck_deliveries(
        self, *, now: float | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Unknown/queued/escalated receipts with age + reason —
        the owner-facing stuck list. Read-only, oldest first.
        Survives restart: it reads the durable rows, not memory."""
        moment = time.time() if now is None else float(now)
        out = [r for r in (self._row_receipt(row, moment)
                           for row in self._stuck_rows())
               if r["state"] in STUCK_STATES]
        return out[:max(1, int(limit))]

    def escalate_stale_delivery_unknown(
        self, *, now: float | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Escalate every due unknown/queued row to its named
        ``*_escalated`` state and return the newly escalated
        receipts — the notify-the-owner-once list. A second
        sweep (or a restarted worker's sweep) returns [] for
        rows already escalated; expiry never resends or drops."""
        moment = time.time() if now is None else float(now)
        out: list[dict[str, Any]] = []
        for row in self._stuck_rows():
            if len(out) >= max(1, int(limit)):
                break
            receipt = self._row_receipt(row, moment)
            if not receipt["escalation_due"]:
                continue
            stored = _parse_json(row.get("result"))
            stored.update({
                "state": _ESCALATED_FOR[receipt["state"]],
                "verdict": _ESCALATED_FOR[receipt["state"]],
                "suppressed_reason":
                    _ESCALATED_FOR[receipt["state"]],
                "unknown_since": receipt["unknown_since"],
                "escalate_at": receipt["escalate_at"],
                "escalated_at": moment,
                "reason": receipt["reason"],
            })
            try:
                # CAS on the exact stored result we read: a racing
                # sweep/resolution wins once, never twice.
                cur = self.db.execute(
                    f"UPDATE {self.queue.TABLE} SET result = ? "
                    "WHERE id = ? AND result = ?",
                    (json.dumps(stored), str(row.get("id") or ""),
                     row.get("result")))
                if not int(getattr(cur, "rowcount", 0) or 0):
                    continue
            except Exception as exc:  # noqa: BLE001
                _log.warning("outbox: escalation write failed for "
                             "%s: %s", row.get("id"), exc)
                continue
            escalated = self._row_receipt(
                {**row, "result": json.dumps(stored)}, moment)
            out.append(escalated)
            _log.warning(
                "outbox: ESCALATED %s for %s (%.0fs unknown): %s "
                "— owner resolution needed, not resent",
                escalated["state"], escalated["chat_key"],
                escalated["age_s"], escalated["reason"][:120])
        return out

    def resolve_delivery_unknown(
        self, job_id: str, *, delivered: bool,
        message_id: str = "", now: float | None = None,
    ) -> dict[str, Any] | None:
        """Owner/reconciler verdict for a stuck row.

        ``delivered=True`` -> ``sent``; ``delivered=False``
        (proven not landed) -> ``failed_terminal`` with the
        original reason preserved. No automatic resend either
        way: a producer that still wants the message submits a
        new logical send. Returns the receipt, or None when the
        row is not stuck."""
        moment = time.time() if now is None else float(now)
        row = self.db.query_one(
            f"SELECT * FROM {self.queue.TABLE} WHERE id = ?",
            (job_id,))
        if row is None:
            return None
        receipt = self._row_receipt(dict(row), moment)
        if receipt["state"] not in STUCK_STATES:
            return None
        stored = _parse_json(row.get("result"))
        stored.update({
            "state": "sent" if delivered else "failed_terminal",
            "verdict": "delivered" if delivered
            else "failed_terminal",
            # Closed shape: resolution clears the stuck
            # markers it supersedes, or the resolved row
            # would read back demoted as still-stuck.  The
            # original stuck reason survives in "reason";
            # "error" must not carry its unknown/queued
            # marker text into the terminal shape.
            "suppressed_reason": "",
            "escalated": False,
            "delivery_unknown": False,
            "queued": False,
            "message_id": str(message_id or
                              stored.get("message_id") or ""),
            "error": "" if delivered
            else "owner_confirmed_not_delivered",
            "reason": receipt["reason"],
            "resolved_at": moment,
            "resolution": ("owner_confirmed_delivered" if delivered
                           else "owner_confirmed_not_delivered"),
        })
        try:
            cur = self.db.execute(
                f"UPDATE {self.queue.TABLE} SET result = ? "
                "WHERE id = ? AND result = ?",
                (json.dumps(stored), job_id, row.get("result")))
            if not int(getattr(cur, "rowcount", 0) or 0):
                return None
        except Exception as exc:  # noqa: BLE001
            _log.warning("outbox: resolve write failed for %s: %s",
                         job_id, exc)
            return None
        return self._row_receipt(
            {**dict(row), "result": json.dumps(stored)}, moment)
