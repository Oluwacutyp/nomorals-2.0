"""TUI recovery department: retry, watchdog, frame budget.

Supervision for the terminal: retry with capped exponential
backoff for transient IO (history/session persistence), a submit
watchdog that names stuck lanes instead of a silently spinning
busy flag, and a frame-budget monitor so render cost is measured
against the owner's budget and reported, never guessed.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

__all__ = [
    "FrameBudget", "SubmitWatchdog", "with_retry",
]


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05, max_backoff_s: float = 30.0,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with capped exponential backoff.

    ``attempts`` 0/negative = keep trying (owner choice, stated);
    backoff caps at ``max_backoff_s`` (0 = no cap).
    """
    if isinstance(attempts, bool) or not isinstance(attempts, int):
        raise ValueError(f"attempts must be an int, got {attempts!r}")
    if backoff_s < 0 or max_backoff_s < 0:
        raise ValueError("backoff values must be >= 0")
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except retry_on:
            if attempts > 0 and attempt >= attempts:
                raise
            delay = backoff_s * (2 ** min(attempt - 1, 30))
            if max_backoff_s > 0:
                delay = min(delay, max_backoff_s)
            time.sleep(delay)


class SubmitWatchdog:
    """Names submit lanes running past the owner's threshold.

    A stuck handler keeps its lane (a thread cannot be killed
    safely) but it is named in health instead of spinning the
    busy indicator forever with no explanation.
    """

    def __init__(self, *, stuck_after_s: float = 120.0) -> None:
        self.stuck_after_s = float(stuck_after_s)
        self._lock = threading.Lock()
        self._started: dict[int, float] = {}

    def track(self, seq: int) -> None:
        """Mark a submit lane as started now."""
        with self._lock:
            self._started[int(seq)] = time.monotonic()

    def release(self, seq: int) -> Optional[float]:
        """Mark a lane finished; returns its runtime seconds."""
        with self._lock:
            started = self._started.pop(int(seq), None)
        return None if started is None else time.monotonic() - started

    def stuck(self) -> list[dict[str, Any]]:
        """Lanes running longer than the threshold, oldest first."""
        now = time.monotonic()
        with self._lock:
            rows = [{"seq": seq, "running_s": round(now - started, 3)}
                    for seq, started in self._started.items()
                    if now - started > self.stuck_after_s]
        return sorted(rows, key=lambda r: -r["running_s"])

    def status(self) -> dict[str, Any]:
        """Watchdog census for health."""
        with self._lock:
            tracked = len(self._started)
        stuck = self.stuck()
        return {"tracked": tracked, "stuck": stuck,
                "stuck_after_s": self.stuck_after_s,
                "ok": not stuck}


class FrameBudget:
    """Render-frame cost monitor against an owner budget (ms)."""

    def __init__(self, *, budget_ms: float = 16.7) -> None:
        self.budget_ms = float(budget_ms)
        self._lock = threading.Lock()
        self._frames = 0
        self._over = 0
        self._total_ms = 0.0
        self._max_ms = 0.0
        self._last_ms = 0.0

    def record(self, elapsed_ms: float) -> bool:
        """Record one frame; True when within budget."""
        elapsed = max(0.0, float(elapsed_ms))
        with self._lock:
            self._frames += 1
            self._total_ms += elapsed
            self._max_ms = max(self._max_ms, elapsed)
            self._last_ms = elapsed
            over = elapsed > self.budget_ms
            if over:
                self._over += 1
        return not over

    def status(self) -> dict[str, Any]:
        """Frame census: count, mean/max/last, over-budget share."""
        with self._lock:
            frames, over = self._frames, self._over
            total, maximum, last = (self._total_ms, self._max_ms,
                                    self._last_ms)
        return {"frames": frames, "budget_ms": self.budget_ms,
                "over_budget": over,
                "over_share": round(over / frames, 4) if frames else 0.0,
                "mean_ms": round(total / frames, 3) if frames else 0.0,
                "max_ms": round(maximum, 3),
                "last_ms": round(last, 3)}
