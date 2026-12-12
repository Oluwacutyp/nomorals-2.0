"""Failure ledger for the triggers subsystem (saved searches).

The saved-search store degrades instead of raising: a broken DB reads
as empty, a failed remove/snooze returns False, a failed dedup key
skips the listing, a filter error matches — all by design, so one
broken path never crashes the alert product. That contract is sound
for a match-alert primitive — but until now the caught failures
vanished without a trace: a watch the owner thinks is snoozed that
keeps alerting instantly, a digest backlog that reads as empty, a
filter error that matches everything, a dedup failure that silently
drops listings, all looked identical to healthy behavior. This ledger
fixes that half of the contract without touching the other half:
failures are recorded, never re-raised, and readable from the package.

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

#: Legacy ring size. The live knob is config.failure_ledger_max()
#: (env NM_TRIGGER_FAILURE_LEDGER_MAX; 0 = unlimited). Default stays
#: 200: the ledger is in-memory and re-persisted whole on every record,
#: so an unbounded default is a memory/write amplifier — but it is a
#: knob now, not a hard cap.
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


_ledger: deque[Failure] = deque(maxlen=_MAX_FAILURES)
_ledger_cap = _MAX_FAILURES
_ledger: deque[Failure] = deque()
_lock = threading.Lock()
_total = 0

_store = _failure_store.Store('triggers')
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


def _apply_cap() -> None:
    """Resize the ring to the configured cap. Caller holds ``_lock``."""
    global _ledger, _ledger_cap
    from . import config as _cfg

    cap = _cfg.failure_ledger_max()
    want = cap if cap > 0 else None  # 0 = unlimited
    if want != _ledger_cap:
        _ledger = deque(_ledger, maxlen=want)
        _ledger_cap = want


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
        _apply_cap()
        _ledger.append(entry)
        _trim_ledger()
        _total += 1
        _store.save(
            [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
              "message": f.message} for f in _ledger], _total)


def recent_failures(limit: int = 20) -> list[Failure]:
    """Newest-first slice of the ledger (oldest drops off at the cap;
    ``limit <= 0`` returns everything retained)."""
    with _lock:
        _ensure_loaded()
        _apply_cap()
        items = list(_ledger)
    items = items[::-1]
    return items if limit is None or limit <= 0 else items[:limit]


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
        return "no triggers failures recorded."
    lines = [f"⚠️ triggers failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for f in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        lines.append(f"• {ts} {f.site}: {f.exc_type}: {f.message}")
    return "\n".join(lines)
