"""Energy arbitrage — import/export spread, degradation, V2G (W35).

Wave 32's ``battery_plan`` charged cheap and discharged dear against
one price.  Real tariffs (Octopus Agile/Flux, Tibber, feed-in
schemes) have *two* prices: importing costs more than exporting
earns, solar surplus has an opportunity cost (export it or store
it), cycling wears the battery, the grid connection caps both
directions, prices go negative, and an EV must leave with enough
charge whatever the market did.  Optimizing against one price
over-cycles the battery and books phantom profit.

Exact DP over discretized SoC, like Wave 32, with honest flows:

* charge input comes from solar surplus first — priced at its
  forgone export value, except the share that would have been
  curtailed (export cap) which is genuinely free — then grid import
  within the import cap (baseline load already occupies some);
* discharge delivered offsets home import first (value = import
  price), exports the rest within the export cap (value = export
  price), and is never dumped: a transition that would waste energy
  is infeasible, not free;
* degradation is priced per kWh of throughput, so a spread thinner
  than wear + efficiency losses correctly yields *no trade*
  (``no_profitable_spread``, idle plan) instead of cycling for a
  loss dressed as activity;
* an equivalent-full-cycle budget is enforced by penalty search
  (raise the internal wear price until the plan respects it);
* reserve floor and terminal SoC (no borrowing tomorrow) as Wave 32;
* EV/V2G: a departure slot + required SoC prunes the DP — the car
  leaves charged, arbitrage happens only with the slack;
* optional carbon price folds grid carbon into the same objective.

Pure functions over slots; executing a plan against a real inverter
is owner policy + live hardware, owed and never claimed here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .energy_opt import Slot

__all__ = ["EnergyArbitrage", "MarketSlot"]


@dataclass(frozen=True)
class MarketSlot:
    start: float
    duration_min: float = 30.0
    import_price_per_kwh: float = 0.0
    export_price_per_kwh: float = 0.0
    solar_w: float = 0.0        # surplus after baseline self-use
    baseline_w: float = 0.0     # home load the battery can offset
    carbon_g_per_kwh: float = 0.0

    @property
    def end(self) -> float:
        return self.start + self.duration_min * 60.0

    @classmethod
    def from_slot(cls, slot: Slot, *, export_price: float | None = None,
                  export_ratio: float = 0.5) -> MarketSlot:
        return cls(
            start=slot.start, duration_min=slot.duration_min,
            import_price_per_kwh=slot.price_per_kwh,
            export_price_per_kwh=(slot.price_per_kwh * export_ratio
                                  if export_price is None
                                  else export_price),
            solar_w=slot.solar_w, baseline_w=slot.baseline_w,
            carbon_g_per_kwh=slot.carbon_g_per_kwh)


class EnergyArbitrage:
    def __init__(self, *, currency: str = "USD") -> None:
        self.currency = currency

    # ── one slot's flow economics ────────────────────────────────────
    @staticmethod
    def _flows(slot: MarketSlot, *, stored_delta_kwh: float,
               efficiency: float, import_cap_w: float | None,
               export_cap_w: float | None, allow_export: bool,
               carbon_price_per_kg: float) -> dict[str, Any] | None:
        """Cost + flows for storing/removing ``stored_delta_kwh``
        (signed) in one slot, or None if caps make it infeasible."""
        hours = slot.duration_min / 60.0
        solar_kwh = max(0.0, slot.solar_w) / 1000.0 * hours
        export_cap_kwh = (float("inf") if export_cap_w is None
                          else export_cap_w / 1000.0 * hours)
        carbon_per_kwh = slot.carbon_g_per_kwh / 1000.0 \
            * carbon_price_per_kg
        out = {"grid_import_kwh": 0.0, "solar_kwh": 0.0,
               "solar_curtailed_avoided_kwh": 0.0,
               "home_offset_kwh": 0.0, "export_kwh": 0.0,
               "cost": 0.0}
        if stored_delta_kwh > 0:  # charge
            needed = stored_delta_kwh / efficiency
            solar_used = min(needed, solar_kwh)
            # Solar that could not have been exported is free; the
            # rest costs its forgone export price.
            curtailed = max(0.0, solar_kwh - export_cap_kwh)
            free = min(solar_used, curtailed)
            out["solar_kwh"] = solar_used
            out["solar_curtailed_avoided_kwh"] = free
            out["cost"] += (solar_used - free) \
                * slot.export_price_per_kwh
            grid = needed - solar_used
            if grid > 1e-12:
                if import_cap_w is not None:
                    headroom_w = max(
                        0.0, import_cap_w
                        - max(0.0, slot.baseline_w - slot.solar_w))
                    if grid > headroom_w / 1000.0 * hours + 1e-9:
                        return None
                out["grid_import_kwh"] = grid
                out["cost"] += grid * (slot.import_price_per_kwh
                                       + carbon_per_kwh)
        elif stored_delta_kwh < 0:  # discharge
            delivered = -stored_delta_kwh * efficiency
            deficit_kwh = max(0.0, slot.baseline_w - slot.solar_w) \
                / 1000.0 * hours
            offset = min(delivered, deficit_kwh)
            rest = delivered - offset
            solar_exporting = min(solar_kwh, export_cap_kwh)
            export_room = max(0.0, export_cap_kwh - solar_exporting) \
                if allow_export else 0.0
            exported = min(rest, export_room)
            if rest - exported > 1e-9:
                return None  # never dump energy to fake a cycle
            out["home_offset_kwh"] = offset
            out["export_kwh"] = exported
            out["cost"] -= offset * (slot.import_price_per_kwh
                                     + carbon_per_kwh)
            out["cost"] -= exported * slot.export_price_per_kwh
        return out

    # ── DP ───────────────────────────────────────────────────────────
    def plan(self, slots: list[MarketSlot], *, capacity_kwh: float,
             soc_kwh: float, reserve_kwh: float = 0.0,
             charge_w: float = 3000.0, discharge_w: float = 3000.0,
             efficiency: float = 0.9, step_kwh: float = 0.5,
             degradation_per_kwh: float = 0.0,
             max_cycles: float | None = None,
             import_cap_w: float | None = None,
             export_cap_w: float | None = None,
             allow_export: bool = True,
             carbon_price_per_kg: float = 0.0,
             departure_index: int | None = None,
             departure_soc_kwh: float | None = None,
             terminal_soc_kwh: float | None = None) -> dict[str, Any]:
        if capacity_kwh <= 0 or not slots:
            return {"planned": False, "reason": "no_battery_or_slots"}
        if not 0 < efficiency <= 1:
            raise ValueError("efficiency must be in (0, 1]")
        if step_kwh <= 0:
            raise ValueError("step_kwh must be positive")
        if departure_index is not None and not (
                0 <= departure_index <= len(slots)):
            raise ValueError("departure_index out of range")
        penalty = 0.0
        result = self._dp(
            slots, capacity_kwh=capacity_kwh, soc_kwh=soc_kwh,
            reserve_kwh=reserve_kwh, charge_w=charge_w,
            discharge_w=discharge_w, efficiency=efficiency,
            step_kwh=step_kwh,
            wear_per_kwh=degradation_per_kwh,
            import_cap_w=import_cap_w, export_cap_w=export_cap_w,
            allow_export=allow_export,
            carbon_price_per_kg=carbon_price_per_kg,
            departure_index=departure_index,
            departure_soc_kwh=departure_soc_kwh,
            terminal_soc_kwh=terminal_soc_kwh)
        if not result.get("planned"):
            return result
        # Cycle budget via penalty search: raise the internal wear
        # price until the optimizer itself chooses fewer cycles.
        tries = 0
        while max_cycles is not None \
                and result["equivalent_full_cycles"] > max_cycles \
                and tries < 24:
            penalty = max(0.01, penalty * 2) if penalty else 0.01
            candidate = self._dp(
                slots, capacity_kwh=capacity_kwh, soc_kwh=soc_kwh,
                reserve_kwh=reserve_kwh, charge_w=charge_w,
                discharge_w=discharge_w, efficiency=efficiency,
                step_kwh=step_kwh,
                wear_per_kwh=degradation_per_kwh + penalty,
                import_cap_w=import_cap_w, export_cap_w=export_cap_w,
                allow_export=allow_export,
                carbon_price_per_kg=carbon_price_per_kg,
                departure_index=departure_index,
                departure_soc_kwh=departure_soc_kwh,
                terminal_soc_kwh=terminal_soc_kwh)
            if not candidate.get("planned"):
                break
            result = candidate
            tries += 1
        # Re-price the chosen plan at the true wear cost: the penalty
        # is a search device, not money.
        if penalty:
            result["net_cost"] = round(
                result["net_cost"]
                - penalty * result["throughput_kwh"], 4)
            result["savings"] = round(-result["net_cost"], 4)
            result["cycle_penalty_applied"] = round(penalty, 4)
        result["max_cycles"] = max_cycles
        result["within_cycle_budget"] = (
            max_cycles is None
            or result["equivalent_full_cycles"] <= max_cycles + 1e-9)
        forced = (departure_soc_kwh is not None
                  and departure_soc_kwh > soc_kwh + 1e-9) or (
                      terminal_soc_kwh is not None
                      and terminal_soc_kwh > soc_kwh + 1e-9)
        if result["net_cost"] >= -1e-9 and not forced:
            return {"planned": True, "actions": [],
                    "reason": "no_profitable_spread",
                    "net_cost": 0.0, "savings": 0.0,
                    "gross_savings": 0.0, "degradation_cost": 0.0,
                    "equivalent_full_cycles": 0.0,
                    "throughput_kwh": 0.0,
                    "grid_import_kwh": 0.0, "export_kwh": 0.0,
                    "solar_charged_kwh": 0.0,
                    "solar_curtailed_avoided_kwh": 0.0,
                    "home_offset_kwh": 0.0,
                    "start_soc_kwh": round(soc_kwh, 2),
                    "end_soc_kwh": round(soc_kwh, 2),
                    "reserve_kwh": reserve_kwh,
                    "currency": self.currency,
                    "max_cycles": max_cycles,
                    "within_cycle_budget": True}
        return result

    def _dp(self, slots: list[MarketSlot], **kw: Any) -> dict[str, Any]:
        capacity = kw["capacity_kwh"]
        step = kw["step_kwh"]
        efficiency = kw["efficiency"]
        levels = int(capacity / step)
        reserve_level = int(kw["reserve_kwh"] / step)
        start_level = min(levels, max(0, round(kw["soc_kwh"] / step)))
        terminal = kw["terminal_soc_kwh"]
        terminal_level = start_level if terminal is None else min(
            levels, max(0, round(terminal / step)))
        departure_index = kw["departure_index"]
        departure_level = None
        if departure_index is not None \
                and kw["departure_soc_kwh"] is not None:
            departure_level = min(
                levels, max(0, round(kw["departure_soc_kwh"] / step)))
        # dp[level] = (cost, actions tuple of signed steps)
        dp: dict[int, tuple[float, tuple[int, ...]]] = {
            start_level: (0.0, ())}
        for index, slot in enumerate(slots):
            if departure_level is not None \
                    and index == departure_index:
                dp = {lvl: val for lvl, val in dp.items()
                      if lvl >= departure_level}
                if not dp:
                    return {"planned": False,
                            "reason": "departure_soc_unreachable"}
            hours = slot.duration_min / 60.0
            gone = departure_index is not None \
                and index >= departure_index
            max_charge = 0 if gone else int(
                kw["charge_w"] / 1000.0 * hours * efficiency / step)
            max_discharge = 0 if gone else int(
                kw["discharge_w"] / 1000.0 * hours / efficiency / step)
            nxt: dict[int, tuple[float, tuple[int, ...]]] = {}
            for level, (cost, actions) in dp.items():
                for delta in range(-max_discharge, max_charge + 1):
                    new_level = level + delta
                    if new_level < 0 or new_level > levels:
                        continue
                    if delta < 0 and new_level < reserve_level:
                        continue  # reserve floor is absolute
                    flows = self._flows(
                        slot, stored_delta_kwh=delta * step,
                        efficiency=efficiency,
                        import_cap_w=kw["import_cap_w"],
                        export_cap_w=kw["export_cap_w"],
                        allow_export=kw["allow_export"],
                        carbon_price_per_kg=kw["carbon_price_per_kg"])
                    if flows is None:
                        continue
                    wear = abs(delta) * step * kw["wear_per_kwh"]
                    candidate = (cost + flows["cost"] + wear,
                                 actions + (delta,))
                    if new_level not in nxt \
                            or candidate[0] < nxt[new_level][0]:
                        nxt[new_level] = candidate
            dp = nxt
            if not dp:
                return {"planned": False, "reason": "no_feasible_plan"}
        if departure_level is not None \
                and departure_index == len(slots):
            dp = {lvl: val for lvl, val in dp.items()
                  if lvl >= departure_level}
        feasible = {lvl: val for lvl, val in dp.items()
                    if lvl >= terminal_level}
        if not feasible:
            return {"planned": False, "reason": "terminal_soc_unreachable"}
        end_level, (net_cost, deltas) = min(
            feasible.items(), key=lambda kv: kv[1][0])
        # Replay for honest flow totals at the true wear price split.
        totals = {"grid_import_kwh": 0.0, "export_kwh": 0.0,
                  "solar_charged_kwh": 0.0,
                  "solar_curtailed_avoided_kwh": 0.0,
                  "home_offset_kwh": 0.0}
        actions = []
        level = start_level
        discharge_stored = 0.0
        for slot, delta in zip(slots, deltas, strict=True):
            flows = self._flows(
                slot, stored_delta_kwh=delta * step,
                efficiency=efficiency,
                import_cap_w=kw["import_cap_w"],
                export_cap_w=kw["export_cap_w"],
                allow_export=kw["allow_export"],
                carbon_price_per_kg=kw["carbon_price_per_kg"]) or {}
            totals["grid_import_kwh"] += flows.get("grid_import_kwh", 0)
            totals["export_kwh"] += flows.get("export_kwh", 0)
            totals["solar_charged_kwh"] += flows.get("solar_kwh", 0)
            totals["solar_curtailed_avoided_kwh"] += flows.get(
                "solar_curtailed_avoided_kwh", 0)
            totals["home_offset_kwh"] += flows.get("home_offset_kwh", 0)
            level += delta
            if delta:
                if delta < 0:
                    discharge_stored += -delta * step
                actions.append({
                    "start": slot.start,
                    "action": "charge" if delta > 0 else "discharge",
                    "stored_kwh": round(abs(delta) * step, 3),
                    "soc_after_kwh": round(level * step, 2),
                    "import_price_per_kwh":
                        slot.import_price_per_kwh,
                    "export_price_per_kwh":
                        slot.export_price_per_kwh,
                    "grid_import_kwh": round(
                        flows.get("grid_import_kwh", 0), 3),
                    "export_kwh": round(flows.get("export_kwh", 0), 3),
                    "home_offset_kwh": round(
                        flows.get("home_offset_kwh", 0), 3),
                    "solar_kwh": round(flows.get("solar_kwh", 0), 3)})
        throughput = sum(abs(d) for d in deltas) * step
        degradation = throughput * kw["wear_per_kwh"]
        return {"planned": True, "actions": actions,
                "net_cost": round(net_cost, 4),
                "savings": round(-net_cost, 4),
                "gross_savings": round(-net_cost + degradation, 4),
                "degradation_cost": round(degradation, 4),
                "equivalent_full_cycles": round(
                    discharge_stored / capacity, 4) if capacity else 0.0,
                "throughput_kwh": round(throughput, 3),
                **{k: round(v, 3) for k, v in totals.items()},
                "start_soc_kwh": round(start_level * step, 2),
                "end_soc_kwh": round(end_level * step, 2),
                "reserve_kwh": kw["reserve_kwh"],
                "currency": self.currency}

    # ── EV / strategy comparison ─────────────────────────────────────
    def ev_v2g_plan(self, slots: list[MarketSlot], *,
                    departure_index: int, departure_soc_kwh: float,
                    **kw: Any) -> dict[str, Any]:
        """Vehicle-to-home/grid with a hard departure SoC: arbitrage
        only with the slack above what the trip needs."""
        result = self.plan(slots, departure_index=departure_index,
                           departure_soc_kwh=departure_soc_kwh, **kw)
        result["departure_index"] = departure_index
        result["departure_soc_kwh"] = departure_soc_kwh
        return result

    def compare_strategies(self, slots: list[MarketSlot],
                           **kw: Any) -> dict[str, Any]:
        """Idle vs self-consumption-only vs full arbitrage, same
        battery, same wear price — the export decision as data."""
        idle = {"savings": 0.0, "equivalent_full_cycles": 0.0}
        self_use = self.plan(slots, allow_export=False, **kw)
        full = self.plan(slots, allow_export=True, **kw)
        def brief(result: dict[str, Any]) -> dict[str, Any]:
            return {"savings": result.get("savings", 0.0),
                    "equivalent_full_cycles": result.get(
                        "equivalent_full_cycles", 0.0),
                    "export_kwh": result.get("export_kwh", 0.0),
                    "reason": result.get("reason", "")}
        strategies = {"idle": idle, "self_consumption": brief(self_use),
                      "arbitrage": brief(full)}
        best = max(strategies, key=lambda k: strategies[k]["savings"])
        return {"strategies": strategies, "best": best,
                "currency": self.currency}
