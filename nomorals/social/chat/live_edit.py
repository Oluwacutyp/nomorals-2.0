"""Async live-message edits: the ticker never waits on the network.

The gapfix151 fix moved the sleeps and gates to 1s, but the owner
still saw 1s, then 5s, then 9s on a live display. Measured
(~/workspace/livetimer-fix-verify/measure.py, experiments A–C):

* The ticker thread calls tick() synchronously and tick() blocks on
  emit — the real network edit. Observed cadence = tick_s + edit
  round-trip. With a 3s edit the display shows 1s, 5s, 9s exactly.
  No sleep value fixes that: the floor is one emit round-trip, and
  the ticker adds its own second on top.
* The adapter owns ONE ProgressThrottler for every message
  (TelegramBotAdapter._progress, WhatsAppAdapter._progress). Two
  ticking displays do not share the 1s slot politely — one
  monopolises it and the others starve (measured: with 4 displays
  one got 6 edits, one got 1, one got 0 in 12s). The gate must be
  per message, not per adapter.
* Every edit opens a fresh TLS connection (urllib, no keep-alive):
  ~2.75x the cost of a reused one on the same path. An edit that
  pays DNS + TCP + TLS + POST every second can never hold a 1s
  cadence on a slow box; the Bot API session must keep one
  connection alive (the adapter owns that half — see _api).

This module is the shared mechanism, one per adapter, used by
every live display in its own design (the timer's reporter emit,
the download tracker's ack, the countdown's tick — each keeps its
own render, content and ticker; only the emit goes through here):

* submit() never blocks on the network: it records the LATEST text
  for (chat_id, message_id) and returns immediately. The ticker's
  cadence is its own again — 1s whatever the network does.
* One daemon sender thread drains the queue: at most one edit per
  second PER MESSAGE (the throttle lives per message now, so
  displays stop starving each other), always the latest text —
  older ticks are superseded, never queued behind. A 3s send means
  the display shows 1s then 4s (the network floor), never 1s, 5s,
  9s (the ticker adding its second on top).
* A message whose sends keep failing (deleted message, refused
  edit) is dropped after MAX_CONSECUTIVE_FAILURES with a log line;
  a later submit re-registers it. The countdown's expiry still
  bounds every entry, so nothing is tracked forever.

The queue never raises: submit() and the sender degrade to
best-effort, exactly like progress edits already are.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "LiveEditQueue",
    "LiveEditItem",
    "MIN_EDIT_INTERVAL_S",
    "MAX_CONSECUTIVE_FAILURES",
]

#: Minimum spacing between two sends to the SAME message. Telegram
#: allows ~1 edit/s per message; the queue enforces it per message,
#: not globally — one display's ticks must never eat another's slot.
MIN_EDIT_INTERVAL_S = 1.0

#: After this many consecutive failed sends to one message, the queue
#: drops it (the message is gone or the surface refuses it); a later
#: submit re-registers it.
MAX_CONSECUTIVE_FAILURES = 3


@dataclass
class LiveEditItem:
    """One queued live edit: the latest text for a message, plus the
    render options the sender needs to reproduce the edit exactly."""

    text: str
    buttons: Any = None
    parse_mode: str = ""
    # Addressing context the sender needs (e.g. the adapter's
    # ChatRef — the queue itself keys on plain strings only).
    context: Any = None


#: (chat_id, message_id, item) -> True when the edit landed.
SendFn = Callable[[str, str, LiveEditItem], bool]


class LiveEditQueue:
    """Per-adapter async edit queue for live displays.

    ``send_fn`` is bound by the adapter to its real edit call
    (Telegram: editMessageText via _api; WhatsApp: the bridge edit
    command). The sender thread is the ONLY caller of send_fn, so a
    slow send blocks the sender, never a ticker.
    """

    def __init__(self, send_fn: SendFn, *,
                 min_interval_s: float = MIN_EDIT_INTERVAL_S) -> None:
        self._send_fn = send_fn
        self._min_interval_s = max(0.0, float(min_interval_s))
        self._cond = threading.Condition(threading.Lock())
        self._pending: dict[tuple[str, str], LiveEditItem] = {}
        # (chat_id, message_id) -> (last LANDED send at, its text).
        # Only a landed send counts as "showing": a failed send must
        # not make the retry look like a duplicate.
        self._last_sent: dict[tuple[str, str], tuple[float, str]] = {}
        # (chat_id, message_id) -> last send ATTEMPT at (landed or
        # not): the per-message interval is measured attempt to
        # attempt, so a failing message is not hammered either.
        self._last_attempt: dict[tuple[str, str], float] = {}
        self._failures: dict[tuple[str, str], int] = {}
        # Keys whose send_fn call is in flight right now (flush()
        # waits on these too — an empty pending dict does not mean
        # the last send has landed).
        self._in_flight: set[tuple[str, str]] = set()
        self._sender: threading.Thread | None = None
        self._stopped = False

    def submit(self, chat_id: str, message_id: str, text: str, *,
               buttons: Any = None, parse_mode: str = "",
               context: Any = None) -> bool:
        """Record the latest text for a message. Never blocks on the
        network; returns False only when the queue is stopped."""
        key = (str(chat_id), str(message_id))
        with self._cond:
            if self._stopped:
                return False
            self._pending[key] = LiveEditItem(
                text=text, buttons=buttons, parse_mode=parse_mode,
                context=context)
            self._failures.pop(key, None)
            self._ensure_sender_locked()
            self._cond.notify_all()
            return True

    def pending_count(self) -> int:
        """Messages with an unsent edit (tests + diagnostics)."""
        with self._cond:
            return len(self._pending)

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until the queue is empty or the timeout elapses.
        Tests only — production never waits on delivery."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._cond:
            while (self._pending or self._in_flight) \
                    and time.monotonic() < deadline:
                self._cond.wait(timeout=max(0.0, deadline - time.monotonic()))
            return not self._pending and not self._in_flight

    def stop(self) -> None:
        """Stop the sender thread (tests + shutdown). Pending edits
        are dropped, never sent after stop."""
        with self._cond:
            self._stopped = True
            self._pending.clear()
            self._cond.notify_all()
        sender = self._sender
        if sender is not None and sender is not threading.current_thread():
            sender.join(timeout=2.0)

    # ── sender ────────────────────────────────────────────────

    def _ensure_sender_locked(self) -> None:
        if self._sender is None or not self._sender.is_alive():
            self._sender = threading.Thread(
                target=self._sender_loop, name="live-edit-sender",
                daemon=True)
            self._sender.start()

    def _sender_loop(self) -> None:
        while True:
            key, item = self._next_due()
            if key is None:
                return  # stopped
            with self._cond:
                self._in_flight.add(key)
                self._cond.notify_all()
            try:
                landed = bool(self._send_fn(key[0], key[1], item))
            except Exception:  # noqa: BLE001 - sender never dies
                _log.debug("live-edit send failed for %s", key,
                           exc_info=True)
                landed = False
            with self._cond:
                self._in_flight.discard(key)
                if landed:
                    self._last_sent[key] = (time.monotonic(), item.text)
                    self._failures.pop(key, None)
                else:
                    fails = self._failures.get(key, 0) + 1
                    if fails >= MAX_CONSECUTIVE_FAILURES:
                        _log.debug(
                            "live-edit dropping %s after %d failed sends",
                            key, fails)
                        self._pending.pop(key, None)
                        self._failures.pop(key, None)
                        self._last_sent.pop(key, None)
                    else:
                        self._failures[key] = fails
                        # Keep the item pending: the next pass retries
                        # it once its per-message interval elapses.
                        self._pending[key] = item
                self._cond.notify_all()

    def _next_due(self) -> tuple[tuple[str, str] | None,
                                 LiveEditItem | None]:
        """Wait for a message whose per-message interval has elapsed
        and take its latest text. Identical text to the last LANDED
        send is skipped without a network call (Telegram 400s on an
        unchanged edit) — a failed send never counts as landed, so
        its retry is not mistaken for a duplicate. Returns
        (None, None) on stop."""
        with self._cond:
            while True:
                if self._stopped:
                    return None, None
                now = time.monotonic()
                best_key: tuple[str, str] | None = None
                best_last = 0.0
                wait_s: float | None = None
                for key, item in list(self._pending.items()):
                    last_sent = self._last_sent.get(key)
                    if last_sent is not None \
                            and item.text == last_sent[1]:
                        # Already showing this text: nothing to send.
                        self._pending.pop(key, None)
                        continue
                    last_attempt = self._last_attempt.get(key, 0.0)
                    due_in = self._min_interval_s - (now - last_attempt)
                    if due_in <= 0:
                        # Earliest last attempt first: fairness across
                        # displays sharing this sender.
                        if best_key is None or last_attempt < best_last:
                            best_key, best_last = key, last_attempt
                    elif wait_s is None or due_in < wait_s:
                        wait_s = due_in
                if best_key is not None:
                    item = self._pending.pop(best_key)
                    # Record the attempt NOW (before the network
                    # call): the interval is measured send to send,
                    # and a slow send must not earn a second
                    # immediate send for the same message.
                    self._last_attempt[best_key] = now
                    return best_key, item
                # Nothing due yet: wait for a submit, or until the
                # earliest message becomes due.
                self._cond.wait(timeout=wait_s)
