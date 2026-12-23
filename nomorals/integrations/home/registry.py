"""Unified device registry — one physical device, many routes (Wave 27).

The audit gap: every backend kept its own device dict, so the same lamp
seen via Home Assistant *and* WeMo (or Matter multi-admin, HomeKit +
Alexa) was two devices with two names, no shared room/floor model, no
aliases, no identity (serial/manufacturer/firmware), and no staleness.
Matter/HomeKit/Alexa/Google/HA all have a registry layer; Devon did not.

This module is that layer, backend-neutral:

* :meth:`DeviceRegistry.ingest` merges :class:`HomeDevice` sightings
  into :class:`DeviceRecord`\\ s, deduplicating by serial/MAC when the
  backend exposes one, else by normalized name+type+room.
* A record carries every *route* (backend, device_id) that can reach
  it; route choice prefers local + owner-enabled routes, so control
  never silently prefers a cloud hop over the LAN.
* Rooms, floors, groups and aliases are first-class (the HomeKit
  room / HA area / Alexa group model), resolution accepts uid, alias,
  exact name, or a unique substring — ambiguity is a named error,
  never a guess.
* Availability is time-aware: a device not seen within its staleness
  window reports ``stale`` instead of pretending to be live.
* Persistence is atomic JSON (tmp+replace, the gate idiom); a corrupt
  registry raises rather than reading as an empty home.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...core.errors import AmbiguousRef, NotFound, StorageError
from .contract import HomeDevice

__all__ = ["DeviceRecord", "DeviceRegistry", "Route"]

#: Backends that reach a device over the LAN / a local hub.  Cloud
#: routes are a fallback, never the preference (local-first parity:
#: the home must work when the internet does not).
LOCAL_BACKENDS = frozenset(
    {"wemo", "zwave", "zigbee", "matter", "homekit", "homeassistant",
     "thread", "bluetooth", "fake"})


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass
class Route:
    """One way to reach a device: a backend + its device id there."""

    backend: str
    device_id: str
    local: bool = True
    priority: int = 100  # lower wins within the same locality class
    last_seen: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"backend": self.backend, "device_id": self.device_id,
                "local": self.local, "priority": self.priority,
                "last_seen": self.last_seen}


@dataclass
class DeviceRecord:
    """One physical device, however many ecosystems can see it."""

    uid: str
    name: str
    device_type: str
    room: str = ""
    floor: str = ""
    routes: list[Route] = field(default_factory=list)
    aliases: set[str] = field(default_factory=set)
    groups: set[str] = field(default_factory=set)
    capabilities: set[str] = field(default_factory=set)
    state: dict[str, Any] = field(default_factory=dict)
    manufacturer: str = ""
    model: str = ""
    serial: str = ""
    firmware: str = ""
    available: bool = True
    first_seen: float = 0.0
    last_seen: float = 0.0

    def best_route(self, *, enabled: Any = None) -> Route | None:
        """Preferred route: owner-enabled first, then local, then
        priority.  ``enabled(backend, device_id) -> bool`` is the
        control gate; without it, locality decides."""
        if not self.routes:
            return None

        def key(r: Route) -> tuple[int, int, int]:
            gate = 0 if (enabled is None
                         or enabled(r.backend, r.device_id)) else 1
            return (gate, 0 if r.local else 1, r.priority)

        return sorted(self.routes, key=key)[0]

    def is_stale(self, now: float, window_s: float = 900.0) -> bool:
        return (now - self.last_seen) > window_s

    def to_dict(self, *, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        return {
            "uid": self.uid, "name": self.name, "type": self.device_type,
            "room": self.room, "floor": self.floor,
            "routes": [r.to_dict() for r in self.routes],
            "aliases": sorted(self.aliases), "groups": sorted(self.groups),
            "capabilities": sorted(self.capabilities),
            "state": dict(self.state), "manufacturer": self.manufacturer,
            "model": self.model, "serial": self.serial,
            "firmware": self.firmware, "available": self.available,
            "stale": self.is_stale(now),
            "first_seen": self.first_seen, "last_seen": self.last_seen,
        }


class DeviceRegistry:
    """The home's single device truth across all backends."""

    def __init__(self, path: str | Path | None = None, *,
                 clock: Any = None) -> None:
        self._path = Path(path) if path is not None else None
        self._clock = clock or time.time
        self._records: dict[str, DeviceRecord] = {}
        self._fingerprint: dict[str, str] = {}  # fingerprint -> uid
        self._seq = 0
        if self._path is not None and self._path.exists():
            self._load(self._path)

    # ── identity ─────────────────────────────────────────────────────
    @staticmethod
    def _fingerprints(dev: HomeDevice) -> list[str]:
        fps: list[str] = []
        addr = dev.address or {}
        for key in ("serial", "mac", "unique_id", "ieee"):
            val = addr.get(key) or dev.state.get(key)
            if val:
                fps.append(f"id:{str(val).lower()}")
        fps.append(f"name:{_norm(dev.name)}|{dev.device_type.lower()}|{_norm(dev.room)}")
        return fps

    # ── ingest / merge ───────────────────────────────────────────────
    def ingest(self, devices: list[HomeDevice], *,
               now: float | None = None) -> dict[str, Any]:
        """Merge sightings; returns added/merged/updated counts."""
        now = self._clock() if now is None else now
        report = {"added": 0, "merged": 0, "updated": 0, "uids": []}
        for dev in devices:
            fps = self._fingerprints(dev)
            uid = next((self._fingerprint[f] for f in fps
                        if f in self._fingerprint), None)
            addr = dev.address or {}
            if uid is None:
                self._seq += 1
                uid = f"dev-{self._seq:04d}"
                rec = DeviceRecord(
                    uid=uid, name=dev.name, device_type=dev.device_type,
                    room=dev.room, floor=str(addr.get("floor", "")),
                    manufacturer=str(addr.get("manufacturer", "")),
                    model=str(addr.get("model", "")),
                    serial=str(addr.get("serial", "")),
                    firmware=str(addr.get("firmware", "")),
                    first_seen=now, last_seen=now)
                self._records[uid] = rec
                report["added"] += 1
            else:
                rec = self._records[uid]
                known = {(r.backend, r.device_id) for r in rec.routes}
                if (dev.backend, dev.device_id) in known:
                    report["updated"] += 1
                else:
                    report["merged"] += 1
                # Fill identity gaps; never overwrite a known serial
                # with a blank from a poorer backend.
                for attr in ("manufacturer", "model", "serial", "firmware"):
                    if not getattr(rec, attr) and addr.get(attr):
                        setattr(rec, attr, str(addr[attr]))
                if not rec.room and dev.room:
                    rec.room = dev.room
            for fp in fps:
                self._fingerprint[fp] = uid
            route = next((r for r in rec.routes
                          if r.backend == dev.backend
                          and r.device_id == dev.device_id), None)
            if route is None:
                rec.routes.append(Route(
                    backend=dev.backend, device_id=dev.device_id,
                    local=bool(addr.get(
                        "local", dev.backend in LOCAL_BACKENDS)),
                    priority=int(addr.get("priority", 100)),
                    last_seen=now))
            else:
                route.last_seen = now
            rec.capabilities.update(dev.capabilities)
            rec.state.update(dev.state)
            rec.available = dev.available
            rec.last_seen = now
            report["uids"].append(uid)
        self._save()
        return report

    # ── organisation (rooms / floors / groups / aliases) ────────────
    def _get(self, uid: str) -> DeviceRecord:
        rec = self._records.get(uid)
        if rec is None:
            raise NotFound(f"no device {uid!r} in registry",
                           details={"uid": uid})
        return rec

    def set_room(self, uid: str, room: str, *, floor: str = "") -> dict:
        rec = self._get(uid)
        rec.room, rec.floor = room, floor or rec.floor
        self._save()
        return rec.to_dict(now=self._clock())

    def rename(self, uid: str, name: str, *,
               keep_old_as_alias: bool = True) -> dict:
        rec = self._get(uid)
        if keep_old_as_alias and rec.name:
            rec.aliases.add(rec.name)
        rec.name = name
        self._save()
        return rec.to_dict(now=self._clock())

    def add_alias(self, uid: str, alias: str) -> dict:
        rec = self._get(uid)
        rec.aliases.add(alias)
        self._save()
        return rec.to_dict(now=self._clock())

    def set_group(self, uid: str, group: str, *, member: bool = True) -> dict:
        rec = self._get(uid)
        (rec.groups.add if member else rec.groups.discard)(group)
        self._save()
        return rec.to_dict(now=self._clock())

    # ── queries ──────────────────────────────────────────────────────
    def all(self) -> list[DeviceRecord]:
        return sorted(self._records.values(),
                      key=lambda r: (_norm(r.room), _norm(r.name)))

    def resolve(self, query: str) -> DeviceRecord:
        """uid > alias/name exact > unique substring; ambiguity raises."""
        if query in self._records:
            return self._records[query]
        q = _norm(query)
        exact = [r for r in self._records.values()
                 if _norm(r.name) == q
                 or any(_norm(a) == q for a in r.aliases)]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise AmbiguousRef(
                query, [(r.uid, r.name) for r in exact],
                len(query) + 1, entity="device")
        partial = [r for r in self._records.values()
                   if q and (q in _norm(r.name)
                             or q in _norm(f"{r.room} {r.name}"))]
        if len(partial) == 1:
            return partial[0]
        if len(partial) > 1:
            raise AmbiguousRef(
                query, [(r.uid, r.name) for r in partial],
                len(query) + 1, entity="device")
        raise NotFound(f"no device matches {query!r}",
                       details={"query": query})

    def by_room(self, room: str) -> list[DeviceRecord]:
        return [r for r in self.all() if _norm(r.room) == _norm(room)]

    def by_group(self, group: str) -> list[DeviceRecord]:
        return [r for r in self.all()
                if any(_norm(g) == _norm(group) for g in r.groups)]

    def by_type(self, device_type: str) -> list[DeviceRecord]:
        return [r for r in self.all()
                if r.device_type.lower() == device_type.lower()]

    def rooms(self) -> list[dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for r in self.all():
            key = r.room or "(unassigned)"
            entry = out.setdefault(key, {"room": key, "floor": r.floor,
                                         "devices": 0, "types": {}})
            entry["devices"] += 1
            entry["types"][r.device_type] = \
                entry["types"].get(r.device_type, 0) + 1
        return sorted(out.values(), key=lambda e: _norm(e["room"]))

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        recs = self.all()
        return {
            "devices": len(recs),
            "multi_route": sum(1 for r in recs if len(r.routes) > 1),
            "unavailable": [r.uid for r in recs if not r.available],
            "stale": [r.uid for r in recs if r.is_stale(now)],
            "rooms": self.rooms(),
            "records": [r.to_dict(now=now) for r in recs],
        }

    # ── persistence ──────────────────────────────────────────────────
    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {"seq": self._seq, "records": [
            {**r.to_dict(), "aliases": sorted(r.aliases),
             "groups": sorted(r.groups),
             "capabilities": sorted(r.capabilities)}
            for r in self._records.values()]}
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self._path)

    def _load(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data["records"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StorageError(
                f"home registry file is unreadable: {path}: {exc}",
                details={"path": str(path)}) from exc
        self._seq = int(data.get("seq", 0))
        for row in rows:
            rec = DeviceRecord(
                uid=row["uid"], name=row["name"],
                device_type=row["type"], room=row.get("room", ""),
                floor=row.get("floor", ""),
                routes=[Route(**r) for r in row.get("routes", [])],
                aliases=set(row.get("aliases", [])),
                groups=set(row.get("groups", [])),
                capabilities=set(row.get("capabilities", [])),
                state=dict(row.get("state", {})),
                manufacturer=row.get("manufacturer", ""),
                model=row.get("model", ""), serial=row.get("serial", ""),
                firmware=row.get("firmware", ""),
                available=bool(row.get("available", True)),
                first_seen=float(row.get("first_seen", 0)),
                last_seen=float(row.get("last_seen", 0)))
            self._records[rec.uid] = rec
            if rec.serial:
                self._fingerprint[f"id:{rec.serial.lower()}"] = rec.uid
            self._fingerprint[f"name:{_norm(rec.name)}|{rec.device_type.lower()}|{_norm(rec.room)}"] = rec.uid
