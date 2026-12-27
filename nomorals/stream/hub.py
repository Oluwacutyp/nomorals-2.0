"""Broadcast hub for SSE subscribers (Mercure-style, stdlib-only).

Instead of every subscriber polling the Timeline itself (one SQLite
connection per subscriber per second), one :class:`EventHub` polls once
and fans new events out to per-subscriber bounded queues. This is the
hub pattern from the Mercure protocol, adapted to this codebase's
threading model:

- each event gets a hub-monotonic sequence number (the SSE ``id:``);
- a retained ring buffer backs ``Last-Event-ID`` catch-up on reconnect;
- :meth:`EventHub.inject` lets in-process producers push live events
  without waiting for the next poll (Mercure's "publish to the hub");
- slow subscribers get drop-oldest backpressure with a ``dropped``
  counter instead of wedging the hub.

Threading: one poller thread per hub; ``offer`` runs on the poller,
``get`` runs on the subscriber's connection thread. Locks are
per-subscription; the hub lock is never held while a subscription lock
is held.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import queue
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from typing import Any, Callable

from ..core.events import Event, global_bus
from ..core.logging_setup import get_logger
from ._poll import (
    _ts_of,
    classify_one,
    drain_backlog,
)
from ._poll import (
    page_limit as _resolve_page_limit,
)
from .errors import StreamClosed, SubscriberLimitExceeded
from .sse import ServerSentEvent  # noqa: F401  (re-exported for convenience)

__all__ = ["EventHub", "StreamSubscription", "Subscription"]

_log = get_logger(__name__)

#: Sentinel placed on a subscription queue when the hub stops.
_CLOSED: Any = object()


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish telemetry. Best-effort: a broken bus must never break the hub."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)


def _normalize_topics(topic: str | None) -> list[str]:
    """Split ``?topic=a.*,b.*`` into glob patterns (``*`` when empty)."""
    if not topic:
        return ["*"]
    patterns = [p.strip() for p in str(topic).split(",")]
    patterns = [p for p in patterns if p]
    return patterns or ["*"]


def _event_key(event: dict[str, Any]) -> str:
    return str(event.get("event_id") or event.get("id") or "")


def _normalize_event(event: dict[str, Any]) -> dict[str, Any]:
    """Copy with a stable identity: events without an id get a
    content-derived one so dedup/replay work for them too, and a
    malformed ts reads as 0 instead of poisoning the hub."""
    ev = dict(event)
    if not _event_key(ev):
        digest = hashlib.sha256(json.dumps(
            ev, sort_keys=True, default=str).encode()).hexdigest()
        ev["event_id"] = f"derived-{digest[:24]}"
    try:
        ts = float(ev.get("ts", 0) or 0)
    except (TypeError, ValueError):
        ts = 0.0
    ev["ts"] = ts if math.isfinite(ts) else 0.0
    return ev


def _learn(action: str, success: bool, detail: str = "",
           status: str | None = None) -> None:
    try:
        from .department import record_stream_outcome
        record_stream_outcome(action, success, detail=detail,
                              status=status)
    except Exception:  # noqa: BLE001 - learning fail-open
        pass


class StreamSubscription:
    """One subscriber's view of a hub: filter + cursor + bounded queue.

    Ordering: replay/backfill events land in an overflow deque that
    ``get`` drains before the live queue, and live events arriving
    *during* backfill are buffered and flushed after it — a
    subscriber always sees replay-then-live in seq order, never
    live-then-replay. Backpressure is drop-oldest with a dropped
    counter and an explicit gap record (``take_gap``), never a
    silent hole and never a wedged hub. ``maxsize=0`` is the
    owner's explicit unlimited.
    """

    _SEEN_CAP = 10_000

    def __init__(
        self,
        hub: EventHub,
        topics: list[str],
        cursor: float,
        seen_at_cursor: set[str],
        maxsize: int,
    ) -> None:
        if maxsize < 0:
            raise ValueError("queue maxsize must be >= 0 (0=unlimited)")
        self._hub = hub
        self.topics = list(topics)
        self._patterns = [re.compile(fnmatch.translate(pat))
                          for pat in self.topics]
        self.id = uuid.uuid4().hex
        self._cursor = cursor
        self._seen = set(seen_at_cursor)
        self._seen_ids: OrderedDict[str, None] = OrderedDict()
        self._maxsize = maxsize
        self._queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._overflow: deque = deque()
        self._pending: deque = deque()
        self._pending_ids: set[str] = set()
        self._backfilling = False
        self._gap: dict[str, Any] | None = None
        self._lock = threading.Lock()
        self._closed = False
        self.dropped = 0
        self.delivered = 0
        self.created_at = time.time()

    # -- matching -----------------------------------------------------
    def matches(self, topic: str | None) -> bool:
        text = str(topic or "")
        return any(pat.match(text) for pat in self._patterns)

    # -- bookkeeping ----------------------------------------------------
    def _mark_seen(self, key: str) -> None:
        if not key:
            return
        self._seen_ids[key] = None
        while len(self._seen_ids) > self._SEEN_CAP:
            self._seen_ids.popitem(last=False)

    def note_gap(self, info: dict[str, Any]) -> None:
        """Record an explicit replay/backpressure gap for the client."""
        with self._lock:
            gap = dict(info)
            gap["dropped_total"] = self.dropped
            self._gap = gap

    def take_gap(self) -> dict[str, Any] | None:
        with self._lock:
            gap, self._gap = self._gap, None
            return gap

    @property
    def gap(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._gap) if self._gap else None

    def begin_backfill(self) -> None:
        with self._lock:
            self._backfilling = True

    def end_backfill(self) -> None:
        """Flush live events buffered during backfill, in seq order."""
        with self._lock:
            self._backfilling = False
            pending = sorted(self._pending, key=lambda item: item[0])
            self._pending.clear()
            self._pending_ids.clear()
        for seq, event in pending:
            self.offer(seq, event)

    # -- producer side --------------------------------------------------
    def offer(self, seq: int, event: dict[str, Any], *,
              replay: bool = False) -> bool:
        """Route one event to this subscriber. Returns True if queued."""
        with self._lock:
            if self._closed:
                return False
            key = _event_key(event)
            if key and (key in self._seen_ids
                        or key in self._pending_ids):
                return False
            if self._backfilling and not replay:
                # Live during backfill: buffer, flush after replay
                # so per-stream order is replay-then-live.
                self._pending.append((seq, event))
                if key:
                    self._pending_ids.add(key)
                if self._maxsize and \
                        len(self._pending) > self._maxsize:
                    _old_seq, old = self._pending.popleft()
                    self._pending_ids.discard(_event_key(old))
                    self.dropped += 1
                    self._gap = {"reason": "backfill_overflow",
                                 "dropped_total": self.dropped}
                return True
            is_new, self._cursor, self._seen = classify_one(
                event, self._cursor, self._seen)
            if not is_new:
                return False
            item = (seq, event)
            if replay:
                # Replay is retained history the client asked for;
                # it queues in overflow (drained first) instead of
                # being drop-oldest truncated to the live queue size.
                self._overflow.append(item)
                self._mark_seen(key)
                self.delivered += 1
                return True
            if self._overflow:
                # Preserve order behind undrained replay; enforce
                # the bound by dropping the oldest overall.
                self._overflow.append(item)
                if self._maxsize:
                    while len(self._overflow) + \
                            self._queue.qsize() > self._maxsize:
                        self._overflow.popleft()
                        self.dropped += 1
                        self._gap = {
                            "reason": "slow_consumer",
                            "dropped_total": self.dropped}
                self._mark_seen(key)
                self.delivered += 1
                return True
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    _log.debug("hub.offer drain race", exc_info=True)
                self.dropped += 1
                self._gap = {"reason": "slow_consumer",
                             "dropped_total": self.dropped}
                try:
                    self._queue.put_nowait(item)
                except queue.Full:
                    self.dropped += 1
                    return False
            self._mark_seen(key)
            self.delivered += 1
            return True

    def absorb(self, event: dict[str, Any]) -> bool:
        """Advance cursor/seen bookkeeping without queueing (reconnect:
        the client already saw this event)."""
        with self._lock:
            if self._closed:
                return False
            _, self._cursor, self._seen = classify_one(
                event, self._cursor, self._seen)
            self._mark_seen(_event_key(event))
            return True

    def close_sentinel(self) -> None:
        """Wake a blocked consumer: the hub is going away."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._queue.put_nowait(_CLOSED)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    _log.debug("hub.close_sentinel drain race",
                               exc_info=True)
                try:
                    self._queue.put_nowait(_CLOSED)
                except queue.Full:
                    _log.debug("hub.close_sentinel sentinel lost; "
                               "timed get fences it", exc_info=True)

    # -- consumer side --------------------------------------------------
    def get(self, timeout: float | None = None) -> tuple[int, dict[str, Any]]:
        """Next ``(seq, event)`` in order. Raises
        :class:`StreamClosed` once closed and drained,
        :exc:`queue.Empty` on timeout."""
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be >= 0")
        deadline = (None if timeout is None
                    else time.monotonic() + timeout)
        while True:
            with self._lock:
                if self._overflow:
                    return self._overflow.popleft()
                closed = self._closed
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                item = None
            if item is not None:
                if item is _CLOSED:
                    raise StreamClosed("hub stopped")
                return item
            remaining = (0.25 if deadline is None
                         else deadline - time.monotonic())
            if remaining <= 0:
                if closed:
                    raise StreamClosed("hub stopped")
                raise queue.Empty
            try:
                item = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                with self._lock:
                    if self._overflow:
                        continue
                    if self._closed and self._queue.empty():
                        raise StreamClosed("hub stopped") from None
                if deadline is not None and \
                        time.monotonic() >= deadline:
                    raise
                continue
            if item is _CLOSED:
                with self._lock:
                    if self._overflow:
                        # Replay still drains before the farewell;
                        # re-queue the sentinel behind it.
                        try:
                            self._queue.put_nowait(_CLOSED)
                        except queue.Full:
                            pass
                        return self._overflow.popleft()
                raise StreamClosed("hub stopped")
            return item

    def close(self) -> None:
        """Unregister from the hub. Idempotent."""
        self.close_sentinel()
        try:
            self._hub.unsubscribe(self)
        except Exception:  # noqa: BLE001 - best-effort teardown
            _log.debug("subscription close failed", exc_info=True)

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def cursor(self) -> float:
        with self._lock:
            return self._cursor

    def qsize(self) -> int:
        with self._lock:
            return len(self._overflow) + len(self._pending) + \
                self._queue.qsize()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "id": self.id, "topics": list(self.topics),
                "queued": len(self._overflow) + len(self._pending)
                + self._queue.qsize(),
                "dropped": self.dropped,
                "delivered": self.delivered,
                "closed": self._closed,
                "gap": dict(self._gap) if self._gap else None,
                "cursor": self._cursor,
            }


# Compatibility alias (slice 8, census #7): the pre-rename name stays
# importable so existing callers keep working. new code uses StreamSubscription; the old name stays importable.
Subscription = StreamSubscription


class EventHub:
    """One shared poller fanning Timeline events out to subscribers.

    ``timeline_factory`` is a zero-arg callable returning a Timeline-like
    with ``query(since=..., topic=..., limit=..., until=...)``.
    """

    def __init__(
        self,
        timeline_factory: Callable[[], Any],
        *,
        poll_interval: float = 1.0,
        page_limit: int | None = None,
        ring_size: int = 10_000,
        default_queue_size: int = 512,
        max_subscribers: int = 1024,
    ) -> None:
        if timeline_factory is None:
            raise ValueError("timeline_factory is required")
        if not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("poll_interval must be finite and > 0")
        if max_subscribers < 0:
            raise ValueError(
                "max_subscribers must be >= 0 (0 = unlimited)")
        if ring_size < 0:
            raise ValueError("ring_size must be >= 0 (0 = no retain)")
        if default_queue_size < 0:
            raise ValueError(
                "default_queue_size must be >= 0 (0 = unlimited)")
        self.timeline_factory = timeline_factory
        self.poll_interval = poll_interval
        # None = resolve from NM_STREAM_PAGE_LIMIT at construction
        # (0 = unlimited); an explicit value still wins.
        self.page_limit = (_resolve_page_limit() if page_limit is None
                           else page_limit)
        self.ring_size = ring_size
        self.default_queue_size = default_queue_size
        self.max_subscribers = max_subscribers
        #: Detects hub restarts for clients (seq space resets with the hub).
        self.epoch = uuid.uuid4().hex
        self._seq = 0
        self._ring: deque[tuple[int, dict[str, Any]]] = deque(maxlen=ring_size)
        self._subs: dict[str, StreamSubscription] = {}
        self._poll_cursor = 0.0
        self._poll_seen: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at: float | None = None
        self._emitted = 0
        self._poll_errors = 0
        self._backfills = 0
        self._gaps = 0
        self._closed_dropped = 0
        self._last_ts = 0.0
        self._last_poll_at: float | None = None

    # -- lifecycle ------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("hub already started")
        self._thread = None
        self._stop.clear()
        self._started_at = time.time()
        self._thread = threading.Thread(
            target=self._poll_loop, name="stream-hub-poller", daemon=True)
        self._thread.start()
        _log.info("stream hub started (poll_interval=%.2fs)", self.poll_interval)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
            if not thread.is_alive():
                self._thread = None
            # A poller stuck in a timeline query keeps its reference:
            # start() refuses a second poller until it actually dies,
            # so two pollers can never double-route.
        with self._lock:
            subs = list(self._subs.values())
            self._subs.clear()
        for sub in subs:
            sub.close_sentinel()
        _log.info("stream hub stopped (%d subscribers dropped)", len(subs))

    @property
    def running(self) -> bool:
        return self._thread is not None and not self._stop.is_set()

    # -- subscription ---------------------------------------------------
    def subscribe(
        self,
        topic: str | None = None,
        *,
        since: float = 0.0,
        last_event_id: int | None = None,
        queue_size: int | None = None,
    ) -> StreamSubscription:
        """Attach a subscriber.

        ``topic`` is a comma-separated list of fnmatch globs (``*`` =
        everything). ``last_event_id`` (a hub seq, from ``Last-Event-ID``)
        replays the retained ring buffer from that point; otherwise
        ``since`` (epoch) replays ring events with ``ts >= since`` and then
        backfills anything the ring missed from the Timeline. Raises
        :class:`SubscriberLimitExceeded` when full, :class:`StreamClosed`
        when the hub is stopped.
        """
        if self._stop.is_set():
            raise StreamClosed("hub is stopped")
        if not math.isfinite(since) or since < 0:
            raise ValueError("since must be a finite epoch >= 0")
        if last_event_id is not None and last_event_id < 0:
            raise ValueError("last_event_id must be >= 0")
        if queue_size is not None and queue_size < 0:
            raise ValueError("queue_size must be >= 0 (0 = unlimited)")
        topics = _normalize_topics(topic)
        with self._lock:
            if self.max_subscribers and \
                    len(self._subs) >= self.max_subscribers:
                raise SubscriberLimitExceeded(
                    f"hub already has {len(self._subs)} subscribers "
                    f"(max {self.max_subscribers})")
            sub = StreamSubscription(
                self, topics, since, set(),
                maxsize=(self.default_queue_size
                         if queue_size is None else queue_size))
            self._subs[sub.id] = sub
        _emit("stream.subscriber_connected", {
            "subscription_id": sub.id,
            "topics": topics,
            "subscribers": self.subscriber_count,
        })
        sub.begin_backfill()
        try:
            self._backfill(sub, since=since,
                           last_event_id=last_event_id)
        except Exception as exc:
            sub.end_backfill()
            sub.close()
            _learn("subscribe", False,
                   f"{type(exc).__name__}: {exc}", status="errored")
            raise
        sub.end_backfill()
        with self._lock:
            self._backfills += 1
            if sub.gap:
                self._gaps += 1
        _learn("subscribe", True,
               f"topics={topics} queued={sub.qsize()}")
        return sub

    def _backfill(
        self,
        sub: StreamSubscription,
        *,
        since: float,
        last_event_id: int | None,
    ) -> None:
        """Bring a new subscription up to date: ring replay + Timeline.

        Resume is at-least-once by design (the SSE contract): a
        reconnecting client never misses events, and may see a bounded
        overlap window re-delivered — never an unbounded full-history
        replay, and never a silent gap.
        """
        with self._lock:
            ring = list(self._ring)
        if last_event_id is not None:
            self._backfill_from_id(sub, ring, since, last_event_id)
            return
        # Epoch-based resume: the Timeline is the source of truth, then
        # the ring adds anything the poller hasn't persisted/seen —
        # notably events pushed via inject(), which live only in the ring.
        # The subscription cursor dedups the overlap.
        self._drain_into(sub, floor=since)
        for seq, event in ring:
            if sub.closed:
                return
            if sub.matches(event.get("topic")) and _ts_of(event) >= since:
                sub.offer(seq, event, replay=True)

    def _backfill_from_id(
        self,
        sub: StreamSubscription,
        ring: list[tuple[int, dict[str, Any]]],
        since: float,
        last_event_id: int,
    ) -> None:
        if not ring:
            # Hub restarted: the seq space is gone. Bounded full
            # backfill + explicit gap, never silent nothing.
            _log.warning(
                "stream: Last-Event-ID %r with an empty ring (hub restart?)"
                " — bounded full backfill", last_event_id)
            if last_event_id > 0:
                sub.note_gap({"reason": "ring_empty_restart",
                              "last_event_id": last_event_id})
                _learn("replay", False,
                       "ring empty on resume (restart)",
                       status="stale")
            self._drain_into(sub, floor=0.0)
            return
        ring_min, ring_max = ring[0][0], ring[-1][0]
        if last_event_id > ring_max:
            # From another epoch/hub: the seq means nothing here.
            sub.note_gap({"reason": "last_event_id_ahead",
                          "last_event_id": last_event_id,
                          "ring_max": ring_max})
            _learn("replay", False,
                   f"last_event_id {last_event_id} ahead of ring "
                   f"{ring_max} (epoch mismatch)", status="stale")
            self._drain_into(sub, floor=since)
            for seq, event in ring:
                if sub.closed:
                    return
                if (sub.matches(event.get("topic"))
                        and _ts_of(event) >= since):
                    sub.offer(seq, event, replay=True)
            return
        if last_event_id < ring_min - 1:
            sub.note_gap({"reason": "ring_rotated",
                          "last_event_id": last_event_id,
                          "ring_min": ring_min})
            _learn("replay", False,
                   f"ring rotated past {last_event_id} "
                   f"(min {ring_min})", status="stale")
            # The ring rotated past the client: fall back to the
            # epoch-based path (bounded, at-least-once).
            _log.warning(
                "stream: Last-Event-ID %r older than retained %r — "
                "falling back to since=%r", last_event_id, ring_min, since)
            self._drain_into(sub, floor=since)
            for seq, event in ring:
                if sub.closed:
                    return
                if (sub.matches(event.get("topic"))
                        and _ts_of(event) >= since):
                    sub.offer(seq, event, replay=True)
            return
        # Normal case: absorb what the client already saw (cursor
        # bookkeeping only), offer the rest, then catch the at-least-once
        # tail — timeline events at/after the newest absorbed timestamp
        # that never passed through the ring.
        for seq, event in ring:
            if sub.closed:
                return
            if not sub.matches(event.get("topic")):
                continue
            if seq <= last_event_id:
                sub.absorb(event)
            else:
                sub.offer(seq, event, replay=True)
        self._drain_into(sub, floor=sub.cursor)

    def _drain_into(self, sub: StreamSubscription, floor: float) -> None:
        """Drain Timeline history at/after ``floor`` into one subscriber.

        Backfilled events get hub seqs (so the client can resume from
        them) but are *not* re-retained in the ring — the ring stays
        duplicate-free; per-subscription dedup keeps replay correct.
        """
        cursor, seen = drain_backlog(
            lambda ev: self._offer_to_sub(sub, ev, retain=False),
            self.timeline_factory, None, sub.cursor, set(),
            limit=self.page_limit, _floor=floor,
            on_truncate=lambda info: (
                sub.note_gap(info),
                _learn("replay", False,
                       f"backlog truncated {info}", status="stale")),
        )
        # Advance the shared poll cursor past what backfill already
        # delivered, so the poller does not re-drain all history
        # (duplicate seqs/ring pollution) on its first tick.
        with self._lock:
            if cursor > self._poll_cursor:
                self._poll_cursor = cursor
                self._poll_seen = set(seen)
            elif cursor == self._poll_cursor:
                self._poll_seen |= set(seen)

    def _offer_to_sub(
        self,
        sub: StreamSubscription,
        event: dict[str, Any],
        *,
        retain: bool = True,
    ) -> None:
        event = _normalize_event(event)
        with self._lock:
            self._seq += 1
            seq = self._seq
            if retain:
                self._ring.append((seq, event))
        if sub.matches(event.get("topic")):
            sub.offer(seq, event, replay=True)

    def unsubscribe(self, sub: StreamSubscription | str) -> None:
        sub_id = sub.id if isinstance(sub, StreamSubscription) else sub
        with self._lock:
            removed = self._subs.pop(sub_id, None)
            if removed is not None:
                self._closed_dropped += removed.dropped
        if removed is not None:
            _emit("stream.subscriber_disconnected", {
                "subscription_id": sub_id,
                "subscribers": self.subscriber_count,
            })

    # -- live routing ----------------------------------------------------
    def _poll_loop(self) -> None:
        while not self._stop.wait(self.poll_interval):
            try:
                self._poll_once()
            except Exception:  # noqa: BLE001 - a bad poll must not kill the hub
                _log.exception("stream hub poll failed")

    def _poll_once(self) -> None:
        with self._lock:
            subs = list(self._subs.values())
        if not subs:
            return  # nobody listening — skip the DB round-trip entirely
        routed = 0
        def route(event: dict[str, Any]) -> None:
            nonlocal routed
            routed += 1
            self._route_event(event, subs)
        try:
            self._poll_cursor, self._poll_seen = drain_backlog(
                route, self.timeline_factory, None,
                self._poll_cursor, self._poll_seen,
                limit=self.page_limit,
                on_truncate=lambda info: _learn(
                    "poll", False, f"backlog truncated {info}",
                    status="stale"))
        except Exception as exc:
            with self._lock:
                self._poll_errors += 1
            _learn("poll", False,
                   f"{type(exc).__name__}: {exc}", status="errored")
            raise
        with self._lock:
            self._last_poll_at = time.time()
        if routed:
            _learn("poll", True, f"routed {routed} events")

    def _route_event(
        self,
        event: dict[str, Any],
        subs: list[StreamSubscription],
    ) -> int:
        event = _normalize_event(event)
        with self._lock:
            self._seq += 1
            seq = self._seq
            self._ring.append((seq, event))
            self._emitted += 1
            self._last_ts = max(self._last_ts, event["ts"])
        topic = event.get("topic")
        # Fanout offers are non-blocking (bounded queues, drop-
        # oldest): a slow subscriber costs one lock+put, never a
        # wait, so serial fanout cannot head-of-line block the hub.
        for sub in subs:
            if sub.matches(topic):
                sub.offer(seq, event)
        return seq

    # -- ad-hoc publish ---------------------------------------------------
    def inject(self, topic: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Push a live event to matching subscribers immediately.

        The in-process equivalent of Mercure's "publish to the hub": no
        Timeline write, no waiting for the next poll. Returns the event.
        """
        if not isinstance(topic, str) or not topic.strip():
            raise ValueError("inject topic must be a non-empty string")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("inject payload must be a dict")
        # Reserved identity fields cannot be overridden by payload:
        # a forged event_id/ts/topic would break dedup, ordering,
        # and routing for every subscriber.
        body = {k: v for k, v in (payload or {}).items()
                if k not in ("event_id", "id", "ts", "topic")}
        with self._lock:
            subs = list(self._subs.values())
            # Monotonic ts per hub: clock skew never reorders injects.
            ts = max(time.time(), self._last_ts)
            self._last_ts = ts
        event: dict[str, Any] = {
            "event_id": uuid.uuid4().hex,
            "ts": ts,
            "topic": topic,
            **body,
        }
        self._route_event(event, subs)
        return event

    # -- introspection ------------------------------------------------------
    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            dropped = self._closed_dropped + sum(
                s.dropped for s in self._subs.values())
            return {
                "running": self.running,
                "subscribers": len(self._subs),
                "max_subscribers": self.max_subscribers,
                "events_emitted": self._emitted,
                "events_dropped": dropped,
                "ring_size": len(self._ring),
                "ring_capacity": self.ring_size,
                "ring_min_seq": self._ring[0][0] if self._ring else None,
                "ring_max_seq": self._ring[-1][0] if self._ring else None,
                "seq": self._seq,
                "poll_interval": self.poll_interval,
                "poll_errors": self._poll_errors,
                "last_poll_at": self._last_poll_at,
                "backfills": self._backfills,
                "gaps": self._gaps,
                "uptime_s": (
                    time.time() - self._started_at
                    if self._started_at else 0.0),
                "epoch": self.epoch,
            }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"EventHub(subscribers={self.subscriber_count}, "
            f"emitted={self._emitted}, running={self.running})")
