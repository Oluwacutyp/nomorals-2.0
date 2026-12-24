"""Matter + Home Assistant bridge adapters over fake transports (W35).

Wave 27 ``bridges.py`` could *translate vocabulary* (device type ->
Matter clusters / HA domains, parity losses, multi-admin shares) but
nothing could actually *speak* either ecosystem: no Matter node, no
cluster command, no HA entity, no service call ever reached a device
through the hub.  This module is the adapter layer, code-side with
strict fake transports (the emulator idiom — real Matter
commissioning needs a Thread/Wi-Fi radio + CSA stack, a real HA needs
the owner's instance + long-lived token; both owed live proof, never
claimed):

* :class:`FakeMatterTransport` — nodes with endpoints/clusters/
  attributes, a commissioning window + setup-code check, cluster
  command validation (unknown cluster/command refused by name),
  attribute subscriptions, failure injection, assertion log.
* :class:`MatterBridgeBackend` — a real :class:`HomeBackend`: cluster
  sets become capabilities, attribute scaling is honest Matter
  (level 0-254, thermostat centidegrees, covering percent-100ths,
  temperature centidegrees), control invokes the cluster command and
  returns read-back state.  The owner gate in ``HomeBackend.control``
  still stands in front of every command.
* :class:`FakeHATransport` — HA REST shapes: ``/states`` entities
  with attributes, area/device registries, ``call_service`` with
  domain/service validation and realistic state mutation.
* :class:`HomeAssistantBridgeBackend` — entities become registry
  sightings (entity_id is the device id, area is the room, device
  registry serial feeds multi-route dedupe), verbs become service
  calls (brightness 0-255 <-> percent), ``unavailable`` is data, and
  read-back is the truth after every service call.

Both backends are local routes in the registry, so a lamp seen via
Matter *and* HA (same serial) merges into one record with two routes
and control prefers whichever the owner enabled.
"""

from __future__ import annotations

import time
from typing import Any

from ...core.errors import CapabilityDenied, NetworkError, ValidationError
from .contract import (
    BackendCapabilities,
    HomeBackend,
    HomeDevice,
    clamp,
    clamp_int,
)
from .gate import ControlGate

__all__ = [
    "FakeHATransport",
    "FakeMatterTransport",
    "HomeAssistantBridgeBackend",
    "MatterBridgeBackend",
]

_VERBS = ("turn_on", "turn_off", "set_brightness", "set_temperature",
          "lock", "unlock", "open", "close", "snapshot")


# ── Matter ───────────────────────────────────────────────────────────

#: Matter device type -> Devon device type.
_MATTER_TYPES = {
    "on_off_light": "light", "dimmable_light": "light",
    "color_temperature_light": "light", "extended_color_light": "light",
    "on_off_plug_in_unit": "switch", "on_off_switch": "switch",
    "door_lock": "lock", "thermostat": "thermostat",
    "window_covering": "cover", "temperature_sensor": "sensor",
    "occupancy_sensor": "sensor", "contact_sensor": "sensor",
    "light_sensor": "sensor", "fan": "fan", "pump": "switch",
    "room_air_conditioner": "hvac", "air_purifier": "hvac",
    "camera": "camera", "smoke_co_alarm": "sensor",
    "water_leak_detector": "sensor",
}

#: cluster -> {command: required fields}
_CLUSTER_COMMANDS: dict[str, dict[str, tuple[str, ...]]] = {
    "on_off": {"on": (), "off": (), "toggle": ()},
    "level_control": {"move_to_level": ("level",)},
    "door_lock": {"lock_door": (), "unlock_door": ()},
    "thermostat": {"setpoint_raise_lower": ("mode", "amount")},
    "window_covering": {"up_open": (), "down_close": (),
                        "go_to_lift_percentage": ("percentage",)},
    "fan_control": {"set_percent": ("percent",)},
}

#: cluster -> Devon verbs it grants.
_CLUSTER_VERBS = {
    "on_off": ("turn_on", "turn_off"),
    "level_control": ("set_brightness",),
    "door_lock": ("lock", "unlock"),
    "thermostat": ("set_temperature",),
    "window_covering": ("open", "close"),
    "fan_control": ("turn_on", "turn_off"),
}


class FakeMatterTransport:
    """Strict in-memory Matter fabric: nodes, commissioning window,
    cluster commands, subscriptions.  Rejects what a real stack
    would reject — wrong setup code, closed window, unknown
    cluster/command, missing fields — by name."""

    def __init__(self, *, clock: Any = None) -> None:
        self._clock = clock or time.time
        self.nodes: dict[str, dict[str, Any]] = {}
        self.log: list[dict[str, Any]] = []
        self.fail_next = ""
        self._window_until = 0.0
        self._subscriptions: dict[str, dict[str, Any]] = {}
        self._sub_seq = 0
        self.events: list[dict[str, Any]] = []

    # -- commissioning -------------------------------------------------
    def open_commissioning_window(self, *, ttl_s: float = 180.0,
                                  now: float | None = None) -> dict:
        now = self._clock() if now is None else now
        self._window_until = now + ttl_s
        return {"window_open_until": self._window_until, "ttl_s": ttl_s}

    def commission(self, spec: dict[str, Any], *, setup_code: str,
                   now: float | None = None) -> dict[str, Any]:
        """Commission one node.  The window must be open and the
        11-digit manual setup code must match the node's — a pairing
        code is a credential, not a suggestion."""
        now = self._clock() if now is None else now
        if now > self._window_until:
            raise CapabilityDenied(
                "matter commissioning window is closed",
                details={"node_id": spec.get("node_id", "")})
        code = str(setup_code).replace("-", "").replace(" ", "")
        if not (code.isdigit() and len(code) == 11):
            raise ValidationError(
                "matter setup code must be 11 digits",
                details={"node_id": spec.get("node_id", "")})
        if code != str(spec.get("setup_code", "")).replace("-", ""):
            raise CapabilityDenied(
                "matter setup code does not match this node",
                details={"node_id": spec.get("node_id", "")})
        node_id = str(spec["node_id"])
        if node_id in self.nodes:
            raise ValidationError(
                f"matter node {node_id!r} already commissioned; "
                "remove it before re-commissioning",
                details={"node_id": node_id})
        node = {
            "node_id": node_id,
            "name": str(spec.get("name", node_id)),
            "device_type": str(spec.get("device_type", "on_off_light")),
            "room": str(spec.get("room", "")),
            "serial": str(spec.get("serial", "")),
            "manufacturer": str(spec.get("manufacturer", "")),
            "model": str(spec.get("model", "")),
            "firmware": str(spec.get("firmware", "")),
            "clusters": {str(k): dict(v) for k, v in
                         dict(spec.get("clusters", {})).items()},
            "available": bool(spec.get("available", True)),
            "fabric": str(spec.get("fabric", "devon")),
        }
        self.nodes[node_id] = node
        self.log.append({"op": "commission", "node_id": node_id})
        return {"node_id": node_id, "name": node["name"],
                "device_type": node["device_type"],
                "clusters": sorted(node["clusters"])}

    def decommission(self, node_id: str) -> bool:
        existed = self.nodes.pop(node_id, None) is not None
        if existed:
            self.log.append({"op": "decommission", "node_id": node_id})
        return existed

    def set_available(self, node_id: str, available: bool) -> None:
        self._node(node_id)["available"] = bool(available)

    def set_attribute(self, node_id: str, cluster: str, attribute: str,
                      value: Any) -> None:
        """Device-side change (someone flips the physical switch):
        updates the attribute and notifies subscribers."""
        node = self._node(node_id)
        node["clusters"].setdefault(cluster, {})[attribute] = value
        event = {"node_id": node_id, "cluster": cluster,
                 "attribute": attribute, "value": value,
                 "at": self._clock()}
        self.events.append(event)

    def _node(self, node_id: str) -> dict[str, Any]:
        node = self.nodes.get(node_id)
        if node is None:
            raise NetworkError(f"matter node {node_id!r} not on fabric",
                               details={"node_id": node_id})
        return node

    def _maybe_fail(self) -> None:
        if self.fail_next:
            err, self.fail_next = self.fail_next, ""
            raise NetworkError(f"matter transport: {err}")

    # -- reads / commands ----------------------------------------------
    def read_node(self, node_id: str) -> dict[str, Any]:
        self._maybe_fail()
        node = self._node(node_id)
        return {**node, "clusters": {k: dict(v) for k, v in
                                     node["clusters"].items()}}

    def list_nodes(self) -> list[dict[str, Any]]:
        self._maybe_fail()
        return [self.read_node(nid) for nid in sorted(self.nodes)]

    def invoke(self, node_id: str, cluster: str, command: str,
               fields: dict[str, Any] | None = None) -> dict[str, Any]:
        fields = dict(fields or {})
        self.log.append({"op": "invoke", "node_id": node_id,
                         "cluster": cluster, "command": command,
                         "fields": fields})
        self._maybe_fail()
        node = self._node(node_id)
        if not node["available"]:
            raise NetworkError(
                f"matter node {node_id!r} is unavailable (no route)",
                details={"node_id": node_id})
        if cluster not in node["clusters"]:
            raise ValidationError(
                f"matter node {node_id!r} has no {cluster} cluster",
                details={"node_id": node_id, "cluster": cluster})
        known = _CLUSTER_COMMANDS.get(cluster, {})
        if command not in known:
            raise ValidationError(
                f"matter cluster {cluster} has no command {command!r}",
                details={"cluster": cluster, "command": command})
        missing = [f for f in known[command] if f not in fields]
        if missing:
            raise ValidationError(
                f"matter {cluster}.{command} missing fields {missing}",
                details={"cluster": cluster, "command": command,
                         "missing": missing})
        attrs = node["clusters"][cluster]
        if cluster == "on_off":
            attrs["on_off"] = {"on": True, "off": False}.get(
                command, not attrs.get("on_off", False))
        elif cluster == "level_control":
            attrs["current_level"] = clamp_int(fields["level"], 0, 254)
            node["clusters"].setdefault("on_off", {})["on_off"] = \
                attrs["current_level"] > 0
        elif cluster == "door_lock":
            attrs["lock_state"] = 1 if command == "lock_door" else 2
        elif cluster == "thermostat":
            key = ("occupied_heating_setpoint"
                   if fields["mode"] == "heat"
                   else "occupied_cooling_setpoint")
            attrs[key] = int(attrs.get(key, 2100)) + int(fields["amount"])
        elif cluster == "window_covering":
            pct = {"up_open": 0, "down_close": 10000}.get(
                command, clamp_int(fields.get("percentage", 0), 0, 10000))
            attrs["current_position_lift_percent100ths"] = pct
        elif cluster == "fan_control":
            attrs["percent_setting"] = clamp_int(fields["percent"], 0, 100)
        return {"node_id": node_id, "cluster": cluster,
                "command": command, "attributes": dict(attrs)}

    def subscribe(self, node_id: str, cluster: str) -> str:
        self._node(node_id)
        self._sub_seq += 1
        sid = f"matter-sub-{self._sub_seq}"
        self._subscriptions[sid] = {"node_id": node_id,
                                    "cluster": cluster}
        return sid

    def unsubscribe(self, sid: str) -> bool:
        return self._subscriptions.pop(sid, None) is not None

    def subscriptions(self) -> list[dict[str, Any]]:
        return [{"id": sid, **sub}
                for sid, sub in sorted(self._subscriptions.items())]


def _matter_state(node: dict[str, Any]) -> dict[str, Any]:
    """Cluster attributes -> Devon state, with honest scaling."""
    clusters = node["clusters"]
    state: dict[str, Any] = {}
    on_off = clusters.get("on_off", {})
    if "on_off" in on_off:
        state["on"] = bool(on_off["on_off"])
    level = clusters.get("level_control", {}).get("current_level")
    if level is not None:
        state["brightness"] = round(clamp(level, 0, 254) / 254 * 100)
    lock = clusters.get("door_lock", {}).get("lock_state")
    if lock is not None:
        # Matter DoorLock: 0 not-fully-locked, 1 locked, 2 unlocked.
        state["locked"] = lock == 1
        state["lock_state"] = {0: "not_fully_locked", 1: "locked",
                               2: "unlocked"}.get(lock, "unknown")
    thermo = clusters.get("thermostat", {})
    if "local_temperature" in thermo:
        state["current_temperature"] = thermo["local_temperature"] / 100.0
    if "occupied_heating_setpoint" in thermo:
        state["temperature"] = thermo["occupied_heating_setpoint"] / 100.0
    covering = clusters.get("window_covering", {}).get(
        "current_position_lift_percent100ths")
    if covering is not None:
        # percent100ths: 0 = fully open, 10000 = fully closed.
        state["position_pct"] = round(100 - covering / 100.0)
        state["open"] = covering < 10000
    temp = clusters.get("temperature_measurement", {}).get(
        "measured_value")
    if temp is not None:
        state["temperature_c"] = temp / 100.0
    occ = clusters.get("occupancy_sensing", {}).get("occupancy")
    if occ is not None:
        state["occupied"] = bool(occ & 1) if isinstance(occ, int) \
            else bool(occ)
    contact = clusters.get("boolean_state", {}).get("state_value")
    if contact is not None:
        state["contact_open"] = not bool(contact)
        state["open"] = not bool(contact)
    battery = clusters.get("power_source", {}).get(
        "bat_percent_remaining")
    if battery is not None:
        state["battery_pct"] = battery / 2.0  # Matter: 0-200 = 0-100%
    power = clusters.get("electrical_power_measurement", {}).get(
        "active_power")
    if power is not None:
        state["power_w"] = power / 1000.0  # milliwatts
    return state


class MatterBridgeBackend(HomeBackend):
    """Matter fabric as a hub backend.  Commissioning is explicit
    (window + setup code on the transport); discovery is read-only;
    control goes through the owner gate like every backend."""

    name = "matter"

    def __init__(self, transport: FakeMatterTransport, *,
                 gate: ControlGate | None = None) -> None:
        super().__init__(gate)
        self.transport = transport

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            backend=self.name, transport="matter-fake",
            discovery="fabric-nodes", readable=("state", "clusters"),
            controllable=_VERBS,
            notes="Matter cluster adapter over fake fabric; real "
                  "commissioning/radio owed live proof")

    def discover(self) -> list[HomeDevice]:
        devices = []
        for node in self.transport.list_nodes():
            verbs: list[str] = []
            for cluster in node["clusters"]:
                verbs.extend(_CLUSTER_VERBS.get(cluster, ()))
            devices.append(HomeDevice(
                backend=self.name, device_id=node["node_id"],
                name=node["name"],
                device_type=_MATTER_TYPES.get(node["device_type"],
                                              "sensor"),
                room=node["room"], state=_matter_state(node),
                capabilities=tuple(sorted(set(verbs))),
                address={"serial": node["serial"],
                         "manufacturer": node["manufacturer"],
                         "model": node["model"],
                         "firmware": node["firmware"],
                         "matter_type": node["device_type"],
                         "clusters": sorted(node["clusters"]),
                         "local": True},
                available=node["available"]))
        self.last_discovery_notes = [
            f"matter fabric: {len(devices)} node(s)"]
        return self._register(devices)

    def read_state(self, device_id: str) -> dict[str, Any]:
        self._resolve(device_id)
        return _matter_state(self.transport.read_node(device_id))

    def _control(self, device: HomeDevice, action: str,
                 params: dict[str, Any]) -> dict[str, Any]:
        node_id = device.device_id
        t = self.transport
        if action == "turn_on":
            t.invoke(node_id, "on_off", "on")
        elif action == "turn_off":
            t.invoke(node_id, "on_off", "off")
        elif action == "set_brightness":
            pct = clamp(params.get("brightness", 100), 0, 100)
            t.invoke(node_id, "level_control", "move_to_level",
                     {"level": round(pct / 100 * 254)})
        elif action in ("lock", "unlock"):
            t.invoke(node_id, "door_lock",
                     "lock_door" if action == "lock" else "unlock_door")
        elif action == "set_temperature":
            current = _matter_state(t.read_node(node_id)).get(
                "temperature", 21.0)
            target = clamp(params.get("temperature", current), 5, 35)
            t.invoke(node_id, "thermostat", "setpoint_raise_lower",
                     {"mode": "heat",
                      "amount": round((target - current) * 100)})
        elif action in ("open", "close"):
            t.invoke(node_id, "window_covering",
                     "up_open" if action == "open" else "down_close")
        else:
            raise ValidationError(
                f"matter adapter cannot {action!r}",
                details={"action": action, "device_id": node_id})
        return self.read_state(node_id)

    def subscribe(self, device_id: str, **kw: Any) -> str:
        self._resolve(device_id)
        return self.transport.subscribe(
            device_id, str(kw.get("cluster", "on_off")))

    def unsubscribe(self, subscription_id: str) -> bool:
        return self.transport.unsubscribe(subscription_id)

    def subscriptions(self) -> list[Any]:
        return self.transport.subscriptions()

    def subscription_events(self, sid: str | None = None) -> list[Any]:
        return list(self.transport.events)


# ── Home Assistant ───────────────────────────────────────────────────

_HA_DOMAINS = {
    "light": "light", "switch": "switch", "lock": "lock",
    "climate": "thermostat", "cover": "cover", "fan": "fan",
    "camera": "camera", "alarm_control_panel": "alarm",
    "vacuum": "vacuum", "water_heater": "thermostat",
    "media_player": "tv", "humidifier": "hvac",
}
_HA_SENSOR_CLASSES = {
    "door": "sensor", "window": "sensor", "motion": "sensor",
    "occupancy": "sensor", "smoke": "sensor", "gas": "sensor",
    "moisture": "sensor", "temperature": "sensor",
    "battery": "sensor", "power": "sensor", "energy": "sensor",
}
#: domain -> {service: Devon verb}
_HA_SERVICES: dict[str, dict[str, str]] = {
    "light": {"turn_on": "turn_on", "turn_off": "turn_off"},
    "switch": {"turn_on": "turn_on", "turn_off": "turn_off"},
    "fan": {"turn_on": "turn_on", "turn_off": "turn_off",
            "set_percentage": "set_brightness"},
    "lock": {"lock": "lock", "unlock": "unlock"},
    "climate": {"set_temperature": "set_temperature",
                "turn_on": "turn_on", "turn_off": "turn_off"},
    "cover": {"open_cover": "open", "close_cover": "close",
              "set_cover_position": "open"},
    "camera": {"snapshot": "snapshot"},
    "alarm_control_panel": {"alarm_arm_away": "lock",
                            "alarm_disarm": "unlock"},
    "vacuum": {"start": "turn_on", "return_to_base": "turn_off"},
    "water_heater": {"set_temperature": "set_temperature"},
    "media_player": {"turn_on": "turn_on", "turn_off": "turn_off"},
    "humidifier": {"turn_on": "turn_on", "turn_off": "turn_off"},
}


class FakeHATransport:
    """Strict in-memory HA REST surface: states, registries, services.
    A service call for the wrong domain / unknown service is refused
    by name, like HA's 400; state mutates the way HA's would."""

    def __init__(self, entities: list[dict[str, Any]] | None = None,
                 *, areas: dict[str, str] | None = None,
                 devices: dict[str, dict[str, Any]] | None = None
                 ) -> None:
        self.entities: dict[str, dict[str, Any]] = {}
        for row in entities or []:
            self.add_entity(row)
        #: entity_id -> area name; entity_id -> device registry row.
        self.areas = dict(areas or {})
        self.devices = dict(devices or {})
        self.log: list[dict[str, Any]] = []
        self.fail_next = ""

    def add_entity(self, row: dict[str, Any]) -> None:
        entity_id = str(row["entity_id"])
        self.entities[entity_id] = {
            "entity_id": entity_id,
            "state": str(row.get("state", "off")),
            "attributes": dict(row.get("attributes", {})),
        }

    def set_state(self, entity_id: str, state: str,
                  **attributes: Any) -> None:
        ent = self._entity(entity_id)
        ent["state"] = state
        ent["attributes"].update(attributes)

    def _entity(self, entity_id: str) -> dict[str, Any]:
        ent = self.entities.get(entity_id)
        if ent is None:
            raise NetworkError(
                f"homeassistant entity {entity_id!r} not found",
                details={"entity_id": entity_id})
        return ent

    def _maybe_fail(self) -> None:
        if self.fail_next:
            err, self.fail_next = self.fail_next, ""
            raise NetworkError(f"homeassistant transport: {err}")

    def get_states(self) -> list[dict[str, Any]]:
        self._maybe_fail()
        return [{"entity_id": e["entity_id"], "state": e["state"],
                 "attributes": dict(e["attributes"])}
                for e in sorted(self.entities.values(),
                                key=lambda e: e["entity_id"])]

    def get_state(self, entity_id: str) -> dict[str, Any]:
        self._maybe_fail()
        ent = self._entity(entity_id)
        return {"entity_id": ent["entity_id"], "state": ent["state"],
                "attributes": dict(ent["attributes"])}

    def call_service(self, domain: str, service: str,
                     data: dict[str, Any] | None = None
                     ) -> dict[str, Any]:
        data = dict(data or {})
        self.log.append({"op": "call_service", "domain": domain,
                         "service": service, "data": data})
        self._maybe_fail()
        if service not in _HA_SERVICES.get(domain, {}):
            raise ValidationError(
                f"homeassistant service {domain}.{service} unknown",
                details={"domain": domain, "service": service})
        entity_id = str(data.get("entity_id", ""))
        ent = self._entity(entity_id)
        if entity_id.split(".")[0] != domain:
            raise ValidationError(
                f"homeassistant service {domain}.{service} cannot "
                f"target {entity_id}",
                details={"domain": domain, "entity_id": entity_id})
        if ent["state"] == "unavailable":
            raise NetworkError(
                f"homeassistant entity {entity_id} is unavailable",
                details={"entity_id": entity_id})
        attrs = ent["attributes"]
        if service == "turn_on":
            ent["state"] = "on"
            if "brightness" in data:
                attrs["brightness"] = clamp_int(data["brightness"],
                                                0, 255)
        elif service == "turn_off":
            ent["state"] = "off"
        elif service == "set_percentage":
            attrs["percentage"] = clamp_int(data.get("percentage", 0),
                                            0, 100)
            ent["state"] = "on" if attrs["percentage"] else "off"
        elif service == "lock":
            ent["state"] = "locked"
        elif service == "unlock":
            ent["state"] = "unlocked"
        elif service == "set_temperature":
            attrs["temperature"] = float(data["temperature"])
            if ent["state"] in ("off", "unavailable"):
                ent["state"] = "heat"
        elif service == "open_cover":
            ent["state"], attrs["current_position"] = "open", 100
        elif service == "close_cover":
            ent["state"], attrs["current_position"] = "closed", 0
        elif service == "set_cover_position":
            pos = clamp_int(data.get("position", 0), 0, 100)
            attrs["current_position"] = pos
            ent["state"] = "open" if pos else "closed"
        elif service == "alarm_arm_away":
            ent["state"] = "armed_away"
        elif service == "alarm_disarm":
            ent["state"] = "disarmed"
        elif service == "snapshot":
            attrs["last_snapshot_at"] = time.time()
        elif service == "start":
            ent["state"] = "cleaning"
        elif service == "return_to_base":
            ent["state"] = "docked"
        return self.get_state(entity_id)


def _ha_type(entity_id: str, attributes: dict[str, Any]) -> str | None:
    domain = entity_id.split(".")[0]
    if domain in _HA_DOMAINS:
        return _HA_DOMAINS[domain]
    if domain in ("sensor", "binary_sensor"):
        return _HA_SENSOR_CLASSES.get(
            str(attributes.get("device_class", "")), "sensor")
    return None  # sun/person/zone/weather…: not home devices


def _ha_state(entity_id: str, state: str,
              attributes: dict[str, Any]) -> dict[str, Any]:
    domain = entity_id.split(".")[0]
    out: dict[str, Any] = {"ha_state": state}
    if state in ("on", "off"):
        out["on"] = state == "on"
    if "brightness" in attributes and attributes["brightness"] is not None:
        out["brightness"] = round(
            clamp(attributes["brightness"], 0, 255) / 255 * 100)
    if domain == "lock":
        out["locked"] = state == "locked"
    if domain == "cover":
        pos = attributes.get("current_position")
        if pos is not None:
            out["position_pct"] = pos
        out["open"] = state in ("open", "opening")
    if domain in ("climate", "water_heater"):
        if attributes.get("temperature") is not None:
            out["temperature"] = attributes["temperature"]
        if attributes.get("current_temperature") is not None:
            out["current_temperature"] = \
                attributes["current_temperature"]
        out["on"] = state not in ("off", "unavailable")
    device_class = str(attributes.get("device_class", ""))
    if domain == "binary_sensor":
        if device_class in ("door", "window", "garage_door"):
            out["contact_open"] = state == "on"
            out["open"] = state == "on"
        elif device_class in ("motion", "occupancy", "presence"):
            out["occupied"] = state == "on"
        elif device_class in ("smoke", "gas", "moisture", "problem"):
            out["alarm"] = state == "on"
            out["alarm_kind"] = device_class
    if domain == "sensor":
        try:
            value = float(state)
        except ValueError:
            value = None
        if value is not None:
            key = {"temperature": "temperature_c", "battery":
                   "battery_pct", "power": "power_w",
                   "energy": "energy_kwh", "humidity": "humidity_pct",
                   "illuminance": "lux"}.get(device_class, "value")
            out[key] = value
    for src, dst in (("battery_level", "battery_pct"),
                     ("current_power_w", "power_w"),
                     ("power_w", "power_w")):
        if attributes.get(src) is not None:
            out[dst] = attributes[src]
    return out


class HomeAssistantBridgeBackend(HomeBackend):
    """HA instance as a hub backend (fake transport; the real REST /
    websocket wiring is the owed live proof).  Areas are rooms, the
    device registry serial feeds dedupe against Matter/native
    routes, and non-device domains are skipped by name in the
    discovery notes instead of polluting the registry."""

    name = "homeassistant"

    def __init__(self, transport: FakeHATransport, *,
                 gate: ControlGate | None = None) -> None:
        super().__init__(gate)
        self.transport = transport

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            backend=self.name, transport="homeassistant-fake",
            discovery="states+registries", readable=("state",),
            controllable=_VERBS,
            notes="HA entity/service adapter over fake transport; "
                  "real instance + token owed live proof")

    def discover(self) -> list[HomeDevice]:
        devices, skipped = [], []
        for row in self.transport.get_states():
            entity_id = row["entity_id"]
            dtype = _ha_type(entity_id, row["attributes"])
            if dtype is None:
                skipped.append(entity_id)
                continue
            domain = entity_id.split(".")[0]
            verbs = sorted(set(_HA_SERVICES.get(domain, {}).values()))
            if domain == "light" and row["attributes"].get(
                    "supported_color_modes") not in (None, ["onoff"]):
                verbs = sorted(set(verbs) | {"set_brightness"})
            registry = self.transport.devices.get(entity_id, {})
            devices.append(HomeDevice(
                backend=self.name, device_id=entity_id,
                name=str(row["attributes"].get("friendly_name")
                         or entity_id),
                device_type=dtype,
                room=self.transport.areas.get(entity_id, ""),
                state=_ha_state(entity_id, row["state"],
                                row["attributes"]),
                capabilities=tuple(verbs),
                address={"serial": str(registry.get("serial", "")),
                         "manufacturer": str(
                             registry.get("manufacturer", "")),
                         "model": str(registry.get("model", "")),
                         "firmware": str(
                             registry.get("firmware", "")),
                         "ha_domain": domain, "local": True},
                available=row["state"] != "unavailable"))
        self.last_discovery_notes = [
            f"homeassistant: {len(devices)} entit(ies) as devices",
            f"skipped non-device domains: {skipped}"]
        return self._register(devices)

    def read_state(self, device_id: str) -> dict[str, Any]:
        self._resolve(device_id)
        row = self.transport.get_state(device_id)
        return _ha_state(device_id, row["state"], row["attributes"])

    def _control(self, device: HomeDevice, action: str,
                 params: dict[str, Any]) -> dict[str, Any]:
        entity_id = device.device_id
        domain = entity_id.split(".")[0]
        service = next((s for s, verb in
                        _HA_SERVICES.get(domain, {}).items()
                        if verb == action), None)
        if action == "set_brightness" and domain == "light":
            service = "turn_on"
        if service is None:
            raise ValidationError(
                f"homeassistant {domain} cannot {action!r}",
                details={"action": action, "entity_id": entity_id})
        data: dict[str, Any] = {"entity_id": entity_id}
        if action == "set_brightness":
            pct = clamp(params.get("brightness", 100), 0, 100)
            if domain == "fan":
                data["percentage"] = round(pct)
            else:
                data["brightness"] = round(pct / 100 * 255)
        elif action == "set_temperature":
            data["temperature"] = clamp(
                params.get("temperature", 21.0), 5, 35)
        elif action == "open" and params.get("position_pct") is not None:
            service = "set_cover_position"
            data["position"] = clamp_int(params["position_pct"], 0, 100)
        self.transport.call_service(domain, service, data)
        return self.read_state(entity_id)
