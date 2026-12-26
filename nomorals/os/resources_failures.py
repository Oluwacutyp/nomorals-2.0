"""Failure ledger for the host-resource probes and budget accounting.

``resources`` is deliberately never-raises in its best-effort paths: a
platform probe that cannot run, an environment detection that cannot
complete, a PSI line that cannot parse, a cgroup limit that cannot be
read, a CPU quota that cannot be parsed, a battery detail that cannot
be assembled — all fall back to safe defaults instead of breaking the
caller's budgeting. That contract is sound for a production resource
manager — but until now the caught failures vanished without a trace.
A failed detection that silently reported kind="unknown", a malformed
CPU quota that silently reported "unlimited", a cgroup limit that
silently fell back to host memory, a failed sizing that silently left
admission control unguarded, looked identical to a healthy
probe — now each leaves a trace. The same holds for the manager's
sampling chain: a failed sample that silently reported "no swap",
"no thermal data", or a host CPU count in place of the cgroup quota
looked like a measured sample — now each leaves a trace too. The same
holds for the manager's analysis chain: a trend that silently reported
"insufficient data", a forecast that silently returned an empty
prediction set, a pressure score that silently reported "all clear", a
degradation mapping that silently reported level 0, a dropped alert
edge, or a dashboard that silently reported "unavailable" looked like
a measured analysis — now each leaves a trace too. The same holds for
the /proc readers at the file's foundation, split branch by branch:
OSError stays silent by design — /proc absent on a host is not a
failure, the contract is "None when unavailable" — while malformed
content on present-but-broken input (ValueError/IndexError) now
records, so a corrupt /proc line no longer reads as a healthy absence.

Stdlib + core only (``core.failure_store`` + ``core.limits``; pinned
L1, slice 114 — the same shape as ``agency.failures`` /
``browser.failures``). ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

from nomorals.core import failure_store as _failure_store
from nomorals.core.limits import env_limit, tail

_log = logging.getLogger(__name__)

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

_store = _failure_store.Store('os.resources')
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
        record_failure_outcome(str(site or "os"), exc,
                               label=label)
    except Exception as learn_exc:  # noqa: BLE001 - learning never breaks work
        # Never breaks work, never vanishes either: the ledger entry
        # above already recorded the original failure; note that the
        # learning hand-off itself failed so it can be diagnosed.
        _log.debug("resources failure learning hand-off failed: %r",
                   learn_exc)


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
        return "no recorded resource failures"
    lines = []
    for entry in entries:
        lines.append(f"{entry.site}: {entry.exc_type}: {entry.message}")
    return "\n".join(lines)
