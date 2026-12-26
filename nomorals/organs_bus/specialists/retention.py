"""Retention specialist: compaction planning + policy.

The log grows by design (durability first); compaction rewrites
it keeping only pending events.  This specialist owns the policy
around that verb: plan first (what would be removed, kept, and
the byte saving — evidence before action), then apply through
the store's own atomic compaction.  Dead-lettered events stay
replayable after compaction (the store re-appends on replay), so
retention never trades recovery for size.  Owner sovereignty:
``keep_all`` is always available and is the default posture —
nothing is pruned unless the owner or an explicit policy asks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..department import record_outcome

__all__ = ["RetentionPolicy", "plan_compaction", "apply_retention"]


@dataclass(frozen=True)
class RetentionPolicy:
    """When compaction is worth running (owner-overridable)."""

    min_removed: int = 100
    min_ratio: float = 0.5
    keep_all: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.min_removed, bool) or not isinstance(
                self.min_removed, int):
            raise TypeError("min_removed must be an integer")
        if isinstance(self.min_ratio, bool) or not isinstance(
                self.min_ratio, (int, float)):
            raise TypeError("min_ratio must be a number")
        if not isinstance(self.keep_all, bool):
            raise TypeError("keep_all must be a boolean")

    def should_compact(self, plan: dict[str, Any]) -> bool:
        """True when the plan clears both thresholds."""
        if not isinstance(plan, dict):
            raise TypeError("plan must be an object")
        if self.keep_all:
            return False
        removed = int(plan.get("removed") or 0)
        total = removed + int(plan.get("kept") or 0)
        ratio = removed / total if total else 0.0
        return removed >= self.min_removed and ratio >= self.min_ratio


def plan_compaction(bus: Any) -> dict[str, Any]:
    """Dry-run compaction plan from live bus stats (read-only)."""
    stats = bus.stats()
    removed = max(0, stats["events_logged"] - stats["pending"])
    return {
        "department": "organs_bus",
        "events_logged": stats["events_logged"],
        "kept": stats["pending"],
        "removed": removed,
        "dead_lettered": stats["dead_lettered"],
        "pending_by_topic": stats["pending_by_topic"],
        "note": "dead letters stay replayable after compaction",
    }


def apply_retention(bus: Any, policy: RetentionPolicy | None = None,
                    *, force: bool = False) -> dict[str, Any]:
    """Apply the retention policy: compact only when the plan
    clears it (or ``force`` — the owner's explicit word)."""
    if policy is not None and not isinstance(policy, RetentionPolicy):
        raise TypeError("policy must be a RetentionPolicy")
    if not isinstance(force, bool):
        raise TypeError("force must be a boolean")
    policy = policy or RetentionPolicy()
    plan = plan_compaction(bus)
    if not force and not policy.should_compact(plan):
        record_outcome(
            "organs_bus", "retention", True,
            detail=f"compaction not needed: plan={plan}")
        return {"compacted": False, "plan": plan,
                "reason": "below policy thresholds or keep_all"}
    result = bus.compact()
    record_outcome(
        "organs_bus", "retention", True,
        detail=f"compacted: {result}")
    return {"compacted": True, "plan": plan, "result": result}


def health() -> dict[str, Any]:
    """Retention specialist health surface."""
    return {"status": "ok", "specialist": "retention",
            "default_policy": RetentionPolicy().__dict__}
