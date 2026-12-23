"""Load-balancing department: many backends behind one route.

The routing department maps a prefix to *one* backend.  A real
deployment edge also spreads traffic across a pool of equivalent
backends (blue/green, canary, replicas) with a strategy the owner
picks: round-robin, weighted round-robin, least-connections,
sticky hashing (same client key -> same backend while the pool is
stable), or seeded random.  Backends can be drained (no new
connections, existing ones finish), marked down/up by health
probes, and weighted for canary splits.  Selection is thread-safe
and O(pool); connection accounting is explicit so
least-connections is measured truth, not a guess.

Owner sovereignty: pool size, weights and strategy are owner-set
with no ceiling; nothing here filters what the owner deploys.
Outcomes record into department learning (success AND failure,
true labels) fail-open.
"""

from __future__ import annotations

import contextlib
import hashlib
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional, Sequence

__all__ = [
    "STRATEGIES",
    "Backend",
    "BackendPool",
    "NoBackendAvailable",
]

STRATEGIES = ("round_robin", "weighted", "least_connections",
              "sticky", "random")


class NoBackendAvailable(RuntimeError):
    """Raised when every backend is down or draining."""


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open (never breaks proxying)."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


@dataclass
class Backend:
    """One pool member: address, weight, health and load truth."""

    host: str
    port: int
    weight: int = 1
    healthy: bool = True
    draining: bool = False
    active: int = 0
    total_selected: int = 0
    total_completed: int = 0
    total_failed: int = 0
    last_error: str = ""
    last_change_s: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        """Stable ``host:port`` identity."""
        return f"{self.host}:{self.port}"

    @property
    def available(self) -> bool:
        """Whether new connections may be sent here."""
        return self.healthy and not self.draining and self.weight > 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable snapshot."""
        return {"host": self.host, "port": self.port,
                "key": self.key, "weight": self.weight,
                "healthy": self.healthy, "draining": self.draining,
                "available": self.available, "active": self.active,
                "total_selected": self.total_selected,
                "total_completed": self.total_completed,
                "total_failed": self.total_failed,
                "last_error": self.last_error}


class BackendPool:
    """Thread-safe backend pool with owner-chosen strategy.

    ``strategy`` is one of :data:`STRATEGIES`; an unknown strategy
    is a loud ``ValueError`` at construction, never a silent
    fallback.  ``seed`` makes ``random`` reproducible (tests,
    audits).  Weights are owner-unlimited; weight 0 parks a
    backend without removing it (canary at 0%).
    """

    def __init__(self, backends: Sequence[Backend] = (),
                 *, strategy: str = "round_robin",
                 seed: Optional[int] = None) -> None:
        if strategy not in STRATEGIES:
            raise ValueError(
                f"unknown balancing strategy {strategy!r}; "
                f"expected one of {STRATEGIES}")
        self.strategy = strategy
        self._lock = threading.Lock()
        self._backends: dict[str, Backend] = {}
        self._cursor = 0
        self._rng = random.Random(seed)
        for backend in backends:
            self.add(backend)

    # -- registry ---------------------------------------------------
    def add(self, backend: Backend) -> Backend:
        """Add (or replace) a backend; returns it."""
        with self._lock:
            self._backends[backend.key] = backend
        return backend

    def remove(self, key: str) -> bool:
        """Remove a backend by ``host:port``; True when present."""
        with self._lock:
            return self._backends.pop(key, None) is not None

    def get(self, key: str) -> Optional[Backend]:
        """Look up a backend by ``host:port``."""
        with self._lock:
            return self._backends.get(key)

    def backends(self) -> list[Backend]:
        """Snapshot of all backends in insertion order."""
        with self._lock:
            return list(self._backends.values())

    def set_health(self, key: str, healthy: bool,
                   *, error: str = "") -> bool:
        """Mark a backend up/down (probe verdict); True if known."""
        with self._lock:
            backend = self._backends.get(key)
            if backend is None:
                return False
            backend.healthy = bool(healthy)
            backend.last_error = "" if healthy else error
            backend.last_change_s = time.time()
        _record("pool_health", bool(healthy),
                detail=f"{key} healthy={healthy} {error}".strip(),
                status=None if healthy else "errored")
        return True

    def drain(self, key: str, *, draining: bool = True) -> bool:
        """Drain/undrain: no new connections while draining."""
        with self._lock:
            backend = self._backends.get(key)
            if backend is None:
                return False
            backend.draining = bool(draining)
            backend.last_change_s = time.time()
            return True

    def set_weight(self, key: str, weight: int) -> bool:
        """Set canary weight (0 parks, unlimited above)."""
        with self._lock:
            backend = self._backends.get(key)
            if backend is None:
                return False
            backend.weight = max(0, int(weight))
            return True

    # -- selection ----------------------------------------------------
    def _available_locked(self) -> list[Backend]:
        return [b for b in self._backends.values() if b.available]

    def select(self, *, sticky_key: str = "") -> Backend:
        """Pick the next backend per strategy; counts the connection.

        Raises :class:`NoBackendAvailable` (recorded as a failure,
        true label) when the pool has no available member — the
        caller answers 503 honestly instead of queueing forever.
        Pair every select with :meth:`release` (or use
        :meth:`connection`).
        """
        with self._lock:
            pool = self._available_locked()
            if not pool:
                chosen = None
            elif self.strategy == "least_connections":
                chosen = min(
                    pool,
                    key=lambda b: (b.active / max(b.weight, 1),
                                   b.total_selected))
            elif self.strategy == "sticky" and sticky_key:
                digest = hashlib.sha256(
                    sticky_key.encode("utf-8")).digest()
                weighted = [b for b in pool
                            for _ in range(max(b.weight, 1))]
                chosen = weighted[
                    int.from_bytes(digest[:8], "big") % len(weighted)]
            elif self.strategy == "weighted":
                weighted = [b for b in pool
                            for _ in range(max(b.weight, 1))]
                chosen = weighted[self._cursor % len(weighted)]
                self._cursor += 1
            elif self.strategy == "random":
                chosen = self._rng.choices(
                    pool, weights=[max(b.weight, 1) for b in pool],
                    k=1)[0]
            else:  # round_robin (also sticky without a key)
                chosen = pool[self._cursor % len(pool)]
                self._cursor += 1
            if chosen is not None:
                chosen.active += 1
                chosen.total_selected += 1
        if chosen is None:
            _record("pool_select", False,
                    detail="no available backend", status="errored")
            raise NoBackendAvailable(
                "no available backend (all down, draining or "
                "weight 0)")
        return chosen

    def release(self, backend: Backend, *, ok: bool = True,
                error: str = "") -> None:
        """Finish a connection: load down, outcome counted."""
        with self._lock:
            backend.active = max(0, backend.active - 1)
            if ok:
                backend.total_completed += 1
            else:
                backend.total_failed += 1
                if error:
                    backend.last_error = error
        if not ok:
            _record("pool_connection", False,
                    detail=f"{backend.key} {error}".strip(),
                    status="errored")

    @contextlib.contextmanager
    def connection(self, *, sticky_key: str = ""
                   ) -> Iterator[Backend]:
        """Select + release around a block; failure is recorded."""
        backend = self.select(sticky_key=sticky_key)
        try:
            yield backend
        except Exception as exc:
            self.release(backend, ok=False,
                         error=f"{type(exc).__name__}: {exc}")
            raise
        self.release(backend, ok=True)

    # -- observability --------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """Pool status: strategy, availability, per-backend truth."""
        with self._lock:
            rows = [b.to_dict() for b in self._backends.values()]
        return {"strategy": self.strategy,
                "backends": rows,
                "total": len(rows),
                "available": sum(1 for r in rows if r["available"]),
                "active_connections": sum(r["active"] for r in rows),
                "total_selected": sum(r["total_selected"]
                                       for r in rows),
                "total_failed": sum(r["total_failed"] for r in rows)}

    def health(self) -> dict[str, Any]:
        """Health verdict: ok / degraded / down, never silent."""
        stats = self.stats()
        if stats["total"] == 0:
            status = "empty"
        elif stats["available"] == 0:
            status = "down"
        elif stats["available"] < stats["total"]:
            status = "degraded"
        else:
            status = "ok"
        return {"status": status, **stats}
