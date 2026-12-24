"""Progress ledger: progress OBSERVED by the system, not reported by the job.

A job emitting its own progress is the basic version — this module
is the better one.  The work flows through the system's own organs
(DB agent, file/PDF reader, HTTP, counted iterators), and each organ
reports its own activity — a monotonic position per work unit (page
number, row id, byte offset), not just a count — to this ledger.
The scheduler's guarded join extends the silence window only while
an observed position advances.  The job author cannot forget to
report, because reporting is not the job's responsibility.

The job declares its work unit at registration (pages, rows, items,
bytes) and, where knowable, its total; the scheduler registers the
worker thread in the ledger with that declaration when the run
starts.  Organs call :func:`observe` / :func:`observe_count` for the
current thread; the call is a no-op when the thread has no active
observation, so organs call it unconditionally and non-scheduler
threads cost a dict lookup.  A heartbeat proves the thread is still
running, NOT that it is making progress — heartbeats never touch
this ledger, and a heartbeat with a frozen observed position is not
progress.  A job whose work goes through no instrumented organ is
silent and runs DETACHED from the tick loop (see the scheduler's
``detached`` job flag), never on the tick's worker.

The ledger is keyed by thread ident: the organ reports for the
thread it runs on, and the scheduler reads the entry for the worker
thread it is joining.  Positions are monotonic per unit — an organ
reporting a position behind the recorded one is ignored (a position
that goes backwards is not progress).
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

__all__ = [
    "LivenessDecision",
    "ProgressLedger",
    "liveness_for",
    "ledger",
    "observe",
    "observe_count",
    "counted",
    "current_worker_abandoned",
    "register_worker",
    "unregister_worker",
    "snapshot_for",
    "describe_for",
]


@dataclass(frozen=True)
class LivenessDecision:
    """The silence-window verdict over observed progress (wave 62).

    ``progressing`` — a position advanced inside the window (slow
    is not wedged, never abandoned for slowness).  ``wedged`` —
    registered, alive-or-not unknown, but no observed position
    moved for the whole window.  ``unknown`` — no observation
    registered (detached work; liveness cannot be judged here).
    """
    status: str            # progressing | wedged | unknown
    age_s: float           # seconds since last observed advance
    units: dict[str, Any]
    silence_window_s: float

    @property
    def wedged(self) -> bool:
        return self.status == "wedged"

    @property
    def progressing(self) -> bool:
        return self.status == "progressing"


class ProgressLedger:
    """Thread-keyed record of observed progress positions.

    One entry per running worker thread: the job's declared unit and
    total, plus a per-unit map of observed monotonic positions.
    All access is lock-guarded; the unregistered-thread fast path
    (the common case for organs on non-scheduler threads) is a
    single dict lookup without the lock.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[int, dict[str, Any]] = {}

    def register(self, ident: int, *, unit: str = "",
                 total: float = 0.0) -> None:
        """Open an observation for a worker thread.

        ``unit`` is the job's declared work unit, ``total`` its
        declared total where knowable (0 = unknown).
        """
        with self._lock:
            self._entries[int(ident)] = {
                "unit": str(unit or ""),
                "total": float(total or 0.0),
                "units": {},
                "updated_at": time.monotonic(),
            }

    def unregister(self, ident: int) -> None:
        """Close the observation for a worker thread."""
        with self._lock:
            self._entries.pop(int(ident), None)

    def observe(self, unit: str, position: Any, *,
                total: float | None = None) -> bool:
        """Record an observed position for the current thread.

        Returns True when the position was recorded.  False when the
        thread has no active observation, or the position is behind
        the recorded one for that unit (not monotonic — ignored).
        """
        ident = threading.get_ident()
        if ident not in self._entries:
            return False
        with self._lock:
            entry = self._entries.get(ident)
            if entry is None:
                return False
            current = entry["units"].get(unit)
            if current is not None:
                try:
                    if position < current:
                        return False
                except TypeError:
                    return False
            entry["units"][unit] = position
            entry["updated_at"] = time.monotonic()
            if total is not None:
                with contextlib.suppress(TypeError, ValueError):
                    entry["total"] = float(total)
            return True

    def observe_count(self, unit: str) -> bool:
        """Advance the observed position for ``unit`` by one.

        For organs whose position is a count of units flowed through
        them (statements executed, requests completed).  Returns
        False when the thread has no active observation.
        """
        ident = threading.get_ident()
        if ident not in self._entries:
            return False
        with self._lock:
            entry = self._entries.get(ident)
            if entry is None:
                return False
            try:
                entry["units"][unit] = entry["units"].get(unit, 0) + 1
            except TypeError:
                return False
            entry["updated_at"] = time.monotonic()
            return True

    def snapshot(self, ident: int) -> dict[str, Any] | None:
        """A copy of the observation for a worker thread, or None."""
        with self._lock:
            entry = self._entries.get(int(ident))
            if entry is None:
                return None
            return {
                "unit": entry["unit"],
                "total": entry["total"],
                "units": dict(entry["units"]),
                "updated_at": entry["updated_at"],
            }

    def liveness(self, ident: int, *, silence_window_s: float,
                 now: float | None = None,
                 last_seen_units: dict[str, Any] | None = None
                 ) -> LivenessDecision:
        """Decide wedged vs progressing from OBSERVED positions.

        The decision the scheduler's guarded join used to inline:
        one API, one semantics.  A position that differs from
        ``last_seen_units`` is progress however old the entry; an
        unchanged (or never-observed) position older than the
        silence window is wedged.  Heartbeats/self-reports never
        enter this ledger, so they can never fake progress here.
        """
        snap = self.snapshot(ident)
        window = max(0.0, float(silence_window_s))
        if snap is None:
            return LivenessDecision("unknown", 0.0, {}, window)
        moment = time.monotonic() if now is None else float(now)
        age = max(0.0, moment - float(snap["updated_at"]))
        units = dict(snap["units"])
        if last_seen_units is not None and units != last_seen_units:
            return LivenessDecision("progressing", age, units, window)
        if window and age >= window:
            return LivenessDecision("wedged", age, units, window)
        return LivenessDecision("progressing", age, units, window)

    def describe(self, ident: int) -> str:
        """Human-readable position, e.g. ``"pages 47 of 400"``.

        The job's declared unit reads first; every observed unit
        follows.  "" when the thread has no observation or no
        position has been observed yet.
        """
        snap = self.snapshot(ident)
        if snap is None:
            return ""
        units = snap["units"]
        if not units:
            return ""
        declared = snap["unit"]
        total = snap["total"]
        parts: list[str] = []
        if declared and declared in units:
            pos = units[declared]
            if total:
                parts.append(f"{declared} {pos} of {total:g}")
            else:
                parts.append(f"{declared} {pos}")
        for unit, pos in sorted(units.items()):
            if unit == declared:
                continue
            parts.append(f"{unit} {pos}")
        return "; ".join(parts)


#: The process-wide ledger.  Organs report to it; the scheduler reads it.
ledger = ProgressLedger()


def observe(unit: str, position: Any, *,
            total: float | None = None) -> bool:
    """Record an observed position for the current thread.

    Organs call this at natural checkpoints of the work itself (a
    page read, a row written, a byte offset reached).  No-op when
    the thread has no active observation.
    """
    return ledger.observe(unit, position, total=total)


def observe_count(unit: str) -> bool:
    """Advance the observed position for ``unit`` by one."""
    return ledger.observe_count(unit)


def register_worker(ident: int, *, unit: str = "",
                    total: float = 0.0) -> None:
    """Open an observation for a worker thread (the scheduler's job)."""
    ledger.register(ident, unit=unit, total=total)


def unregister_worker(ident: int) -> None:
    """Close the observation for a worker thread."""
    ledger.unregister(ident)


def snapshot_for(ident: int) -> dict[str, Any] | None:
    """A copy of the observation for a worker thread, or None."""
    return ledger.snapshot(ident)


def liveness_for(ident: int, *, silence_window_s: float,
                 now: float | None = None,
                 last_seen_units: dict[str, Any] | None = None
                 ) -> LivenessDecision:
    """Liveness verdict from the process-wide ledger."""
    return ledger.liveness(ident, silence_window_s=silence_window_s,
                           now=now, last_seen_units=last_seen_units)


def describe_for(ident: int) -> str:
    """Human-readable position for a worker thread, or ""."""
    return ledger.describe(ident)


def counted(iterable: Iterable[Any], unit: str, *,
            total: int | None = None) -> Iterator[Any]:
    """Yield an iterable's items, observing the position as it advances.

    The counted-iterator organ: the work flows through it, and it
    reports its own activity to the ledger — a monotonic position
    (the item index) in the declared unit.  A loop that iterates
    through ``counted(...)`` gets its progress observed without its
    author calling any reporter; the total is the iterable's length
    when knowable.  Outside a scheduler worker run the observation
    is a no-op and the iterator behaves identically.
    """
    if total is None:
        try:
            total = len(iterable)  # type: ignore[arg-type]
        except TypeError:
            total = None
    for index, item in enumerate(iterable, start=1):
        observe(unit, index, total=total)
        yield item


def current_worker_abandoned() -> bool:
    """True when the scheduler has abandoned the job on this thread.

    Loops check this at natural checkpoints and unwind promptly with
    an honest partial result instead of lingering — an abandoned
    worker is never stopped by Python, but it can stop itself.  The
    flag is set on the worker thread by the scheduler's
    ``_record_abandoned``; this read needs no scheduler import, so
    any loop in the repo can check it without a cycle.
    """
    return bool(getattr(threading.current_thread(),
                        "_scheduler_abandoned", False))
