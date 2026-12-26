"""Museum failures analytics department: trends, alerts, reports.

The ledger records; analytics answers what it means: failure
trend buckets over time, alert thresholds (rate spikes the owner
should see), per-site and per-fingerprint reports with
acknowledgement state, and dry-run retention planning (what a
prune would remove, before removing it). Read-only over a ledger
snapshot — analytics never mutates the store it measures.
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

from . import state as _s
from .ledger import _aggregate_all
from .state import DEPARTMENT, _ensure_loaded

__all__ = [
    "alert_status", "fingerprint_report", "retention_plan",
    "site_report", "trend",
]


def _check_number(value: Any, name: str) -> None:
    if value is not None and (isinstance(value, bool)
                              or not isinstance(value, (int, float))):
        raise TypeError(f"{name} must be a number")


def _check_int(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")


def _rows() -> list[Any]:
    """Ledger snapshot under the store lock."""
    with _s._lock:
        _ensure_loaded()
        return list(_s._ledger)


def trend(*, bucket_s: float = 3600.0, buckets: int = 24,
          now: float | None = None) -> dict[str, Any]:
    """Failure counts in time buckets, oldest first.

    The window ends at ``now`` (default: the newest failure, or
    the current time when the ledger is empty) and spans
    ``buckets * bucket_s`` seconds; failures outside the window
    are counted separately, never silently folded in.
    """
    _check_number(bucket_s, "bucket_s")
    _check_int(buckets, "buckets")
    _check_number(now, "now")
    if bucket_s <= 0:
        raise ValueError("bucket_s must be > 0")
    if buckets <= 0:
        raise ValueError("buckets must be > 0")
    rows = _rows()
    end = float(now) if now is not None else (
        max((f.ts for f in rows), default=time.time()))
    start = end - bucket_s * buckets
    counts = [0] * buckets
    outside = 0
    for failure in rows:
        if failure.ts < start or failure.ts > end:
            outside += 1
            continue
        index = min(buckets - 1,
                    int((failure.ts - start) / bucket_s))
        counts[index] += 1
    return {"department": DEPARTMENT, "bucket_s": bucket_s,
            "start": start, "end": end,
            "buckets": [{"start": start + i * bucket_s,
                         "count": counts[i]}
                        for i in range(buckets)],
            "in_window": sum(counts), "outside_window": outside,
            "total_kept": len(rows)}


def alert_status(*, window_s: float = 3600.0,
                 threshold: int = 50,
                 now: float | None = None) -> dict[str, Any]:
    """Rate alert: failures inside the window vs the threshold.

    ``firing`` is a stated fact with the numbers behind it (count,
    window, threshold, top sites) — the owner sets the threshold,
    the department never silently suppresses a spike.
    """
    _check_number(window_s, "window_s")
    _check_int(threshold, "threshold")
    _check_number(now, "now")
    if window_s <= 0:
        raise ValueError("window_s must be > 0")
    if threshold < 0:
        raise ValueError("threshold must be >= 0")
    rows = _rows()
    end = float(now) if now is not None else time.time()
    recent = [f for f in rows if end - window_s <= f.ts <= end]
    by_site = Counter(f.site for f in recent)
    return {"department": DEPARTMENT,
            "firing": len(recent) > threshold,
            "count": len(recent), "window_s": window_s,
            "threshold": threshold,
            "rate_per_hour": round(len(recent) * 3600.0 / window_s, 3),
            "top_sites": [{"site": site, "count": count}
                          for site, count in by_site.most_common(5)]}


def site_report(site: str) -> dict[str, Any]:
    """Everything known about one failure site."""
    if not isinstance(site, str):
        raise TypeError("site must be a string")
    rows = [f for f in _rows() if f.site == site]
    aggregated = _aggregate_all(rows)
    groups = sorted(aggregated["groups"].values(),
                    key=lambda g: (-g["count"], -g["last_seen"]))
    for group in groups:
        group["acknowledged"] = (
            group["fingerprint"] in _s._acknowledged)
    return {"department": DEPARTMENT, "site": site,
            "count": len(rows),
            "by_exc_type": dict(aggregated["by_type"]),
            "first_seen": min((f.ts for f in rows), default=None),
            "last_seen": max((f.ts for f in rows), default=None),
            "groups": groups}


def fingerprint_report(fingerprint: str) -> dict[str, Any]:
    """Everything known about one failure fingerprint."""
    if not isinstance(fingerprint, str):
        raise TypeError("fingerprint must be a string")
    rows = [f for f in _rows() if f.fingerprint == fingerprint]
    return {"department": DEPARTMENT,
            "fingerprint": fingerprint,
            "count": len(rows),
            "site": rows[0].site if rows else None,
            "exc_type": rows[0].exc_type if rows else None,
            "message": rows[0].message[:300] if rows else None,
            "first_seen": min((f.ts for f in rows), default=None),
            "last_seen": max((f.ts for f in rows), default=None),
            "acknowledged": fingerprint in _s._acknowledged,
            "acknowledged_at": _s._acknowledged.get(fingerprint)}


def retention_plan(*, keep_last: int | None = None,
                   older_than: float | None = None,
                   ) -> dict[str, Any]:
    """Dry-run prune: what retention would remove, removing nothing.

    Mirrors :func:`prune` semantics exactly (older-than first,
    then keep-last) so the plan the owner approves is the prune
    that runs.
    """
    if keep_last is not None:
        _check_int(keep_last, "keep_last")
    _check_number(older_than, "older_than")
    if keep_last is not None and keep_last < 0:
        raise ValueError("keep_last must be >= 0 or None")
    rows = _rows()
    kept = list(rows)
    if older_than is not None:
        kept = [f for f in kept if f.ts >= older_than]
    if keep_last is not None:
        kept = kept[-keep_last:] if keep_last else []
    return {"department": DEPARTMENT, "kept": len(kept),
            "would_remove": len(rows) - len(kept),
            "total_kept_now": len(rows),
            "keep_last": keep_last, "older_than": older_than,
            "oldest_kept_ts": kept[0].ts if kept else None}
