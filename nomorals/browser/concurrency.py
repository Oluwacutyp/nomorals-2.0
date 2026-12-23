"""Per-domain concurrency: polite, bounded parallelism for browsing.

Two caps, both optional:

* **per-domain**: at most ``max_per_domain`` concurrent acquisitions
  for one host — a burst against one site is throttled even when the
  global pool is idle.
* **global**: at most ``global_cap`` concurrent acquisitions overall.

**0 means unlimited** for either, and unlimited is the default
(owner rule: many browsers at once, no hard cap; any limit
user-configurable). Defaults come from
``NM_BROWSER_CONCURRENCY_PER_DOMAIN`` / ``NM_BROWSER_CONCURRENCY_GLOBAL``
via :mod:`nomorals.browser.limits`; explicit constructor arguments
win over the env. Set e.g. ``NM_BROWSER_CONCURRENCY_PER_DOMAIN=2``
for politeness throttling against single hosts.

Hosts are normalized (lowercased, port stripped) so
``Example.COM:443`` and ``example.com`` share one bucket. Acquire
with :meth:`slot` (a context manager) or :meth:`try_acquire`
(non-blocking / timed). A timeout is a failure the caller sees —
never a silent queue.

Production wiring: :func:`shared_limiter` is the process-wide
instance the browser service / parallel reads consult, so the caps
above are real when set and absent when not.
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from contextlib import contextmanager
from typing import Any, Iterator

from ..core.logging_setup import get_logger
from .limits import limit

__all__ = ["ConcurrencyError", "DomainConcurrency", "shared_limiter",
           "reset_shared_limiter"]

_log = get_logger(__name__)


class ConcurrencyError(RuntimeError):
    """A slot could not be acquired within the timeout."""


def _normalize_domain(domain_or_url: str) -> str:
    """Host part of a URL or a bare domain, lowercased, port stripped."""
    raw = (domain_or_url or "").strip()
    if not raw:
        raise ConcurrencyError("concurrency slot needs a domain or URL")
    if "://" in raw:
        try:
            host = urllib.parse.urlparse(raw).hostname or ""
        except Exception as exc:
            raise ConcurrencyError(f"bad URL {raw!r}: {exc}") from exc
    else:
        host = raw.split("/")[0].split(":")[0]
    host = host.strip().lower()
    if not host:
        raise ConcurrencyError(f"could not determine a domain from {domain_or_url!r}")
    return host


def _validate(name: str, value: int | None) -> int:
    if value is None:
        return 0
    ivalue = int(value)
    if ivalue < 0:
        raise ConcurrencyError(
            f"{name} must be >= 0 (0 = unlimited), got {value!r}")
    return ivalue


class DomainConcurrency:
    """Per-domain semaphores + one global cap, all thread-safe.

    ``max_per_domain`` / ``global_cap``: ``None`` = read the env
    limit (unlimited by default); ``0`` = unlimited explicitly;
    positive = that cap.
    """

    def __init__(self, *, max_per_domain: int | None = None,
                 global_cap: int | None = None) -> None:
        if max_per_domain is None:
            max_per_domain = int(limit("concurrency_per_domain"))
        if global_cap is None:
            global_cap = int(limit("concurrency_global"))
        self.max_per_domain = _validate("max_per_domain", max_per_domain)
        self.global_cap = _validate("global_cap", global_cap)
        self._lock = threading.Lock()
        self._global = None  # condition-based counter below
        self._global_cond = threading.Condition()
        self._domain_semaphores: dict[str, threading.Semaphore] = {}
        self._in_use: dict[str, int] = {}
        self._global_in_use = 0
        self._owner_in_use = 0
        self._stats = {"acquired": 0, "timeouts": 0, "released": 0,
                       "owner_acquired": 0, "wait_seconds": 0.0}

    @property
    def unlimited(self) -> bool:
        return self.max_per_domain == 0 and self.global_cap == 0

    # -- internals -------------------------------------------------------------
    def _semaphore_for(self, domain: str) -> threading.Semaphore | None:
        if self.max_per_domain == 0:
            return None
        with self._lock:
            sem = self._domain_semaphores.get(domain)
            if sem is None:
                sem = threading.Semaphore(self.max_per_domain)
                self._domain_semaphores[domain] = sem
                self._in_use.setdefault(domain, 0)
            return sem

    def _count(self, domain: str, delta: int, *,
               owner: bool = False) -> None:
        with self._lock:
            self._in_use[domain] = self._in_use.get(domain, 0) + delta
            if self._in_use[domain] <= 0:
                del self._in_use[domain]
                # Prune the semaphore too: the domain dict grew
                # forever (one entry per host ever seen).
                if delta < 0:
                    self._domain_semaphores.pop(domain, None)
            self._global_in_use = max(0, self._global_in_use + delta)
            if owner:
                self._owner_in_use = max(0, self._owner_in_use + delta)

    def _acquire_global(self, *, owner: bool,
                        timeout: float | None) -> bool:
        """Global slot with owner reserve: background work may fill
        all but one slot (cap > 1), so an owner acquisition always
        finds the reserved slot free instead of queueing behind a
        saturated background fleet."""
        if self.global_cap <= 0:
            return True
        # Owner reserve = one slot BEYOND the cap: background work
        # keeps the full cap it was promised, and the owner still
        # never queues behind a saturated fleet.
        limit = self.global_cap + 1 if owner else self.global_cap
        with self._global_cond:
            def ready() -> bool:
                with self._lock:
                    return self._global_in_use < limit
            if timeout is None:
                while not ready():
                    self._global_cond.wait(timeout=0.5)
                return True
            deadline = time.monotonic() + max(0.0, timeout)
            while not ready():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._global_cond.wait(timeout=min(0.5, remaining))
            return True

    def _release_global(self) -> None:
        with self._global_cond:
            self._global_cond.notify_all()

    # -- acquire / release -------------------------------------------------------
    def try_acquire(self, domain_or_url: str, *, timeout: float = 0.0,
                    owner: bool = False) -> bool:
        """Try to take a slot within ONE deadline budget.

        Returns True on success, False on timeout (never blocks past
        ``timeout`` seconds total — the old code waited the full
        timeout on the domain semaphore and then the full timeout
        again on the global one, doubling the caller's budget).
        Owner work uses a reserved slot beyond the cap, so the
        owner is never locked out by a saturated background fleet
        while background work keeps the full cap.  (Per-domain
        politeness caps still apply to everyone — they protect the
        target site, and the owner can set them to 0 = unlimited.)
        """
        domain = _normalize_domain(domain_or_url)
        sem = self._semaphore_for(domain)
        deadline = time.monotonic() + max(0.0, float(timeout or 0.0))
        started = time.monotonic()
        def remaining() -> float:
            return max(0.0, deadline - time.monotonic())
        if sem is not None and not sem.acquire(timeout=remaining()):
            with self._lock:
                self._stats["timeouts"] += 1
            return False
        if not self._acquire_global(owner=owner, timeout=remaining()):
            if sem is not None:
                sem.release()
            with self._lock:
                self._stats["timeouts"] += 1
            return False
        self._count(domain, +1, owner=owner)
        with self._lock:
            self._stats["acquired"] += 1
            if owner:
                self._stats["owner_acquired"] += 1
            self._stats["wait_seconds"] += time.monotonic() - started
        return True

    def acquire(self, domain_or_url: str, *, timeout: float | None = None,
                owner: bool = False) -> str:
        """Block until a slot is free (``timeout=None`` = wait forever),
        or raise ConcurrencyError on timeout."""
        domain = _normalize_domain(domain_or_url)
        sem = self._semaphore_for(domain)
        wait = None if timeout is None else max(0.0, float(timeout))
        deadline = None if wait is None else time.monotonic() + wait
        started = time.monotonic()
        if sem is not None:
            acquired = sem.acquire() if wait is None else sem.acquire(timeout=wait)
            if not acquired:
                raise ConcurrencyError(
                    f"timed out waiting for a {domain} slot "
                    f"(max {self.max_per_domain}/domain; "
                    f"NM_BROWSER_CONCURRENCY_PER_DOMAIN=0 removes the cap)")
        try:
            if True:
                remaining = (None if deadline is None else
                             max(0.0, deadline - time.monotonic()))
                global_ok = self._acquire_global(
                    owner=owner, timeout=remaining)
                if not global_ok:
                    raise ConcurrencyError(
                        f"timed out waiting for a global slot "
                        f"(cap {self.global_cap}; "
                        f"NM_BROWSER_CONCURRENCY_GLOBAL=0 removes the cap)")
        except BaseException:  # noqa: BLE001 — release, then re-raise
            # Deliberate catch-all: the domain slot is already held
            # here, so ANY failure to take the global slot — error or
            # interrupt — must hand the domain slot back before the
            # failure propagates, or the domain leaks a permit.
            if sem is not None:
                sem.release()
            raise
        self._count(domain, +1, owner=owner)
        with self._lock:
            self._stats["acquired"] += 1
            if owner:
                self._stats["owner_acquired"] += 1
            self._stats["wait_seconds"] += time.monotonic() - started
        return domain

    def release(self, domain_or_url: str, *, owner: bool = False) -> None:
        """Release one slot. Releasing a domain with no held slot raises
        — a release/acquire imbalance is a bug, not a no-op."""
        domain = _normalize_domain(domain_or_url)
        with self._lock:
            held = self._in_use.get(domain, 0)
            if held <= 0:
                raise ConcurrencyError(
                    f"release without acquire for domain {domain!r}")
            # Claim the release atomically under the lock: two
            # concurrent releases of one held slot used to both pass
            # the check and over-release both semaphores.
            sem = self._domain_semaphores.get(domain)
            self._in_use[domain] = held - 1
            if self._in_use[domain] <= 0:
                del self._in_use[domain]
                self._domain_semaphores.pop(domain, None)
            self._global_in_use = max(0, self._global_in_use - 1)
            if owner:
                self._owner_in_use = max(0, self._owner_in_use - 1)
            self._stats["released"] += 1
        if sem is not None:
            sem.release()
        self._release_global()

    @contextmanager
    def slot(self, domain_or_url: str, *, timeout: float | None = None,
             owner: bool = False) -> Iterator[str]:
        """``with limiter.slot(url): ...`` — acquire, run, always release."""
        domain = self.acquire(domain_or_url, timeout=timeout, owner=owner)
        try:
            yield domain
        finally:
            self.release(domain, owner=owner)

    # -- observability --------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """Current usage: global in-use/cap plus per-domain in-use/max.
        Cap 0 = unlimited. Domains with zero in-use are omitted."""
        with self._lock:
            return {
                "global": {"in_use": self._global_in_use,
                           "cap": self.global_cap,
                           "unlimited": self.global_cap == 0},
                "per_domain": {d: {"in_use": n, "max": self.max_per_domain}
                               for d, n in sorted(self._in_use.items()) if n > 0},
                "max_per_domain": self.max_per_domain,
                "unlimited": self.unlimited,
                "owner_in_use": self._owner_in_use,
                "stats": dict(self._stats),
            }


_SHARED: DomainConcurrency | None = None
_SHARED_LOCK = threading.Lock()


def shared_limiter() -> DomainConcurrency:
    """Process-wide limiter, built from the env limits on first use.

    This is the production instance: parallel reads and the browser
    service consult it, so setting the env caps actually throttles
    and leaving them unset actually means unlimited.
    """
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = DomainConcurrency()
        return _SHARED


def reset_shared_limiter() -> None:
    """Drop the shared instance (tests / env change at runtime)."""
    global _SHARED
    with _SHARED_LOCK:
        _SHARED = None
