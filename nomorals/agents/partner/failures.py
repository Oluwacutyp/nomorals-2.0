"""Failure ledger for the partner runtime.

The partner runtime is deliberately best-effort: the tool loop, the
brain, and the games/media/memory/voice mixins all fall back to safe
defaults instead of raising, because a companion that can't load one
thing should still answer. That contract is sound — but until now the
caught failures vanished without a trace: a tool-listing lookup that
failed, a relationship graph that wouldn't save, a group-role check
that fell closed to member, all looked identical to a healthy no-op.
This ledger fixes that half of the contract without touching the other
half: failures are recorded, never re-raised, and readable via
:meth:`PartnerRuntime.status` (``failures`` key), the ``/status``
control reply, and :func:`format_failures`.

Stdlib only. ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass

from nomorals.core import failure_store as _failure_store

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures",
           "group_failures"]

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


_ledger: deque[Failure] = deque()
_lock = threading.Lock()
_total = 0

_store = _failure_store.Store('agents.partner')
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

def record_failure(site: str, exc: BaseException, *,
                   label: str = "errored") -> None:
    """Append ``exc`` to the ledger under ``site``. Never raises.

    Also teaches department learning under the outcome's TRUE
    label (wave-9): the default ``errored`` is a failure; callers
    journaling a protective hold pass ``label="denied"`` (an
    access-path slice, not incompetence) and callers journaling a
    recovery pass ``label="success"`` — recovery recorded through
    this ledger must never teach the system that recovering is
    failing. Learning is fail-open and never raises into a turn.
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
        _trim_ledger()
        _total += 1
        _store.save(
            [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
              "message": f.message} for f in _ledger], _total)
    try:
        from nomorals.core.department_learning import record_outcome
        if label == "success":
            record_outcome("partner", str(site or "partner"), True,
                           detail=message[:200])
        elif label in ("denied", "stale", "permission", "pending"):
            record_outcome("partner", str(site or "partner"), False,
                           detail=message[:200], status=label)
        else:
            record_outcome("partner", str(site or "partner"), False,
                           detail=message[:200], status="errored")
    except Exception:  # noqa: BLE001 - learning never breaks a turn
        pass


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


def _plain_failure_message(site: str, exc_type: str,
                           message: str) -> str:
    """A raw exception string in plain words (the same shape as
    ``RuntimeMeta._plain_model_reason``: a companion that speaks
    like a system, not a traceback). The exception TYPE is never
    part of the message — the detail view shows it in its own
    field. Unknown messages pass through unchanged: plain words
    must never invent a cause."""
    text = (message or "").strip()
    low = text.lower()
    if "burst guard" in low or "baileys safety guard" in low:
        count = re.search(r"(\d+)\s+sends?\s+in\s+60s", text)
        tail = f" ({count.group(1)} sends in 60s)" if count else ""
        return ("sends held by the burst guard — pacing, not "
                f"blasting{tail}")
    if "timed out" in low or "timeout" in low:
        return "took too long — try again shortly"
    if "connection refused" in low or "errno 111" in low:
        return "connection refused — not running"
    if "rate limit" in low or "429" in low:
        return "rate limited — recovers on its own"
    return text


def group_failures(items: list[Failure]
                   ) -> list[tuple[Failure, int]]:
    """Newest-first DISTINCT failures: identical (site, type,
    message) entries collapse to their newest record plus a count.
    ``items`` is newest-first (see :func:`recent_failures`); the
    groups keep that order."""
    groups: dict[tuple[str, str, str], list] = {}
    order: list[tuple[str, str, str]] = []
    for f in items or ():
        key = (f.site, f.exc_type, f.message)
        if key in groups:
            groups[key][1] += 1
        else:
            groups[key] = [f, 1]
            order.append(key)
    return [(groups[k][0], groups[k][1]) for k in order]


#: Summary lines cap the plain-words message: the full text lives
#: behind the /status ⚠️ All errors button, never dumped raw into
#: the card.
_SUMMARY_MESSAGE_CHARS = 160


def format_failures(limit: int = 20) -> str:
    """One human-readable block for the ``/status`` reply.

    Identical failures collapse to ONE line with a ×N count and the
    newest timestamp — five identical burst-guard holds read as one
    line, not five (owner, 2026-12-06). The message speaks plain
    words, never a raw ``ExcType:`` prefix or raw guard jargon; the
    total stays visible, in the status surface's serif-bold digits
    (owner correction, 2026-12-06 — per-surface fonts)."""
    from ...social.chat.design import surface_digits as _digits
    from ...social.chat.design import surface_number as _number

    items = recent_failures(limit=1000)
    if not items:
        return "no partner failures recorded."
    # Group FIRST, then take the newest ``limit`` groups: slicing
    # the raw records first would under-count a duplicate run
    # straddling the window edge (five identical holds + one
    # newer distinct failure read as ×4, not ×5).
    groups = group_failures(items)[:limit]
    lines = [f"⚠️ partner failures ({_number('status', failure_count())} total, "
             f"showing {len(groups)} newest):"]
    for f, count in groups:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        plain = _plain_failure_message(f.site, f.exc_type, f.message)
        if len(plain) > _SUMMARY_MESSAGE_CHARS:
            plain = plain[:_SUMMARY_MESSAGE_CHARS - 1].rstrip() + "…"
        mark = f" ×{_number('status', count)}" if count > 1 else ""
        lines.append(f"• {ts} {f.site}{mark}: {_digits('status', plain)}")
    return "\n".join(lines)
