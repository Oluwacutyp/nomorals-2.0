"""Injectable clock (ARCHITECTURE.md §3, corrected).

There is no single global clock in the codebase: ``time.time()`` appears
in logic paths across ``core/``, ``memory/``, ``llm/`` and elsewhere.
This module is the one injectable clock those paths should use, so
decay, backoff, TTLs and schedules are unit-testable at arbitrary
speed without patching ``time`` globally.

Options (user-configurable, all valid — pick per call site):

* :class:`SystemClock` (default) — real wall + monotonic time.
* :class:`FakeClock` — deterministic, manually advanced; for tests.
* Any object with ``now() -> float`` and ``monotonic() -> float``
  (the :class:`Clock` protocol) — pass it as ``clock=`` to
  :class:`~nomorals.core.policy.Policy`,
  :class:`~nomorals.core.process_isolation.run_isolated`, etc.

``core/policy.py`` used to define its own private ``_DefaultClock``;
it now re-exports :class:`SystemClock` and accepts any
:class:`Clock`. Call sites that still call ``time.time()`` directly
are listed in ``tests/test_audit_fix_docs.py`` as a shrinking
inventory, not as a claim that the migration is finished.
"""

from __future__ import annotations

import time
from typing import Protocol, runtime_checkable

__all__ = ["Clock", "SystemClock", "FakeClock"]


@runtime_checkable
class Clock(Protocol):
    """Minimal clock interface: wall time and a monotonic tick."""

    def now(self) -> float:
        """Wall-clock seconds since the epoch (``time.time()``)."""
        ...

    def monotonic(self) -> float:
        """Monotonic seconds (``time.monotonic()``); never goes backwards."""
        ...


class SystemClock:
    """The real clock: ``time.time()`` / ``time.monotonic()``."""

    def now(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "SystemClock()"


class FakeClock:
    """Deterministic clock for tests.

    Starts at ``start`` (default 1_000_000.0) and only moves when
    :meth:`advance` is called, so TTLs, backoffs and decays can be
    exercised without sleeping.
    """

    def __init__(self, start: float = 1_000_000.0) -> None:
        self._now = float(start)
        self._mono = float(start)

    def now(self) -> float:
        return self._now

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        """Move both wall and monotonic time forward by ``seconds``."""
        self._now += float(seconds)
        self._mono += float(seconds)

    def skew_wall(self, delta_s: float) -> None:
        """Jump ONLY the wall clock (NTP step / manual change):
        monotonic time — what schedules ride — does not move."""
        self._now += float(delta_s)

    def set(self, timestamp: float) -> None:
        """Jump both clocks to an absolute timestamp."""
        self._now = float(timestamp)
        self._mono = float(timestamp)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"FakeClock(now={self._now!r})"
