"""Energy optimization — scheduling, battery, demand response (Wave 32).

Wave 27/28 metered and costed energy; nothing *optimized* it.  The
benchmarks (HA energy + automations, Sense/Emporia, Octopus/Tibber
tariff apps, Nest renewables) all answer: when should the washer/EV/
water heater run, what should the battery do, and what sheds first
when the grid asks — without touching critical loads or comfort the
owner did not offer up.

Everything here is a pure function of slots + loads (injected data, no
transport, no tariff API): a slot carries price, optional solar
surplus, carbon intensity and baseline load.  Solar surplus is free
energy first — effective price of a slot is discounted by the share
of the load solar would cover.  Infeasibility is named data
(``window_too_short`` / ``peak_cap``), never a silently bad schedule.

* :meth:`EnergyOptimizer.schedule_load` — cheapest contiguous window
  (washer) or cheapest slots (EV, interruptible), peak-cap aware,
  savings vs running now / at earliest, carbon reported alongside
  cost so the owner sees the trade, not just the bill.
* :meth:`schedule_many` — priority order, capacity reserved as loads
  land, unscheduled loads named with reasons.
* :meth:`battery_plan` — exact DP over discretized state-of-charge:
  charge cheap / discharge dear, efficiency losses, reserve floor the
  plan may never cross, terminal SoC no lower than it started (no
  borrowing tomorrow's energy to fake today's saving).
* :meth:`demand_response` — shed by comfort-cost-per-watt (not just
  biggest first), critical loads protected, restore staggered so the
  rebound spike does not trip what the shed just saved.
* :meth:`hourly_profile` / :meth:`forecast` — median watts by local
  hour from ledger samples; a forecast labelled with its sample count.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from .energy import Tariff

__all__ = ["DeferrableLoad", "EnergyOptimizer", "Slot"]


@dataclass(frozen=True)
class Slot:
    start: float  # epoch
    duration_min: float = 30.0
    price_per_kwh: float = 0.0
    solar_w: float = 0.0        # surplus available in this slot
    carbon_g_per_kwh: float = 0.0
    baseline_w: float = 0.0     # load already committed

    @property
    def end(self) -> float:
        return self.start + self.duration_min * 60.0

    def effective_price(self, power_w: float) -> float:
        """Grid price after solar covers part of the load."""
        if power_w <= 0 or self.solar_w <= 0:
            return self.price_per_kwh
        grid_share = max(0.0, 1.0 - self.solar_w / power_w)
        return self.price_per_kwh * grid_share


@dataclass
class DeferrableLoad:
    name: str
    power_w: float
    duration_min: float
    earliest: float = 0.0       # epoch; 0 = first slot
    deadline: float = 0.0       # epoch; 0 = last slot end
    interruptible: bool = False
    priority: int = 50          # lower schedules first
    uid: str = ""


@dataclass
class EnergyOptimizer:
    tariffs: list[Tariff] = field(default_factory=list)
    currency: str = "USD"
    utc_offset_hours: float = 0.0

    # ── slot construction ────────────────────────────────────────────
    def slots_from_tariffs(self, start: float, *, hours: float = 24.0,
                           slot_min: float = 30.0,
                           solar_w: dict[int, float] | None = None,
                           carbon: dict[int, float] | None = None,
                           ) -> list[Slot]:
        """Price slots from the ledger's tariffs.  ``solar_w`` /
        ``carbon`` keyed by slot index (a forecast feed's shape)."""
        if not self.tariffs:
            raise ValueError("no tariffs configured for optimization")
        count = int(hours * 60 / slot_min)
        slots = []
        for i in range(count):
            ts = start + i * slot_min * 60.0
            hour = ((ts + self.utc_offset_hours * 3600) % 86400) / 3600.0
            tariff = next((t for t in self.tariffs if t.covers(hour)),
                          self.tariffs[-1])
            slots.append(Slot(
                start=ts, duration_min=slot_min,
                price_per_kwh=tariff.price_per_kwh,
                solar_w=(solar_w or {}).get(i, 0.0),
                carbon_g_per_kwh=(carbon or {}).get(i, 0.0)))
        return slots

    # ── deferrable loads ─────────────────────────────────────────────
    def _eligible(self, load: DeferrableLoad,
                  slots: list[Slot]) -> list[Slot]:
        return [s for s in slots
                if s.end > max(load.earliest, slots[0].start)
                and (not load.deadline or s.end <= load.deadline)
                and s.start >= load.earliest]

    def _cost(self, load: DeferrableLoad,
              chosen: list[Slot]) -> dict[str, float]:
        kwh = cost = carbon = 0.0
        for slot in chosen:
            slot_kwh = load.power_w / 1000.0 * slot.duration_min / 60.0
            # Interruptible loads may need a partial final slot.
            kwh += slot_kwh
            cost += slot_kwh * slot.effective_price(load.power_w)
            grid_share = (slot.effective_price(load.power_w)
                          / slot.price_per_kwh) if slot.price_per_kwh \
                else 1.0
            carbon += slot_kwh * grid_share * slot.carbon_g_per_kwh
        return {"kwh": round(kwh, 4), "cost": round(cost, 4),
                "carbon_g": round(carbon, 1)}

    def schedule_load(self, load: DeferrableLoad, slots: list[Slot], *,
                      peak_cap_w: float | None = None
                      ) -> dict[str, Any]:
        if not slots:
            return {"load": load.name, "scheduled": False,
                    "reason": "no_slots"}
        eligible = self._eligible(load, slots)
        need_min = load.duration_min
        if sum(s.duration_min for s in eligible) < need_min:
            return {"load": load.name, "scheduled": False,
                    "reason": "window_too_short",
                    "available_min": sum(s.duration_min
                                         for s in eligible),
                    "needed_min": need_min}
        feasible = [s for s in eligible if peak_cap_w is None
                    or s.baseline_w + load.power_w <= peak_cap_w]
        if sum(s.duration_min for s in feasible) < need_min:
            return {"load": load.name, "scheduled": False,
                    "reason": "peak_cap", "peak_cap_w": peak_cap_w}
        slot_min = feasible[0].duration_min
        need_slots = max(1, round(need_min / slot_min))
        if load.interruptible:
            chosen = sorted(
                feasible,
                key=lambda s: s.effective_price(load.power_w)
            )[:need_slots]
            chosen.sort(key=lambda s: s.start)
        else:
            # Cheapest contiguous run within the feasible sequence;
            # contiguity is by time, a cap-blocked slot breaks a run.
            best: list[Slot] | None = None
            best_cost = float("inf")
            run: list[Slot] = []
            for slot in eligible:
                if slot in feasible and (not run
                                         or slot.start == run[-1].end):
                    run.append(slot)
                else:
                    run = [slot] if slot in feasible else []
                if len(run) >= need_slots:
                    window = run[-need_slots:]
                    cost = self._cost(load, window)["cost"]
                    if cost < best_cost:
                        best, best_cost = list(window), cost
            if best is None:
                return {"load": load.name, "scheduled": False,
                        "reason": "no_contiguous_window"}
            chosen = best
        totals = self._cost(load, chosen)
        earliest = feasible[:need_slots] if load.interruptible else None
        if earliest is None:
            run = []
            for slot in eligible:
                if slot in feasible and (not run
                                         or slot.start == run[-1].end):
                    run.append(slot)
                else:
                    run = [slot] if slot in feasible else []
                if len(run) >= need_slots:
                    earliest = run[-need_slots:]
                    break
        baseline_cost = self._cost(load, earliest or chosen)["cost"]
        return {
            "load": load.name, "uid": load.uid, "scheduled": True,
            "interruptible": load.interruptible,
            "start": chosen[0].start, "end": chosen[-1].end,
            "slots": [{"start": s.start,
                       "price_per_kwh": s.price_per_kwh,
                       "solar_w": s.solar_w} for s in chosen],
            **totals, "currency": self.currency,
            "baseline_cost": baseline_cost,
            "savings": round(baseline_cost - totals["cost"], 4),
            "solar_slots": sum(1 for s in chosen if s.solar_w > 0),
        }

    def schedule_many(self, loads: list[DeferrableLoad],
                      slots: list[Slot], *,
                      peak_cap_w: float | None = None) -> dict[str, Any]:
        """Priority-ordered; each landed load raises the baseline so
        later loads see the real remaining capacity."""
        working = list(slots)
        results = []
        for load in sorted(loads, key=lambda item: item.priority):
            result = self.schedule_load(load, working,
                                        peak_cap_w=peak_cap_w)
            results.append(result)
            if result["scheduled"]:
                starts = {s["start"] for s in result["slots"]}
                working = [
                    Slot(s.start, s.duration_min, s.price_per_kwh,
                         max(0.0, s.solar_w - load.power_w)
                         if s.start in starts else s.solar_w,
                         s.carbon_g_per_kwh,
                         s.baseline_w + (load.power_w
                                         if s.start in starts else 0.0))
                    for s in working]
        scheduled = [r for r in results if r["scheduled"]]
        return {"results": results,
                "scheduled": len(scheduled),
                "unscheduled": [r["load"] for r in results
                                if not r["scheduled"]],
                "total_cost": round(sum(r["cost"] for r in scheduled), 4),
                "total_savings": round(
                    sum(r["savings"] for r in scheduled), 4),
                "currency": self.currency}

    # ── battery (exact DP over discretized SoC) ──────────────────────
    def battery_plan(self, slots: list[Slot], *, capacity_kwh: float,
                     soc_kwh: float, reserve_kwh: float = 0.0,
                     charge_w: float = 3000.0,
                     discharge_w: float = 3000.0,
                     efficiency: float = 0.9,
                     step_kwh: float = 0.5) -> dict[str, Any]:
        """Cheapest charge / dearest discharge, reserve never crossed.

        DP state = SoC in ``step_kwh`` units; actions idle/charge/
        discharge bounded by power × slot length.  Discharge value is
        the slot price (avoided import); charge cost is the slot
        price (solar surplus discounts it).  Terminal SoC must be at
        least the starting SoC."""
        if capacity_kwh <= 0 or not slots:
            return {"planned": False, "reason": "no_battery_or_slots"}
        if not 0 < efficiency <= 1:
            raise ValueError("efficiency must be in (0, 1]")
        levels = int(capacity_kwh / step_kwh)
        reserve_level = int(reserve_kwh / step_kwh)
        start_level = min(levels, max(reserve_level,
                                      round(soc_kwh / step_kwh)))
        # dp[level] = (net_cost, actions tuple) — minimize cost.
        dp: dict[int, tuple[float, tuple[str, ...]]] = {
            start_level: (0.0, ())}
        for slot in slots:
            hours = slot.duration_min / 60.0
            max_charge = int(charge_w / 1000.0 * hours
                             * efficiency / step_kwh)
            max_discharge = int(discharge_w / 1000.0 * hours
                                / efficiency / step_kwh)
            nxt: dict[int, tuple[float, tuple[str, ...]]] = {}
            for level, (cost, actions) in dp.items():
                moves = [("idle", level, 0.0)]
                for steps in range(1, max_charge + 1):
                    if level + steps > levels:
                        break
                    grid_kwh = steps * step_kwh / efficiency
                    price = slot.effective_price(charge_w)
                    moves.append(("charge", level + steps,
                                  grid_kwh * price))
                for steps in range(1, max_discharge + 1):
                    if level - steps < reserve_level:
                        break
                    grid_kwh = steps * step_kwh * efficiency
                    moves.append(("discharge", level - steps,
                                  -grid_kwh * slot.price_per_kwh))
                for name, new_level, delta in moves:
                    candidate = (cost + delta, actions + (name,))
                    if new_level not in nxt \
                            or candidate[0] < nxt[new_level][0]:
                        nxt[new_level] = candidate
            dp = nxt
        feasible = {lvl: val for lvl, val in dp.items()
                    if lvl >= start_level}
        if not feasible:
            return {"planned": False, "reason": "reserve_unreachable"}
        end_level, (net_cost, actions) = min(
            feasible.items(), key=lambda kv: kv[1][0])
        plan = [{"start": slot.start, "action": action,
                 "price_per_kwh": slot.price_per_kwh}
                for slot, action in zip(slots, actions, strict=True)
                if action != "idle"]
        return {"planned": True, "actions": plan,
                "net_cost": round(net_cost, 4),
                "savings": round(-net_cost, 4),
                "currency": self.currency,
                "start_soc_kwh": round(start_level * step_kwh, 2),
                "end_soc_kwh": round(end_level * step_kwh, 2),
                "reserve_kwh": reserve_kwh}

    # ── demand response / setback / forecast ─────────────────────────
    @staticmethod
    def demand_response(devices: list[dict[str, Any]], *,
                        target_watts: float,
                        restore_stagger_min: float = 5.0
                        ) -> dict[str, Any]:
        """Shed to target at least comfort cost; restore staggered.

        ``devices``: uid/watts/critical/comfort_cost (owner-set, per
        shed event).  Greedy by comfort-per-watt; critical protected
        absolutely.  Restore order is reverse shed order, staggered,
        so inrush does not recreate the peak."""
        candidates = [d for d in devices
                      if not d.get("critical") and d.get("watts", 0) > 0]
        candidates.sort(key=lambda d: (
            float(d.get("comfort_cost", 1.0)) / float(d["watts"]),
            -float(d["watts"])))
        shed, saved, comfort = [], 0.0, 0.0
        for dev in candidates:
            if saved >= target_watts:
                break
            shed.append({"uid": dev["uid"], "watts": dev["watts"],
                         "room": dev.get("room", ""),
                         "comfort_cost": dev.get("comfort_cost", 1.0)})
            saved += float(dev["watts"])
            comfort += float(dev.get("comfort_cost", 1.0))
        restore = [{"uid": entry["uid"],
                    "restore_after_min": round(
                        i * restore_stagger_min, 1)}
                   for i, entry in enumerate(reversed(shed))]
        return {"target_watts": target_watts,
                "saved_watts": round(saved, 1),
                "met": saved >= target_watts, "shed": shed,
                "comfort_cost": round(comfort, 2), "restore": restore,
                "protected_critical": sorted(
                    d["uid"] for d in devices if d.get("critical"))}

    @staticmethod
    def away_setback_estimate(*, current_watts: float,
                              setback_watts: float, hours: float,
                              price_per_kwh: float) -> dict[str, Any]:
        saved_kwh = max(0.0, current_watts - setback_watts) \
            / 1000.0 * hours
        return {"saved_kwh": round(saved_kwh, 3),
                "saved_cost": round(saved_kwh * price_per_kwh, 4),
                "hours": hours}

    def hourly_profile(self, samples: list[tuple[float, float]]
                       ) -> dict[int, dict[str, Any]]:
        """Median watts per local hour from (ts, watts) samples."""
        by_hour: dict[int, list[float]] = {}
        for ts, watts in samples:
            hour = int(((ts + self.utc_offset_hours * 3600) % 86400)
                       // 3600)
            by_hour.setdefault(hour, []).append(watts)
        return {hour: {"median_watts": round(statistics.median(vals), 1),
                       "samples": len(vals)}
                for hour, vals in sorted(by_hour.items())}

    def forecast(self, samples: list[tuple[float, float]], *,
                 start: float, hours: int = 24) -> dict[str, Any]:
        profile = self.hourly_profile(samples)
        if not profile:
            return {"forecast": [], "reason": "no_samples"}
        overall = statistics.median(
            [entry["median_watts"] for entry in profile.values()])
        out = []
        for i in range(hours):
            ts = start + i * 3600.0
            hour = int(((ts + self.utc_offset_hours * 3600) % 86400)
                       // 3600)
            entry = profile.get(hour)
            out.append({"start": ts, "hour": hour,
                        "expected_watts": entry["median_watts"]
                        if entry else round(overall, 1),
                        "basis": "hour_median" if entry else "overall"})
        return {"forecast": out,
                "expected_kwh": round(
                    sum(e["expected_watts"] for e in out) / 1000.0, 3),
                "profile_hours": sorted(profile)}
