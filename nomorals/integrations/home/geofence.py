"""Geofence presence + away-mode planning (Wave 32).

Wave 27 presence fused *assertions* (``home``/``away`` signals) but had
no geography: a phone reporting coordinates had nowhere to land, and
"away mode" was a mode string, not a verified sequence (locks locked,
oven off, thermostat set back, critical loads left alone).  Benchmarks:
HA zones/person, HomeKit people, Nest Home/Away, Alexa Guard.

Geofence rules, because raw GPS at a boundary is a liar:

* Zones are circles (centre + radius) or polygons.  Enter and exit use
  *different* radii (hysteresis): jitter on the fence line cannot flap
  the house between home and away.
* A fix whose accuracy circle straddles the boundary is ``uncertain``
  — recorded, never acted on.
* A transition needs *dwell*: the candidate state must hold for
  ``dwell_s`` before it confirms.  Driving past the house is not
  arriving home.
* Stale fixes (older than ``max_fix_age_s``) are rejected by name; a
  fix implying impossible speed (teleport/spoof/bug) is held as
  ``suspicious`` and only believed once a following fix is consistent
  with the new location.
* An outer *approach ring* emits ``approaching`` with distance and a
  closing-rate ETA, so return-home preparation (preheat, porch light)
  can start before arrival — but a geofence alone never unlocks a
  door: :meth:`AwayPlanner.return_plan` marks unlock
  ``requires_owner`` unless the owner explicitly confirmed.

Away planning is data first: :class:`AwayPlanner` produces an ordered,
checkable plan from registry records (already-desired devices skipped,
critical loads — freezer/fridge/medical/network, ``critical`` group —
never switched off, hazards like an oven left on named in the
checklist).  Execution is the hub's job, through the same gated
control path as everything else.  Vacation simulated presence is a
deterministic seeded schedule, so it is testable and auditable, not
``random`` at runtime.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["AwayPlanner", "GeofenceEngine", "LocationFix", "Zone",
           "haversine_m", "point_in_polygon"]

_EARTH_R_M = 6_371_000.0
#: Device types never switched off by an away plan.
CRITICAL_TYPES = frozenset({"freezer", "fridge", "refrigerator",
                            "medical", "network", "router", "alarm",
                            "camera", "sensor", "lock"})


def haversine_m(lat1: float, lon1: float, lat2: float,
                lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) \
        * math.sin(dl / 2) ** 2
    return 2 * _EARTH_R_M * math.asin(min(1.0, math.sqrt(a)))


def point_in_polygon(lat: float, lon: float,
                     polygon: list[tuple[float, float]]) -> bool:
    """Ray-casting containment; polygon is [(lat, lon), ...]."""
    inside = False
    n = len(polygon)
    for i in range(n):
        y1, x1 = polygon[i]
        y2, x2 = polygon[(i + 1) % n]
        if (y1 > lat) != (y2 > lat):
            x_at = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < x_at:
                inside = not inside
    return inside


def _valid(lat: float, lon: float) -> bool:
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


@dataclass
class Zone:
    """One geofence.  Circle (lat/lon/radius) or polygon; ``kind`` is
    ``home`` for the house (drives presence), else a named place."""

    name: str
    lat: float = 0.0
    lon: float = 0.0
    radius_m: float = 150.0
    #: Exit needs this much *more* distance than entry (hysteresis).
    exit_margin_m: float = 75.0
    dwell_s: float = 60.0
    approach_radius_m: float = 2000.0
    kind: str = "place"  # home | place
    polygon: list[tuple[float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.polygon:
            if len(self.polygon) < 3 or not all(
                    _valid(a, b) for a, b in self.polygon):
                raise ValueError(f"zone {self.name!r}: bad polygon")
            self.lat = sum(p[0] for p in self.polygon) / len(self.polygon)
            self.lon = sum(p[1] for p in self.polygon) / len(self.polygon)
        elif not _valid(self.lat, self.lon):
            raise ValueError(f"zone {self.name!r}: bad centre")
        if self.radius_m <= 0:
            raise ValueError(f"zone {self.name!r}: radius must be > 0")

    def distance_m(self, lat: float, lon: float) -> float:
        return haversine_m(lat, lon, self.lat, self.lon)

    def classify(self, lat: float, lon: float, accuracy_m: float,
                 *, currently_inside: bool) -> tuple[str, float]:
        """``inside`` | ``outside`` | ``uncertain`` + distance to centre.

        Uncertain when the accuracy circle straddles the effective
        boundary (enter radius when out, radius+margin when in)."""
        dist = self.distance_m(lat, lon)
        if self.polygon:
            inside = point_in_polygon(lat, lon, self.polygon)
            # Accuracy vs polygon edge distance is approximated by
            # centre distance only for the approach ring; containment
            # itself is exact, uncertainty needs an edge model we do
            # not fake.
            return ("inside" if inside else "outside"), dist
        boundary = self.radius_m + (self.exit_margin_m
                                    if currently_inside else 0.0)
        if dist + accuracy_m <= boundary:
            return "inside", dist
        if dist - accuracy_m > boundary:
            return "outside", dist
        return "uncertain", dist

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "radius_m": self.radius_m,
                "exit_margin_m": self.exit_margin_m,
                "dwell_s": self.dwell_s,
                "approach_radius_m": self.approach_radius_m,
                "polygon": bool(self.polygon)}


@dataclass(frozen=True)
class LocationFix:
    person: str
    lat: float
    lon: float
    accuracy_m: float = 25.0
    at: float = 0.0  # epoch; 0 = engine clock
    source: str = "phone"


@dataclass
class _PersonZone:
    state: str = "unknown"  # inside | outside | unknown
    candidate: str = ""
    candidate_since: float = 0.0
    approaching: bool = False
    last_distance_m: float | None = None


class GeofenceEngine:
    """Per-person, per-zone confirmed state from raw location fixes."""

    def __init__(self, *, clock: Any = None,
                 max_fix_age_s: float = 900.0,
                 max_speed_mps: float = 350.0) -> None:
        self._clock = clock or time.time
        self.max_fix_age_s = max_fix_age_s
        self.max_speed_mps = max_speed_mps
        self.zones: dict[str, Zone] = {}
        self._state: dict[tuple[str, str], _PersonZone] = {}
        self._last_fix: dict[str, LocationFix] = {}
        self._held: dict[str, LocationFix] = {}  # suspicious, unconfirmed
        self.events: list[dict[str, Any]] = []

    # ── zones ────────────────────────────────────────────────────────
    def add_zone(self, zone: Zone) -> Zone:
        self.zones[zone.name.lower()] = zone
        return zone

    def remove_zone(self, name: str) -> bool:
        return self.zones.pop(name.lower(), None) is not None

    def home_zone(self) -> Zone | None:
        return next((z for z in self.zones.values()
                     if z.kind == "home"), None)

    # ── ingest ───────────────────────────────────────────────────────
    def ingest(self, fix: LocationFix, *,
               now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        at = fix.at or now
        if not _valid(fix.lat, fix.lon):
            raise ValueError(f"invalid coordinates {fix.lat},{fix.lon}")
        if now - at > self.max_fix_age_s:
            return {"accepted": False, "reason": "stale_fix",
                    "age_s": round(now - at, 1), "transitions": [],
                    "person": fix.person}
        if at > now + 300:  # clock skew beyond tolerance
            return {"accepted": False, "reason": "future_fix",
                    "transitions": [], "person": fix.person}
        held = self._held.get(fix.person)
        last = self._last_fix.get(fix.person)
        if held is not None:
            # A second fix near the held one confirms the jump was
            # real (flight landed); near the old anchor, the held fix
            # was the glitch and is discarded.
            if haversine_m(fix.lat, fix.lon, held.lat, held.lon) \
                    <= max(500.0, fix.accuracy_m + held.accuracy_m):
                self._held.pop(fix.person)
                last = held
            elif last is not None and haversine_m(
                    fix.lat, fix.lon, last.lat, last.lon) <= max(
                    500.0, fix.accuracy_m + last.accuracy_m):
                self._held.pop(fix.person)
            else:
                self._held[fix.person] = fix
                return {"accepted": False, "reason": "suspicious_jump",
                        "transitions": [], "person": fix.person}
        elif last is not None and at > (last.at or at):
            dist = haversine_m(fix.lat, fix.lon, last.lat, last.lon)
            speed = dist / max(1.0, at - (last.at or at))
            if speed > self.max_speed_mps and dist > 1000.0:
                self._held[fix.person] = fix
                return {"accepted": False, "reason": "suspicious_jump",
                        "implied_speed_mps": round(speed, 1),
                        "transitions": [], "person": fix.person}
        transitions: list[dict[str, Any]] = []
        evaluations: dict[str, Any] = {}
        for zone in self.zones.values():
            key = (fix.person, zone.name.lower())
            pz = self._state.setdefault(key, _PersonZone())
            verdict, dist = zone.classify(
                fix.lat, fix.lon, max(0.0, fix.accuracy_m),
                currently_inside=pz.state == "inside")
            evaluations[zone.name] = {
                "verdict": verdict, "distance_m": round(dist),
                "state": pz.state}
            eta = self._eta(pz, dist, at, last)
            pz.last_distance_m = dist
            # Approach ring: outside, closing in, not yet home.
            if zone.kind == "home" and pz.state != "inside" \
                    and verdict == "outside" \
                    and dist <= zone.approach_radius_m \
                    and not pz.approaching:
                pz.approaching = True
                event = {"kind": "approaching", "person": fix.person,
                         "zone": zone.name, "distance_m": round(dist),
                         "eta_s": eta, "at": at}
                self.events.append(event)
                transitions.append(event)
            if verdict == "uncertain" or verdict == pz.state:
                if verdict == pz.state:
                    pz.candidate = ""
                continue
            if pz.candidate != verdict:
                pz.candidate, pz.candidate_since = verdict, at
            if at - pz.candidate_since >= zone.dwell_s:
                event = {"kind": "geofence", "person": fix.person,
                         "zone": zone.name, "zone_kind": zone.kind,
                         "from": pz.state,
                         "to": "enter" if verdict == "inside" else "exit",
                         "distance_m": round(dist), "at": at,
                         "source": fix.source}
                pz.state, pz.candidate = verdict, ""
                if verdict == "inside":
                    pz.approaching = False
                self.events.append(event)
                transitions.append(event)
                evaluations[zone.name]["state"] = pz.state
        self._last_fix[fix.person] = LocationFix(
            fix.person, fix.lat, fix.lon, fix.accuracy_m, at, fix.source)
        return {"accepted": True, "person": fix.person,
                "evaluations": evaluations, "transitions": transitions}

    def _eta(self, pz: _PersonZone, dist: float, at: float,
             last: LocationFix | None) -> float | None:
        if pz.last_distance_m is None or last is None or not last.at:
            return None
        dt = at - last.at
        if dt <= 0:
            return None
        closing = (pz.last_distance_m - dist) / dt  # m/s toward home
        if closing < 0.5:
            return None
        return round(dist / closing)

    # ── queries (no raw coordinates leave the engine) ────────────────
    def person_zones(self, person: str) -> dict[str, Any]:
        out = {}
        for zone in self.zones.values():
            pz = self._state.get((person, zone.name.lower()))
            out[zone.name] = {
                "kind": zone.kind,
                "state": pz.state if pz else "unknown",
                "approaching": bool(pz and pz.approaching),
                "distance_m": (round(pz.last_distance_m)
                               if pz and pz.last_distance_m is not None
                               else None)}
        return out

    def at_home(self, person: str) -> bool | None:
        zone = self.home_zone()
        if zone is None:
            return None
        pz = self._state.get((person, zone.name.lower()))
        if pz is None or pz.state == "unknown":
            return None
        return pz.state == "inside"

    def status(self) -> dict[str, Any]:
        people = sorted({p for p, _ in self._state}
                        | set(self._last_fix))
        return {"zones": [z.to_dict() for z in self.zones.values()],
                "people": {p: self.person_zones(p) for p in people},
                "held_suspicious": sorted(self._held),
                "events": list(self.events[-20:])}


class AwayPlanner:
    """Away/vacation/return plans as ordered, checkable data."""

    def __init__(self, *, thermostat_away_c: float = 16.0,
                 thermostat_home_c: float = 21.0) -> None:
        self.thermostat_away_c = thermostat_away_c
        self.thermostat_home_c = thermostat_home_c

    @staticmethod
    def _critical(rec: dict[str, Any]) -> bool:
        groups = {str(g).lower() for g in rec.get("groups", [])}
        return rec.get("type", "").lower() in CRITICAL_TYPES \
            or "critical" in groups

    def away_plan(self, records: list[dict[str, Any]], *,
                  mode: str = "away") -> dict[str, Any]:
        """Steps in safe order: hazards off, energy setback, secure.

        Already-desired devices are skipped (named), critical loads
        are protected (named), and anything the plan cannot fix
        (unavailable lock, garage with no close verb) lands in
        ``checklist`` instead of being silently dropped."""
        if mode not in ("away", "vacation"):
            raise ValueError(f"unknown away mode {mode!r}")
        hazards, energy, secure = [], [], []
        skipped, protected, checklist = [], [], []
        for rec in records:
            state, dtype = rec.get("state", {}), rec.get("type", "")
            caps = set(rec.get("capabilities", []))
            uid = rec["uid"]
            if dtype in ("oven", "stove") and state.get("on"):
                hazards.append(self._step(rec, "turn_off",
                                          "oven left on in empty house"))
                checklist.append({"uid": uid, "kind": "oven_on",
                                  "severity": "critical"})
                continue
            if dtype == "lock":
                if state.get("locked"):
                    skipped.append(uid)
                elif not rec.get("available", True):
                    checklist.append({"uid": uid, "kind": "lock_unavailable",
                                      "severity": "critical"})
                else:
                    secure.append(self._step(rec, "lock", "secure entry"))
                continue
            if dtype == "garage":
                if not state.get("open"):
                    skipped.append(uid)
                elif caps and "close" not in caps:
                    checklist.append({"uid": uid, "kind": "garage_no_close",
                                      "severity": "critical"})
                else:
                    secure.append(self._step(rec, "close", "secure garage"))
                continue
            if dtype == "thermostat":
                current = state.get("temperature")
                if current is not None \
                        and float(current) <= self.thermostat_away_c:
                    skipped.append(uid)
                else:
                    energy.append(self._step(
                        rec, "set_temperature", "away setback",
                        {"temperature": self.thermostat_away_c}))
                continue
            if dtype == "camera":
                if mode == "vacation" and "snapshot" in caps:
                    secure.append(self._step(rec, "snapshot",
                                             "vacation evidence frame"))
                continue
            if self._critical(rec):
                if state.get("on"):
                    protected.append(uid)
                continue
            if state.get("on") and dtype in (
                    "light", "switch", "plug", "tv", "hvac", "fan",
                    "cover"):
                verb = "close" if dtype == "cover" and state.get("open") \
                    else "turn_off"
                if dtype == "cover" and not state.get("open"):
                    skipped.append(uid)
                    continue
                energy.append(self._step(rec, verb, f"{mode} energy"))
            elif state.get("on") is False:
                skipped.append(uid)
        steps = hazards + energy + secure
        return {"mode": mode, "steps": steps, "skipped": skipped,
                "protected_critical": protected, "checklist": checklist,
                "ready": not any(c["severity"] == "critical"
                                 for c in checklist
                                 if c["kind"] != "oven_on")}

    @staticmethod
    def _step(rec: dict[str, Any], verb: str, why: str,
              params: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"uid": rec["uid"], "name": rec.get("name", ""),
                "type": rec.get("type", ""), "room": rec.get("room", ""),
                "verb": verb, "params": params or {}, "why": why}

    def return_plan(self, records: list[dict[str, Any]], *,
                    dark: bool = False,
                    owner_confirmed: bool = False) -> dict[str, Any]:
        """Coming home: comfort first; unlock only on owner confirm.

        A geofence approach/enter is a phone's claim, not the owner
        standing at the door — unlock steps are emitted flagged
        ``requires_owner`` and the hub refuses to execute them from
        automation without that confirmation.  The owner themselves
        is never gated (sovereignty)."""
        steps = []
        for rec in records:
            state, dtype = rec.get("state", {}), rec.get("type", "")
            if dtype == "thermostat":
                steps.append(self._step(
                    rec, "set_temperature", "restore comfort",
                    {"temperature": self.thermostat_home_c}))
            elif dtype == "light" and dark and not state.get("on") \
                    and rec.get("room", "").lower() in (
                        "entry", "hall", "hallway", "porch", "living"):
                steps.append(self._step(rec, "turn_on",
                                        "arrival lighting"))
            elif dtype == "lock" and not state.get("locked", True):
                pass  # already open
            elif dtype == "lock":
                step = self._step(rec, "unlock", "arrival entry")
                step["requires_owner"] = not owner_confirmed
                steps.append(step)
        return {"steps": steps, "owner_confirmed": owner_confirmed,
                "dark": dark}

    def simulated_presence(self, records: list[dict[str, Any]], *,
                           seed: str = "vacation", days: int = 7,
                           ) -> list[dict[str, Any]]:
        """Deterministic vacation light schedule (seeded, auditable).

        Each evening 2–4 lights in different rooms cycle in a
        plausible pattern; the same seed reproduces the same week, so
        what Devon *would* do is reviewable before it does it."""
        lights = [r for r in records if r.get("type") == "light"]
        schedule: list[dict[str, Any]] = []
        for day in range(max(0, days)):
            digest = hashlib.sha256(
                f"{seed}:{day}".encode()).digest()
            count = 2 + digest[0] % 3
            chosen: list[dict[str, Any]] = []
            rooms: set[str] = set()
            order = sorted(lights, key=lambda r: hashlib.sha256(
                f"{seed}:{day}:{r['uid']}".encode()).hexdigest())
            for rec in order:
                room = rec.get("room", "")
                if room and room in rooms and len(order) > count:
                    continue
                chosen.append(rec)
                rooms.add(room)
                if len(chosen) >= count:
                    break
            for i, rec in enumerate(chosen):
                start_min = 18 * 60 + digest[1 + i] % 90
                duration = 45 + digest[8 + i] % 90
                schedule.append({
                    "day": day, "uid": rec["uid"],
                    "name": rec.get("name", ""), "room": rec.get("room", ""),
                    "on_at": f"{start_min // 60:02d}:{start_min % 60:02d}",
                    "off_at": f"{(start_min + duration) // 60 % 24:02d}:"
                              f"{(start_min + duration) % 60:02d}"})
        return sorted(schedule, key=lambda s: (s["day"], s["on_at"]))
