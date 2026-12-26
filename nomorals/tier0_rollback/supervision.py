"""Tier0 supervision department: retry, watchdog, prune, export.

Recovery supervision around the rollback engine: retry with
exponential backoff for transient failures (owner-tunable,
unlimited when the owner says so), a stuck-rollback watchdog,
registry pruning of finished generations, and a durable export
snapshot of the whole department state. Every action records its
true outcome; supervision never hides a failure behind a retry —
the final verdict is the one that teaches.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from . import journal
from . import state as _s
from .engine import rollback
from .journal import _emit, history, recover
from .planning import promotion_audit
from .registry import _forget, promotions
from .state import DEPARTMENT, record_outcome

__all__ = [
    "export_registry", "prune_registry", "rollback_with_retry",
    "stuck_rollbacks",
]


def rollback_with_retry(name: str, *, attempts: int = 3,
                        backoff_s: float = 0.05,
                        max_backoff_s: float = 5.0,
                        sleep: Callable[[float], None] = time.sleep,
                        ) -> dict[str, Any]:
    """Roll back, retrying failures with exponential backoff.

    ``attempts=0`` (or negative) is the owner's unlimited override:
    keep retrying until success. The last failure re-raises after
    the final attempt and records as ``errored`` — retrying never
    launders a failure into a success.
    """
    if not isinstance(name, str) or not name.strip():
        raise TypeError("name must be a non-empty string")
    if isinstance(attempts, bool) or not isinstance(attempts, int):
        raise TypeError("attempts must be an int (0 = unlimited)")
    for _label, _value in (("backoff_s", backoff_s),
                           ("max_backoff_s", max_backoff_s)):
        if isinstance(_value, bool) or not isinstance(
                _value, (int, float)):
            raise TypeError(f"{_label} must be a number")
    if backoff_s < 0 or max_backoff_s < 0:
        raise ValueError("backoff values must be >= 0")
    started = time.perf_counter()
    attempt = 0
    while True:
        attempt += 1
        try:
            record = rollback(name)
        except Exception as exc:
            if attempts > 0 and attempt >= attempts:
                record_outcome(
                    "rollback_with_retry", False,
                    detail=f"name={name} attempts={attempt} "
                           f"{type(exc).__name__}: {exc}",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    status="errored")
                raise
            delay = min(max_backoff_s,
                        backoff_s * (2 ** (attempt - 1)))
            if delay:
                sleep(delay)
            continue
        record_outcome(
            "rollback_with_retry", True,
            detail=f"name={name} attempts={attempt}",
            latency_ms=(time.perf_counter() - started) * 1000)
        return record


def stuck_rollbacks(*, older_than_s: float = 300.0,
                    ) -> list[dict[str, Any]]:
    """Rollbacks in flight longer than ``older_than_s`` (watchdog).

    A hung rollback function cannot be killed safely, but it must
    never be invisible: health degrades and the audit names it.
    """
    return promotion_audit(stuck_after_s=older_than_s)["stuck"]


def prune_registry(*, statuses: Sequence[str] = ("rolled_back",),
                   keep_last: int = 0) -> dict[str, Any]:
    """Drop finished registry records (owner housekeeping).

    Only records in ``statuses`` are eligible; the newest
    ``keep_last`` of them survive. Active and failed promotions
    are never pruned unless the owner names their status
    explicitly. Journal events record each prune so recovery
    agrees with the live registry.
    """
    if isinstance(statuses, (str, bytes)):
        raise TypeError("statuses must be a sequence of status "
                        "names, not one string")
    if any(not isinstance(s, str) or not s.strip()
           for s in statuses):
        raise TypeError("statuses must be non-empty strings")
    if isinstance(keep_last, bool) or not isinstance(
            keep_last, int):
        raise TypeError("keep_last must be an int")
    if keep_last < 0:
        raise ValueError("keep_last must be >= 0")
    wanted = set(statuses)
    rows = promotions()
    eligible = [row for row in rows if row.get("status") in wanted]
    doomed = eligible[:-keep_last] if keep_last else eligible
    if keep_last and len(eligible) <= keep_last:
        doomed = []
    removed = []
    for row in doomed:
        _forget(row["name"])
        _emit("pruned", row["name"],
              generation=int(row.get("generation") or 0),
              journal=not _s._journal_suppressed.get())
        removed.append(row["name"])
    record_outcome("prune_registry", True,
                   detail=f"removed={len(removed)} "
                          f"statuses={sorted(wanted)}")
    return {"department": DEPARTMENT, "removed": removed,
            "kept": len(promotions())}


def export_registry(path: str | None = None, *,
                    history_limit: int = 500) -> dict[str, Any]:
    """Durable snapshot of the department: registry + journal.

    With ``path``, the snapshot is written atomically (tmp +
    replace + fsync) as schema-versioned JSON the owner can
    archive or diff; without, it is returned as data. Rollback
    functions are code and cannot ride the snapshot — the export
    says so, and ``recover()`` orphan state rides along.
    """
    if path is not None and not isinstance(
            path, (str, os.PathLike)):
        raise TypeError("path must be a path string or None")
    if isinstance(path, str) and not path.strip():
        raise ValueError("path must not be blank")
    if isinstance(history_limit, bool) or not isinstance(
            history_limit, int):
        raise TypeError("history_limit must be an int")
    snapshot: dict[str, Any] = {
        "schema": 1,
        "department": DEPARTMENT,
        "exported_at": time.time(),
        "promotions": promotions(),
        "history": history(limit=history_limit),
        "journal_recovery": recover(),
        "audit": promotion_audit(),
        "note": "rollback functions are code and are not in this "
                "snapshot; re-register to restore rollback ability",
    }
    if path:
        target = Path(path).expanduser()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(
                f".{target.name}.tmp-{os.getpid()}")
            tmp.write_text(json.dumps(snapshot, indent=2,
                                      sort_keys=True, default=str),
                           encoding="utf-8")
            with open(tmp, "r+b") as handle:
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        except OSError as exc:
            record_outcome("export_registry", False,
                           detail=f"errored: {exc}", status="errored")
            raise
        snapshot["path"] = str(target)
    record_outcome("export_registry", True,
                   detail=f"promotions={len(snapshot['promotions'])}")
    return snapshot
