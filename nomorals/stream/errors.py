"""Stream errors."""

from __future__ import annotations

__all__ = [
    "StreamError",
    "SubscriberLimitExceeded",
    "StreamClosed",
    "StreamGap",
    "StreamAuthError",
    "BackpressureError",
]


class StreamError(Exception):
    """Base for all stream errors."""


class SubscriberLimitExceeded(StreamError):
    """The hub already has ``max_subscribers`` live subscriptions."""


class StreamClosed(StreamError):
    """The hub was stopped (or was never started)."""


class StreamGap(StreamError):
    """Replay cannot cover the requested resume point: events were
    dropped/rotated past. Raised/reported honestly instead of
    silently delivering a gappy stream as if it were complete."""


class StreamAuthError(StreamError):
    """A stream grant was missing, expired, or invalid."""


class BackpressureError(StreamError):
    """A bounded buffer refused work rather than growing without
    limit (the caller may retry; nothing was silently queued)."""
