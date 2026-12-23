"""Rotation: HOW all AI systems take turns (owner refinement).

This is the centerpiece. Every AI system — digestion, wisdom,
research, Impossible Made Possible, planner, and the domain loops
(deals/weather/news/social/leads/gigs) — works on its own, and they
share one capacity pool through this scheduler:

* **Weighted fair queuing** (virtual time): each system accrues
  virtual time proportional to ``cost / weight`` per turn. The
  scheduler always picks the runnable system with the LOWEST virtual
  time. Shares are respected proportionally; nobody starves, because
  a system that hasn't run has the lowest virtual time.
* **Capacity sharing**: ``allocate_cycle`` splits one cycle budget
  by weight, clamped to per-system ``[min_share, max_share]`` — one
  system can never hog the whole cycle.
* **Yielding**: a system that blocks (external wait, no useful work
  mid-turn) calls ``yield_slot`` and hands its remaining slice to the
  next system. Yielding advances its virtual time so it doesn't get
  picked again immediately.
* **Preemption**: an urgent set (overdue-critical initiatives,
  deadline pressure) jumps the queue — checked before rotation order.
  Preemption is bounded: urgency must be real (caller-supplied set),
  not a priority label a system grants itself.
* **Standing down**: a system with no useful work is NOT picked and
  consumes NO budget. Standing down is recorded, not punished — and
  it must not manufacture busywork to look active. Empty runs back
  off: ``cooldown_after_empty`` consecutive useless turns put the
  system on cooldown; real useful work resets the streak.
* **Duplicate-work prevention**: ``claim_work`` / ``complete_work``
  guard work keys (e.g. ``gig:<id>``). A key runs in one system at a
  time; after completion it stays reserved for ``dedupe_ttl_s`` so a
  later rotation doesn't blindly redo it.

The scheduler is deterministic and dependency-free: it decides WHO
runs, never WHAT the work means. Tick callables live in
:mod:`nomorals.agency.systems`.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["SystemSlot", "WorkResult", "RotationScheduler"]


@dataclass
class SystemSlot:
    name: str
    weight: float = 1.0
    min_share: float = 0.05  # guaranteed floor of a cycle budget
    max_share: float = 0.5   # hogging cap: never more than half a cycle
    cooldown_after_empty: int = 3
    cooldown_s: float = 1800.0
    virtual_time: float = 0.0
    empty_streak: int = 0
    cooldown_until: float = 0.0
    last_run: float = 0.0


@dataclass
class WorkResult:
    useful: bool
    work_key: str = ""
    cost: float = 1.0  # abstract cost units consumed by this turn
    knowledge_items: int = 0


class RotationScheduler:
    def __init__(self, *, dedupe_ttl_s: float = 86400.0,
                 claim_ttl_s: float = 3600.0,
                 settings: Any = None) -> None:
        #: Share knobs (agency_rotation_max_share / _min_share;
        #: 0 = unlimited max / no floor). None = slot defaults.
        self._share_settings = settings
        self._slots: dict[str, SystemSlot] = {}
        self._yields: dict[str, int] = {}
        self._stand_downs: dict[str, int] = {}
        self._preemptions: int = 0
        self.cycles_run: int = 0
        self._active_work: dict[str, tuple[str, float]] = {}
        self._done_work: dict[str, float] = {}
        self.dedupe_ttl_s = dedupe_ttl_s
        self.claim_ttl_s = claim_ttl_s
        #: Parallel execution lanes share one scheduler: every mutation
        #: below is lock-guarded (the old scheduler was single-thread
        #: only, so parallel ticks raced virtual time and work claims).
        self._lock = threading.RLock()
        self._consecutive_preemptions = 0
        #: Urgency may jump the queue, but not forever: after this many
        #: consecutive preemptions one fair-rotation pick runs, so a
        #: permanently-urgent system cannot starve the rest.
        self.max_consecutive_preemptions = 3

    # ── registration ───────────────────────────────────────────────
    def register(self, slot: SystemSlot) -> None:
        with self._lock:
            self._apply_shares(slot)
            existing = self._slots.get(slot.name)
            if existing is not None:
                # Re-registration (config reload) must not reset fairness
                # state — that handed the system a fresh lowest vt.
                slot.virtual_time = existing.virtual_time
                slot.empty_streak = existing.empty_streak
                slot.cooldown_until = existing.cooldown_until
                slot.last_run = existing.last_run
            elif self._slots:
                # WFQ newcomer joins at the current minimum virtual
                # time, not 0: starting at 0 monopolised the rotation
                # until it "caught up" with long-running incumbents.
                slot.virtual_time = max(
                    slot.virtual_time,
                    min(s.virtual_time for s in self._slots.values()))
            if not math.isfinite(slot.weight) or slot.weight <= 0:
                slot.weight = 1.0
            self._slots[slot.name] = slot

    def _apply_shares(self, slot: SystemSlot) -> None:
        if self._share_settings is None:
            return
        from ..autonomy.knobs import knob
        max_share = knob(self._share_settings,
                         "agency_rotation_max_share", None)
        if max_share is not None:
            value = float(max_share)
            slot.max_share = 1.0 if value <= 0 else min(1.0, value)
        min_share = knob(self._share_settings,
                         "agency_rotation_min_share", None)
        if min_share is not None:
            slot.min_share = max(0.0, min(1.0, float(min_share)))

    def apply_share_knobs(self, settings: Any) -> None:
        """Re-apply share knobs to already-registered slots."""
        self._share_settings = settings
        for slot in self._slots.values():
            self._apply_shares(slot)

    def slot(self, name: str) -> SystemSlot:
        return self._slots[name]

    def names(self) -> list[str]:
        return list(self._slots)

    # ── picking: preemption → fair rotation → stand-down ───────────
    def next_system(self, *, runnable: set[str] | frozenset[str],
                    urgent: set[str] | frozenset[str] | None = None,
                    now: float | None = None) -> str | None:
        now = time.time() if now is None else now
        with self._lock:
            for name in self._slots:
                if name not in runnable:
                    self._stand_downs[name] = \
                        self._stand_downs.get(name, 0) + 1
            urgent_set = set(urgent or set())
            # Urgent work bypasses empty-run cooldown (a cooldown must
            # not starve a deadline); ordinary work respects it.
            candidates = [self._slots[n] for n in runnable
                          if n in self._slots
                          and (self._slots[n].cooldown_until <= now
                               or n in urgent_set)]
            if not candidates:
                return None
            urgent_c = [c for c in candidates if c.name in urgent_set]
            if urgent_c and self._consecutive_preemptions \
                    < self.max_consecutive_preemptions:
                self._preemptions += 1
                self._consecutive_preemptions += 1
                return min(urgent_c, key=lambda c: c.virtual_time).name
            self._consecutive_preemptions = 0
            return min(candidates, key=lambda c: c.virtual_time).name

    def yield_slot(self, name: str, *, reason: str = "") -> None:
        """Voluntary yield: hand the rest of this slice to the next system."""
        with self._lock:
            return self._yield_locked(name)

    def _yield_locked(self, name: str) -> None:
        slot = self._slots.get(name)
        if slot is None:
            return
        self._yields[name] = self._yields.get(name, 0) + 1
        # Advance virtual time so the yielder is not re-picked at once.
        slot.virtual_time += 2.0 / max(0.1, slot.weight)

    def yields(self, name: str) -> int:
        return self._yields.get(name, 0)

    def stand_downs(self, name: str) -> int:
        return self._stand_downs.get(name, 0)

    @property
    def preemptions(self) -> int:
        return self._preemptions

    # ── result accounting: fairness + empty-run backoff ─────────────
    def record_result(self, name: str, result: WorkResult, *,
                      now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._record_locked(name, result, now)

    def _record_locked(self, name, result, now):
        slot = self._slots.get(name)
        if slot is None:
            return
        slot.last_run = now
        cost = result.cost if math.isfinite(result.cost) else 1.0
        slot.virtual_time += max(0.0, cost) / max(0.1, slot.weight)
        if result.useful:
            slot.empty_streak = 0
            slot.cooldown_until = 0.0
        else:
            slot.empty_streak += 1
            if slot.empty_streak >= slot.cooldown_after_empty:
                slot.cooldown_until = now + slot.cooldown_s

    # ── capacity sharing ───────────────────────────────────────────
    def allocate_cycle(self, *, total_budget: float) -> dict[str, float]:
        """Split one cycle budget by weight within [min,max] shares.

        Invariants the old version broke: allocations never exceed the
        budget (floors alone could), and never strand budget idle when
        every system is capped (a lone system got max_share=50% of its
        own cycle). Caps/floors govern COMPETITION; with no competitor
        left to protect, the remainder is distributed by weight.
        """
        if not math.isfinite(total_budget) or total_budget <= 0 \
                or not self._slots:
            return {n: 0.0 for n in self._slots}
        with self._lock:
            slots = dict(self._slots)
        total_w = sum(max(0.0, s.weight) for s in slots.values()) or 1.0
        alloc, floors, caps = {}, {}, {}
        for name, sl in slots.items():
            lo = total_budget * min(max(sl.min_share, 0.0), 1.0)
            hi = total_budget * min(max(sl.max_share, 0.0), 1.0)
            if hi < lo:
                hi = lo  # contradictory knobs: floor wins, named here
            floors[name], caps[name] = lo, hi
            alloc[name] = min(max(total_budget * sl.weight / total_w, lo), hi)
        total = sum(alloc.values())
        if total > total_budget:
            # Scale the above-floor portion; if floors alone exceed the
            # budget, scale floors proportionally (sum == budget).
            floor_total = sum(floors.values())
            if floor_total >= total_budget:
                return {n: total_budget * floors[n] / floor_total
                        if floor_total else 0.0 for n in alloc}
            headroom = total - floor_total
            keep = (total_budget - floor_total) / headroom if headroom else 0
            return {n: floors[n] + (alloc[n] - floors[n]) * keep
                    for n in alloc}
        if total < total_budget:
            remainder = total_budget - total
            uncapped = [n for n in alloc if alloc[n] < caps[n] - 1e-12]
            pool = uncapped or list(alloc)
            pool_w = sum(max(0.0, slots[n].weight) for n in pool) or 1.0
            for n in pool:
                alloc[n] += remainder * max(0.0, slots[n].weight) / pool_w
        return alloc

    # ── duplicate-work prevention ──────────────────────────────────
    def claim_work(self, key: str, *, owner: str, now: float) -> bool:
        with self._lock:
            # Prune expired bookkeeping so the maps cannot grow forever.
            for k in [k for k, (_o, ts) in self._active_work.items()
                      if now - ts >= self.claim_ttl_s]:
                del self._active_work[k]
            for k in [k for k, ts in self._done_work.items()
                      if now - ts >= self.dedupe_ttl_s]:
                del self._done_work[k]
            active = self._active_work.get(key)
            if active is not None:
                if active[0] == owner:
                    self._active_work[key] = (owner, now)  # renew own claim
                    return True
                return False  # already running elsewhere
            if key in self._done_work:
                return False  # completed recently: do not blindly redo
            self._active_work[key] = (owner, now)
            return True

    def complete_work(self, key: str, *, owner: str, now: float) -> bool:
        with self._lock:
            active = self._active_work.get(key)
            if active is None or active[0] != owner:
                return False
            if now - active[1] >= self.claim_ttl_s:
                # Stale generation: the claim lapsed (owner presumed
                # dead); a late completion must not mark work done
                # that a new owner may already be redoing.
                del self._active_work[key]
                return False
            del self._active_work[key]
            self._done_work[key] = now
            return True

    def fairness_stats(self) -> dict[str, Any]:
        """Virtual-time spread + counters: the no-starvation evidence."""
        with self._lock:
            vts = {n: round(s.virtual_time, 4)
                   for n, s in self._slots.items()}
            return {"virtual_time": vts,
                    "spread": (max(vts.values()) - min(vts.values()))
                    if vts else 0.0,
                    "preemptions": self._preemptions,
                    "yields": dict(self._yields),
                    "stand_downs": dict(self._stand_downs),
                    "active_work": len(self._active_work),
                    "done_work": len(self._done_work)}
