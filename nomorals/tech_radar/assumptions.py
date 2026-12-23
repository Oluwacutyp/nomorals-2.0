"""Stale-assumption audit.

Designs get built on yesterday's limits ("the Bot API cannot list group
members, so scrape what we can").  Technology moves daily, so every
such assumption is registered with its evidence, date and expiry, the
designs built on it, and the capability keywords that would falsify it.
The audit flags expired assumptions as *stale* and assumptions a new
signal contradicts as *contradicted* — with the superseding route named
(e.g. bot-token MTProto ``channels.getParticipants``) so the workaround
can be retired instead of fossilising.  Existence proof beats an
assumed API limit: when a live system does it, find the real route.
"""
from __future__ import annotations

import hashlib
import time
from typing import Callable, Iterable

from .models import Assumption, Signal, token_set


def _assumption_id(statement: str) -> str:
    return "asm-" + hashlib.sha256(
        statement.strip().lower().encode()).hexdigest()[:12]


class AssumptionRegistry:
    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._items: dict[str, Assumption] = {}

    def register(self, statement: str, **kw) -> Assumption:
        assumption = Assumption(id=kw.pop("id", "") or _assumption_id(statement),
                                statement=statement,
                                recorded_at=kw.pop("recorded_at", self._clock()),
                                **kw)
        self._items[assumption.id] = assumption
        return assumption

    def get(self, assumption_id: str) -> Assumption | None:
        return self._items.get(assumption_id)

    def all(self) -> list[Assumption]:
        return list(self._items.values())

    def retire(self, assumption_id: str, *, reason: str = "") -> Assumption:
        item = self._items[assumption_id]
        item.status = "retired"
        item.flag_reason = reason or item.flag_reason
        return item

    def audit(self, signals: Iterable[Signal] = (), *,
              now: float | None = None) -> list[Assumption]:
        """Flag stale (expired) and contradicted (falsified by a signal)
        assumptions.  Returns only newly flagged items."""
        now = self._clock() if now is None else now
        signal_list = list(signals)
        flagged: list[Assumption] = []
        for item in self._items.values():
            if item.status in ("retired", "contradicted"):
                continue
            contradiction = self._contradicted_by(item, signal_list)
            if contradiction is not None:
                item.status = "contradicted"
                item.flagged_at = now
                route = item.superseding_route or contradiction.name
                item.flag_reason = (
                    f"falsified by signal {contradiction.name!r} "
                    f"({contradiction.id}); superseding route: {route}; "
                    f"designs to re-examine: "
                    f"{', '.join(item.designs_built_on) or 'none recorded'}")
                flagged.append(item)
            elif item.status == "active" and item.is_expired(now):
                item.status = "stale"
                item.flagged_at = now
                item.flag_reason = (
                    f"evidence expired (ttl {item.ttl_days:g}d); re-verify "
                    f"against current platform before trusting designs: "
                    f"{', '.join(item.designs_built_on) or 'none recorded'}")
                flagged.append(item)
        return flagged

    @staticmethod
    def _contradicted_by(item: Assumption,
                         signals: list[Signal]) -> Signal | None:
        if not item.falsified_by:
            return None
        needles = token_set(item.falsified_by)
        for signal in signals:
            haystack = token_set(signal.capabilities, signal.name,
                                 signal.summary)
            # A falsifier matches when most of its keywords appear in the
            # signal, so "list group members" is killed by a capability
            # named "channels.getParticipants list members".
            if needles and len(needles & haystack) >= max(
                    1, (len(needles) + 1) // 2):
                return signal
        return None


def seed_assumptions(registry: AssumptionRegistry, *,
                     now: float | None = None) -> list[Assumption]:
    """Known old-limit assumptions, seeded so the audit has teeth from
    day one.  Dates/evidence are the record; expiry forces re-checks."""
    recorded = time.time() if now is None else now
    seeds = [
        dict(
            statement="Telegram Bot API cannot list group/channel members",
            domain="telegram",
            evidence=("Bot API has no getChatMembers-style enumeration; "
                      "only getChatMember for a known user id",),
            ttl_days=30,
            designs_built_on=("community member census",
                              "group growth analytics"),
            workaround="infer membership from observed messages/joins",
            superseding_route=("bot-token MTProto channels.getParticipants "
                               "(bot account, no user session needed)"),
            falsified_by=("list members", "getParticipants",
                          "enumerate participants"),
        ),
        dict(
            statement="A capability with no existing product cannot be shipped",
            domain="doctrine",
            evidence=("none — this is the anti-assumption Stephanie "
                      "rejected 2026-12-23: be first",),
            ttl_days=1,
            designs_built_on=("any roadmap item deferred for lack of precedent",),
            workaround="wait for a vendor",
            superseding_route="benchmark best, invent route, prototype, prove",
            falsified_by=("invented route proven", "be first prototype"),
        ),
        dict(
            statement="Model/provider quality rankings from last quarter still hold",
            domain="providers",
            evidence=("provider releases land weekly; rankings decay fast",),
            ttl_days=14,
            designs_built_on=("llm routing table", "provider failover order"),
            workaround="static routing table",
            superseding_route="radar-driven re-benchmark on new model signals",
            falsified_by=("new model release", "provider benchmark"),
        ),
    ]
    return [registry.register(recorded_at=recorded, **seed) for seed in seeds]
