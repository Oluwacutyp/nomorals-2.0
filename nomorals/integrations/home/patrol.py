"""Away security patrol — armed modes, corroborated intrusion,
coverage (Wave 35).

Wave 32 armed the *away plan* (locks, setback) and watchdogs flagged
a garage left open, but nothing patrolled: no armed state, no entry/
exit delay, no sensor-event classification, no difference between a
cat tripping one motion sensor and a door opening followed by motion
in the hall.  Benchmarks: HA alarm_control_panel + Alarmo, Ring/
SimpliSafe armed modes + entry delay, Alexa Guard, Nest Secure
pathlight/deterrence, SmartThings Home Monitor.

Model (plans as data; execution through the hub's gated control):

* Armed modes ``away`` / ``vacation`` / ``night`` / disarmed.  Night
  arms the perimeter (contacts, glass, cameras outside) while
  interior motion is expected — the household is home asleep.
  Hazards (smoke/CO/leak) alarm in *every* mode, disarmed included:
  fire does not wait for arming.
* Exit delay (arming completes after the owner leaves) and entry
  delay (a perimeter contact starts a countdown a legitimate return
  can disarm inside; interior motion during entry delay does not
  instantly alarm, motion *without* an entry event does).
* Corroboration: one interior motion = ``suspicious`` (snapshot +
  notify, no siren); motion in two zones with no entry event, a
  second perimeter breach, or a camera person detection =
  ``confirmed`` intrusion (lights, siren plan, notify).  Interior
  motion during entry delay is a *follower zone* — the legitimate
  return walking in — and only alarms when the delay expires
  undisarmed.  A single flaky sensor cannot wake the street; a real
  entry cannot hide behind "only one sensor fired".
* Bypass is owner-only, per sensor, expiring, reasoned — and a noisy
  sensor earns a *suggestion*, never an automatic bypass: Devon does
  not learn to ignore a door.
* ``patrol_sweep`` over registry records: unlocked/open entries,
  unavailable cameras/sensors, stale sensors, low batteries, oven
  on, plus a coverage report (entry points protected, rooms with
  sensing, blind spots named).  A sweep that has not run while armed
  is itself a finding (``patrol_stale``) — silence is not safety.
* Response plans never unlock/open anything.  Incidents are
  acknowledgeable/resolvable with an audit trail.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["SecurityPatrol"]

MODES = ("disarmed", "away", "vacation", "night")
HAZARD_KINDS = frozenset({"smoke", "co", "leak", "gas"})
PERIMETER_KINDS = frozenset({"contact_open", "glass_break",
                             "camera_person", "tamper"})
INTERIOR_KINDS = frozenset({"motion", "occupancy"})
EVENT_KINDS = HAZARD_KINDS | PERIMETER_KINDS | INTERIOR_KINDS | {
    "contact_closed", "motion_clear", "camera_motion"}


@dataclass
class _Incident:
    id: str
    kind: str            # hazard | intrusion | suspicious
    severity: str        # critical | high | medium
    at: float
    events: list[dict[str, Any]] = field(default_factory=list)
    status: str = "active"   # active | acknowledged | resolved
    acknowledged_by: str = ""
    resolved_by: str = ""
    false_alarm: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind,
                "severity": self.severity, "at": self.at,
                "events": list(self.events), "status": self.status,
                "acknowledged_by": self.acknowledged_by,
                "resolved_by": self.resolved_by,
                "false_alarm": self.false_alarm}


class SecurityPatrol:
    def __init__(self, *, clock: Any = None,
                 exit_delay_s: float = 60.0,
                 entry_delay_s: float = 45.0,
                 corroboration_window_s: float = 180.0,
                 sweep_interval_s: float = 900.0,
                 sensor_stale_s: float = 3600.0) -> None:
        self._clock = clock or time.time
        self.exit_delay_s = exit_delay_s
        self.entry_delay_s = entry_delay_s
        self.corroboration_window_s = corroboration_window_s
        self.sweep_interval_s = sweep_interval_s
        self.sensor_stale_s = sensor_stale_s
        self.mode = "disarmed"
        self._armed_at = 0.0
        self._arm_effective_at = 0.0
        self._entry_deadline: float | None = None
        self._entry_event: dict[str, Any] | None = None
        self._bypasses: dict[str, dict[str, Any]] = {}
        self._incidents: dict[str, _Incident] = {}
        self._seq = 0
        self._recent: list[dict[str, Any]] = []
        self._sensor_counts: dict[str, int] = {}
        self._false_counts: dict[str, int] = {}
        self._last_sweep_at: float | None = None
        self.audit: list[dict[str, Any]] = []

    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else now

    # ── arm / disarm / bypass ────────────────────────────────────────
    def arm(self, mode: str = "away", *, by: str = "owner",
            exit_delay_s: float | None = None,
            now: float | None = None) -> dict[str, Any]:
        if mode not in MODES or mode == "disarmed":
            raise ValueError(f"cannot arm mode {mode!r}; "
                             f"known: {list(MODES[1:])}")
        now = self._now(now)
        self.mode = mode
        self._armed_at = now
        delay = self.exit_delay_s if exit_delay_s is None \
            else exit_delay_s
        self._arm_effective_at = now + max(0.0, delay)
        self._entry_deadline = None
        self._entry_event = None
        self.audit.append({"at": now, "action": "arm", "mode": mode,
                           "by": by})
        return {"mode": mode, "armed_at": now,
                "effective_at": self._arm_effective_at,
                "exit_delay_s": max(0.0, delay)}

    def disarm(self, *, by: str = "owner",
               now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        was = self.mode
        self.mode = "disarmed"
        cancelled_entry = self._entry_deadline is not None
        self._entry_deadline = None
        self._entry_event = None
        self.audit.append({"at": now, "action": "disarm",
                           "mode": was, "by": by})
        return {"mode": "disarmed", "was": was,
                "cancelled_entry_delay": cancelled_entry}

    def bypass(self, uid: str, *, minutes: float = 120.0,
               reason: str = "", by: str = "owner",
               now: float | None = None) -> dict[str, Any]:
        """Owner-only at the surface; expiring and reasoned here.  A
        bypass silences classification for one sensor, never hazards
        from other sensors and never forever."""
        now = self._now(now)
        entry = {"uid": uid, "until": now + minutes * 60.0,
                 "reason": reason, "by": by}
        self._bypasses[uid] = entry
        self.audit.append({"at": now, "action": "bypass", **entry})
        return dict(entry)

    def clear_bypass(self, uid: str) -> bool:
        return self._bypasses.pop(uid, None) is not None

    def _bypassed(self, uid: str, now: float) -> bool:
        entry = self._bypasses.get(uid)
        if entry is None:
            return False
        if now > entry["until"]:
            del self._bypasses[uid]
            return False
        return True

    def armed_effective(self, now: float | None = None) -> bool:
        now = self._now(now)
        return self.mode != "disarmed" and now >= self._arm_effective_at

    # ── event classification ─────────────────────────────────────────
    def ingest_event(self, kind: str, *, uid: str = "", room: str = "",
                     source: str = "sensor",
                     now: float | None = None) -> dict[str, Any]:
        """Classify one sensor event against the armed mode.

        Returns the verdict as data: ``ignored`` (disarmed / night
        interior / bypassed / exit delay), ``entry_delay`` (perimeter
        opened, countdown running), ``suspicious``, ``intrusion`` or
        ``hazard``, with a response plan the hub may execute.  Plans
        only ever light, snapshot, sound and notify — never unlock."""
        if kind not in EVENT_KINDS:
            raise ValueError(f"unknown security event {kind!r}; "
                             f"known: {sorted(EVENT_KINDS)}")
        now = self._now(now)
        event = {"kind": kind, "uid": uid, "room": room,
                 "source": source, "at": now}
        self._recent = [e for e in self._recent
                        if now - e["at"] <= self.corroboration_window_s]
        if kind in ("contact_closed", "motion_clear"):
            return {"verdict": "cleared", "event": event, "plan": []}
        if uid:
            self._sensor_counts[uid] = \
                self._sensor_counts.get(uid, 0) + 1
        if kind in HAZARD_KINDS:
            incident = self._raise("hazard", "critical", event, now)
            return {"verdict": "hazard", "event": event,
                    "incident": incident.to_dict(),
                    "plan": self._plan("hazard", kind)}
        if self.mode == "disarmed":
            return {"verdict": "ignored", "reason": "disarmed",
                    "event": event, "plan": []}
        if now < self._arm_effective_at:
            return {"verdict": "ignored", "reason": "exit_delay",
                    "event": event, "plan": []}
        if uid and self._bypassed(uid, now):
            return {"verdict": "ignored", "reason": "bypassed",
                    "event": event, "plan": []}
        if self.mode == "night" and kind in INTERIOR_KINDS:
            return {"verdict": "ignored", "reason": "night_interior",
                    "event": event, "plan": []}
        if kind == "camera_motion":
            self._recent.append(event)
            return {"verdict": "noted", "reason": "camera_motion_only",
                    "event": event,
                    "plan": [{"action": "snapshot", "why": "evidence"}]}
        if kind in PERIMETER_KINDS and kind != "camera_person":
            if self._entry_deadline is None:
                self._entry_deadline = now + self.entry_delay_s
                self._entry_event = event
                self._recent.append(event)
                return {"verdict": "entry_delay", "event": event,
                        "deadline": self._entry_deadline,
                        "plan": [{"action": "notify",
                                  "why": "entry started; disarm "
                                         "within entry delay"},
                                 {"action": "snapshot",
                                  "why": "evidence"}]}
            # A second perimeter breach during entry delay is not a
            # legitimate return fumbling one door.
            incident = self._raise("intrusion", "critical", event, now)
            self._entry_deadline = None
            return {"verdict": "intrusion", "event": event,
                    "incident": incident.to_dict(),
                    "plan": self._plan("intrusion", kind)}
        # Interior motion / occupancy / camera person.  During entry
        # delay interior sensors are followers: they neither alarm
        # nor corroborate — the countdown decides.
        if self._entry_deadline is not None:
            self._recent.append(event)
            return {"verdict": "entry_delay", "event": event,
                    "deadline": self._entry_deadline,
                    "plan": [{"action": "snapshot",
                              "why": "evidence during entry delay"}]}
        corroborators = [e for e in self._recent
                         if e["kind"] in PERIMETER_KINDS
                         or (e["kind"] in INTERIOR_KINDS
                             and e["room"] and room
                             and e["room"] != room)]
        self._recent.append(event)
        if kind == "camera_person" or corroborators:
            incident = self._raise("intrusion", "critical", event, now)
            incident.events = corroborators + [event]
            self._entry_deadline = None
            return {"verdict": "intrusion", "event": event,
                    "incident": incident.to_dict(),
                    "corroborated_by": corroborators,
                    "plan": self._plan("intrusion", kind)}
        incident = self._raise("suspicious", "medium", event, now)
        return {"verdict": "suspicious", "event": event,
                "incident": incident.to_dict(),
                "plan": self._plan("suspicious", kind)}

    @staticmethod
    def _plan(verdict: str, kind: str) -> list[dict[str, Any]]:
        if verdict == "hazard":
            return [{"action": "notify", "why": f"{kind} alarm"},
                    {"action": "lights_on", "why": "egress lighting"}]
        if verdict == "intrusion":
            return [{"action": "lights_on", "why": "deter + expose"},
                    {"action": "snapshot", "why": "evidence"},
                    {"action": "siren", "why": "confirmed intrusion"},
                    {"action": "notify", "why": "confirmed intrusion"}]
        return [{"action": "snapshot", "why": "verify single sensor"},
                {"action": "notify", "why": "suspicious activity"}]

    def _raise(self, kind: str, severity: str,
               event: dict[str, Any], now: float) -> _Incident:
        self._seq += 1
        incident = _Incident(id=f"inc-{self._seq:04d}", kind=kind,
                             severity=severity, at=now,
                             events=[event])
        self._incidents[incident.id] = incident
        self.audit.append({"at": now, "action": "incident",
                           "id": incident.id, "kind": kind})
        return incident

    def tick(self, *, now: float | None = None) -> dict[str, Any]:
        """Entry-delay expiry -> intrusion; stale patrol -> finding.
        Deterministic under an injected clock; the hub tick calls it."""
        now = self._now(now)
        out: dict[str, Any] = {"mode": self.mode,
                               "armed_effective":
                                   self.armed_effective(now),
                               "expired_entry": None,
                               "patrol_stale": False}
        if self._entry_deadline is not None \
                and now >= self._entry_deadline:
            event = self._entry_event or {"kind": "contact_open",
                                          "at": now}
            incident = self._raise("intrusion", "critical", event, now)
            self._entry_deadline = None
            self._entry_event = None
            out["expired_entry"] = {
                "verdict": "intrusion", "incident": incident.to_dict(),
                "plan": self._plan("intrusion", event["kind"])}
        if self.armed_effective(now) and (
                self._last_sweep_at is None
                or now - self._last_sweep_at > self.sweep_interval_s):
            out["patrol_stale"] = True
            out["last_sweep_at"] = self._last_sweep_at
        return out

    # ── incidents ────────────────────────────────────────────────────
    def acknowledge(self, incident_id: str, *, by: str = "owner",
                    now: float | None = None) -> dict[str, Any]:
        incident = self._incident(incident_id)
        incident.status = "acknowledged"
        incident.acknowledged_by = by
        self.audit.append({"at": self._now(now), "action": "ack",
                           "id": incident_id, "by": by})
        return incident.to_dict()

    def resolve(self, incident_id: str, *, by: str = "owner",
                false_alarm: bool = False,
                now: float | None = None) -> dict[str, Any]:
        incident = self._incident(incident_id)
        incident.status = "resolved"
        incident.resolved_by = by
        incident.false_alarm = false_alarm
        if false_alarm:
            for event in incident.events:
                uid = event.get("uid", "")
                if uid:
                    self._false_counts[uid] = \
                        self._false_counts.get(uid, 0) + 1
        self.audit.append({"at": self._now(now), "action": "resolve",
                           "id": incident_id, "by": by,
                           "false_alarm": false_alarm})
        return incident.to_dict()

    def _incident(self, incident_id: str) -> _Incident:
        incident = self._incidents.get(incident_id)
        if incident is None:
            raise KeyError(f"no incident {incident_id!r}; known: "
                           f"{sorted(self._incidents)}")
        return incident

    def noisy_sensors(self, *, threshold: int = 3
                      ) -> list[dict[str, Any]]:
        """Sensors with repeated false alarms earn a suggestion —
        never an automatic bypass."""
        return [{"uid": uid, "false_alarms": count,
                 "suggestion": "inspect or owner-bypass this sensor"}
                for uid, count in sorted(self._false_counts.items())
                if count >= threshold]

    # ── patrol sweep + coverage ──────────────────────────────────────
    def patrol_sweep(self, records: list[dict[str, Any]], *,
                     now: float | None = None) -> dict[str, Any]:
        """One patrol pass over registry record dicts.  Findings are
        severity-ordered data with a suggested verb; coverage names
        the blind spots instead of averaging them away."""
        now = self._now(now)
        self._last_sweep_at = now
        findings: list[dict[str, Any]] = []

        def add(severity: str, kind: str, rec: dict[str, Any],
                suggested: str = "") -> None:
            findings.append({"severity": severity, "kind": kind,
                             "uid": rec["uid"],
                             "name": rec.get("name", ""),
                             "room": rec.get("room", ""),
                             "suggested": suggested})

        armed = self.armed_effective(now)
        entries, protected_entries = 0, 0
        rooms: dict[str, dict[str, Any]] = {}
        for rec in records:
            state, dtype = rec.get("state", {}), rec.get("type", "")
            room = rec.get("room", "") or "(unassigned)"
            slot = rooms.setdefault(room, {"room": room,
                                           "sensors": 0,
                                           "cameras": 0,
                                           "entries": 0})
            if dtype == "sensor":
                slot["sensors"] += 1
            if dtype == "camera":
                slot["cameras"] += 1
            is_entry = dtype in ("lock", "garage") or (
                dtype == "sensor" and "contact_open" in state)
            if is_entry:
                entries += 1
                slot["entries"] += 1
                if rec.get("available", True):
                    protected_entries += 1
            if dtype == "lock" and state.get("locked") is False:
                add("critical" if armed else "high", "unlocked",
                    rec, "lock")
            if dtype == "garage" and state.get("open"):
                add("critical" if armed else "high", "garage_open",
                    rec, "close")
            if dtype == "cover" and state.get("open") and armed:
                add("medium", "cover_open_armed", rec, "close")
            if dtype == "sensor" and state.get("contact_open"):
                add("high" if armed else "medium", "contact_open",
                    rec)
            if dtype in ("oven", "stove") and state.get("on") and armed:
                add("critical", "oven_on_armed", rec, "turn_off")
            if dtype in ("camera", "sensor") \
                    and not rec.get("available", True):
                add("high" if armed else "medium",
                    f"{dtype}_unavailable", rec, "inspect")
            last_seen = float(rec.get("last_seen", now))
            if dtype == "sensor" and now - last_seen > self.sensor_stale_s:
                add("medium", "sensor_stale", rec, "inspect")
            battery = state.get("battery_pct")
            if battery is not None and float(battery) <= 20:
                add("medium" if float(battery) > 10 else "high",
                    "sensor_battery_low", rec, "replace_battery")
            if state.get("alarm"):
                add("critical", f"{state.get('alarm_kind', 'hazard')}"
                    "_alarm", rec, "notify")
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        findings.sort(key=lambda f: (order[f["severity"]], f["room"],
                                     f["uid"]))
        blind = sorted(r for r, s in rooms.items()
                       if s["sensors"] == 0 and s["cameras"] == 0)
        coverage = {
            "entry_points": entries,
            "protected_entries": protected_entries,
            "entry_coverage": round(protected_entries / entries, 4)
            if entries else 1.0,
            "rooms": [rooms[r] for r in sorted(rooms)],
            "blind_spot_rooms": blind,
        }
        return {"at": now, "mode": self.mode, "armed": armed,
                "findings": findings,
                "critical": sum(1 for f in findings
                                if f["severity"] == "critical"),
                "coverage": coverage,
                "secure": not any(f["severity"] in ("critical", "high")
                                  for f in findings)}

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        active = [i.to_dict() for i in self._incidents.values()
                  if i.status == "active"]
        return {"mode": self.mode,
                "armed_effective": self.armed_effective(now),
                "entry_deadline": self._entry_deadline,
                "bypasses": [dict(b) for b in self._bypasses.values()
                             if now <= b["until"]],
                "active_incidents": active,
                "incidents_total": len(self._incidents),
                "noisy_sensors": self.noisy_sensors(),
                "last_sweep_at": self._last_sweep_at,
                "audit_tail": self.audit[-10:]}
