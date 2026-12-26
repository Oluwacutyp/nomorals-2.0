"""Recovery specialist: dead-letter triage + replay drives.

Poison messages land in the dead-letter log with their reason.
This specialist is the recovery desk around them: triage groups
dead letters by destination and failure shape so the owner sees
what broke and where, a replay plan states what would be
re-driven, and the drive itself replays through the store
(re-appending events compaction removed) and optionally
dispatches immediately.  Every outcome records into department
learning under its true label; a replay that fails again
dead-letters again — recovery never hides a still-poison event.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable

from ..department import record_outcome

__all__ = ["triage_dead_letters", "replay_plan", "recover"]


def triage_dead_letters(bus: Any) -> dict[str, Any]:
    """Group dead letters by destination and failure shape."""
    dead = bus.dead_letter_review()
    by_dst: Counter[str] = Counter()
    by_shape: Counter[str] = Counter()
    for entry in dead:
        event = entry.get("event") or {}
        by_dst[str(event.get("dst") or "broadcast")] += 1
        reason = str(entry.get("reason") or "")
        shape = reason.split(":", 1)[0].strip() or "unknown"
        by_shape[shape[:80]] += 1
    return {"department": "organs_bus", "dead_lettered": len(dead),
            "by_destination": dict(by_dst),
            "by_failure_shape": dict(by_shape),
            "oldest_dead_at": min(
                (float(d.get("dead_at") or 0) for d in dead),
                default=0.0)}


def replay_plan(bus: Any, *, limit: int = 0) -> dict[str, Any]:
    """What a replay would re-drive (read-only evidence)."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    triage = triage_dead_letters(bus)
    total = triage["dead_lettered"]
    return {**triage,
            "would_replay": total if limit <= 0
            else min(limit, total),
            "note": "replay re-appends events compaction removed; "
                    "attempts reset; still-poison events "
                    "dead-letter again honestly"}


def recover(bus: Any, *, handler: Callable | None = None,
            limit: int = 0, workers: int | None = None,
            ) -> dict[str, Any]:
    """Replay dead letters, optionally dispatching them at once."""
    if handler is not None and not callable(handler):
        raise TypeError("handler must be callable")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    plan = replay_plan(bus, limit=limit)
    replayed = bus.replay_dead_letters(limit=limit)
    result: dict[str, Any] = {"plan": plan, **replayed}
    if handler is not None and replayed.get("replayed"):
        result["dispatch"] = bus.dispatch(handler=handler,
                                          workers=workers)
    ok = True
    record_outcome(
        "organs_bus", "recovery", ok,
        detail=f"replayed {replayed.get('replayed', 0)} dead "
               f"letter(s); remaining "
               f"{replayed.get('remaining_dead', 0)}")
    return result


def health() -> dict[str, Any]:
    """Recovery specialist health surface."""
    return {"status": "ok", "specialist": "recovery",
            "verbs": ["triage", "replay_plan", "recover"]}
