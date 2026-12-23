"""Token budgets for context assembly.

A :class:`ContextBudget` splits a total token budget across the named
sections and :meth:`ContextBudget.fit` trims a section list down to the
budget: lowest-priority non-load-bearing sections are dropped first, and
load-bearing sections are never dropped, ever.

Named profiles (:meth:`ContextBudget.profile`) encode task-specific
allocations — a coding turn, a chat turn, and a research turn do not want
the same context mix.
"""

from __future__ import annotations

import math
import os
from typing import Any

from .sections import Section, priority_for

__all__ = ["ContextBudget", "DEFAULT_ALLOCATIONS", "BUDGET_PROFILES",
           "SECTION_NAMES"]


#: Every canonical section name, in assembly order.  Allocations and
#: profiles cover all of them — a section with no allocation used to fall
#: back to an unaccounted 5% floor, so shares summed past the budget.
SECTION_NAMES = (
    "system", "mission", "skills", "memory", "artifacts", "tools",
    "goals", "project", "user_profile", "history",
)


def _profile(**shares: float) -> dict[str, float]:
    """A complete allocation profile: every section, shares summing to 1."""
    missing = [n for n in SECTION_NAMES if n not in shares]
    if missing:
        raise ValueError(f"profile missing sections: {missing}")
    total = sum(shares.values())
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"profile shares sum to {total}, not 1.0")
    return {name: shares[name] for name in SECTION_NAMES}


#: Default per-section shares of the total budget (sum: 1.0).  History is
#: the swing section: it is large but the first thing the budget sacrifices.
DEFAULT_ALLOCATIONS: dict[str, float] = _profile(
    system=0.08, mission=0.20, skills=0.07, memory=0.07, artifacts=0.15,
    tools=0.13, goals=0.05, project=0.05, user_profile=0.05, history=0.15,
)


#: Task-specific allocation profiles.  Each maps every section name to a
#: share of the total budget, summing to 1.0.  ``default`` matches
#: :data:`DEFAULT_ALLOCATIONS`.
BUDGET_PROFILES: dict[str, dict[str, float]] = {
    "default": dict(DEFAULT_ALLOCATIONS),
    "chat": _profile(
        system=0.06, mission=0.10, skills=0.05, memory=0.10, artifacts=0.08,
        tools=0.10, goals=0.05, project=0.04, user_profile=0.10, history=0.32),
    "coding": _profile(
        system=0.05, mission=0.18, skills=0.08, memory=0.05, artifacts=0.20,
        tools=0.18, goals=0.03, project=0.07, user_profile=0.02, history=0.14),
    "research": _profile(
        system=0.05, mission=0.13, skills=0.06, memory=0.11, artifacts=0.23,
        tools=0.10, goals=0.03, project=0.07, user_profile=0.02, history=0.20),
    "minimal": _profile(
        system=0.18, mission=0.27, skills=0.05, memory=0.05, artifacts=0.09,
        tools=0.18, goals=0.03, project=0.04, user_profile=0.04, history=0.07),
}


def _sparkbar(ratio: float, width: int = 18) -> str:
    filled = max(0, min(width, int(round(ratio * width))))
    return "█" * filled + "░" * (width - filled)


class ContextBudget:
    """Total budget plus per-section allocations, in tokens."""

    def __init__(self, total: int = 8000, **allocations: float) -> None:
        if isinstance(total, bool) or not isinstance(total, (int, float)) \
                or not math.isfinite(float(total)) or total <= 0:
            raise ValueError("budget total must be a positive number")
        self.total = int(total)
        self.allocations: dict[str, float] = dict(DEFAULT_ALLOCATIONS)
        for name, share in allocations.items():
            if isinstance(share, bool):
                raise ValueError(f"allocation for {name!r} must be a number")
            share = float(share)
            if not math.isfinite(share) or share < 0:
                raise ValueError(
                    f"allocation for {name!r} must be finite and "
                    f"non-negative")
            self.allocations[name] = share
        #: tokens of load-bearing content that did not fit, from the last
        #: :meth:`fit` call.  Nonzero means the budget was exceeded by
        #: content the budget is not allowed to drop.
        self.last_overrun: int = 0

    @classmethod
    def default(cls, total: int = 8000) -> "ContextBudget":
        return cls(total)

    @classmethod
    def profile(cls, name: str, total: int = 8000) -> "ContextBudget":
        """Build a budget from a named task profile.

        Profiles: ``default``, ``chat``, ``coding``, ``research``,
        ``minimal``.  Raises ``ValueError`` for unknown names.
        """
        key = name.strip().lower()
        if key not in BUDGET_PROFILES:
            known = ", ".join(sorted(BUDGET_PROFILES))
            raise ValueError(f"unknown budget profile {name!r} (known: {known})")
        return cls(total, **BUDGET_PROFILES[key])

    def allocation_for(self, name: str) -> int:
        """Token allocation for a section name.

        Named allocations come from the configured shares (an explicit
        ``0`` share means zero tokens — it is honoured, not floored).
        Unknown names fall back to a flat 5% share.  A minimum floor
        (``NM_CONTEXT_ALLOCATION_FLOOR``, read at call time, default 16,
        ``0`` disables it) keeps tiny budgets from allocating a section
        less than its own truncation marker.
        """
        if name in self.allocations and self.allocations[name] <= 0:
            return 0
        share = self.allocations.get(name, 0.05)
        try:
            floor = int(os.environ.get("NM_CONTEXT_ALLOCATION_FLOOR", "16"))
        except ValueError:
            floor = 16
        return max(max(0, floor), int(self.total * share))

    def fit(self, sections: list[Section]) -> list[Section]:
        """Drop sections until the survivors fit, returning the survivors.

        Signature: ``fit(sections: list[Section]) -> list[Section]`` — one
        positional argument, no compression parameters.  ``fit`` does NOT
        compress: it judges sections by their *current* token counts, so
        callers must compress first (the engine compresses each section to
        its allocation, redistributing slack, and only then calls ``fit``;
        dropping whole sections on raw pre-compression sizes was the
        drop-before-compress defect).

        Drops lowest-priority non-load-bearing sections first (zero-token
        sections are never dropped).  Load-bearing sections are never
        dropped; if they alone exceed the budget the excess is recorded in
        :attr:`last_overrun` and every load-bearing section is kept (the
        engine surfaces the overrun instead of deleting truth).  Dropped
        sections are flagged ``section.dropped = True`` in place and are
        absent from the returned list, which preserves input order.
        """
        self.last_overrun = 0
        for section in sections:
            section.dropped = False

        load_bearing = [s for s in sections if s.load_bearing]
        flexible = [s for s in sections if not s.load_bearing]
        load_tokens = sum(s.tokens for s in load_bearing)
        if load_tokens > self.total:
            self.last_overrun = load_tokens - self.total

        used = load_tokens + sum(s.tokens for s in flexible)
        # Drop cheapest-to-lose first: ascending priority, ties by size.
        for section in sorted(flexible, key=lambda s: (s.priority, s.tokens)):
            if used <= self.total:
                break
            if section.tokens == 0:
                continue  # free sections never cost a drop
            used -= section.tokens
            section.dropped = True

        return [s for s in sections if not s.dropped]

    def priority_of(self, section: Section) -> float:
        if section.priority:
            return section.priority
        return priority_for(section.name)

    def utilization_report(self, sections: list[Section]) -> list[dict[str, Any]]:
        """Per-section budget utilization: used vs allocated.

        Each row carries ``name``, ``used``, ``allocated``, ``ratio``
        (used/allocated), ``priority``, ``load_bearing`` and ``status``
        (``under``/``over``/``unused``).
        """
        rows: list[dict[str, Any]] = []
        for section in sections:
            allocated = self.allocation_for(section.name)
            used = 0 if section.dropped else section.tokens
            ratio = used / allocated if allocated else 0.0
            if section.dropped or used == 0:
                status = "unused"
            elif ratio > 1.0:
                status = "over"
            else:
                status = "under"
            rows.append({
                "name": section.name,
                "used": used,
                "allocated": allocated,
                "ratio": round(ratio, 3),
                "priority": section.priority,
                "load_bearing": section.load_bearing,
                "dropped": section.dropped,
                "status": status,
            })
        rows.sort(key=lambda r: r["ratio"], reverse=True)
        return rows

    def render_table(
        self,
        sections: list[Section] | None = None,
        *,
        style: str = "plain",
    ) -> str:
        """Render the allocation table, optionally with per-section usage.

        ``style`` is ``"plain"`` (ASCII) or ``"fancy"`` (unicode bars,
        no color codes — safe on any terminal).
        """
        fancy = style == "fancy"
        header = (
            f"Context budget: {self.total} tokens"
            + (f" (overrun +{self.last_overrun})" if self.last_overrun else "")
        )
        lines = [header, "-" * 64]
        rows = self.utilization_report(sections) if sections is not None else None
        if rows is None:
            for name in self.allocations:
                lines.append(
                    f"  {name:<14} {self.allocation_for(name):>6} tokens "
                    f"({self.allocations[name]:.0%})"
                )
            return "\n".join(lines)
        for row in rows:
            if fancy:
                gauge = _sparkbar(min(1.0, row["ratio"]))
                status = {"under": "ok", "over": "OVER", "unused": "—"}[row["status"]]
                mark = "◆" if row["load_bearing"] else " "
                drop = " ✕dropped" if row["dropped"] else ""
                lines.append(
                    f"{mark} {row['name']:<14} {gauge} "
                    f"{row['used']:>6}/{row['allocated']:<6} {status}{drop}"
                )
            else:
                mark = "*" if row["load_bearing"] else " "
                drop = " [dropped]" if row["dropped"] else ""
                lines.append(
                    f"{mark} {row['name']:<14} {row['used']:>6}/{row['allocated']:<6} "
                    f"tokens ({row['ratio']:.0%} of allocation){drop}"
                )
        lines.append("-" * 64)
        total_used = sum(r["used"] for r in rows)
        lines.append(
            f"  {'TOTAL':<14} {total_used:>6}/{self.total:<6} tokens "
            f"({total_used / self.total:.0%} of budget)"
        )
        return "\n".join(lines)
