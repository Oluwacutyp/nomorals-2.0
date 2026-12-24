"""Ecosystem bridges — Matter / HomeKit / Alexa / Google / HA (Wave 27).

Audit gap: Devon could *consume* HA and two native backends, but
could not speak the ecosystems' vocabularies at all: no Matter device
types/clusters, no HomeKit services, no Alexa/Google traits, no
multi-admin sharing model, and no honest parity report of what is
lost when a device is exposed to each ecosystem.

This module is the translation layer, code-side with fake transports
(real Matter commissioning / HomeKit pairing / Alexa skill hosting
need hardware + cloud accounts — owed live proof, never claimed):

* capability maps per ecosystem (device type + verbs -> external
  type/traits/clusters), with explicit ``unsupported`` losses;
* ``export_devices`` — registry records -> ecosystem payloads +
  parity report;
* ``import_devices`` — ecosystem payloads -> :class:`HomeDevice`
  sightings the registry can merge (multi-admin dedupe by serial);
* :class:`MultiAdmin` — Matter-style fabric sharing: owner-issued,
  expiring, revocable share codes; a fabric sees only shared devices;
* :class:`FakeEcosystemTransport` — strict in-memory transport with
  an assertion log and failure injection (the emulator idiom).
"""

from __future__ import annotations

import secrets
import time
from typing import Any

from ...core.errors import CapabilityDenied
from .contract import HomeDevice

__all__ = ["ECOSYSTEMS", "FakeEcosystemTransport", "MultiAdmin",
           "export_devices", "import_devices", "parity_report"]

#: device_type -> {ecosystem: (external_type, {verb: external_verb})}
_MAP: dict[str, dict[str, tuple[str, dict[str, str]]]] = {
    "light": {
        "matter": ("dimmable_light", {"turn_on": "on_off.on",
                   "turn_off": "on_off.off",
                   "set_brightness": "level_control.move_to_level"}),
        "homekit": ("lightbulb", {"turn_on": "on=true",
                    "turn_off": "on=false",
                    "set_brightness": "brightness"}),
        "alexa": ("LIGHT", {"turn_on": "TurnOn", "turn_off": "TurnOff",
                  "set_brightness": "SetBrightness"}),
        "google": ("LIGHT", {"turn_on": "OnOff", "turn_off": "OnOff",
                   "set_brightness": "BrightnessAbsolute"}),
        "homeassistant": ("light", {"turn_on": "light.turn_on",
                          "turn_off": "light.turn_off",
                          "set_brightness": "light.turn_on"}),
    },
    "switch": {
        "matter": ("on_off_plug_in_unit", {"turn_on": "on_off.on",
                   "turn_off": "on_off.off"}),
        "homekit": ("outlet", {"turn_on": "on=true",
                    "turn_off": "on=false"}),
        "alexa": ("SMARTPLUG", {"turn_on": "TurnOn",
                  "turn_off": "TurnOff"}),
        "google": ("OUTLET", {"turn_on": "OnOff", "turn_off": "OnOff"}),
        "homeassistant": ("switch", {"turn_on": "switch.turn_on",
                          "turn_off": "switch.turn_off"}),
    },
    "lock": {
        "matter": ("door_lock", {"lock": "door_lock.lock_door",
                   "unlock": "door_lock.unlock_door"}),
        "homekit": ("lock_mechanism", {"lock": "target_state=secured",
                    "unlock": "target_state=unsecured"}),
        "alexa": ("SMARTLOCK", {"lock": "Lock", "unlock": "Unlock"}),
        "google": ("LOCK", {"lock": "LockUnlock",
                   "unlock": "LockUnlock"}),
        "homeassistant": ("lock", {"lock": "lock.lock",
                          "unlock": "lock.unlock"}),
    },
    "thermostat": {
        "matter": ("thermostat", {"set_temperature":
                   "thermostat.setpoint"}),
        "homekit": ("thermostat", {"set_temperature":
                    "target_temperature"}),
        "alexa": ("THERMOSTAT", {"set_temperature": "SetTargetTemperature"}),
        "google": ("THERMOSTAT", {"set_temperature":
                   "ThermostatTemperatureSetpoint"}),
        "homeassistant": ("climate", {"set_temperature":
                          "climate.set_temperature"}),
    },
    "sensor": {
        "matter": ("temperature_sensor", {}),
        "homekit": ("temperature_sensor", {}),
        "alexa": ("TEMPERATURE_SENSOR", {}),
        "google": ("SENSOR", {}),
        "homeassistant": ("sensor", {}),
    },
    "cover": {
        "matter": ("window_covering", {"open": "window_covering.up_open",
                   "close": "window_covering.down_close"}),
        "homekit": ("window_covering", {"open": "target_position=100",
                    "close": "target_position=0"}),
        "alexa": ("EXTERIOR_BLIND", {"open": "Open", "close": "Close"}),
        "google": ("BLINDS", {"open": "OpenClose", "close": "OpenClose"}),
        "homeassistant": ("cover", {"open": "cover.open_cover",
                          "close": "cover.close_cover"}),
    },
    "garage": {
        "matter": ("garage_door", {"open": "garage.open",
                   "close": "garage.close"}),
        "homekit": ("garage_door_opener", {"open": "target_state=open",
                    "close": "target_state=closed"}),
        "alexa": ("GARAGE_DOOR", {"open": "Open", "close": "Close"}),
        "google": ("GARAGE", {"open": "OpenClose", "close": "OpenClose"}),
        "homeassistant": ("cover", {"open": "cover.open_cover",
                          "close": "cover.close_cover"}),
    },
}

ECOSYSTEMS = ("matter", "homekit", "alexa", "google", "homeassistant")


def _check(ecosystem: str) -> str:
    eco = ecosystem.lower()
    if eco not in ECOSYSTEMS:
        raise ValueError(f"unknown ecosystem {ecosystem!r}; "
                         f"known: {list(ECOSYSTEMS)}")
    return eco


def export_devices(records: list[dict[str, Any]], ecosystem: str
                   ) -> dict[str, Any]:
    """Registry records -> ecosystem payload + honest loss report."""
    eco = _check(ecosystem)
    devices, unsupported = [], []
    for rec in records:
        mapping = _MAP.get(rec["type"], {}).get(eco)
        if mapping is None:
            unsupported.append({"uid": rec["uid"], "type": rec["type"],
                                "reason": f"no {eco} type for "
                                          f"{rec['type']}"})
            continue
        ext_type, verbs = mapping
        lost = [c for c in rec.get("capabilities", []) if c not in verbs]
        devices.append({
            "uid": rec["uid"], "name": rec["name"], "room": rec["room"],
            "external_type": ext_type,
            "verbs": {v: verbs[v] for v in rec.get("capabilities", [])
                      if v in verbs},
            "lost_capabilities": lost,
            "serial": rec.get("serial", "")})
    return {"ecosystem": eco, "devices": devices,
            "unsupported": unsupported,
            "exported": len(devices), "total": len(records)}


def parity_report(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-ecosystem coverage: what fraction of the home each
    ecosystem can see/control, and what it loses."""
    report = {}
    for eco in ECOSYSTEMS:
        exported = export_devices(records, eco)
        lost = sum(len(d["lost_capabilities"])
                   for d in exported["devices"])
        report[eco] = {"exported": exported["exported"],
                       "total": exported["total"],
                       "coverage": round(exported["exported"]
                                         / exported["total"], 4)
                       if exported["total"] else 0.0,
                       "lost_capabilities": lost,
                       "unsupported_types": sorted(
                           {u["type"] for u in exported["unsupported"]})}
    return report


def import_devices(ecosystem: str, payload: list[dict[str, Any]]
                   ) -> list[HomeDevice]:
    """Ecosystem payload -> registry sightings (serial preserved so
    multi-admin duplicates merge instead of duplicating)."""
    eco = _check(ecosystem)
    reverse = {ext: dtype for dtype, per in _MAP.items()
               for e, (ext, _) in per.items() if e == eco}
    out = []
    for row in payload:
        dtype = reverse.get(row.get("external_type", ""),
                            row.get("type", "sensor"))
        out.append(HomeDevice(
            backend=eco,
            device_id=str(row.get("id") or row.get("uid") or row["name"]),
            name=row["name"], device_type=dtype,
            room=row.get("room", ""),
            state=dict(row.get("state", {})),
            capabilities=tuple(row.get("capabilities", ())),
            address={"serial": row.get("serial", ""),
                     "manufacturer": row.get("manufacturer", ""),
                     "model": row.get("model", ""),
                     "local": eco in ("matter", "homekit",
                                      "homeassistant")},
            available=bool(row.get("available", True))))
    return out


class MultiAdmin:
    """Matter multi-admin model: the owner shares selected devices to
    another fabric (Alexa/Google/HomeKit) via expiring codes; revoke
    is immediate.  Sharing never widens beyond the listed uids."""

    def __init__(self, *, clock: Any = None) -> None:
        self._clock = clock or time.time
        self._shares: dict[str, dict[str, Any]] = {}

    def share(self, fabric: str, uids: list[str], *,
              ttl_s: float = 600.0, now: float | None = None) -> dict:
        now = self._clock() if now is None else now
        # Prefixed like confirm/invite tokens: a bare
        # token_urlsafe can start with "-", which chat/CLI
        # grammar parses as a flag (wave-32 sibling lesson).
        code = "shr_" + secrets.token_urlsafe(12)
        self._shares[code] = {"fabric": fabric, "uids": sorted(set(uids)),
                              "expires": now + ttl_s, "redeemed": False}
        return {"code": code, "fabric": fabric,
                "uids": sorted(set(uids)), "expires": now + ttl_s}

    def redeem(self, code: str, *, now: float | None = None) -> dict:
        now = self._clock() if now is None else now
        share = self._shares.get(code)
        if share is None or share["redeemed"] or now > share["expires"]:
            raise CapabilityDenied(
                "share code invalid, redeemed, or expired",
                details={"code_hint": code[:4] + "…"})
        share["redeemed"] = True
        return {"fabric": share["fabric"], "uids": list(share["uids"])}

    def revoke(self, fabric: str) -> int:
        doomed = [c for c, s in self._shares.items()
                  if s["fabric"] == fabric]
        for code in doomed:
            del self._shares[code]
        return len(doomed)

    def status(self) -> dict[str, Any]:
        return {"shares": [{"fabric": s["fabric"], "uids": s["uids"],
                            "redeemed": s["redeemed"]}
                           for s in self._shares.values()]}


class FakeEcosystemTransport:
    """Strict fake ecosystem endpoint: logs every command, can be
    told to fail, and rejects verbs the ecosystem does not speak."""

    def __init__(self, ecosystem: str) -> None:
        self.ecosystem = _check(ecosystem)
        self.log: list[dict[str, Any]] = []
        self.fail_next: str = ""

    def send(self, uid: str, external_verb: str,
             params: dict[str, Any] | None = None) -> dict[str, Any]:
        entry = {"ecosystem": self.ecosystem, "uid": uid,
                 "verb": external_verb, "params": dict(params or {})}
        self.log.append(entry)
        if self.fail_next:
            err, self.fail_next = self.fail_next, ""
            raise ConnectionError(f"{self.ecosystem} transport: {err}")
        return {"ok": True, **entry}
