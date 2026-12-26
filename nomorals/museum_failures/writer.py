"""Museum failures writer department: persistence lane.

Recording never waits on disk: mutations hand a generation to a
coalescing writer lane that persists the newest snapshot, with
exponential backoff when the store fails (never a busy retry
spin starving the machine) and ``flush()`` as the explicit
durability barrier. Epoch guards stop a stale snapshot from
resurrecting pruned or cleared entries. The owner's sync
write-through override (``NM_MUSEUM_FAILURES_SYNC=1``) remains.
"""

from __future__ import annotations

import atexit
import threading
import time
from typing import Any

from . import state as _s

__all__ = ["flush", "restart_writer", "writer_health"]

def _snapshot() -> tuple[list[dict[str, Any]], int, int, int]:
    """(rows, total, generation, epoch) under the ledger lock."""
    with _s._lock:
        _s._ensure_loaded()
        rows = [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
                 "message": f.message} for f in _s._ledger]
        return rows, _s._total, _s._generation, _s._epoch


def _save_snapshot(rows: list[dict[str, Any]], total: int,
                   generation: int, epoch: int) -> bool:
    """Persist one snapshot unless a clear/prune superseded it."""
    started = time.perf_counter()
    with _s._save_lock:
        with _s._lock:
            if epoch != _s._epoch:
                return True  # superseded; the newer state owns disk
        try:
            ok = bool(_s._store.save(rows, total))
        except Exception:  # noqa: BLE001 - a failed save, not a crash
            ok = False
    with _s._writer_cond:
        _s._saves += 1
        _s._last_save_ms = (time.perf_counter() - started) * 1000
        _s._last_save_ok = ok
        if ok:
            _s._saved_generation = max(_s._saved_generation, generation)
            _s._save_failure_streak = 0
            _s._save_backoff_until = 0.0
        else:
            _s._save_failures += 1
            _s._save_failure_streak += 1
            # Exponential backoff: a broken store must never turn
            # the writer lane into a busy retry spin.
            delay = min(30.0, 0.1 * (2 ** min(
                _s._save_failure_streak - 1, 8)))
            _s._save_backoff_until = time.monotonic() + delay
        _s._writer_cond.notify_all()
    return ok


def _writer_loop() -> None:
    """Coalesce bursts: save the newest snapshot, repeat if dirtied.

    After a failed save the lane waits out its backoff (a flush or
    a new mutation can wake it sooner only via flush's explicit
    retry-now), so a broken store costs no CPU and starves nobody.
    """
    while True:
        with _s._writer_cond:
            while True:
                if _s._saved_generation >= _s._generation:
                    _s._writer_cond.wait()
                    continue
                wait_s = _s._save_backoff_until - time.monotonic()
                if wait_s > 0:
                    _s._writer_cond.wait(wait_s)
                    continue
                break
        try:
            rows, total, generation, epoch = _snapshot()
            _save_snapshot(rows, total, generation, epoch)
        except Exception:  # noqa: BLE001 - lane must survive
            with _s._writer_cond:
                _s._save_failures += 1
                _s._save_failure_streak += 1
                _s._save_backoff_until = time.monotonic() + min(
                    30.0, 0.1 * (2 ** min(
                        _s._save_failure_streak - 1, 8)))
                _s._writer_cond.notify_all()


def _kick_writer() -> None:
    """Ensure the writer lane exists and knows work is pending."""
    with _s._writer_cond:
        if _s._writer is None or not _s._writer.is_alive():
            _s._writer = threading.Thread(
                target=_writer_loop, name="museum-failures-writer",
                daemon=True)
            _s._writer.start()
        _s._writer_cond.notify_all()


def _mark_dirty() -> None:
    """Note a mutation; persist via lane (or sync owner override)."""
    with _s._lock:
        _s._generation += 1
    if _s._sync_mode():
        _save_snapshot(*_snapshot())
    else:
        _kick_writer()


def flush(timeout: float | None = 10.0) -> bool:
    """Durability barrier: wait until every record so far is saved.

    Returns True when durable, False on timeout or a failed save
    (the entries stay in memory and the writer keeps retrying on
    the next mutation — nothing is silently dropped).
    """
    if timeout is not None and (isinstance(timeout, bool)
                                or not isinstance(timeout,
                                                  (int, float))):
        raise TypeError("flush timeout must be a number or None")
    if timeout is not None and timeout < 0:
        raise ValueError("flush timeout must be >= 0 or None")
    if _s._sync_mode():
        # Sync mode with pending generations (mode toggled, or a
        # save failed) still owes a write: flush means durable.
        if _s._saved_generation < _s._generation:
            return _save_snapshot(*_snapshot())
        return _s._last_save_ok
    # Flush is the owner's retry-now: clear any save backoff.
    with _s._writer_cond:
        _s._save_backoff_until = 0.0
    _kick_writer()
    deadline = None if timeout is None else time.monotonic() + timeout
    with _s._writer_cond:
        target = _s._generation
        while _s._saved_generation < target:
            remaining = (None if deadline is None
                         else deadline - time.monotonic())
            if remaining is not None and remaining <= 0:
                return False
            _s._writer_cond.wait(remaining)
    return _s._saved_generation >= target and _s._last_save_ok


atexit.register(lambda: flush(timeout=2.0))


def writer_health() -> dict[str, Any]:
    """Writer-lane status: pending, backoff, saves, supervision."""
    return {
        "mode": "sync" if _s._sync_mode() else "writer-lane",
        "pending": max(0, _s._generation - _s._saved_generation),
        "saves": _s._saves,
        "save_failures": _s._save_failures,
        "failure_streak": _s._save_failure_streak,
        "backoff_remaining_s": round(max(
            0.0, _s._save_backoff_until - time.monotonic()), 3),
        "last_save_ms": round(_s._last_save_ms, 3),
        "last_save_ok": _s._last_save_ok,
        "writer_alive": bool(_s._writer and _s._writer.is_alive()),
        "writer_restarts": _s._writer_restarts,
        "store_write_failures": _s._failure_store.write_failures(),
        "store_last_error": _s._failure_store.last_error(),
    }


def restart_writer() -> dict[str, Any]:
    """Supervision: ensure a live writer lane and retry pending.

    A dead lane (or one parked in backoff) is revived and told to
    retry now; returns the writer health after the restart.
    """
    with _s._writer_cond:
        _s._save_backoff_until = 0.0
        if _s._writer is None or not _s._writer.is_alive():
            _s._writer_restarts += 1
    _kick_writer()
    return writer_health()
