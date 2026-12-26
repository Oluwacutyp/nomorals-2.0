"""Routing specialist: subscription registry + topic matching.

The bus dispatch pipeline asks one question per event — which
handlers receive it?  This specialist owns that answer: exact
``dst:kind`` subscriptions, per-destination wildcards, global
wildcards and per-kind wildcards, in that precedence order, with
duplicate-handler suppression.  The durable store
(:mod:`nomorals.organs_bus.bus`) delegates here instead of
re-deriving matching rules inline, so routing is one truth for
dispatch, audit and QA.

Thread-safe registry; snapshots are taken for dispatch so a
subscribe/unsubscribe during a parallel dispatch never mutates
the handler set mid-flight.  Metrics count routes and unrouted
events (starvation observability: an event nobody receives stays
pending and visible, never silently dropped).
"""

from __future__ import annotations

import threading
from typing import Any, Callable

__all__ = ["TopicRouter", "route_keys"]


def route_keys(event: dict[str, Any]) -> tuple[str, ...]:
    """Subscription keys that match ``event``, precedence order."""
    if not isinstance(event, dict):
        raise TypeError("event must be an object")
    dst = str(event.get("dst") or "broadcast")
    kind = str(event.get("kind") or "event")
    return (f"{dst}:{kind}", f"{dst}:*", "*:*", f"*:{kind}")


class TopicRouter:
    """Subscription registry: register, snapshot, route, metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[Callable]] = {}
        self._routed = 0
        self._unrouted = 0

    def subscribe(self, dst: str, handler: Callable, *,
                  kind: str | None = None) -> Callable[[], None]:
        """Register ``handler`` for ``dst`` (or ``"*"``), optionally
        only one ``kind``.  Returns an unsubscribe callable."""
        if not callable(handler):
            raise TypeError("handler must be callable")
        if not isinstance(dst, str) or not dst.strip():
            raise ValueError("dst must be a non-blank string")
        if kind is not None and (not isinstance(kind, str)
                                 or not kind.strip()):
            raise ValueError("kind must be a non-blank string")
        key = f"{dst}:{kind or '*'}"
        with self._lock:
            self._subscribers.setdefault(key, []).append(handler)

        def unsubscribe() -> None:
            """Remove this handler from its subscription key."""
            with self._lock:
                handlers = self._subscribers.get(key) or []
                if handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    def snapshot(self) -> dict[str, list[Callable]]:
        """A dispatch-safe copy of the registry."""
        with self._lock:
            return {k: list(v) for k, v in self._subscribers.items()}

    def handlers_for(self, event: dict[str, Any],
                     explicit: Callable | None = None,
                     snapshot: dict[str, list[Callable]] | None = None,
                     ) -> list[Callable]:
        """Handlers for one event, precedence order, de-duplicated.

        The same handler subscribed under two matching keys runs
        once per event — duplicate delivery is a routing bug, not
        a feature."""
        if explicit is not None:
            return [explicit]
        registry = snapshot if snapshot is not None else self.snapshot()
        handlers: list[Callable] = []
        seen: set[int] = set()
        for key in route_keys(event):
            for handler in registry.get(key) or []:
                if id(handler) not in seen:
                    seen.add(id(handler))
                    handlers.append(handler)
        with self._lock:
            if handlers:
                self._routed += 1
            else:
                self._unrouted += 1
        return handlers

    def subscriptions(self) -> dict[str, int]:
        """Subscription counts by key (observability surface)."""
        with self._lock:
            return {k: len(v) for k, v in self._subscribers.items() if v}

    def stats(self) -> dict[str, Any]:
        """Routing metrics/status: subscriptions, routed, unrouted."""
        return {"subscriptions": self.subscriptions(),
                "routed": self._routed, "unrouted": self._unrouted}

    def health(self) -> dict[str, Any]:
        """Routing health (never raises)."""
        try:
            return {"status": "ok", **self.stats()}
        except Exception as exc:  # noqa: BLE001 - health never raises
            return {"status": "degraded",
                    "error": f"{type(exc).__name__}: {exc}"}
