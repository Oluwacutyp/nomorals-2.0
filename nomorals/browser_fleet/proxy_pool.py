"""Proxy pool: health, sticky-per-account assignment, rotation on failure.

An account keeps the same egress proxy across sessions (sticky), the way a
person's connection is stable; rotation happens only when that proxy is
observed unhealthy, and the account is re-stuck to the replacement. Proxy
credentials are secret references only and never appear in reprs/logs.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .policy import require_secret_ref


@dataclass
class ProxyEndpoint:
    proxy_id: str
    server: str                      # e.g. http://host:port or socks5://host:port
    credential_ref: str | None = None  # secret://… only
    region: str | None = None
    healthy: bool = True
    failures: int = 0
    successes: int = 0
    cooldown_until: float = 0.0
    last_latency_ms: float | None = None

    def __post_init__(self):
        if self.credential_ref is not None:
            require_secret_ref(self.credential_ref, "proxy credential")
        if "://" not in self.server or "@" in self.server.split("://", 1)[1]:
            raise ValueError(
                "proxy server must be scheme://host:port with no embedded "
                "credentials (use credential_ref)")

    def __repr__(self):  # never leak credential material
        return (f"ProxyEndpoint({self.proxy_id!r}, {self.server!r}, "
                f"healthy={self.healthy}, failures={self.failures})")

    def available(self, now: float) -> bool:
        return self.healthy and now >= self.cooldown_until


@dataclass
class ProxyPool:
    endpoints: list = field(default_factory=list)
    failure_threshold: int = 3
    cooldown_s: float = 60.0
    _sticky: dict = field(default_factory=dict)   # account_id -> proxy_id
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _clock: object = time.monotonic

    def add(self, endpoint: ProxyEndpoint) -> None:
        with self._lock:
            if any(e.proxy_id == endpoint.proxy_id for e in self.endpoints):
                raise ValueError(f"duplicate proxy {endpoint.proxy_id!r}")
            self.endpoints.append(endpoint)

    def _by_id(self, proxy_id: str) -> ProxyEndpoint | None:
        return next((e for e in self.endpoints if e.proxy_id == proxy_id), None)

    def assign(self, account_id: str, *, region: str | None = None) -> ProxyEndpoint | None:
        """Sticky assignment. Returns None when the pool is empty (direct
        connection is a legitimate owner choice, labelled as such)."""
        with self._lock:
            if not self.endpoints:
                return None
            now = self._clock()
            stuck = self._by_id(self._sticky.get(account_id, ""))
            if stuck is not None and stuck.available(now):
                return stuck
            candidates = [e for e in self.endpoints if e.available(now)]
            if region:
                regional = [e for e in candidates if e.region == region]
                candidates = regional or candidates
            if not candidates:
                return None
            # Least-loaded healthy endpoint: fewest sticky accounts, then
            # fewest failures. Deterministic tie-break on id.
            load = {e.proxy_id: 0 for e in candidates}
            for pid in self._sticky.values():
                if pid in load:
                    load[pid] += 1
            candidates.sort(key=lambda e: (load[e.proxy_id], e.failures, e.proxy_id))
            chosen = candidates[0]
            self._sticky[account_id] = chosen.proxy_id
            return chosen

    def report(self, proxy_id: str, ok: bool, *, latency_ms: float | None = None) -> None:
        """Record an *observed* outcome (true labels only)."""
        with self._lock:
            ep = self._by_id(proxy_id)
            if ep is None:
                return
            if ok:
                ep.successes += 1
                ep.failures = 0
                ep.healthy = True
                if latency_ms is not None:
                    ep.last_latency_ms = latency_ms
            else:
                ep.failures += 1
                if ep.failures >= self.failure_threshold:
                    ep.healthy = False
                    ep.cooldown_until = self._clock() + self.cooldown_s

    def rotate(self, account_id: str) -> ProxyEndpoint | None:
        """Drop the account's sticky binding and assign a fresh endpoint."""
        with self._lock:
            self._sticky.pop(account_id, None)
        return self.assign(account_id)

    def health(self) -> dict:
        now = self._clock()
        with self._lock:
            return {
                "total": len(self.endpoints),
                "available": sum(1 for e in self.endpoints if e.available(now)),
                "sticky_accounts": len(self._sticky),
                "endpoints": [
                    {"proxy_id": e.proxy_id, "server": e.server,
                     "healthy": e.healthy, "failures": e.failures,
                     "successes": e.successes,
                     "in_cooldown": now < e.cooldown_until,
                     "last_latency_ms": e.last_latency_ms}
                    for e in self.endpoints],
            }
