"""Failure ledger for the agents/morning_briefing subsystem.

The morning briefing degrades instead of raising: a failed section
returns None, a failed prefs read falls back to defaults, a failed
engagement write drops the row, a failed delivery-status read
reports an empty list — all by design, so one broken section never
sinks the briefing. That contract is sound for a daily digest —
but until now the caught failures vanished without a trace: a
markets section that never rendered while the briefing looked
identical to a quiet market day, a prefs save that never landed
while the next briefing read the old settings, an engagement bump
that never persisted while the demotion logic saw no history, all
looked identical to healthy behavior. This ledger fixes that half
of the contract without touching the other half: failures are
recorded, never re-raised, and readable from the package.

``record`` itself never raises — a ledger that can crash its
callers would defeat the purpose.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

from nomorals.core import failure_store as _failure_store
from nomorals.core.limits import env_limit, tail

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures"]

#: Ring size. Default 0 = unlimited (no silent dropping);
#: ``NM_CORE_FAILURES_MAX_ENTRIES`` (read at call time) sets a finite
#: ring, oldest dropping off past it.
_MAX_FAILURES = 0


def _max_failures() -> int:
    return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", _MAX_FAILURES)


@dataclass(frozen=True)
class Failure:
    """One recorded failure: where, what, and when."""

    ts: float
    site: str
    exc_type: str
    message: str


# maxlen=None: the finite cap (when configured) is applied by
# trimming at record/load time so env changes take effect live.
_ledger: deque[Failure] = deque(maxlen=None)
_lock = threading.Lock()
_total = 0

_store = _failure_store.Store('agents.morning_briefing')
_loaded = False


def _ensure_loaded() -> None:
    """Load persisted entries once per process. Caller must hold ``_lock``.

    Runs on first access only: the ring is empty at that point (every
    path through this module loads first), so no duplication is
    possible. ``clear_failures`` sets ``_loaded`` without loading.
    """
    global _loaded, _total
    if _loaded:
        return
    _loaded = True
    entries, total = _store.load()
    for row in tail(entries, _max_failures()):
        _ledger.append(Failure(ts=row["ts"], site=row["site"],
                               exc_type=row["exc_type"], message=row["message"]))
    _total = max(_total, total, len(_ledger))


def record_failure(site: str, exc: BaseException) -> None:
    """Append ``exc`` to the ledger under ``site``. Never raises."""
    try:
        message = str(exc)
    except Exception as _err:  # noqa: BLE001 — pathological __str__; stay silent-proof
        message = f"<unprintable {type(_err).__name__}>"
    entry = Failure(ts=time.time(), site=site,
                    exc_type=type(exc).__name__, message=message)
    global _total
    with _lock:
        _ensure_loaded()
        _ledger.append(entry)
        _cap = _max_failures()
        if _cap > 0:
            while len(_ledger) > _cap:
                _ledger.popleft()
        _total += 1
        _store.save(
            [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
              "message": f.message} for f in _ledger], _total)


def recent_failures(limit: int = 20) -> list[Failure]:
    """Newest-first slice of the ledger (oldest drops off only when the ring is capped)."""
    with _lock:
        _ensure_loaded()
        items = list(_ledger)
    return items[::-1][:max(0, limit)]


def failure_count() -> int:
    """Total failures ever recorded (may exceed the kept ledger)."""
    with _lock:
        _ensure_loaded()
        return _total


def clear_failures() -> None:
    """Empty the ledger and reset the counter. Tests only."""
    global _total, _loaded
    with _lock:
        _ledger.clear()
        _total = 0
        _loaded = True
        _store.clear()


def format_failures(limit: int = 20) -> str:
    """One human-readable block for reading the ledger back."""
    items = recent_failures(limit)
    if not items:
        return "no agents.morning_briefing failures recorded."
    lines = [f"⚠️ agents.morning_briefing failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for f in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        lines.append(f"• {ts} {f.site}: {f.exc_type}: {f.message}")
    return "\n".join(lines)
