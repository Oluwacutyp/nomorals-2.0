"""Failure ledger for the health subsystem (challenges + streaks + squads).

The challenges store never raises: a failed read returns the degraded
value, a failed write vanishes — all by design, so one broken path
never crashes the chat. That contract is sound for a chat-facing organ
— but until now the caught failures vanished without a trace: a join
that never persisted, a streak reset a freeze would have saved, a
personal best never recorded, a monthly badge the database does not
hold, all looked identical to healthy behavior. This ledger fixes that
half of the contract without touching the other half: failures are
recorded, never re-raised, and readable from the package.

Stdlib only. ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from nomorals.core import failure_store as _failure_store

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures"]

#: Legacy default only; effective ring size limits.failure_ledger_max()
#: (NM_HEALTH_FAILURE_LEDGER_MAX, protective default 200, 0 = unlimited).
_MAX_FAILURES = 200
#: Ring size: unlimited by default (core round — no silent drop);
#: NM_CORE_FAILURES_MAX_ENTRIES caps it when set (>0).
_MAX_FAILURES = 0


def _max_failures() -> int:
    from nomorals.core.limits import env_limit
    return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", 0)


def _trim_ledger() -> None:
    cap = _max_failures()
    if cap > 0:
        while len(_ledger) > cap:
            _ledger.popleft()


@dataclass(frozen=True)
class Failure:
    """One recorded failure: where, what, and when."""

    ts: float
    site: str
    exc_type: str
    message: str


_ledger: deque[Failure] = deque()  # trimmed to the configured cap on write
_ledger: deque[Failure] = deque()
_lock = threading.Lock()
_total = 0

_store = _failure_store.Store('health')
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
    for row in entries:
        _ledger.append(Failure(ts=row["ts"], site=row["site"],
                               exc_type=row["exc_type"], message=row["message"]))
    _trim_ledger()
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
        from .limits import failure_ledger_max
        _cap = failure_ledger_max()
        while _cap and len(_ledger) > _cap:
            _ledger.popleft()
        _trim_ledger()
        _total += 1
        _store.save(
            [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
              "message": f.message} for f in _ledger], _total)


def recent_failures(limit: int = 20) -> list[Failure]:
    """Newest-first slice of the ledger (oldest drops off at the cap)."""
    with _lock:
        _ensure_loaded()
        items = list(_ledger)
    return items[::-1] if limit <= 0 else items[::-1][:limit]  # 0 = all


def failure_count() -> int:
    """Total failures ever recorded (ledger length is capped; this is not)."""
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
        return "no health failures recorded."
    lines = [f"⚠️ health failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for f in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        lines.append(f"• {ts} {f.site}: {f.exc_type}: {f.message}")
    return "\n".join(lines)
