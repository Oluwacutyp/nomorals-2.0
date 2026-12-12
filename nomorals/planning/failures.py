"""Failure ledger for the planning subsystem (world graph).

The world graph never raises by design: a failed read returns an empty
list or None, a failed write returns False, a failed analysis returns
its degraded value — so one broken query never silences a planning
flow. That contract is sound for an autonomous flow — but until now
the caught failures vanished without a trace: a DB error read as "no
such node", a propagation failure read as "nothing else affected", a
disruption-clear failure read as "nothing cleared", all looked
identical to healthy behavior. This ledger fixes that half of the
contract without touching the other half: failures are recorded,
never re-raised, and readable from the package.

Stdlib only. ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.

Layering: this module imports only ``nomorals.core.failure_store``,
which is stdlib-only and imports no ``nomorals`` module, so it is safe
to import from any layer — no organ is imported here.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from nomorals.core import failure_store as _failure_store

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures",
           "refresh_cap"]

#: Ring size: enough to see a failing site's history, small enough to
#: never grow. Oldest entries drop off silently by design. Census #20:
#: the live bound is ``nomorals.planning.config.max_failures``
#: (env ``NM_PLANNING_MAX_FAILURES``, 0 = unlimited, the default);
#: this constant is only the pre-config fallback for the module-level
#: deque, re-read (and re-sized) on first load.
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


def _maxlen() -> int | None:
    """Live ring size from config; None = unlimited (0 = unlimited)."""
    try:
        from .config import max_failures
    except Exception:  # noqa: BLE001 — config is stdlib-only; never fatal
        return _MAX_FAILURES
    cap = max_failures()
    return cap if cap else None


_ledger: deque[Failure] = deque(maxlen=_maxlen())
# RLock: refresh_cap() is called from _ensure_loaded() while held.
_lock = threading.RLock()
_ledger: deque[Failure] = deque()
_lock = threading.Lock()
_total = 0


def refresh_cap() -> None:
    """Re-size the ring to the current env cap (0 = unlimited).

    A deque's maxlen is fixed at creation, so a changed cap rebuilds
    the deque from its current rows. Called on first load; tests and
    long-lived processes call it after changing the env var.
    """
    global _ledger
    wanted = _maxlen()
    if _ledger.maxlen == wanted:
        return
    with _lock:
        _ledger = deque(_ledger, maxlen=wanted)

_store = _failure_store.Store('planning')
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
    refresh_cap()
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
    # Census #20: the ring is env-configurable (0 = unlimited); re-read
    # the cap on every record so a changed env var takes effect in
    # long-lived processes. No-op when the cap is unchanged.
    refresh_cap()
    with _lock:
        _ensure_loaded()
        _ledger.append(entry)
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
    return items[::-1][:max(0, limit)]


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
        return "no planning failures recorded."
    lines = [f"⚠️ planning failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for f in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        lines.append(f"• {ts} {f.site}: {f.exc_type}: {f.message}")
    return "\n".join(lines)
