"""Failure ledger for the game engine.

``engine`` is deliberately never-raises in its best-effort paths: a
store read that cannot land, a mastery lookup that cannot run, an
inventory mirror that cannot complete, a final message that cannot
render, a difficulty or streak lookup that cannot resolve, an
achievement step that cannot award — all fall back to safe defaults
instead of breaking the player's game. That contract is sound for a
production engine — but until now the caught failures vanished without
a trace. A game-over card that silently rendered empty, a veteran
silently started at mastery tier 0, a room that silently failed to
restore after a restart, a milestone that silently never awarded,
looked identical to a healthy game — now it leaves a trace.

Stdlib only. ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.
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

_store = _failure_store.Store('games.engine')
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

def record_failure(site: str, exc: BaseException, *,
                   label: str = "errored") -> None:
    """Append ``exc`` to the ledger under ``site``. Never raises.

    Also teaches department learning under the outcome's TRUE
    label (wave-13): default ``errored`` is a failure; a
    protective hold passes ``label="denied"`` (access-path slice,
    not incompetence) and a recovery passes ``label="success"``
    — recovering must never teach that recovering is failing.
    Learning is fail-open and never raises into the work.
    """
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
    try:
        from .learning import record_failure_outcome
        record_failure_outcome(str(site or "games"), exc,
                               label=label)
    except Exception:  # noqa: BLE001 - learning never breaks work
        pass


def recent_failures(limit: int = 20) -> list[Failure]:
    """Newest-first snapshot of the ledger (up to ``limit`` entries)."""
    with _lock:
        _ensure_loaded()
        return list(reversed(_ledger))[:limit]


def failure_count() -> int:
    """Total failures recorded since process start (ring may have dropped old ones)."""
    with _lock:
        _ensure_loaded()
        return _total


def clear_failures() -> None:
    """Empty the ring and reset the count (tests, mostly)."""
    global _total, _loaded
    with _lock:
        _ledger.clear()
        _total = 0
        _loaded = True
        _store.clear()


def format_failures(limit: int = 20) -> str:
    """Human-readable render of the newest ledger entries, or an empty note."""
    entries = recent_failures(limit)
    if not entries:
        return "no recorded engine failures"
    lines = []
    for entry in entries:
        lines.append(f"{entry.site}: {entry.exc_type}: {entry.message}")
    return "\n".join(lines)
