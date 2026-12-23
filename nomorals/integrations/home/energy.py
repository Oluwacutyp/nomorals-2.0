"""Energy — metering, tariffs, budgets, load shedding (Wave 27).

Audit gap: WeMo Insight / Z-Wave meter readings were readable raw
state and nothing else — no kWh integration, no per-room/home
aggregation, no tariff costing, no budget alerts, no vampire-load or
spike detection, no load-shed planning (HA Energy dashboard, Sense,
Emporia, Alexa Energy, Google Home energy all cover parts of this).

Model: timestamped power samples (watts) per device uid; energy is
the trapezoidal integral between samples (a sample-and-hold guess
overstates spiky loads).  Tariffs are hour windows (peak/off-peak,
wrapping midnight); cost is integrated per segment at the segment
midpoint's rate.  Everything is a pure function of recorded samples
plus an injected clock — no transport, fully testable offline.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any

__all__ = ["EnergyLedger", "Tariff"]


@dataclass(frozen=True)
class Tariff:
    """One rate window in local hours; ``end <= start`` wraps midnight."""

    name: str
    start_hour: float
    end_hour: float
    price_per_kwh: float

    def covers(self, hour: float) -> bool:
        if self.start_hour <= self.end_hour:
            return self.start_hour <= hour < self.end_hour
        return hour >= self.start_hour or hour < self.end_hour


class EnergyLedger:
    def __init__(self, *, tariffs: list[Tariff] | None = None,
                 currency: str = "USD", clock: Any = None,
                 utc_offset_hours: float = 0.0) -> None:
        self.tariffs = tariffs or [Tariff("flat", 0, 24, 0.0)]
        self.currency = currency
        self._clock = clock or time.time
        self._offset = utc_offset_hours * 3600.0
        self._samples: dict[str, list[tuple[float, float]]] = {}
        self._rooms: dict[str, str] = {}
        self._critical: set[str] = set()

    # ── ingest ───────────────────────────────────────────────────────
    def record(self, uid: str, watts: float, *,
               now: float | None = None, room: str = "",
               critical: bool = False) -> None:
        ts = self._clock() if now is None else now
        series = self._samples.setdefault(uid, [])
        series.append((ts, max(0.0, float(watts))))
        series.sort()
        if room:
            self._rooms[uid] = room
        if critical:
            self._critical.add(uid)

    def latest_watts(self, uid: str) -> float | None:
        series = self._samples.get(uid)
        return series[-1][1] if series else None

    # ── integration ──────────────────────────────────────────────────
    def _segments(self, uid: str, start: float, end: float):
        series = [(ts, w) for ts, w in self._samples.get(uid, [])
                  if start <= ts <= end]
        for (t0, w0), (t1, w1) in zip(series, series[1:], strict=False):
            if t1 > t0:
                yield t0, t1, (w0 + w1) / 2.0  # trapezoid mean watts

    def kwh(self, uid: str, *, start: float = 0.0,
            end: float | None = None) -> float:
        end = self._clock() if end is None else end
        return sum(w * (t1 - t0) / 3_600_000.0
                   for t0, t1, w in self._segments(uid, start, end))

    def _rate_at(self, ts: float) -> Tariff:
        hour = ((ts + self._offset) % 86400) / 3600.0
        for tariff in self.tariffs:
            if tariff.covers(hour):
                return tariff
        return self.tariffs[-1]

    def cost(self, uid: str, *, start: float = 0.0,
             end: float | None = None) -> dict[str, Any]:
        end = self._clock() if end is None else end
        by_tariff: dict[str, float] = {}
        total = 0.0
        for t0, t1, w in self._segments(uid, start, end):
            tariff = self._rate_at((t0 + t1) / 2.0)
            amount = w * (t1 - t0) / 3_600_000.0 * tariff.price_per_kwh
            by_tariff[tariff.name] = by_tariff.get(tariff.name, 0.0) + amount
            total += amount
        return {"uid": uid, "kwh": round(self.kwh(uid, start=start,
                                                  end=end), 6),
                "cost": round(total, 6), "currency": self.currency,
                "by_tariff": {k: round(v, 6)
                              for k, v in sorted(by_tariff.items())}}

    # ── aggregation ──────────────────────────────────────────────────
    def summary(self, *, start: float = 0.0,
                end: float | None = None,
                budget_kwh: float | None = None) -> dict[str, Any]:
        end = self._clock() if end is None else end
        devices, rooms = {}, {}
        total_kwh = total_cost = 0.0
        for uid in sorted(self._samples):
            entry = self.cost(uid, start=start, end=end)
            entry["room"] = self._rooms.get(uid, "")
            entry["current_watts"] = self.latest_watts(uid)
            devices[uid] = entry
            total_kwh += entry["kwh"]
            total_cost += entry["cost"]
            room = entry["room"] or "(unassigned)"
            agg = rooms.setdefault(room, {"kwh": 0.0, "cost": 0.0})
            agg["kwh"] = round(agg["kwh"] + entry["kwh"], 6)
            agg["cost"] = round(agg["cost"] + entry["cost"], 6)
        out: dict[str, Any] = {
            "kwh": round(total_kwh, 6), "cost": round(total_cost, 6),
            "currency": self.currency,
            "current_watts": round(sum(
                w for w in (self.latest_watts(u) for u in self._samples)
                if w is not None), 3),
            "devices": devices, "rooms": rooms}
        if budget_kwh is not None:
            out["budget"] = {
                "budget_kwh": budget_kwh,
                "used_fraction": round(total_kwh / budget_kwh, 4)
                if budget_kwh else 0.0,
                "over_budget": total_kwh > budget_kwh,
                "alert": total_kwh > 0.8 * budget_kwh}
        return out

    # ── insight ──────────────────────────────────────────────────────
    def anomalies(self, *, vampire_watts: float = 5.0,
                  spike_factor: float = 4.0) -> list[dict[str, Any]]:
        """Always-on (vampire) loads and spikes vs the device median."""
        out = []
        for uid, series in sorted(self._samples.items()):
            watts = [w for _, w in series]
            if len(watts) >= 3 and min(watts) >= vampire_watts:
                out.append({"uid": uid, "kind": "always_on",
                            "min_watts": min(watts),
                            "room": self._rooms.get(uid, "")})
            if len(watts) >= 4:
                median = statistics.median(watts)
                if median > 0 and max(watts) > spike_factor * median:
                    out.append({"uid": uid, "kind": "spike",
                                "max_watts": max(watts),
                                "median_watts": median})
        return out

    def load_shed_plan(self, *, target_watts: float) -> dict[str, Any]:
        """Rank non-critical loads to shed to reach ``target_watts``
        of savings.  Critical loads (fridge, medical, network) are
        never proposed — shedding is a plan for the owner/automation
        to approve, not an actuation."""
        candidates = sorted(
            ((self.latest_watts(u) or 0.0, u) for u in self._samples
             if u not in self._critical),
            reverse=True)
        shed, saved = [], 0.0
        for watts, uid in candidates:
            if saved >= target_watts:
                break
            if watts <= 0:
                continue
            shed.append({"uid": uid, "watts": watts,
                         "room": self._rooms.get(uid, "")})
            saved += watts
        return {"target_watts": target_watts, "saved_watts": round(saved, 3),
                "met": saved >= target_watts, "shed": shed,
                "protected_critical": sorted(self._critical)}
