"""Tier0 durable journal department: persistence + recovery.

Append-only JSON-lines event journal under ``$NM_HOME`` with a
schema version and per-event checksum, atomic compaction with
backup, integrity verification, audit history, and restart
recovery (orphan detection). Fail-open: journaling never breaks
a rollback; corrupt lines are counted and reported, never fatal.
Owner sovereignty: path override, disable switch, and history cap
are all owner knobs (0 = unlimited).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from . import state as _s
from .state import DEPARTMENT, record_outcome

__all__ = [
    "JOURNAL_SCHEMA", "compact_journal", "history", "journal_stats",
    "recover", "verify_journal",
]

JOURNAL_SCHEMA = 1


def _check_path(path: Any) -> None:
    if path is not None and not isinstance(
            path, (str, os.PathLike)):
        raise TypeError("path must be a path string or None")
    if isinstance(path, str) and not path.strip():
        raise ValueError("path must not be blank")

def _journal_path() -> Path | None:
    """Journal file, or None when the owner disabled journaling."""
    override = _s._journal_override.get()
    if override is not None:
        return Path(override) if override else None
    explicit = os.environ.get("NM_TIER0_JOURNAL_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    if os.environ.get("NM_TIER0_JOURNAL", "").strip() in ("0", "off"):
        return None
    home = os.environ.get("NM_HOME", "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "tier0_rollback" / "journal.jsonl"


def _history_max() -> int:
    """Owner cap on in-memory history; 0 = unlimited (default)."""
    try:
        return max(0, int(os.environ.get("NM_TIER0_HISTORY_MAX", "0")))
    except ValueError:
        return 0


def _emit(event: str, name: str, *, generation: int = 0,
          detail: str = "", journal: bool = True) -> None:
    """Append one audit event to history + journal.  Fail-open."""
    row: dict[str, Any] = {
        "schema": JOURNAL_SCHEMA, "ts": time.time(), "event": event,
        "name": name, "generation": generation,
        "detail": str(detail)[:500]}
    row["checksum"] = _checksum(row)
    with _s._lock:
        _s._history.append(row)
        cap = _history_max()
        if cap and len(_s._history) > cap:
            del _s._history[:len(_s._history) - cap]
    if not journal:
        return
    path = _journal_path()
    if path is None:
        return
    try:
        line = (json.dumps(row) + "\n").encode("utf-8")
        with _s._journal_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                         0o644)
            try:
                os.write(fd, line)  # one append write: no torn lines
            finally:
                os.close(fd)
            _s._journal_writes += 1
    except Exception:  # noqa: BLE001 - journal never breaks rollback
        with _s._journal_lock:
            _s._journal_failures += 1


def _checksum(row: dict[str, Any]) -> str:
    """SHA-256 over the canonical event (checksum field excluded)."""
    payload = {k: v for k, v in row.items() if k != "checksum"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def history(name: str | None = None, *,
            limit: int | None = 100) -> list[dict[str, Any]]:
    """Audit events, newest first, optionally for one promotion.

    ``limit=None`` means every kept event (owner unlimited).
    """
    if name is not None and not isinstance(name, str):
        raise TypeError("name must be a string or None")
    if limit is not None and (isinstance(limit, bool)
                              or not isinstance(limit, int)):
        raise TypeError("limit must be an int or None")
    with _s._lock:
        rows = [dict(r) for r in _s._history
                if name is None or r["name"] == name]
    rows = rows[::-1]
    return rows if limit is None else rows[:max(0, limit)]


def recover(path: str | None = None) -> dict[str, Any]:
    """Restart recovery: last-known journal state + orphans.

    An orphan is a promotion the journal last saw ``active`` (or
    ``rollback_failed``) that this process has not re-registered —
    its rollback function died with the old process, so the owner
    must re-register or consciously abandon it.  Corrupt journal
    lines are skipped and counted, never fatal.
    """
    _check_path(path)
    journal = Path(path).expanduser() if path else _journal_path()
    last: dict[str, dict[str, Any]] = {}
    events = corrupt = 0
    if journal is not None and journal.is_file():
        try:
            lines = journal.read_text(
                encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) \
                        or not isinstance(row.get("name"), str) \
                        or not isinstance(row.get("event"), str):
                    raise ValueError("not an event")
            except (ValueError, TypeError):
                corrupt += 1
                continue
            events += 1
            if row.get("event") == "cleared":
                last.clear()
                continue
            if row.get("event") in ("pruned", "forgotten"):
                last.pop(str(row["name"]), None)
                continue
            state = {"recorded": "active",
                     "rolled_back": "rolled_back",
                     "rollback_failed": "rollback_failed"}.get(
                         str(row.get("event")))
            if state:
                last[str(row["name"])] = {
                    "name": str(row["name"]), "status": state,
                    "generation": row.get("generation", 0),
                    "ts": row.get("ts"), "detail": row.get("detail", "")}
    with _s._lock:
        registered = set(_s._registry)
    orphans = [r for n, r in sorted(last.items())
               if r["status"] != "rolled_back" and n not in registered]
    return {"department": DEPARTMENT,
            "journal": str(journal) if journal else None,
            "events": events, "corrupt_lines": corrupt,
            "last_known": [last[n] for n in sorted(last)],
            "orphans": orphans, "orphan_count": len(orphans)}


def _read_events(journal: Path | None,
                 ) -> tuple[list[dict[str, Any]], int]:
    """Parsed journal events + corrupt-line count (never raises)."""
    rows: list[dict[str, Any]] = []
    corrupt = 0
    if journal is None or not journal.is_file():
        return rows, corrupt
    try:
        lines = journal.read_text(
            encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows, 1
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) \
                    or not isinstance(row.get("name"), str) \
                    or not isinstance(row.get("event"), str):
                raise ValueError("not an event")
        except (ValueError, TypeError):
            corrupt += 1
            continue
        rows.append(row)
    return rows, corrupt


def verify_journal(path: str | None = None) -> dict[str, Any]:
    """Journal integrity audit: schema, checksums, corrupt lines.

    Legacy events without a checksum are counted as ``unsigned``
    (honest absence, not failure); a checksum mismatch or a schema
    newer than this department understands fails verification.
    """
    _check_path(path)
    journal = Path(path).expanduser() if path else _journal_path()
    rows, corrupt = _read_events(journal)
    mismatched = unsigned = future_schema = 0
    by_event: dict[str, int] = {}
    for row in rows:
        by_event[str(row.get("event"))] = \
            by_event.get(str(row.get("event")), 0) + 1
        raw_schema = row.get("schema")
        schema = raw_schema if isinstance(raw_schema, int) \
            and not isinstance(raw_schema, bool) else 0
        if schema > JOURNAL_SCHEMA:
            future_schema += 1
        checksum = row.get("checksum")
        if not checksum:
            unsigned += 1
        elif checksum != _checksum(row):
            mismatched += 1
    ok = corrupt == 0 and mismatched == 0 and future_schema == 0
    return {"department": DEPARTMENT, "ok": ok,
            "journal": str(journal) if journal else None,
            "exists": bool(journal and journal.is_file()),
            "events": len(rows), "by_event": by_event,
            "corrupt_lines": corrupt,
            "checksum_mismatches": mismatched,
            "unsigned_legacy_events": unsigned,
            "future_schema_events": future_schema,
            "schema": JOURNAL_SCHEMA}


def journal_stats() -> dict[str, Any]:
    """Journal store status for health/metrics (stat only)."""
    path = _journal_path()
    size = None
    if path is not None:
        try:
            size = path.stat().st_size
        except OSError:
            size = None
    return {"path": str(path) if path else None,
            "enabled": path is not None,
            "exists": bool(path and path.is_file()),
            "bytes": size, "schema": JOURNAL_SCHEMA,
            "writes": _s._journal_writes,
            "failures": _s._journal_failures,
            "history_events": len(_s._history),
            "history_max": _history_max()}


def compact_journal(path: str | None = None, *,
                    backup: bool = True) -> dict[str, Any]:
    """Compact the journal to last-known state, atomically.

    The full journal is preserved in a timestamped backup first
    (housekeeping, never amnesia); the compacted journal carries
    one schema-versioned, checksummed event per promotion's
    last-known state, so ``recover()`` answers identically.
    A damaged journal (corrupt lines, checksum mismatches,
    future schema) is refused by name — compaction never
    launders damage away, even with a backup.
    """
    _check_path(path)
    if not isinstance(backup, bool):
        raise TypeError("backup must be a boolean")
    journal = Path(path).expanduser() if path else _journal_path()
    if journal is None or not journal.is_file():
        result = {"department": DEPARTMENT, "ok": False,
                  "reason": "no journal file to compact",
                  "journal": str(journal) if journal else None}
        record_outcome("compact_journal", False,
                       detail=result["reason"], status="denied")
        return result
    verdict = verify_journal(str(journal))
    if not verdict["ok"]:
        result = {"department": DEPARTMENT, "ok": False,
                  "reason": "journal is damaged; refusing to "
                            "compact over corrupt, mismatched "
                            "or future-schema events",
                  "journal": str(journal),
                  "corrupt_lines": verdict["corrupt_lines"],
                  "checksum_mismatches":
                      verdict["checksum_mismatches"],
                  "future_schema_events":
                      verdict["future_schema_events"]}
        record_outcome("compact_journal", False,
                       detail=result["reason"], status="denied")
        return result
    started = time.perf_counter()
    try:
        with _s._journal_lock:
            before = recover(str(journal))
            backup_path = None
            if backup:
                stamp = time.strftime("%Y%m%dT%H%M%S")
                backup_path = journal.with_name(
                    f"{journal.name}.backup-{stamp}-"
                    f"{os.getpid()}.jsonl")
                backup_path.write_bytes(journal.read_bytes())
            event_for = {"active": "recorded",
                         "rolled_back": "rolled_back",
                         "rollback_failed": "rollback_failed"}
            lines = []
            for row in before["last_known"]:
                event: dict[str, Any] = {
                    "schema": JOURNAL_SCHEMA,
                    "ts": row.get("ts") or time.time(),
                    "event": event_for.get(
                        str(row.get("status")), "recorded"),
                    "name": row["name"],
                    "generation": row.get("generation", 0),
                    "detail": str(row.get("detail") or "")[:500],
                    "compacted_from_events": before["events"],
                }
                event["checksum"] = _checksum(event)
                lines.append(json.dumps(event, sort_keys=True))
            tmp = journal.with_name(
                f".{journal.name}.compact-{os.getpid()}.tmp")
            tmp.write_text("\n".join(lines) + ("\n" if lines else ""),
                           encoding="utf-8")
            with open(tmp, "r+b") as handle:
                os.fsync(handle.fileno())
            os.replace(tmp, journal)
    except OSError as exc:
        record_outcome("compact_journal", False,
                       detail=f"errored: {exc}", status="errored")
        raise
    result = {"department": DEPARTMENT, "ok": True,
              "journal": str(journal),
              "events_before": before["events"],
              "events_after": len(lines),
              "corrupt_lines_dropped": before["corrupt_lines"],
              "backup": str(backup_path) if backup_path else None}
    record_outcome(
        "compact_journal", True,
        detail=f"events {result['events_before']}->"
               f"{result['events_after']}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return result
