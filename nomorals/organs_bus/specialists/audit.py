"""Audit specialist: event-log integrity verification.

The durable store promises exactly-once drain, per-topic ordering
and dead-letter recovery.  This specialist checks those promises
against the files as they stand: duplicate event ids, global and
per-topic sequence monotonicity, consumed ids that exist, dead
letters that parse, pending depth by topic.  Audit is read-only —
it reports issues with evidence and records the outcome into
department learning (success AND failure true labels); repair
stays with the store's recovery paths (quarantine, replay,
compaction), never a silent rewrite here.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..department import record_outcome

__all__ = ["audit_bus", "audit_files"]


def audit_files(path: str | Path) -> dict[str, Any]:
    """Audit one bus log + sidecars by path (read-only)."""
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise ValueError("path must be a non-blank path string")
    log_path = Path(path)
    state_path = log_path.with_suffix(log_path.suffix + ".state.json")
    dead_path = log_path.with_suffix(log_path.suffix + ".dead.jsonl")
    issues: list[str] = []
    events: list[dict[str, Any]] = []
    torn = 0
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            torn += 1
            continue
        if isinstance(row, dict) and row.get("id") is not None:
            events.append(row)
    if torn:
        issues.append(f"{torn} torn/unparseable log line(s)")
    ids = [e["id"] for e in events]
    duplicates = [eid for eid, n in Counter(ids).items() if n > 1]
    if duplicates:
        issues.append(f"duplicate event ids: {duplicates[:5]}")
    seqs = [int(e["_seq"]) for e in events
            if isinstance(e.get("_seq"), int)]
    if seqs != sorted(seqs):
        issues.append("global sequence is not monotonic in log order")
    topic_seqs: dict[str, list[int]] = {}
    for event in events:
        if isinstance(event.get("_topic_seq"), int):
            key = f"{event.get('dst')}:{event.get('kind')}"
            topic_seqs.setdefault(key, []).append(event["_topic_seq"])
    for key, values in topic_seqs.items():
        if values != sorted(values):
            issues.append(f"per-topic sequence not monotonic: {key}")
    consumed: set[Any] = set()
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(state, dict):
            consumed = set(state.get("consumed") or [])
    except (OSError, ValueError):
        if state_path.exists():
            issues.append("state sidecar is corrupt (quarantine on "
                          "next load; recovery is toward redelivery)")
    orphan_consumed = consumed - set(ids)
    dead = 0
    try:
        for line in dead_path.read_text(
                encoding="utf-8").splitlines():
            if line.strip():
                json.loads(line)
                dead += 1
    except (OSError, ValueError):
        if dead_path.exists():
            issues.append("dead-letter log has unparseable lines")
    pending = [e for e in events if e["id"] not in consumed]
    by_topic: dict[str, int] = {}
    for event in pending:
        key = str(event.get("dst"))
        by_topic[key] = by_topic.get(key, 0) + 1
    report = {
        "department": "organs_bus", "path": str(log_path),
        "ok": not issues, "issues": issues,
        "events": len(events), "pending": len(pending),
        "pending_by_topic": by_topic, "consumed": len(consumed),
        "orphan_consumed": len(orphan_consumed),
        "dead_lettered": dead, "torn_lines": torn,
        "duplicate_ids": len(duplicates),
    }
    record_outcome(
        "organs_bus", "audit", not issues,
        detail=("audit clean" if not issues
                else f"errored: {'; '.join(issues)}"),
        status=None if not issues else "errored")
    return report


def audit_bus(bus: Any) -> dict[str, Any]:
    """Audit a live :class:`PersistedBus` instance by its path."""
    return audit_files(bus.path)


def health() -> dict[str, Any]:
    """Audit specialist health surface."""
    return {"status": "ok", "specialist": "audit",
            "checks": ["duplicate-ids", "sequence-monotonicity",
                       "consumed-existence", "dead-letter-parse",
                       "pending-by-topic"]}
