"""Device health — fleet condition, prediction, maintenance (Wave 32).

Wave 27 registry knew ``available`` and ``stale``; nothing graded a
device, predicted a battery death, noticed flapping, or turned any of
it into a maintenance list.  Benchmarks: HA diagnostics, SmartThings
device health, Aqara/Philips Hue battery + signal reporting, Matter
basic-information + power-source clusters.

Model: timestamped telemetry observations per uid (battery, RSSI/LQI,
availability, errors, firmware) fused with the registry record
(last_seen, routes, firmware).  Assessment is a 0–100 score with
*named deductions* — never a bare number the owner cannot interrogate
— plus a grade and status.  No data is ``unknown``, not ``healthy``:
a device nobody has heard from does not get a clean bill.

Prediction is honest linear extrapolation: battery drain rate from
observations (least squares), days-to-critical with the sample count
attached; one reading predicts nothing.  Flapping (availability
transitions in a window) and error rate are first-class signals —
a device that answers half the time is worse than one cleanly off,
because automations trust it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["DeviceHealthMonitor", "version_tuple"]


def version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for chunk in str(version).replace("-", ".").split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


@dataclass
class _Observation:
    at: float
    battery_pct: float | None = None
    rssi_dbm: float | None = None
    lqi: float | None = None
    available: bool | None = None
    error: str = ""
    firmware: str = ""


@dataclass
class DeviceHealthMonitor:
    clock: Any = None
    stale_s: float = 900.0
    battery_warn_pct: float = 30.0
    battery_critical_pct: float = 15.0
    flap_window_s: float = 3600.0
    flap_threshold: int = 4
    #: uid or model -> latest known firmware (owner/feed supplied;
    #: never guessed — absent means "unknown", not "current").
    firmware_latest: dict[str, str] = field(default_factory=dict)
    _obs: dict[str, list[_Observation]] = field(default_factory=dict)

    def _now(self, now: float | None) -> float:
        return (self.clock or time.time)() if now is None else now

    # ── ingest ───────────────────────────────────────────────────────
    def observe(self, uid: str, *, now: float | None = None,
                battery_pct: float | None = None,
                rssi_dbm: float | None = None,
                lqi: float | None = None,
                available: bool | None = None, error: str = "",
                firmware: str = "") -> None:
        at = self._now(now)
        series = self._obs.setdefault(uid, [])
        series.append(_Observation(at, battery_pct, rssi_dbm, lqi,
                                   available, error, firmware))
        series.sort(key=lambda o: o.at)
        del series[:-200]  # bounded history per device

    def observe_records(self, records: list[dict[str, Any]], *,
                        now: float | None = None) -> int:
        """Pull telemetry out of registry record state dicts."""
        count = 0
        for rec in records:
            state = rec.get("state", {})
            battery = _first(state, ("battery_pct", "battery",
                                     "battery_level"))
            rssi = _first(state, ("rssi_dbm", "rssi", "signal_dbm"))
            lqi = _first(state, ("lqi", "link_quality"))
            if battery is None and rssi is None and lqi is None \
                    and not rec.get("firmware"):
                continue
            # Status/tick call this repeatedly; identical telemetry
            # within an hour is one observation, not new evidence
            # (duplicates would flatten the battery-drain slope).
            at = self._now(now)
            series = self._obs.get(rec["uid"], [])
            if series and at - series[-1].at < 3600 \
                    and series[-1].battery_pct == battery \
                    and series[-1].rssi_dbm == rssi \
                    and series[-1].available == rec.get("available"):
                continue
            self.observe(rec["uid"], now=now, battery_pct=battery,
                         rssi_dbm=rssi, lqi=lqi,
                         available=rec.get("available"),
                         firmware=rec.get("firmware", ""))
            count += 1
        return count

    # ── signals ──────────────────────────────────────────────────────
    def battery_forecast(self, uid: str) -> dict[str, Any] | None:
        points = [(o.at, o.battery_pct) for o in self._obs.get(uid, [])
                  if o.battery_pct is not None]
        if len(points) < 2:
            return None
        # Least-squares slope (pct per day).
        n = len(points)
        mean_t = sum(p[0] for p in points) / n
        mean_b = sum(p[1] for p in points) / n
        denom = sum((p[0] - mean_t) ** 2 for p in points)
        if denom == 0:
            return None
        slope = sum((p[0] - mean_t) * (p[1] - mean_b)
                    for p in points) / denom * 86400.0
        current = points[-1][1]
        days = None
        if slope < -0.01:
            days = max(0.0, (current - self.battery_critical_pct)
                       / -slope)
        return {"current_pct": current,
                "drain_pct_per_day": round(-slope, 3),
                "days_to_critical": round(days, 1)
                if days is not None else None,
                "samples": n}

    def _flaps(self, uid: str, now: float) -> int:
        states = [o.available for o in self._obs.get(uid, [])
                  if o.available is not None
                  and now - o.at <= self.flap_window_s]
        return sum(1 for a, b in zip(states, states[1:], strict=False)
                   if a != b)

    def _error_rate(self, uid: str) -> float | None:
        series = self._obs.get(uid, [])[-20:]
        if len(series) < 4:
            return None
        return sum(1 for o in series if o.error) / len(series)

    # ── assessment ───────────────────────────────────────────────────
    def assess(self, record: dict[str, Any], *,
               now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        uid = record["uid"]
        series = self._obs.get(uid, [])
        deductions: list[dict[str, Any]] = []

        def deduct(points: float, kind: str, detail: str) -> None:
            deductions.append({"kind": kind, "points": points,
                               "detail": detail})

        last_seen = float(record.get("last_seen") or 0)
        age = now - last_seen if last_seen else None
        if record.get("available") is False:
            deduct(40, "unavailable", "backend reports unavailable")
        if age is None:
            deduct(20, "never_seen", "no last_seen recorded")
        elif age > self.stale_s * 4:
            deduct(35, "long_stale", f"not seen for {int(age)}s")
        elif age > self.stale_s:
            deduct(15, "stale", f"not seen for {int(age)}s")
        forecast = self.battery_forecast(uid)
        battery = forecast["current_pct"] if forecast else _first(
            record.get("state", {}), ("battery_pct", "battery"))
        if battery is not None:
            if battery <= self.battery_critical_pct:
                deduct(30, "battery_critical", f"battery {battery}%")
            elif battery <= self.battery_warn_pct:
                deduct(15, "battery_low", f"battery {battery}%")
            if forecast and forecast["days_to_critical"] is not None \
                    and forecast["days_to_critical"] < 14 \
                    and battery > self.battery_warn_pct:
                deduct(10, "battery_draining_fast",
                       f"~{forecast['days_to_critical']}d to critical")
        rssi = next((o.rssi_dbm for o in reversed(series)
                     if o.rssi_dbm is not None), None)
        if rssi is None:
            rssi = _first(record.get("state", {}), ("rssi_dbm", "rssi"))
        if rssi is not None:
            if rssi < -85:
                deduct(20, "signal_very_weak", f"RSSI {rssi} dBm")
            elif rssi < -75:
                deduct(10, "signal_weak", f"RSSI {rssi} dBm")
        lqi = next((o.lqi for o in reversed(series)
                    if o.lqi is not None), None)
        if lqi is not None and lqi < 80:
            deduct(10, "link_quality_low", f"LQI {lqi}")
        flaps = self._flaps(uid, now)
        if flaps >= self.flap_threshold:
            deduct(20, "flapping",
                   f"{flaps} availability flips in "
                   f"{int(self.flap_window_s)}s")
        error_rate = self._error_rate(uid)
        if error_rate is not None and error_rate > 0.25:
            deduct(20, "error_rate_high",
                   f"{int(error_rate * 100)}% of recent ops failed")
        elif error_rate:
            deduct(8, "errors_present",
                   f"{int(error_rate * 100)}% of recent ops failed")
        firmware = record.get("firmware", "")
        latest = self.firmware_latest.get(uid) \
            or self.firmware_latest.get(record.get("model", ""))
        firmware_status = "unknown"
        if firmware and latest:
            if version_tuple(firmware) < version_tuple(latest):
                firmware_status = "outdated"
                deduct(8, "firmware_outdated",
                       f"{firmware} < {latest}")
            else:
                firmware_status = "current"
        routes = record.get("routes", [])
        if routes and not any(r.get("local") for r in routes):
            deduct(5, "cloud_only_route",
                   "no local route; dies with the internet")
        if len(routes) == 1:
            deduct(3, "single_route", "one route, no failover")
        score = max(0.0, 100.0 - sum(d["points"] for d in deductions))
        has_data = bool(series) or age is not None
        status = ("unknown" if not has_data else
                  "critical" if score < 50 else
                  "degraded" if score < 85 else "healthy")
        grade = ("?" if status == "unknown" else
                 "A" if score >= 90 else "B" if score >= 75 else
                 "C" if score >= 60 else "D" if score >= 40 else "F")
        return {"uid": uid, "name": record.get("name", ""),
                "type": record.get("type", ""),
                "room": record.get("room", ""),
                "score": round(score), "grade": grade, "status": status,
                "deductions": deductions, "battery": forecast,
                "rssi_dbm": rssi, "flaps": flaps,
                "error_rate": error_rate,
                "firmware": firmware or None,
                "firmware_status": firmware_status,
                "last_seen_age_s": round(age) if age is not None else None,
                "observations": len(series)}

    def fleet(self, records: list[dict[str, Any]], *,
              now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        assessed = [self.assess(r, now=now) for r in records]
        counts: dict[str, int] = {}
        for entry in assessed:
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        tasks = []
        for entry in assessed:
            for deduction in entry["deductions"]:
                if deduction["kind"] in (
                        "battery_critical", "battery_low",
                        "battery_draining_fast"):
                    due = (entry["battery"] or {}).get(
                        "days_to_critical")
                    tasks.append({
                        "uid": entry["uid"], "task": "replace_battery",
                        "priority": "critical" if deduction["kind"]
                        == "battery_critical" else "soon",
                        "due_in_days": due,
                        "detail": deduction["detail"]})
                elif deduction["kind"] == "firmware_outdated":
                    tasks.append({"uid": entry["uid"],
                                  "task": "update_firmware",
                                  "priority": "soon", "due_in_days": None,
                                  "detail": deduction["detail"]})
                elif deduction["kind"] in ("flapping", "long_stale",
                                           "unavailable",
                                           "signal_very_weak"):
                    tasks.append({"uid": entry["uid"],
                                  "task": "inspect_device",
                                  "priority": "soon", "due_in_days": None,
                                  "detail": deduction["detail"]})
        # One task per (uid, task), critical first.
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        for task in tasks:
            key = (task["uid"], task["task"])
            if key not in seen or task["priority"] == "critical":
                seen[key] = task
        ordered_tasks = sorted(
            seen.values(),
            key=lambda t: (t["priority"] != "critical",
                           t["due_in_days"] is None,
                           t["due_in_days"] or 0))
        worst = sorted(assessed, key=lambda e: e["score"])[:5]
        return {"devices": len(assessed), "counts": counts,
                "mean_score": round(
                    sum(e["score"] for e in assessed) / len(assessed))
                if assessed else None,
                "worst": worst, "assessments": assessed,
                "maintenance": ordered_tasks}


def _first(state: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = state.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None
