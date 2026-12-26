"""Museum failures ledger department: record/query/retain.

The ledger verbs: ``record_failure`` (never raises, not even on
a pathological exception), recent/query/groups/format reads,
fingerprint aggregation over parallel lanes for large ledgers,
and epoch-guarded retention pruning that preserves the
ever-count. Every recorded failure teaches department learning
under its true label (failure, ``errored``).
"""

from __future__ import annotations

import os
import time
from collections import Counter
from itertools import islice
from typing import Any, Sequence

from . import state as _s
from .lanes import parallel_map, resolve_workers
from .model import Failure
from .state import DEPARTMENT, _ensure_loaded, record_outcome
from .writer import _mark_dirty

__all__ = [
    "clear_failures", "export_failures", "failure_count",
    "format_failures", "groups", "prune", "query",
    "recent_failures", "record_failure",
]

def _check_limit(limit: Any, name: str = "limit") -> None:
    if limit is not None and (isinstance(limit, bool)
                              or not isinstance(limit, int)):
        raise TypeError(f"{name} must be an int or None")


def _check_number(value: Any, name: str) -> None:
    if value is not None and (isinstance(value, bool)
                              or not isinstance(value, (int, float))):
        raise TypeError(f"{name} must be a number or None")


def record_failure(site: str, exc: BaseException, *,
                   detail: str = "") -> Failure:
    """Append ``exc`` to the ledger under ``site``.  Never raises.

    Returns the recorded entry.  Persistence is handed to the
    writer lane (see :func:`flush` for the durability barrier) and
    the failure teaches department learning under its true label.
    """
    def _safe_text(value: Any, fallback: str) -> str:
        try:
            return str(value)
        except Exception:  # noqa: BLE001 - pathological __str__
            return fallback

    message = _safe_text(exc, f"<unprintable {type(exc).__name__}>")
    detail_text = _safe_text(detail, "<unprintable detail>") \
        if detail else ""
    if detail_text:
        message = (f"{message} [{detail_text}]" if message
                   else f"[{detail_text}]")
    # Owner message cap (0 = unlimited, the default): one
    # pathological exception must not flood memory or disk when
    # the owner has set a bound.
    try:
        cap_chars = max(0, int(os.environ.get(
            "NM_MUSEUM_FAILURES_MAX_MESSAGE", "0")))
    except ValueError:
        cap_chars = 0
    if cap_chars and len(message) > cap_chars:
        message = message[:cap_chars] + "...[truncated]"
    site_text = (_safe_text(site, "unknown").strip()
                 if site else "unknown") or "unknown"
    entry = Failure(ts=time.time(), site=site_text,
                    exc_type=type(exc).__name__, message=message)
    recorded = True
    try:
        with _s._lock:
            _ensure_loaded()
            _s._ledger.append(entry)
            cap = _s._max_failures()
            if cap > 0:
                while len(_s._ledger) > cap:
                    _s._ledger.popleft()
            _s._total += 1
        _mark_dirty()
    except Exception:  # noqa: BLE001 - a ledger must not crash callers
        recorded = False
    record_outcome("museum_failure", False,
                   detail=f"{entry.site}: {entry.exc_type}: "
                          f"{entry.message[:200]}"
                          + ("" if recorded
                             else " [ledger append failed]"),
                   status="errored")
    return entry


def recent_failures(limit: int | None = 20) -> list[Failure]:
    """Newest-first slice; O(limit), ``limit=None`` means all kept."""
    _check_limit(limit)
    with _s._lock:
        _ensure_loaded()
        if limit is None:
            return list(reversed(_s._ledger))
        return list(islice(reversed(_s._ledger), max(0, limit)))


def failure_count() -> int:
    """Total failures ever recorded (may exceed the kept ledger)."""
    with _s._lock:
        _ensure_loaded()
        return _s._total


def query(*, site: str | None = None,
          exc_type: str | None = None,
          since: float | None = None,
          until: float | None = None,
          contains: str | None = None,
          limit: int | None = 100, offset: int = 0,
          site_prefix: str | None = None,
          fingerprint: str | None = None) -> list[Failure]:
    """Filtered ledger read, newest first.  All filters optional.

    ``limit=0`` returns nothing (a stated bound is honoured);
    ``offset`` pages past the newest matches.
    """
    _check_limit(limit)
    _check_limit(offset, "offset")
    for _name, _val in (("site", site), ("exc_type", exc_type),
                        ("contains", contains),
                        ("site_prefix", site_prefix),
                        ("fingerprint", fingerprint)):
        if _val is not None and not isinstance(_val, str):
            raise TypeError(f"{_name} must be a string or None")
    _check_number(since, "since")
    _check_number(until, "until")
    if limit is not None and limit <= 0:
        return []
    if offset < 0:
        raise ValueError("offset must be >= 0")
    needle = contains.lower() if contains else None
    out: list[Failure] = []
    skipped = 0
    with _s._lock:
        _ensure_loaded()
        rows = list(_s._ledger)
    for failure in reversed(rows):
        if site is not None and failure.site != site:
            continue
        if site_prefix is not None and not failure.site.startswith(
                site_prefix):
            continue
        if fingerprint is not None \
                and failure.fingerprint != fingerprint:
            continue
        if exc_type is not None and failure.exc_type != exc_type:
            continue
        if since is not None and failure.ts < since:
            continue
        if until is not None and failure.ts > until:
            continue
        if needle and needle not in failure.message.lower() \
                and needle not in failure.site.lower():
            continue
        if skipped < offset:
            skipped += 1
            continue
        out.append(failure)
        if limit is not None and len(out) >= limit:
            break
    return out


def export_failures(limit: int | None = None) -> list[dict[str, Any]]:
    """JSON-ready export, newest first."""
    return [f.to_dict() for f in recent_failures(limit)]


def _aggregate(rows: Sequence[Failure]) -> dict[str, Any]:
    """Counters + fingerprint groups over one chunk of the ledger."""
    by_site: Counter[str] = Counter()
    by_type: Counter[str] = Counter()
    grouped: dict[str, dict[str, Any]] = {}
    for failure in rows:
        by_site[failure.site] += 1
        by_type[failure.exc_type] += 1
        fp = failure.fingerprint
        group = grouped.get(fp)
        if group is None:
            grouped[fp] = {
                "fingerprint": fp,
                "site": failure.site, "exc_type": failure.exc_type,
                "message": failure.message[:300], "count": 1,
                "first_seen": failure.ts, "last_seen": failure.ts}
        else:
            group["count"] += 1
            group["first_seen"] = min(group["first_seen"], failure.ts)
            group["last_seen"] = max(group["last_seen"], failure.ts)
    return {"by_site": by_site, "by_type": by_type, "groups": grouped}


def _aggregate_all(rows: list[Failure]) -> dict[str, Any]:
    """Aggregate the whole ledger, parallel lanes when it is large."""
    width = resolve_workers(items=len(rows)) if len(rows) >= 2_000 else 1
    if width == 1:
        return _aggregate(rows)
    chunk = (len(rows) + width - 1) // width
    parts = parallel_map(
        _aggregate,
        [rows[i:i + chunk] for i in range(0, len(rows), chunk)],
        workers=width)
    merged = _aggregate([])
    for part in parts:
        merged["by_site"].update(part["by_site"])
        merged["by_type"].update(part["by_type"])
        for key, group in part["groups"].items():
            current = merged["groups"].get(key)
            if current is None:
                merged["groups"][key] = dict(group)
            else:
                current["count"] += group["count"]
                current["first_seen"] = min(current["first_seen"],
                                            group["first_seen"])
                current["last_seen"] = max(current["last_seen"],
                                           group["last_seen"])
    return merged


def groups(limit: int | None = 20) -> list[dict[str, Any]]:
    """Fingerprint groups, most frequent first (then most recent).

    ``limit=None`` returns every group; each group carries its
    acknowledgement state.
    """
    _check_limit(limit)
    with _s._lock:
        _ensure_loaded()
        rows = list(_s._ledger)
    grouped = _aggregate_all(rows)["groups"]
    ordered = sorted(grouped.values(),
                     key=lambda g: (-g["count"], -g["last_seen"]))
    for group in ordered:
        group["acknowledged"] = \
            group["fingerprint"] in _s._acknowledged
    return ordered if limit is None else ordered[:max(0, limit)]


def prune(*, keep_last: int | None = None,
          older_than: float | None = None) -> dict[str, Any]:
    """Owner retention: drop kept entries, keep the ever-count.

    ``keep_last`` keeps the newest N; ``older_than`` (epoch seconds)
    drops entries before it.  Epoch-guarded and written through
    clear+save so neither a pending writer snapshot nor the store's
    cross-process merge resurrects what was pruned.
    """
    _check_limit(keep_last, "keep_last")
    _check_number(older_than, "older_than")
    if keep_last is not None and keep_last < 0:
        raise ValueError("keep_last must be >= 0 or None")
    started = time.perf_counter()
    with _s._lock:
        _ensure_loaded()
        before = len(_s._ledger)
        kept = list(_s._ledger)
        if older_than is not None:
            kept = [f for f in kept if f.ts >= older_than]
        if keep_last is not None:
            kept = kept[-keep_last:] if keep_last else []
        _s._ledger.clear()
        _s._ledger.extend(kept)
        _s._epoch += 1
        _s._generation += 1
        generation, epoch, total = _s._generation, _s._epoch, _s._total
        rows = [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
                 "message": f.message} for f in kept]
    try:
        with _s._save_lock:
            _s._store.clear()
            ok = bool(_s._store.save(rows, total))
    except Exception:  # noqa: BLE001 - named in the result
        ok = False
    with _s._writer_cond:
        if ok:
            _s._saved_generation = max(_s._saved_generation, generation)
        _s._writer_cond.notify_all()
    removed = before - len(kept)
    record_outcome("prune", ok,
                   detail=f"removed={removed} kept={len(kept)}",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if ok else "errored")
    return {"department": DEPARTMENT, "removed": removed,
            "kept": len(kept), "total": total, "persisted": ok,
            "epoch": epoch}


def clear_failures() -> None:
    """Empty the ledger and reset the counter.  Tests only."""
    with _s._lock:
        try:
            _s._bound_home = str(_s._failure_store.home_dir())
        except Exception:  # noqa: BLE001
            _s._bound_home = None
        _s._ledger.clear()
        _s._total = 0
        _s._loaded = True
        _s._epoch += 1
        _s._generation += 1
        generation = _s._generation
        _s._acknowledged.clear()
        _s._save_failure_streak = 0
        _s._save_backoff_until = 0.0
    with _s._save_lock:
        _s._store.clear()
    with _s._writer_cond:
        _s._saved_generation = max(_s._saved_generation, generation)
        _s._writer_cond.notify_all()


def format_failures(limit: int = 20) -> str:
    """One human-readable block for reading the ledger back.

    Messages are single-lined and truncated so one pathological
    exception cannot forge extra ledger lines or flood the reader.
    """
    _check_limit(limit)
    items = recent_failures(limit)
    if not items:
        return "no museum failures recorded."
    lines = [f"⚠️ museum failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for failure in items:
        ts = time.strftime("%Y-%m-%d %H:%M",
                           time.localtime(failure.ts))
        message = " ".join(failure.message.split())
        if len(message) > 200:
            message = message[:197] + "..."
        lines.append(f"• {ts} {failure.site}: "
                     f"{failure.exc_type}: {message}")
    return "\n".join(lines)
