"""Shared Timeline polling primitives for the stream package.

Both the per-connection emitter (:mod:`nomorals.stream.server`) and the
broadcast hub (:mod:`nomorals.stream.hub`) drain the Timeline through this
one code path, so the exactly-once cursor bookkeeping and the
deep-backlog drain exist exactly once.

``Timeline.query(since=)`` is inclusive (``ts >= cursor``) while the cursor
only advances on strictly newer timestamps — without identity tracking, an
event whose ``ts`` equals the cursor is re-emitted on every poll.
``seen_at_cursor`` holds the event_ids already emitted at this cursor, so a
stream is exactly-once per event while resume across reconnects stays
at-least-once (the boundary event is delivered again, once, to the new
connection).
"""

from __future__ import annotations

import os
from typing import Any, Callable

from ..core.limits import register_cap
from ..core.logging_setup import get_logger

__all__ = [
    "PAGE_LIMIT",
    "POLL_INTERVAL",
    "advance_cursor",
    "classify_one",
    "drain_backlog",
    "max_drain_depth",
    "page_limit",
    "query_page",
]

_log = get_logger(__name__)

#: Seconds between Timeline polls when a hub has live subscribers.
POLL_INTERVAL = 1.0

#: Events per backlog-drain page. A poll that finds a full page drains the
#: older slice behind it (see drain_backlog) instead of silently dropping
#: the tail the way a single fixed page would. Configurable via
#: ``NM_STREAM_PAGE_LIMIT`` (0 = unlimited — one unbounded page);
#: the page size is pagination, never a functional cap, because the
#: drain loop fetches the whole backlog across pages. Registered cap
#: (slice 31); ``page_limit()`` already read the env at call time, so
#: registration makes the knob visible in the caps view.
PAGE_LIMIT = register_cap(
    "NM_STREAM_PAGE_LIMIT", 1000, area="stream",
    what="events per stream backlog-drain page (0 = one unbounded page)")

#: Backlog-drain recursion cap: each level consumes at least one full
#: page, so this bounds the drain at ~50k events per poll — beyond that
#: the subscriber gets the newest slice and a loud warning, never a
#: RecursionError or a silent drop. Configurable via
#: ``NM_STREAM_MAX_DRAIN_DEPTH`` (0 = unlimited — the drain still
#: terminates, because each level strictly narrows the ceiling).
#: Registered cap (slice 31); ``max_drain_depth()`` already read the
#: env at call time.
_MAX_DRAIN_DEPTH = register_cap(
    "NM_STREAM_MAX_DRAIN_DEPTH", 50, area="stream",
    what="deepest stream backlog-drain recursion (0 = unlimited)")

#: A page size the Timeline cannot refuse: SQLite ``LIMIT -1`` is
#: unbounded, but Timeline.query clamps negatives to its default,
#: so an unbounded page is fetched as one very large page instead.
_UNLIMITED_PAGE_LIMIT = 1_000_000_000


def _env_int(name: str, default: int) -> int:
    """An env int: unset/invalid -> ``default``; 0 stays 0 (unlimited)."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(0, value)


def page_limit() -> int:
    """Configured page size (``NM_STREAM_PAGE_LIMIT``, 0 = unlimited)."""
    return _env_int("NM_STREAM_PAGE_LIMIT", PAGE_LIMIT)


def max_drain_depth() -> int | None:
    """Configured drain-depth bound (``NM_STREAM_MAX_DRAIN_DEPTH``).

    ``None`` = unlimited (0 in the env).
    """
    depth = _env_int("NM_STREAM_MAX_DRAIN_DEPTH", _MAX_DRAIN_DEPTH)
    return None if depth == 0 else depth


def _ts_of(ev: dict[str, Any]) -> float:
    """Event timestamp; malformed/NaN/inf read as 0, never raise —
    one poisoned event must not kill the poller for every stream."""
    try:
        ts = float(ev.get("ts", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    if ts != ts or ts in (float("inf"), float("-inf")):
        return 0.0
    return ts


def _id_of(ev: dict[str, Any]) -> str:
    return str(ev.get("event_id") or "")


def _effective_limit(limit: int | None) -> int:
    """The page size to actually query: explicit > env > default.

    ``0`` means unlimited — fetched as one very large page, because
    Timeline.query clamps negatives to its own default.
    """
    resolved = page_limit() if limit is None else int(limit)
    return _UNLIMITED_PAGE_LIMIT if resolved <= 0 else resolved


def query_page(
    timeline_factory: Callable[[], Any],
    topic: str | None,
    since: float,
    until: float | None,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """One newest-first page; the timeline instance is never shared."""
    timeline = timeline_factory()
    try:
        kwargs: dict[str, Any] = {
            "since": since, "topic": topic, "limit": _effective_limit(limit)}
        if until is not None:
            kwargs["until"] = until
        rows = timeline.query(**kwargs)
        return list(rows) if isinstance(rows, (list, tuple)) else []
    finally:
        close = getattr(timeline, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - close never masks query
                _log.debug("timeline close failed", exc_info=True)


def classify_one(
    ev: dict[str, Any],
    cursor: float,
    seen_at_cursor: set[str],
) -> tuple[bool, float, set[str]]:
    """Classify a single event against a cursor.

    Returns ``(is_new, cursor, seen_at_cursor)`` — the cursor bookkeeping
    for exactly-once delivery within one continuous stream.
    """
    ts = _ts_of(ev)
    eid = _id_of(ev)
    if ts > cursor:
        return True, ts, {eid} if eid else set()
    if eid and eid not in seen_at_cursor:
        # Same-timestamp sibling, or an out-of-order/late event
        # (ts < cursor) this stream has never seen: deliver it
        # (at-least-once) rather than silently losing it, remember
        # the id, and never move the cursor backwards. The seen set
        # is capped: past the cap it resets to the current id, so
        # dedup degrades to at-least-once instead of unbounded memory.
        if len(seen_at_cursor) >= 50_000:
            seen_at_cursor = set()
        seen_at_cursor.add(eid)
        return True, cursor, seen_at_cursor
    return False, cursor, seen_at_cursor


def advance_cursor(
    events: list[dict[str, Any]],
    cursor: float,
    seen_at_cursor: set[str],
) -> tuple[list[dict[str, Any]], float, set[str]]:
    """Split a newest-first page into new events (oldest-first).

    Returns ``(new_events, cursor, seen_at_cursor)`` with the cursor
    advanced past everything emitted.
    """
    new: list[dict[str, Any]] = []
    for ev in reversed(events):  # query() is newest-first; emit oldest-first
        is_new, cursor, seen_at_cursor = classify_one(
            ev, cursor, seen_at_cursor)
        if is_new:
            new.append(ev)
    return new, cursor, seen_at_cursor


def drain_backlog(
    sink: Callable[[dict[str, Any]], None],
    timeline_factory: Callable[[], Any],
    topic: str | None,
    cursor: float,
    seen_at_cursor: set[str],
    *,
    limit: int | None = None,
    on_truncate: Callable[[dict[str, Any]], None] | None = None,
    _floor: float | None = None,
    _ceiling: float | None = None,
    _depth: int = 0,
) -> tuple[float, set[str]]:
    """Emit every event with ``_floor <= ts`` (``ts <= _ceiling`` when set).

    New events go to ``sink`` oldest-first. A full page may hide older
    events behind it (the query is newest-first): those are drained first
    via a narrowed ``until`` bound, so a burst bigger than one page cannot
    silently drop its tail. The inclusive-boundary overlap between the
    narrowed slice and its parent page is harmless — the event_id dedup in
    :func:`advance_cursor` skips re-emission.

    Recursion strictly narrows ``_ceiling`` each level, so the only
    non-shrinking shape is a full page of identical timestamps; that —
    and any backlog deeper than the configured drain depth
    (``max_drain_depth()``, 0 = unlimited) — is emitted once and
    logged loudly instead of looping forever or dying silently.
    """
    limit = _effective_limit(limit)
    _depth_cap = max_drain_depth()
    floor = cursor if _floor is None else _floor
    events = query_page(timeline_factory, topic, floor, _ceiling, limit=limit)
    if len(events) < limit:
        new, cursor, seen_at_cursor = advance_cursor(
            events, cursor, seen_at_cursor)
        for ev in new:
            sink(ev)
        return cursor, seen_at_cursor
    oldest = min(_ts_of(e) for e in events)
    if (_depth_cap is not None and _depth >= _depth_cap) or (
            _ceiling is not None and oldest >= _ceiling):
        _log.warning(
            "stream: backlog of >%d events at/above ts %r truncated for "
            "this poll (depth=%d)", limit, oldest, _depth)
        if on_truncate is not None:
            # Honest gap signal to the subscriber, not just a log line.
            on_truncate({"reason": "backlog_truncated",
                         "limit": limit, "oldest_ts": oldest,
                         "depth": _depth})
        new, cursor, seen_at_cursor = advance_cursor(
            events, cursor, seen_at_cursor)
        for ev in new:
            sink(ev)
        return cursor, seen_at_cursor
    # Drain the older slice first, then this page.
    cursor, seen_at_cursor = drain_backlog(
        sink, timeline_factory, topic, cursor, seen_at_cursor,
        limit=limit, on_truncate=on_truncate,
        _floor=floor, _ceiling=oldest, _depth=_depth + 1)
    new, cursor, seen_at_cursor = advance_cursor(
        events, cursor, seen_at_cursor)
    for ev in new:
        sink(ev)
    return cursor, seen_at_cursor
