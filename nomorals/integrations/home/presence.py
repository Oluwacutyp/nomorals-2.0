"""Presence — who is home, which rooms are occupied (Wave 27).

Audit gap: no presence model at all (HA ``person``/zones, HomeKit
people, Alexa/Google home-away routines, Nest Home/Away all have
one).  Presence drives away mode, safety interlocks and routines, so
it must be *fused*, not one flaky signal: geofence, Wi-Fi association,
manual assertion and room motion each vote, with hysteresis — a phone
briefly dropping off Wi-Fi must not flip the house to Away and arm
everything.

Rules:
* A ``home`` signal from any strong source (geofence enter, manual,
  Wi-Fi) marks the person home immediately.
* ``away`` requires either an explicit strong away signal (geofence
  exit / manual) or *silence*: no home signal for ``away_grace_s``.
  A lone Wi-Fi disconnect is recorded, not acted on.
* Household mode is derived (home / away) with owner overrides:
  ``vacation`` and ``guest`` are explicit owner modes that derivation
  never silently clears.
* Room occupancy is separate from person presence: motion/mmWave
  sensors mark a room occupied until ``occupancy_ttl_s`` after the
  last detection.
* Every transition is an event (data) routines and audits consume.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Person", "PresenceTracker"]

STRONG = frozenset({"geofence", "manual", "nfc", "ble_beacon"})
WEAK = frozenset({"wifi", "bluetooth", "motion", "door"})


@dataclass
class Person:
    name: str
    state: str = "unknown"  # home | away | unknown
    last_home_signal: float = 0.0
    last_change: float = 0.0
    last_source: str = ""
    weak_away_votes: set[str] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "state": self.state,
                "last_home_signal": self.last_home_signal,
                "last_change": self.last_change,
                "last_source": self.last_source}


class PresenceTracker:
    def __init__(self, *, away_grace_s: float = 600.0,
                 occupancy_ttl_s: float = 300.0, clock: Any = None) -> None:
        self.away_grace_s = away_grace_s
        self.occupancy_ttl_s = occupancy_ttl_s
        self._clock = clock or time.time
        self._people: dict[str, Person] = {}
        self._rooms: dict[str, float] = {}  # room -> last motion ts
        self._override: str = ""  # "" | vacation | guest
        self.events: list[dict[str, Any]] = []

    # ── people ───────────────────────────────────────────────────────
    def add_person(self, name: str) -> Person:
        return self._people.setdefault(name, Person(name=name))

    def signal(self, name: str, *, home: bool, source: str,
               now: float | None = None) -> dict[str, Any]:
        """One presence signal.  Returns the person's state + whether
        this signal caused a transition."""
        now = self._clock() if now is None else now
        person = self.add_person(name)
        transition = None
        if home:
            person.last_home_signal = now
            person.weak_away_votes.clear()
            if person.state != "home":
                transition = self._set(person, "home", source, now)
        elif source in STRONG:
            if person.state != "away":
                transition = self._set(person, "away", source, now)
        else:  # weak away vote: recorded, hysteresis decides in tick()
            person.weak_away_votes.add(source)
        return {"person": person.to_dict(), "transition": transition,
                "mode": self.mode(now=now)}

    def _set(self, person: Person, state: str, source: str,
             now: float) -> dict[str, Any]:
        event = {"kind": "presence", "person": person.name,
                 "from": person.state, "to": state, "source": source,
                 "at": now}
        person.state, person.last_change, person.last_source = \
            state, now, source
        self.events.append(event)
        return event

    def tick(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Apply silence-based away transitions.  Call periodically;
        deterministic under an injected clock."""
        now = self._clock() if now is None else now
        out = []
        for person in self._people.values():
            if (person.state == "home"
                    and now - person.last_home_signal > self.away_grace_s):
                out.append(self._set(person, "away", "silence", now))
        return out

    # ── household mode ───────────────────────────────────────────────
    def set_override(self, mode: str) -> str:
        """Owner mode: ``vacation`` | ``guest`` | ``""`` (derive)."""
        if mode not in ("", "vacation", "guest"):
            raise ValueError(f"unknown presence override {mode!r}")
        self._override = mode
        return self.mode()

    def mode(self, *, now: float | None = None) -> str:
        if self._override:
            return self._override
        states = [p.state for p in self._people.values()]
        if any(s == "home" for s in states):
            return "home"
        if states and all(s == "away" for s in states):
            return "away"
        return "unknown"

    def anyone_home(self) -> bool:
        return self.mode() in ("home", "guest")

    # ── room occupancy ───────────────────────────────────────────────
    def motion(self, room: str, *, now: float | None = None) -> None:
        self._rooms[room] = self._clock() if now is None else now

    def occupied_rooms(self, *, now: float | None = None) -> list[str]:
        now = self._clock() if now is None else now
        return sorted(r for r, ts in self._rooms.items()
                      if now - ts <= self.occupancy_ttl_s)

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        return {"mode": self.mode(now=now), "override": self._override,
                "people": [p.to_dict() for p in self._people.values()],
                "occupied_rooms": self.occupied_rooms(now=now),
                "events": list(self.events[-20:])}
