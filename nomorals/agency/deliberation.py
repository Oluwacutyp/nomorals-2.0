"""Deliberation loop, SEPARATE from execution (audit §2C).

Cheap deterministic checks for ordinary scheduling; the planner is
invoked (by the caller) only when evidence changes the decision, a
plan fails, a deadline approaches, or capacity becomes available.

Ranking (conceptual, audit §2C):
  goal contribution + urgency + expected outcome + information value
  − effort − cash cost − disruption − duplication.
Scores are estimates, calibrated from outcomes — never presented as
objective expected value.

Guards:
* Exploration gets a bounded share of capacity (default 20%).
* Waiting items age: overdue critical work is never starved by
  research/exploration.
* Never start more commitments than capacity allows.
"""
from __future__ import annotations

import math
import time
from typing import Any

from .initiatives import Initiative, InitiativeStore

__all__ = ["DeliberationLoop", "score", "waiting_since"]

#: Max share of a deliberation batch that may be exploration.
EXPLORATION_SHARE = 0.20
#: Overdue past this is "critical" — it outranks everything else.
OVERDUE_CRITICAL_S = 3600.0


def waiting_since(it: Initiative) -> float:
    """When this initiative last made progress (or was created)."""
    return float(it.last_action_at or it.created_at or 0)


def score(it: Initiative, *, now: float) -> float:
    """Ranking score with UNBOUNDED (log) aging.

    The old age bonus capped at 1.0 and only counted overdue reviews:
    an initiative with a next action but no review time aged by zero
    forever and starved behind every fresh high-benefit arrival.
    Waiting now counts from last progress/creation, grows without a
    cap (logarithmically), and choose() additionally reserves a slot
    for the longest-waiting executable initiative past the starvation
    threshold — a queue-discipline guarantee, not just a score hope.
    """
    overdue = max(0.0, now - it.next_review_at) if it.next_review_at else 0.0
    urgency = 0.0
    if it.deadline:
        remaining = max(1.0, it.deadline - now)
        urgency = min(2.0, 86400.0 / remaining)
    if overdue:
        urgency += min(2.0, overdue / 3600.0)
    uncertainty = min(1.0, max(0.0, it.uncertainty))
    expected = it.benefit * (1.0 - uncertainty) * max(0.1, it.priority)
    info_value = 0.3 if it.kind == "exploration" else 0.0
    cost = max(0.0, it.effort) * 0.2 + max(0.0, it.cost) * 0.1
    wait_s = max(0.0, now - waiting_since(it)) if waiting_since(it) else 0.0
    age_bonus = math.log1p(wait_s / 3600.0) + min(2.0, overdue / 86400.0)
    return expected + urgency + info_value + age_bonus - cost


class DeliberationLoop:
    """Chooses what to start / continue / defer / stop this cycle."""

    def __init__(self, store: InitiativeStore,
                 exploration_share: float = EXPLORATION_SHARE,
                 starvation_s: float = 86400.0) -> None:
        self.store = store
        # Owner-set share, clamped to a share (0..1); 1 = all exploration.
        self.exploration_share = min(1.0, max(0.0, float(exploration_share)))
        #: Executable work waiting longer than this is guaranteed a slot
        #: (oldest first) regardless of score. 0 disables the reservation.
        self.starvation_s = max(0.0, float(starvation_s))

    def _dependency_state(self, active):
        """id -> unmet dependency ids. Dependencies were stored but
        never consulted: deliberation could start work whose
        prerequisites were incomplete, missing, or in a cycle."""
        by_id = {it.id: it for it in active}
        # Completed deps are not in the active set; one list_all read
        # only when some initiative actually declares dependencies.
        completed = set()
        if any(it.dependencies for it in active):
            completed = {it.id for it in self.store.list_all()
                         if it.status == "completed"}
        unmet = {}
        for it in active:
            missing = [d for d in it.dependencies if d not in completed]
            if missing:
                unmet[it.id] = missing
        return unmet

    def explain(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Ranked deliberation table: score, wait, eligibility, reason.

        The honest surface behind choose(): every active initiative
        with why it is/isn't executable — estimates labelled estimates.
        """
        now = time.time() if now is None else now
        active = self.store.list_active()
        unmet = self._dependency_state(active)
        rows = []
        for it in active:
            if it.blocker:
                reason = f"blocked: {it.blocker}"
            elif it.id in unmet:
                reason = f"waiting on dependencies {unmet[it.id]}"
            elif it.lease_owner and it.lease_until > now:
                reason = f"leased to {it.lease_owner}"
            elif not (it.next_action or "").strip() and it.next_review_at > now:
                reason = "future wake-up, nothing to start yet"
            else:
                reason = "executable"
            rows.append({
                "id": it.id, "outcome": it.outcome, "kind": it.kind,
                "score_estimate": round(score(it, now=now), 4),
                "waiting_s": max(0.0, now - waiting_since(it))
                if waiting_since(it) else 0.0,
                "executable": reason == "executable", "reason": reason})
        rows.sort(key=lambda r: (not r["executable"], -r["score_estimate"],
                                 -r["waiting_s"], r["id"]))
        return rows

    def choose(self, *, now: float | None = None,
               capacity: int = 3) -> list[Initiative]:
        now = time.time() if now is None else now
        if capacity <= 0:
            return []
        active = self.store.list_active()
        unmet = self._dependency_state(active)
        executable = [it for it in active if not it.blocker
                      and it.id not in unmet
                      and not (it.lease_owner and it.lease_until > now)
                      and not (not (it.next_action or "").strip()
                               and it.next_review_at
                               and it.next_review_at > now)]
        def rank(it):
            # Deterministic: score, then longest waiting, then id.
            return (-score(it, now=now), waiting_since(it), it.id)
        critical = sorted(
            (it for it in executable if it.next_review_at
             and now - it.next_review_at > OVERDUE_CRITICAL_S
             and it.priority >= 0.8), key=rank)
        chosen: list[Initiative] = []
        chosen_ids: set[str] = set()
        def take(candidates, limit):
            for it in candidates:
                if len(chosen) >= capacity or limit <= 0:
                    break
                if it.id not in chosen_ids:
                    chosen.append(it); chosen_ids.add(it.id); limit -= 1
        take(critical, capacity)
        # Starvation reservation: the longest-waiting executable
        # initiative past the threshold gets a slot even if fresh
        # high-benefit work outscores it — nobody waits forever.
        if self.starvation_s and len(chosen) < capacity:
            starved = sorted(
                (it for it in executable if it.id not in chosen_ids
                 and waiting_since(it)
                 and now - waiting_since(it) > self.starvation_s),
                key=lambda it: (waiting_since(it), it.id))
            take(starved, 1)
        rest = sorted((it for it in executable if it.id not in chosen_ids),
                      key=rank)
        explore = [it for it in rest if it.kind == "exploration"]
        exploit = [it for it in rest if it.kind != "exploration"]
        room = capacity - len(chosen)
        max_explore = int(capacity * self.exploration_share)
        if explore and self.exploration_share > 0:
            max_explore = max(1, max_explore)
        explore_pick = explore[:min(max_explore, room)]
        take(explore_pick, len(explore_pick))
        take(exploit, capacity - len(chosen))
        # The exploration share bounds exploration only UNDER
        # COMPETITION. If exploit ran out, idle capacity goes to the
        # remaining exploration instead of starving it beside an
        # empty lane (the old under-filled batch).
        take(explore, capacity - len(chosen))
        take(exploit, capacity - len(chosen))
        # One bulk lineage write, not one INSERT per initiative.
        rows = [(it.id, "selected",
                 f"deliberation chose for this cycle (capacity={capacity})")
                for it in chosen]
        for it in active:
            if it.id not in chosen_ids:
                why = (f"blocked={bool(it.blocker)}"
                       + (f" unmet_deps={unmet[it.id]}" if it.id in unmet
                          else ""))
                rows.append((it.id, "deferred",
                             f"not chosen this cycle; {why}"))
        self.store.record_events(rows)
        return chosen

    def stop_stale(self, *, now: float | None = None,
                   max_age_s: float = 30 * 86400) -> list[Initiative]:
        """Cancel plans whose deadline passed or whose value expired.

        Leased initiatives are skipped (another generation owns them —
        cancelling raised StaleInitiativeLease and aborted the whole
        sweep). Age is measured from last progress, not creation, and
        explicit goals / standing responsibilities are never silently
        cancelled for age alone: only their own deadline expires them.
        One failure never aborts the rest.
        """
        now = time.time() if now is None else now
        stopped = []
        for it in self.store.list_active():
            if it.lease_owner and it.lease_until > now:
                continue
            reason = ""
            if it.deadline and it.deadline < now:
                reason = "expired: deadline passed"
            elif it.kind not in ("explicit_goal", "standing") \
                    and waiting_since(it) \
                    and now - waiting_since(it) > max_age_s:
                reason = "expired: stale, no progress"
            if not reason:
                continue
            try:
                stopped.append(self.store.cancel(it.id, stop_reason=reason))
            except Exception:  # noqa: BLE001 - one bad row, sweep continues
                continue
        return stopped
