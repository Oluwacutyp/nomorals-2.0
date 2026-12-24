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
* A rate-limited send (the surface's 429, raised by send_fn as
  :class:`LiveEditRateLimited` with the surface's retry_after) is
  NOT a failure: the message backs off until retry_after
  elapses and is tried again — never dropped, never counted —
  so a flood-control pause can never kill a working message or
  break the command it belongs to.

Wave 55 (the old-slow regression, re-measured): ONE sender thread
meant one slow/flood-sleeping edit (WhatsApp bridge timeout 15s,
Bot API final sleeping inside its 429 retry) froze EVERY display
behind it — per-message throttle, global stall. The queue is now
bounded-parallel lanes: per-message single-flight + interval +
latest-only coalescing, other messages proceed concurrently, and
a final render outranks queued ticks. A failed/rate-limited
in-flight tick can no longer clobber a newer pending/final item
on requeue (that silently ate finals), tick submits no longer
reset the failure count (a dead message ticked at 1/s never
dropped), caller sequence numbers drop stale out-of-order ticks,
and :meth:`LiveEditQueue.supersede` is the barrier a synchronous
final crosses so no queued tick can land after it.

The queue never raises: submit() and the sender degrade to
best-effort, exactly like progress edits already are.
"""

from __future__ import annotations

import inspect
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from ...core.limits import register_cap

_log = logging.getLogger(__name__)

__all__ = [
    "LiveEditQueue",
    "LiveEditItem",
    "LiveEditRateLimited",
    "MIN_EDIT_INTERVAL_S",
    "MAX_CONSECUTIVE_FAILURES",
    "LiveEditMode",
    "RouteCapability",
    "ROUTE_CAPABILITIES",
    "capability_for",
    "LiveEditTransport",
    "adapter_transport",
    "LiveStreamResult",
    "LiveEditSession",
    "open_live_edit",
]

#: Minimum spacing between two sends to the SAME message. Telegram
#: allows ~1 edit/s per message; the queue enforces it per message,
#: not globally — one display's ticks must never eat another's slot.
MIN_EDIT_INTERVAL_S = 1.0

#: After this many consecutive failed sends to one message, the queue
#: drops it (the message is gone or the surface refuses it); a later
#: submit re-registers it. Registered cap (slice 28), protective;
#: 0 = never drop a failing edit (retry it on every pass).
MAX_CONSECUTIVE_FAILURES = register_cap(
    "NM_SOCIAL_CHAT_LIVE_EDIT_MAX_CONSECUTIVE_FAILURES",
    3,
    area="social",
    what="most consecutive failed live-edit sends before the message is dropped (0 = never drop)",
    protective=True,
)


class LiveEditRateLimited(Exception):
    """A send_fn's signal that the surface rate-limited this edit.

    Carries the surface's own ``retry_after`` (seconds, as reported
    by the surface — Telegram's 429 ``parameters.retry_after``).
    The queue backs this message off until then instead of counting
    a failure: a 429 is a slow-down signal, not a dead message, so
    it must never count toward the drop-after-N rule and must never
    break the command whose working message it is. Raising it never
    kills the sender loop. ``retry_after_s`` <= 0 means "back off
    one minimum interval".
    """

    def __init__(self, retry_after_s: float = 0.0) -> None:
        super().__init__(
            f"rate limited, retry after {retry_after_s}s")
        self.retry_after_s = max(0.0, float(retry_after_s or 0.0))


@dataclass
class LiveEditItem:
    """One queued live edit: the latest text for a message, plus the
    render options the sender needs to reproduce the edit exactly."""

    text: str
    buttons: Any = None
    parse_mode: str = ""
    # The origin command the edit answers ("" when unknown): the
    # sender derives the edit's keyboard from it when the item
    # carries no authored buttons, exactly like a fresh send.
    origin_command: str = ""
    # Addressing context the sender needs (e.g. the adapter's
    # ChatRef — the queue itself keys on plain strings only).
    context: Any = None
    # The terminal render: never superseded by a later tick, never
    # skipped as "identical text" (its buttons may differ), and due
    # immediately (flood backoff still applies).
    final: bool = False
    # Queue-assigned arrival order (monotonic per queue): a requeue
    # after failure/flood only happens when nothing newer is
    # pending, so an old in-flight tick can never overwrite the
    # coalesced latest or a final submitted while it was flying.
    seq: int = 0
    stream: str = ""


#: (chat_id, message_id, item) -> True when the edit landed.
SendFn = Callable[[str, str, LiveEditItem], bool]


class LiveEditQueue:
    """Per-adapter async edit queue for live displays.

    ``send_fn`` is bound by the adapter to its real edit call
    (Telegram: editMessageText via _api; WhatsApp: the bridge edit
    command). Bounded-parallel sender lanes (``max_workers``) are
    the only callers of send_fn: per message at most one send is
    in flight and sends are spaced ``min_interval_s`` apart, but a
    slow send for one message never stalls another display — the
    wave-55 fix for the single-sender global stall. Finals are
    picked before ticks. ``submit`` never blocks on the network.
    """

    def __init__(self, send_fn: SendFn, *,
                 min_interval_s: float = MIN_EDIT_INTERVAL_S,
                 max_workers: int = 8) -> None:
        self._send_fn = send_fn
        self._min_interval_s = max(0.0, float(min_interval_s))
        self._max_workers = max(1, int(max_workers))
        self._cond = threading.Condition(threading.Lock())
        self._pending: dict[tuple[str, str], LiveEditItem] = {}
        # (chat_id, message_id) -> (last LANDED send at, its text,
        # its buttons repr). Only a landed send counts as
        # "showing": a failed send must not make the retry look
        # like a duplicate.
        self._last_sent: dict[tuple[str, str],
                              tuple[float, str, str]] = {}
        # (chat_id, message_id) -> last send ATTEMPT at (landed or
        # not): the per-message interval is measured attempt to
        # attempt, so a failing message is not hammered either.
        self._last_attempt: dict[tuple[str, str], float] = {}
        # (chat_id, message_id) -> monotonic deadline before which
        # no attempt is made (flood-control backoff).
        self._backoff_until: dict[tuple[str, str], float] = {}
        self._failures: dict[tuple[str, str], int] = {}
        # Keys whose send_fn call is in flight right now: excluded
        # from due selection (per-message single-flight), waited on
        # by flush()/supersede().
        self._in_flight: set[tuple[str, str]] = set()
        # Keys with a final render pending/in flight (or superseded
        # for a synchronous final): ticks for them are ignored so a
        # stale tick can never land after the final text + buttons.
        self._final_keys: set[tuple[str, str]] = set()
        # Caller-sequence guard: key -> (stream, highest sequence
        # accepted). A tick arriving out of order (concurrent
        # ticker vs milestone threads) with a sequence at/below the
        # highest seen for its stream is stale and dropped; a new
        # stream token on the same message resets the guard (a new
        # session reusing the message is not stale).
        self._seq_state: dict[tuple[str, str], tuple[str, int]] = {}
        # Landed-final tombstones: key -> (until, stream). A stale
        # tick arriving just after the final landed must not
        # repaint over it; a tick carrying a NEW stream token is a
        # genuine reuse and passes.
        self._final_tombstone: dict[tuple[str, str],
                                    tuple[float, str]] = {}
        self._next_seq = 0
        self._senders: list[threading.Thread] = []
        self._stopped = False
        # Honest counters (diagnostics + speed proof): submits,
        # coalesced-away pendings, stale drops, sends, floods.
        self.stats = {"submitted": 0, "coalesced": 0,
                      "dropped_stale": 0, "sent": 0,
                      "rate_limited": 0, "failed": 0}

    def submit(self, chat_id: str, message_id: str, text: str, *,
               buttons: Any = None, parse_mode: str = "",
               context: Any = None, origin_command: str = "",
               final: bool = False, sequence: int | None = None,
               stream: str = "") -> bool:
        """Record the latest text for a message. Never blocks on the
        network; returns False only when the queue is stopped.
        A stale tick (after a final, or sequence not advancing its
        stream) is accepted-and-dropped (True): the caller must not
        fall back to a synchronous edit that would go backwards."""
        key = (str(chat_id), str(message_id))
        with self._cond:
            if self._stopped:
                return False
            if key in self._final_keys and not final:
                self.stats["dropped_stale"] += 1
                return True  # final already queued: tick is stale
            if not final:
                tomb = self._final_tombstone.get(key)
                if tomb is not None and time.monotonic() < tomb[0] \
                        and not (stream and stream != tomb[1]):
                    self.stats["dropped_stale"] += 1
                    return True
            if sequence is not None:
                stream_key = str(stream or "")
                seen_stream, seen_seq = self._seq_state.get(
                    key, (stream_key, -1))
                if seen_stream == stream_key \
                        and int(sequence) <= seen_seq and not final:
                    self.stats["dropped_stale"] += 1
                    return True
                self._seq_state[key] = (
                    stream_key, max(int(sequence),
                                    seen_seq if seen_stream == stream_key
                                    else -1))
            if final:
                self._final_keys.add(key)
                # A terminal render earns fresh failure chances:
                # ticks failing must not eat the final's budget.
                self._failures.pop(key, None)
            if key in self._pending:
                self.stats["coalesced"] += 1
            self._next_seq += 1
            self._pending[key] = LiveEditItem(
                text=text, buttons=buttons, parse_mode=parse_mode,
                context=context, origin_command=origin_command,
                final=bool(final), seq=self._next_seq,
                stream=str(stream or ""))
            self.stats["submitted"] += 1
            # NOTE: tick submits deliberately do NOT reset the
            # failure count — a 1/s ticker resetting it meant a
            # dead message was retried forever and never dropped.
            self._ensure_senders_locked()
            self._cond.notify_all()
            return True

    def supersede(self, chat_id: str, message_id: str, *,
                  timeout: float = 20.0) -> bool:
        """Barrier before a SYNCHRONOUS final edit of this message:
        drop any pending tick, block later ticks, and wait for an
        in-flight tick to land, so nothing queued can overwrite
        the final after it. True when the lane is clear; False on
        timeout/stopped (caller should queue its final instead of
        racing the in-flight tick)."""
        key = (str(chat_id), str(message_id))
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._cond:
            if self._stopped:
                return False
            self._final_keys.add(key)
            self._pending.pop(key, None)
            self._cond.notify_all()
            while key in self._in_flight \
                    and time.monotonic() < deadline:
                self._cond.wait(
                    timeout=max(0.0, deadline - time.monotonic()))
            return key not in self._in_flight

    def release_final(self, chat_id: str, message_id: str) -> None:
        """Clear a supersede/final guard after a synchronous final
        landed (or failed into its fallback send): the message may
        be reused by a later stream/card revision."""
        key = (str(chat_id), str(message_id))
        with self._cond:
            self._final_keys.discard(key)
            self._seq_state.pop(key, None)
            self._final_tombstone[key] = (
                time.monotonic() + 30.0, "")
            self._cond.notify_all()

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
        """Stop the sender lanes (tests + shutdown). Pending edits
        are dropped, never sent after stop."""
        with self._cond:
            self._stopped = True
            self._pending.clear()
            self._final_keys.clear()
            self._cond.notify_all()
        for sender in list(self._senders):
            if sender is not threading.current_thread():
                sender.join(timeout=2.0)

    # ── sender lanes ──────────────────────────────────────────

    def _ensure_senders_locked(self) -> None:
        # Grow lanes with demand (distinct messages wanting a
        # send), capped: one display keeps one lane, many displays
        # never queue behind one slow edit.
        want = min(self._max_workers,
                   max(1, len(self._pending) + len(self._in_flight)))
        alive = [t for t in self._senders if t.is_alive()]
        self._senders = alive
        while len(self._senders) < want:
            sender = threading.Thread(
                target=self._sender_loop,
                name=f"live-edit-sender-{len(self._senders)}",
                daemon=True)
            self._senders.append(sender)
            sender.start()

    def _sender_loop(self) -> None:
        while True:
            key, item = self._next_due()
            if key is None:
                return  # stopped
            try:
                landed = bool(self._send_fn(key[0], key[1], item))
            except LiveEditRateLimited as exc:
                # Flood control: back this message off until the
                # surface says it may be tried again. NOT a
                # failure — and never clobber a newer pending item
                # (coalesced tick or final) submitted while this
                # send was in flight: the newer item is the truth,
                # this one is already history.
                with self._cond:
                    self._in_flight.discard(key)
                    self.stats["rate_limited"] += 1
                    self._backoff_until[key] = (
                        time.monotonic()
                        + max(exc.retry_after_s,
                              self._min_interval_s))
                    newer = self._pending.get(key)
                    if newer is None:
                        self._pending[key] = item
                    self._cond.notify_all()
                continue
            except Exception:  # noqa: BLE001 - sender never dies
                _log.debug("live-edit send failed for %s", key,
                           exc_info=True)
                landed = False
            with self._cond:
                self._in_flight.discard(key)
                if landed:
                    self.stats["sent"] += 1
                    if item.final:
                        self._final_keys.discard(key)
                        self._seq_state.pop(key, None)
                        self._final_tombstone[key] = (
                            time.monotonic() + 30.0, item.stream)
                    self._last_sent[key] = (
                        time.monotonic(), item.text,
                        repr(item.buttons))
                    self._failures.pop(key, None)
                    self._backoff_until.pop(key, None)
                else:
                    self.stats["failed"] += 1
                    newer = self._pending.get(key)
                    if True:
                        # Count every failed send: a ticker
                        # supplying a newer tick each pass must not
                        # keep a dead message alive forever. A
                        # pending FINAL is never dropped by tick
                        # failures — it gets its own attempts.
                        fails = self._failures.get(key, 0) + 1
                        if MAX_CONSECUTIVE_FAILURES and fails >= MAX_CONSECUTIVE_FAILURES \
                                and not (newer is not None and newer.final):
                            _log.debug(
                                "live-edit dropping %s after %d failed sends",
                                key, fails)
                            self._pending.pop(key, None)
                            self._failures.pop(key, None)
                            self._last_sent.pop(key, None)
                            self._final_keys.discard(key)
                            self._seq_state.pop(key, None)
                        else:
                            self._failures[key] = fails
                            # Retry the SAME item once its interval
                            # elapses — only if nothing newer came.
                            if newer is None:
                                self._pending[key] = item
                self._cond.notify_all()

    def _next_due(self) -> tuple[tuple[str, str] | None,
                                 LiveEditItem | None]:
        """Wait for a message whose per-message interval has elapsed
        (and which is not already in flight) and take its latest
        text. Finals outrank ticks; among equals the earliest last
        attempt wins (fairness). Identical text+buttons to the last
        LANDED send is skipped without a network call. Returns
        (None, None) on stop."""
        with self._cond:
            while True:
                if self._stopped:
                    return None, None
                now = time.monotonic()
                best_key: tuple[str, str] | None = None
                best_rank: tuple[int, float, int] | None = None
                wait_s: float | None = None
                for key, item in list(self._pending.items()):
                    if key in self._in_flight:
                        continue  # per-message single-flight
                    last_sent = self._last_sent.get(key)
                    if last_sent is not None \
                            and item.text == last_sent[1] \
                            and repr(item.buttons) == last_sent[2] \
                            and not item.final \
                            and not item.origin_command:
                        # Already showing exactly this: no send.
                        self._pending.pop(key, None)
                        continue
                    last_attempt = self._last_attempt.get(key, 0.0)
                    due_in = (0.0 if item.final else
                              self._min_interval_s - (now - last_attempt))
                    backoff_until = self._backoff_until.get(key, 0.0)
                    if backoff_until > now:
                        due_in = max(due_in, backoff_until - now)
                    if due_in <= 0:
                        # Final first, then earliest attempt, then
                        # arrival order.
                        rank = (0 if item.final else 1,
                                last_attempt, item.seq)
                        if best_rank is None or rank < best_rank:
                            best_key, best_rank = key, rank
                    elif wait_s is None or due_in < wait_s:
                        wait_s = due_in
                if best_key is not None:
                    item = self._pending.pop(best_key)
                    # Record the attempt NOW (before the network
                    # call) and claim the lane for this message.
                    self._last_attempt[best_key] = now
                    self._in_flight.add(best_key)
                    self._cond.notify_all()
                    return best_key, item
                # Nothing due: wait for a submit/completion, or
                # until the earliest message becomes due. When the
                # only pendings are in flight, completions notify.
                self._cond.wait(timeout=wait_s)

# ── per-route capability + streaming session (wave 18) ──────────
#
# Live edits are a PER-ROUTE capability, never a platform guess:
# the same Telegram chat reached through the Bot API, an MTProto
# bot session, and the userbot account has three different edit
# contracts, and WhatsApp's edit dies 15 minutes after the send.
# Every row below is labelled with how it is known —
# ``verified-in-code`` (a seam in this repo does it),
# ``verified-docs`` (the platform's own documentation says so),
# ``unverified-live`` (no live account has proven it in this
# wave; the gate is named in docs/LIVE_EDIT.md). A route with no
# proven edit seam streams by buffering and sending the complete
# final exactly once — never by spraying partial messages.

VERIFIED_IN_CODE = "verified-in-code"
VERIFIED_DOCS = "verified-docs"
UNVERIFIED_LIVE = "unverified-live"
NOT_WIRED = "not-wired-in-code"


class LiveEditMode(str, Enum):
    """How a route shows a streaming reply."""

    EDIT = "edit"                # placeholder, then edit it in place
    DRAFT = "draft"              # ephemeral draft, final is a new send
    NEW_MESSAGE = "new_message"  # buffer; one complete final send


@dataclass(frozen=True)
class RouteCapability:
    """One route's live-edit contract. ``mode`` is the default
    streaming mode; ``draft_private_only`` routes may opt into
    DRAFT in private chats when the caller asks."""

    route: str
    mode: LiveEditMode
    own_only: bool
    edit_window_s: float | None  # None = no documented window / n/a
    min_interval_s: float
    buttons_final: str  # markup|action_lines|interactive|view|none
    draft_private_only: bool
    evidence: tuple[str, ...]
    seam: str
    fallback: str
    notes: str = ""


def _cap(**kw: Any) -> RouteCapability:
    return RouteCapability(**kw)


ROUTE_CAPABILITIES: dict[str, RouteCapability] = {
    # Bot API: editMessageText edits the bot's OWN messages (docs:
    # business messages not sent by the bot are the 48h exception;
    # our placeholder is bot-sent). sendMessageDraft streams an
    # ephemeral draft in PRIVATE chats only and must be finalized
    # with sendMessage — wired as an opt-in seam, not the default,
    # until a live bot proves it on this account.
    "telegram-bot": _cap(
        route="telegram-bot", mode=LiveEditMode.EDIT, own_only=True,
        edit_window_s=None, min_interval_s=1.0, buttons_final="markup",
        draft_private_only=True,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS, UNVERIFIED_LIVE),
        seam="TelegramBotAdapter._send_live_edit/editMessageText + "
             "queue_live_edit; send_message_draft (opt-in)",
        fallback="one new sendMessage with the complete final",
        notes="429 carries parameters.retry_after; 'message is not "
              "modified' counts as landed."),
    "telegram-personal": _cap(
        route="telegram-personal", mode=LiveEditMode.EDIT, own_only=True,
        edit_window_s=None, min_interval_s=1.0, buttons_final="markup",
        draft_private_only=True,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS, UNVERIFIED_LIVE),
        seam="same TelegramBotAdapter class, owner-only instance",
        fallback="one new sendMessage with the complete final"),
    # MTProto userbot: messages.editMessage is documented for BOTH
    # users and bots, with MESSAGE_AUTHOR_REQUIRED /
    # MESSAGE_EDIT_TIME_EXPIRED refusals — so a user account CAN
    # edit its own messages (Stephanie's doubt, answered by the
    # method page + the existing Telethon edit_message verb), but
    # no inline keyboard renders for a user account: final buttons
    # ride as tappable action lines in the text. FloodWaitError
    # carries the backoff. Live cadence on the owner's account is
    # the owed proof.
    "telegram": _cap(
        route="telegram", mode=LiveEditMode.EDIT, own_only=True,
        edit_window_s=None, min_interval_s=1.0,
        buttons_final="action_lines", draft_private_only=False,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS, UNVERIFIED_LIVE),
        seam="TelegramAdapter.edit_message (Telethon edit_message) + "
             "queue_live_edit (wave 18)",
        fallback="one new send with the complete final",
        notes="edit window: docs name MESSAGE_EDIT_TIME_EXPIRED but "
              "no duration; treated as unknown, refusal falls back."),
    # MTProto with a BOT token: the method page says bots may call
    # messages.editMessage, but this repo's bot-token session is a
    # lookup spine with NO send/edit seam — claiming the route
    # would be assuming. Buffer + final send until wired+proven.
    "telegram-mtproto-bot": _cap(
        route="telegram-mtproto-bot", mode=LiveEditMode.NEW_MESSAGE,
        own_only=True, edit_window_s=None, min_interval_s=1.0,
        buttons_final="markup", draft_private_only=False,
        evidence=(VERIFIED_DOCS, NOT_WIRED, UNVERIFIED_LIVE),
        seam="none (BotTokenSession is lookup-only)",
        fallback="one new message with the complete final"),
    # WhatsApp: own text messages, 15-minute window (Help Center),
    # via both bridges' edit commands; the replacement carries the
    # keyboard. A refused keyboard-clearing edit already falls
    # back inside the adapter to revoke + resend — the session
    # therefore never sends interim clearing edits (ticks ride
    # edit_progress) and accepts a revoke_resend verdict id as
    # the final, never a second fallback send.
    "whatsapp": _cap(
        route="whatsapp", mode=LiveEditMode.EDIT, own_only=True,
        edit_window_s=900.0, min_interval_s=1.0,
        buttons_final="interactive", draft_private_only=False,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS, UNVERIFIED_LIVE),
        seam="WhatsAppAdapter.edit_progress/edit_message + "
             "queue_live_edit (bridges: whatsmeow BuildEdit / "
             "Baileys MESSAGE_EDIT)",
        fallback="one new send with the complete final",
        notes="window expiry is checked before editing; expired = "
              "fallback send, no doomed edit attempt."),
    # Discord (user client in this repo): own messages editable
    # via fetch + message.edit, view carries final buttons.
    # discord.py honours 429 retry_after internally; the session
    # still coalesces at 1s and treats a surfaced 429 as backoff.
    "discord": _cap(
        route="discord", mode=LiveEditMode.EDIT, own_only=True,
        edit_window_s=None, min_interval_s=1.0, buttons_final="view",
        draft_private_only=False,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS, UNVERIFIED_LIVE),
        seam="DiscordAdapter.edit_message + queue_live_edit (wave 18)",
        fallback="one new send with the complete final"),
    # In-process surfaces have no edit seam in code: web captures
    # append-only reply parts, local prints to stdout. Buffering
    # to one complete final is the honest native behaviour; a
    # future web push channel can claim EDIT only when wired.
    "web": _cap(
        route="web", mode=LiveEditMode.NEW_MESSAGE, own_only=True,
        edit_window_s=None, min_interval_s=0.0, buttons_final="none",
        draft_private_only=False,
        evidence=(VERIFIED_IN_CODE,),
        seam="none (WebAdapter.send appends reply parts)",
        fallback="the buffered final is the only send"),
    "local": _cap(
        route="local", mode=LiveEditMode.NEW_MESSAGE, own_only=True,
        edit_window_s=None, min_interval_s=0.0, buttons_final="none",
        draft_private_only=False,
        evidence=(VERIFIED_IN_CODE,),
        seam="none (LocalAdapter.send prints; CLI has no in-place "
             "message identity)",
        fallback="the buffered final is the only send"),
    "sms": _cap(
        route="sms", mode=LiveEditMode.NEW_MESSAGE, own_only=True,
        edit_window_s=None, min_interval_s=0.0, buttons_final="none",
        draft_private_only=False,
        evidence=(VERIFIED_IN_CODE, VERIFIED_DOCS),
        seam="none (SMS cannot edit a delivered message)",
        fallback="the buffered final is the only send"),
    # WhatsApp Cloud API: no message edit verb exists; buffer
    # and send the complete final once (templates/24h window
    # are the route's shape, not an edit seam).
    "whatsapp-cloud": _cap(
        route="whatsapp-cloud", mode=LiveEditMode.NEW_MESSAGE,
        own_only=True, edit_window_s=None, min_interval_s=0.0,
        buttons_final="interactive", draft_private_only=False,
        evidence=(VERIFIED_DOCS, NOT_WIRED, UNVERIFIED_LIVE),
        seam="none (Cloud API has no edit; route not provisioned)",
        fallback="the buffered final is the only send"),
    "webhook": _cap(
        route="webhook", mode=LiveEditMode.NEW_MESSAGE, own_only=True,
        edit_window_s=None, min_interval_s=0.0, buttons_final="none",
        draft_private_only=False,
        evidence=(VERIFIED_IN_CODE,),
        seam="none (WebhookAdapter.send appends reply parts)",
        fallback="the buffered final is the only send"),
}

_ROUTE_ALIASES = {
    # Same aliases platform_limits resolves, so a route named
    # either way lands on the same capability row.
    "tgbot": "telegram-bot",
    "tgpersonal": "telegram-personal",
    "tg": "telegram",
    "wa": "whatsapp",
    "twilio": "sms",
    "webapp": "web",
    "telegram-userbot": "telegram",
    "telegram-mtproto-userbot": "telegram",
    "telegram-mtproto": "telegram",
    "cli": "local",
    "console": "local",
    # Wave 22: route_router route ids and parity surface ids
    # resolve to the same rows. Before this, capability_for(
    # "tg-bot-api-public") / ("wa-whatsmeow") fell through to
    # the unknown-route NEW_MESSAGE contract — a route that CAN
    # edit silently buffered instead, per-route fallback wrong
    # for every router-named route.
    "tg-bot-api-personal": "telegram-personal",
    "tg-bot-api-public": "telegram-bot",
    "tg-mtproto-bot": "telegram-mtproto-bot",
    "tg-mtproto-userbot": "telegram",
    "wa-whatsmeow": "whatsapp",
    "wa-baileys": "whatsapp",
    "discord-gateway": "discord",
    "web-console": "web",
    "cli-local": "local",
    "wa-cloud": "whatsapp-cloud",
    "sms-twilio": "sms",
    "webhook-http": "webhook",
    "telegram-personal": "telegram-personal",
    "telegram-public": "telegram-bot",
    "whatsapp-self": "whatsapp",
    "whatsapp-dm": "whatsapp",
    "whatsapp-group": "whatsapp",
    "whatsapp-status": "whatsapp",
}


def capability_for(route: str) -> RouteCapability:
    """The capability row for a route name (adapter ``name`` /
    platform). Unknown routes get the safe contract: buffer and
    send the complete final once, labelled unverified — never an
    assumed edit seam."""
    key = _ROUTE_ALIASES.get(str(route or "").strip().lower(),
                             str(route or "").strip().lower())
    cap = ROUTE_CAPABILITIES.get(key)
    if cap is not None:
        return cap
    return RouteCapability(
        route=key or "unknown", mode=LiveEditMode.NEW_MESSAGE,
        own_only=True, edit_window_s=None, min_interval_s=0.0,
        buttons_final="none", draft_private_only=False,
        evidence=(UNVERIFIED_LIVE,), seam="none known",
        fallback="the buffered final is the only send",
        notes="unknown route: no edit capability assumed")


@dataclass
class LiveEditTransport:
    """The three verbs a session needs, route-shaped by the caller.

    ``send(text, buttons) -> message_id | None``
    ``edit(message_id, text, buttons) -> bool | new_message_id`` —
    interim edits pass ``buttons=None`` meaning "tick: no buttons,
    do not derive"; the final passes the authored buttons (or
    ``None`` = derive, adapter-transport only). May raise
    :class:`LiveEditRateLimited`.
    ``draft(text) -> bool`` (ephemeral; final is still a send).
    """

    send: Callable[[str, Any], str | None]
    edit: Callable[[str, str, Any], Any] | None = None
    draft: Callable[[str], bool] | None = None
    # True when interim edits ride a coalescing queue that owns
    # the per-message interval/latest-only/backoff: the session
    # then submits EVERY update at once instead of pre-throttling
    # (double-throttle phase lag was part of the old-slow shape —
    # the queue, not the session, is the one gate).
    coalesces: bool = False
    # Barrier before the synchronous final: drop pending ticks,
    # wait out an in-flight tick. False = lane not clear (the
    # final must queue behind the tick, never race it).
    supersede: Callable[[str], bool] | None = None
    # Release the supersede guard after the terminal settled.
    release: Callable[[str], None] | None = None
    # Queue the final behind an in-flight tick (supersede timed
    # out): accepted = it will land in order; no fallback send.
    queue_final: Callable[[str, str, Any], bool] | None = None


@dataclass
class LiveStreamResult:
    ok: bool
    state: str  # complete | cancelled | error
    mode_used: str
    message_id: str = ""
    fallback_used: bool = False
    edits_attempted: int = 0
    updates_coalesced: int = 0
    updates_dropped_nonmonotonic: int = 0
    error: str = ""


_RATE_RE = re.compile(
    r"(?:retry[_ ]?after|flood[_ ]?wait(?:\D{0,20})?|wait of)\D{0,10}"
    r"(\d+(?:\.\d+)?)", re.IGNORECASE)


def _rate_limit_from_error(text: str) -> float | None:
    """Seconds from a surfaced rate-limit error string, else None.
    Only fires when the text actually names a limit — a generic
    failure must fall back, not back off forever."""
    low = (text or "").lower()
    if not any(k in low for k in ("429", "flood", "retry_after",
                                  "retry after", "too many requests",
                                  "rate limit", "rate_limit",
                                  "wait of")):
        return None
    match = _RATE_RE.search(text or "")
    return float(match.group(1)) if match else 1.0


def _norm_send_result(result: Any) -> str | bool | None:
    if result is None or result is False:
        return None
    if isinstance(result, str):
        return result or None
    ok = getattr(result, "ok", None)
    if ok is not None:
        if not ok:
            return None
        # Delivered but id-less: True, not None. Reporting a
        # landed send as refused invites a duplicate fallback.
        return str(getattr(result, "message_id", "") or "") or True
    if isinstance(result, dict):
        if not result.get("ok"):
            return None
        return str(result.get("message_id") or "") or True
    return str(result) or None


def adapter_transport(adapter: Any, chat: Any, *,
                      parse_mode: str = "",
                      origin_command: str = "") -> LiveEditTransport:
    """Bind a session to a real adapter's send/edit seams.

    Interim edits ride the adapter's ``queue_live_edit`` tick form
    when it exists (Telegram bot raw edit, WhatsApp progress edit,
    userbot/Discord queue) — accepted-by-queue, coalesced and
    throttled there; the FINAL edit is synchronous
    ``edit_message`` so the session knows it landed (or falls
    back exactly once). Adapters without a queue edit directly.
    """

    def _accepts(fn: Any, name: str) -> bool:
        try:
            params = inspect.signature(fn).parameters
        except (TypeError, ValueError):
            return False
        return name in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in params.values())

    def _send(text: str, buttons: Any) -> str | bool | None:
        # Wave 22: decide kwargs from the signature, never by
        # catching TypeError — an adapter that raises TypeError
        # internally AFTER delivering would be retried into a
        # duplicate send.
        kwargs: dict[str, Any] = {"buttons": buttons}
        if _accepts(adapter.send, "origin_command"):
            kwargs["origin_command"] = origin_command or None
        return _norm_send_result(adapter.send(chat, text, **kwargs))

    # One stream identity + advancing sequence per transport, so
    # the queue can drop an out-of-order stale tick from a racing
    # producer thread instead of painting backwards.
    _stream = f"session-{id(adapter):x}-{time.monotonic_ns():x}"
    _seq = [0]

    def _next_seq() -> int:
        _seq[0] += 1
        return _seq[0]

    def _queue_verb() -> Any:
        queue = getattr(adapter, "queue_live_edit", None)
        # The ChatAdapter base verb is an honest no-op for
        # no-edit routes; only a subclass override is a queue.
        for klass in type(adapter).__mro__:
            if "queue_live_edit" in klass.__dict__:
                if klass.__name__ == "ChatAdapter":
                    queue = None
                break
        return queue if callable(queue) else None

    def _edit(message_id: str, text: str, buttons: Any) -> Any:
        interim = buttons is None and not _edit.final  # type: ignore[attr-defined]
        if interim:
            queue = _queue_verb()
            if queue is not None:
                qkw = {"buttons": None, "parse_mode": "",
                       "origin_command": "",
                       "sequence": _next_seq(), "stream": _stream}
                qkw = {k: v for k, v in qkw.items()
                       if _accepts(queue, k)}
                return bool(queue(chat, message_id, text, **qkw))
            buttons = []
        edit_message = getattr(adapter, "edit_message", None)
        if not callable(edit_message):
            return False
        kwargs = {"buttons": buttons}
        if _accepts(edit_message, "parse_mode"):
            kwargs["parse_mode"] = parse_mode
        if _accepts(edit_message, "origin_command"):
            kwargs["origin_command"] = origin_command
        if _accepts(edit_message, "flood_guard"):
            # The session owns flood backoff (bounded, labelled);
            # the adapter must not sleep inside the edit on a 429
            # (Bot API _api slept up to ~2min — the old-slow final).
            kwargs["flood_guard"] = True
        result = edit_message(chat, message_id, text, **kwargs)
        # Normalise the adapters' three verdict shapes.
        if isinstance(result, dict):
            if result.get("ok"):
                return str(result.get("message_id") or "") or True
            error = str(result.get("error") or "")
        elif result is None:
            error = str(getattr(adapter, "_last_edit_error", "") or "")
        else:
            if getattr(result, "ok", False):
                return str(getattr(result, "message_id", "") or "") \
                    or True
            error = str(getattr(result, "error", "") or "")
        if "not modified" in error.lower():
            return True  # the final text IS showing
        wait = _rate_limit_from_error(error)
        if wait is not None:
            raise LiveEditRateLimited(wait)
        return False

    _edit.final = False  # type: ignore[attr-defined]

    def _edit_final_aware(message_id: str, text: str,
                          buttons: Any) -> Any:
        # The session marks the terminal edit by passing buttons
        # (possibly []); interim ticks pass None. A final with
        # buttons=None (derive) is disambiguated by the session
        # setting transport-level state — see LiveEditSession.
        return _edit(message_id, text, buttons)

    draft_fn = getattr(adapter, "send_message_draft", None)

    def _draft(text: str) -> bool:
        return bool(draft_fn(chat, text)) if callable(draft_fn) else False

    def _supersede(message_id: str) -> bool:
        verb = getattr(adapter, "supersede_live_edit", None)
        if not callable(verb):
            return True  # no queue: nothing can land after us
        try:
            return bool(verb(chat, message_id))
        except Exception:  # noqa: BLE001
            return False

    def _release(message_id: str) -> None:
        verb = getattr(adapter, "release_live_edit", None)
        if callable(verb):
            try:
                verb(chat, message_id)
            except Exception:  # noqa: BLE001
                pass

    def _queue_final(message_id: str, text: str, buttons: Any) -> bool:
        queue = _queue_verb()
        if queue is None:
            return False
        try:
            qkw = {"buttons": buttons, "parse_mode": parse_mode,
                   "origin_command": origin_command, "final": True,
                   "sequence": _next_seq(), "stream": _stream}
            qkw = {k: v for k, v in qkw.items() if _accepts(queue, k)}
            return bool(queue(chat, message_id, text, **qkw))
        except Exception:  # noqa: BLE001
            return False

    transport = LiveEditTransport(
        send=_send, edit=_edit_final_aware,
        draft=_draft if callable(draft_fn) else None,
        coalesces=_queue_verb() is not None,
        supersede=_supersede, release=_release,
        queue_final=_queue_final)
    transport._mark_final = lambda: setattr(_edit, "final", True)  # type: ignore[attr-defined]
    return transport


class LiveEditSession:
    """One streaming reply on one route.

    Lifecycle: ``start()`` (placeholder/draft/buffer) →
    ``update(cumulative_text)`` / ``append(delta)`` (monotonic,
    coalesced at the route's min interval, flood backoff honoured)
    → exactly one terminal: ``finish`` / ``cancel`` / ``error``.
    The terminal render is the COMPLETE text with buttons, landed
    by final edit or by exactly one fallback send — never a
    half-edit left as the answer, never a duplicate final.
    Terminal calls are idempotent.
    """

    def __init__(self, transport: LiveEditTransport,
                 capability: RouteCapability, *,
                 chat_kind: str = "dm",
                 placeholder: str = "…",
                 prefer_draft: bool = False,
                 clock: Callable[[], float] = time.monotonic,
                 sleeper: Callable[[float], None] = time.sleep,
                 max_final_wait_s: float = 65.0,
                 max_rate_retries: int = 3) -> None:
        self._transport = transport
        self.capability = capability
        self._chat_kind = str(chat_kind or "dm").lower()
        self._placeholder = placeholder or "…"
        self._prefer_draft = bool(prefer_draft)
        self._clock = clock
        self._sleeper = sleeper
        self._max_final_wait_s = max(0.0, float(max_final_wait_s))
        self._max_rate_retries = max(0, int(max_rate_retries))
        self.mode = capability.mode
        if (self._prefer_draft and capability.draft_private_only
                and self._chat_kind == "dm"
                and transport.draft is not None):
            self.mode = LiveEditMode.DRAFT
        if self.mode is LiveEditMode.EDIT and transport.edit is None:
            self.mode = LiveEditMode.NEW_MESSAGE
        self.message_id = ""
        self._started = False
        self._placeholder_at = 0.0
        self._accepted = ""       # latest monotonic cumulative text
        self._displayed = ""      # latest text known/accepted shown
        self._pending: str | None = None
        self._last_attempt = -1e18
        self._backoff_until = 0.0
        self._edit_dead = False   # interim edit refused: buffer now
        self._draft_dead = False
        self._result: LiveStreamResult | None = None
        # Terminals are exactly-once even when a ticker thread
        # and the caller race finish/cancel (wave 22).
        self._lock = threading.RLock()
        self._flush_timer: threading.Timer | None = None
        self._edits_attempted = 0
        self._coalesced = 0
        self._dropped = 0

    # ── lifecycle ─────────────────────────────────────────────

    def start(self, initial: str = "") -> bool:
        """Open the stream. False = placeholder/draft refused;
        the session still buffers and the final send carries the
        complete text (no placeholder retry loop)."""
        if self._started:
            return bool(self.message_id) or self.mode is not LiveEditMode.EDIT
        self._started = True
        if initial:
            self._accepted = initial
        text = initial or self._placeholder
        if self.mode is LiveEditMode.DRAFT:
            if self._try_draft(text):
                self._displayed = text
                return True
            # Draft refused before anything showed: an edit
            # placeholder is not a duplicate — fall through to it.
            self._draft_dead = True
            if self._clock() < self._backoff_until:
                # Rate-limited draft: do not immediately spend an
                # edit placeholder against the same flood budget.
                self.mode = LiveEditMode.NEW_MESSAGE
                return False
            if self._transport.edit is not None:
                self.mode = LiveEditMode.EDIT
            else:
                self.mode = LiveEditMode.NEW_MESSAGE
                return False
        if self.mode is LiveEditMode.EDIT:
            try:
                message_id = self._transport.send(text, [])
            except Exception:  # noqa: BLE001 - buffer, final sends
                message_id = None
            if message_id is True:
                # Placeholder landed but the route gave no id:
                # it cannot be edited, so buffer for the final
                # send rather than editing a bogus "True" id.
                self._edit_dead = True
                self._displayed = text
                return True
            if message_id:
                self.message_id = str(message_id)
                self._placeholder_at = self._clock()
                self._last_attempt = self._placeholder_at
                self._displayed = text
                return True
            self._edit_dead = True
            return False
        return True  # NEW_MESSAGE: buffering is the open state

    def update(self, text: str) -> bool:
        """Offer the cumulative text so far. Non-monotonic offers
        (shorter, or not extending the accepted text) are dropped
        — the display never goes backwards; ``finish`` text is
        authoritative and may revise. Returns True when accepted."""
        if self._result is not None:
            return False
        if not self._started:
            self.start()
        text = str(text or "")
        if text == self._accepted:
            return True
        if self._accepted and not text.startswith(self._accepted):
            self._dropped += 1
            return False
        if self._pending is not None and text != self._pending:
            self._coalesced += 1  # superseded before it ever showed
        self._accepted = text
        self._pending = text
        self.flush()
        return True

    def append(self, delta: str) -> bool:
        return self.update(self._accepted + str(delta or ""))

    def flush(self) -> bool:
        """Show the pending text if the route's interval/backoff
        allows. A coalescing (queue-backed) transport is submitted
        to immediately — the queue owns spacing/latest-only, and
        pre-throttling here only added phase lag. Otherwise a
        trailing timer flushes at the due moment, so a stream that
        PAUSES still shows its latest partial instead of leaving
        stale text up until the next token/finish."""
        if self._result is not None or self._pending is None:
            return False
        if self._pending == self._displayed:
            self._pending = None
            return False
        if not self._transport.coalesces and not self._due():
            self._arm_trailing_flush()
            return False
        return self._attempt_interim()

    def _arm_trailing_flush(self) -> None:
        if self._flush_timer is not None:
            return
        now = self._clock()
        wait = max(self._backoff_until - now,
                   self.capability.min_interval_s
                   - (now - self._last_attempt), 0.01)
        # Only arm on the real clock: fake-clock tests drive
        # flush() themselves and must not spawn wall timers.
        if self._clock is not time.monotonic:
            return
        timer = threading.Timer(wait, self._trailing_flush)
        timer.daemon = True
        self._flush_timer = timer
        timer.start()

    def _trailing_flush(self) -> None:
        self._flush_timer = None
        with self._lock:
            self.flush()

    # ── terminals ─────────────────────────────────────────────

    def finish(self, text: str | None = None,
               buttons: Any = None) -> LiveStreamResult:
        final = self._accepted if text is None else str(text)
        return self._terminal("complete", final, buttons)

    def cancel(self, text: str | None = None,
               buttons: Any = None) -> LiveStreamResult:
        if text is None:
            text = (self._accepted.rstrip() + "\n\n— cancelled").strip() \
                if self._accepted else "— cancelled."
        return self._terminal("cancelled", text, buttons)

    def error(self, text: str | None = None,
              buttons: Any = None) -> LiveStreamResult:
        if text is None:
            text = (self._accepted.rstrip()
                    + "\n\n— something went wrong.").strip() \
                if self._accepted else "— something went wrong."
        return self._terminal("error", text, buttons)

    # ── internals ─────────────────────────────────────────────

    def _window_expired(self) -> bool:
        window = self.capability.edit_window_s
        return bool(window and self._placeholder_at
                    and self._clock() - self._placeholder_at >= window)

    def _due(self) -> bool:
        now = self._clock()
        return (now >= self._backoff_until
                and now - self._last_attempt
                >= self.capability.min_interval_s)

    def _try_draft(self, text: str) -> bool:
        if self._transport.draft is None or self._draft_dead:
            return False
        self._last_attempt = self._clock()
        self._edits_attempted += 1
        try:
            return bool(self._transport.draft(text))
        except LiveEditRateLimited as exc:
            self._backoff_until = self._clock() + max(
                exc.retry_after_s, self.capability.min_interval_s)
            return False
        except Exception:  # noqa: BLE001
            return False

    def _attempt_interim(self) -> bool:
        text = self._pending or ""
        if self.mode is LiveEditMode.DRAFT:
            if self._try_draft(text):
                self._displayed = text
                self._pending = None
                return True
            if self._clock() < self._backoff_until:
                return False  # rate-limited: keep pending, retry later
            self._draft_dead = True  # buffer; final send is the answer
            return False
        if (self.mode is not LiveEditMode.EDIT or self._edit_dead
                or not self.message_id or self._transport.edit is None):
            return False
        if self._window_expired():
            self._edit_dead = True
            return False
        self._last_attempt = self._clock()
        self._edits_attempted += 1
        try:
            landed = self._transport.edit(self.message_id, text, None)
        except LiveEditRateLimited as exc:
            self._backoff_until = self._clock() + max(
                exc.retry_after_s, self.capability.min_interval_s)
            return False  # pending retained, not a failure
        except Exception:  # noqa: BLE001
            landed = False
        if landed:
            if isinstance(landed, str):
                self.message_id = landed
            self._displayed = text
            self._pending = None
            return True
        # A refused interim edit (deleted, window, not-own) will
        # not heal by hammering: buffer, final falls back once.
        self._edit_dead = True
        return False

    def _wait_due(self) -> None:
        """Wait out interval/backoff before the terminal render,
        bounded — a flood wait longer than the budget must not
        park the caller; the terminal then tries anyway and the
        rate-limit retry/fallback rules decide."""
        deadline = self._clock() + self._max_final_wait_s
        while not self._due():
            now = self._clock()
            wait = max(self._backoff_until - now,
                       self.capability.min_interval_s
                       - (now - self._last_attempt))
            if wait <= 0 or now + wait > deadline:
                return
            self._sleeper(wait)

    def _terminal(self, state: str, final: str,
                  buttons: Any) -> LiveStreamResult:
        with self._lock:
            return self._terminal_locked(state, final, buttons)

    def _terminal_locked(self, state: str, final: str,
                         buttons: Any) -> LiveStreamResult:
        if self._result is not None:
            return self._result  # exactly one terminal, ever
        if not str(final or "").strip():
            # An empty final is a silent no-reply wearing a
            # terminal costume: land an honest placeholder line
            # instead of editing/sending nothing.
            final = "— no reply text was produced."
        if not self._started:
            self.start()
        self._pending = None
        if self._flush_timer is not None:
            self._flush_timer.cancel()
            self._flush_timer = None
        fallback = False
        ok = False
        error = ""
        can_edit = (self.mode is LiveEditMode.EDIT
                    and not self._edit_dead and bool(self.message_id)
                    and self._transport.edit is not None
                    and not self._window_expired())
        if can_edit:
            # Barrier: no queued tick may land after the final.
            # Coalescing transports cross supersede (drops pending,
            # waits out in-flight); if the lane will not clear, the
            # final queues BEHIND the tick in order — accepted, no
            # racing sync edit, no duplicate fallback send.
            if self._transport.supersede is not None:
                try:
                    clear = bool(self._transport.supersede(
                        self.message_id))
                except Exception:  # noqa: BLE001
                    clear = False
                if not clear and self._transport.queue_final is not None:
                    mark = getattr(self._transport, "_mark_final", None)
                    if callable(mark):
                        mark()
                    self._edits_attempted += 1
                    try:
                        queued = bool(self._transport.queue_final(
                            self.message_id, final, buttons))
                    except Exception:  # noqa: BLE001
                        queued = False
                    if queued:
                        self._displayed = final
                        self._result = LiveStreamResult(
                            ok=True, state=state,
                            mode_used=self.mode.value,
                            message_id=self.message_id,
                            fallback_used=False,
                            edits_attempted=self._edits_attempted,
                            updates_coalesced=self._coalesced,
                            updates_dropped_nonmonotonic=self._dropped,
                            error="")
                        return self._result
            if not self._transport.coalesces:
                self._wait_due()
            # Coalescing: try the final NOW; a flood answer comes
            # back as LiveEditRateLimited and the bounded retry
            # below waits the surface's own retry_after — never a
            # blind pre-wait, never an adapter-side sleep.
            mark = getattr(self._transport, "_mark_final", None)
            if callable(mark):
                mark()
            retries = 0
            waited = 0.0
            while True:
                self._last_attempt = self._clock()
                self._edits_attempted += 1
                try:
                    landed = self._transport.edit(  # type: ignore[misc]
                        self.message_id, final, buttons)
                except LiveEditRateLimited as exc:
                    wait = max(exc.retry_after_s,
                               self.capability.min_interval_s)
                    if (retries < self._max_rate_retries
                            and waited + wait <= self._max_final_wait_s):
                        retries += 1
                        waited += wait
                        self._sleeper(wait)
                        continue
                    landed = False
                    error = f"rate limited (retry after {wait:g}s)"
                except Exception as exc:  # noqa: BLE001
                    landed = False
                    error = str(exc)
                if landed:
                    if isinstance(landed, str):
                        self.message_id = landed
                    ok = True
                break
        if not ok:
            # Exactly one fallback send of the COMPLETE final —
            # for draft/new-message routes this is the designed
            # final, for edit routes it is the rescue. Its failure
            # is reported, never retried into a possible duplicate.
            fallback = self.mode is LiveEditMode.EDIT
            try:
                message_id = self._transport.send(final, buttons)
            except Exception as exc:  # noqa: BLE001
                message_id = None
                error = error or str(exc)
            if message_id:
                if message_id is not True:
                    self.message_id = str(message_id)
                ok = True
                error = ""
            elif not error:
                error = "final send refused"
        self._displayed = final if ok else self._displayed
        if self._transport.release is not None and self.message_id:
            try:
                self._transport.release(self.message_id)
            except Exception:  # noqa: BLE001
                pass
        self._result = LiveStreamResult(
            ok=ok, state=state, mode_used=self.mode.value,
            message_id=self.message_id, fallback_used=fallback,
            edits_attempted=self._edits_attempted,
            updates_coalesced=self._coalesced,
            updates_dropped_nonmonotonic=self._dropped,
            error=error)
        return self._result


def open_live_edit(adapter: Any, chat: Any, *,
                   route: str = "", placeholder: str = "…",
                   prefer_draft: bool = False,
                   parse_mode: str = "",
                   origin_command: str = "") -> LiveEditSession:
    """Open a streaming session on a real adapter+chat, choosing
    the mode from the route capability matrix. The caller feeds
    ``update``/``append`` and ends with one terminal call."""
    cap = capability_for(route or getattr(adapter, "name", "")
                         or getattr(chat, "platform", ""))
    session = LiveEditSession(
        adapter_transport(adapter, chat, parse_mode=parse_mode,
                          origin_command=origin_command),
        cap, chat_kind=getattr(chat, "kind", "dm"),
        placeholder=placeholder, prefer_draft=prefer_draft)
    session.start()
    return session
