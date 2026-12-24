"""Wave 35 home/away deeper: Matter/HA bridge adapters (fake
transports), away security patrol, energy arbitrage, multi-home
tenants, chat commands on the shared surface.  No sockets."""
from __future__ import annotations

import copy

import pytest

from nomorals.core.errors import (
    CapabilityDenied,
    NetworkError,
    ValidationError,
)
from nomorals.integrations.home import (
    ControlGate,
    EnergyArbitrage,
    FakeHATransport,
    FakeHomeBackend,
    FakeMatterTransport,
    HomeHub,
    HomeSurface,
    HomeTenancy,
    MarketSlot,
    Principal,
    SecurityPatrol,
    Tariff,
)
from nomorals.integrations.home.errors import ControlNotEnabledError
from nomorals.integrations.home.surface import parse_tokens

T0 = 1_700_000_000.0

DEVICES = [
    {"device_id": "lock1", "name": "Front Door", "type": "lock",
     "room": "Entry", "state": {"locked": True}},
    {"device_id": "lamp1", "name": "Entry Lamp", "type": "light",
     "room": "Entry", "state": {"on": False}},
    {"device_id": "cam1", "name": "Porch Cam", "type": "camera",
     "room": "Porch", "state": {"on": True}},
    {"device_id": "sir1", "name": "Siren", "type": "siren",
     "room": "Hall", "state": {"on": False}},
    {"device_id": "mot1", "name": "Hall Motion", "type": "sensor",
     "room": "Hall", "state": {"occupied": False, "battery_pct": 15}},
    {"device_id": "bed1", "name": "Bedroom Lamp", "type": "light",
     "room": "Bedroom", "state": {"on": False}},
]


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def make_hub(clock=None):
    clock = clock or Clock()
    gate = ControlGate()
    backend = FakeHomeBackend(copy.deepcopy(DEVICES), gate=gate)
    hub = HomeHub({"fake": backend}, gate=gate, clock=clock)
    hub.discover_all()
    for d in DEVICES:
        gate.set_enabled("fake", d["device_id"], True)
    return hub, backend, gate, clock


def matter_transport(clock=None):
    transport = FakeMatterTransport(clock=clock or Clock())
    transport.open_commissioning_window(now=T0)
    transport.commission(
        {"node_id": "node-lamp", "setup_code": "12345678901",
         "name": "Matter Lamp",
         "device_type": "dimmable_light", "room": "Living",
         "serial": "MAT-001", "manufacturer": "Acme",
         "clusters": {"on_off": {"on_off": True},
                      "level_control": {"current_level": 127},
                      "power_source": {"bat_percent_remaining": 160}}},
        setup_code="12345678901", now=T0)
    transport.commission(
        {"node_id": "node-lock", "setup_code": "12345678902",
         "name": "Matter Lock",
         "device_type": "door_lock", "room": "Entry",
         "serial": "MAT-002",
         "clusters": {"door_lock": {"lock_state": 1}}},
        setup_code="12345678902", now=T0)
    transport.commission(
        {"node_id": "node-blind", "setup_code": "12345678903",
         "name": "Matter Blind",
         "device_type": "window_covering", "room": "Living",
         "serial": "MAT-003",
         "clusters": {"window_covering": {
             "current_position_lift_percent100ths": 2500}}},
        setup_code="12345678903", now=T0)
    transport.commission(
        {"node_id": "node-thermo", "setup_code": "12345678904",
         "name": "Matter Thermo",
         "device_type": "thermostat", "room": "Hall",
         "serial": "MAT-004",
         "clusters": {"thermostat": {
             "local_temperature": 2150,
             "occupied_heating_setpoint": 2100}}},
        setup_code="12345678904", now=T0)
    return transport


def ha_transport():
    return FakeHATransport(
        entities=[
            {"entity_id": "light.living", "state": "on",
             "attributes": {"friendly_name": "Living Lamp",
                            "brightness": 128,
                            "supported_color_modes": ["brightness"]}},
            {"entity_id": "lock.front", "state": "locked",
             "attributes": {"friendly_name": "HA Front Lock"}},
            {"entity_id": "climate.hall", "state": "heat",
             "attributes": {"friendly_name": "HA Thermostat",
                            "temperature": 21.0,
                            "current_temperature": 20.5}},
            {"entity_id": "binary_sensor.door", "state": "off",
             "attributes": {"friendly_name": "Door Contact",
                            "device_class": "door"}},
            {"entity_id": "sensor.power", "state": "450.0",
             "attributes": {"friendly_name": "Meter",
                            "device_class": "power"}},
            {"entity_id": "switch.dead", "state": "unavailable",
             "attributes": {"friendly_name": "Dead Plug"}},
            {"entity_id": "sun.sun", "state": "above_horizon",
             "attributes": {"friendly_name": "Sun"}},
        ],
        areas={"light.living": "Living", "lock.front": "Entry"},
        devices={"light.living": {"serial": "HA-001",
                                  "manufacturer": "Acme"}})


def market(prices, *, export=None, start=T0, **kw):
    out = []
    for i, price in enumerate(prices):
        out.append(MarketSlot(
            start=start + i * 3600, duration_min=60,
            import_price_per_kwh=price,
            export_price_per_kwh=(export[i] if export else price / 2),
            **kw))
    return out


# ── Matter adapter ───────────────────────────────────────────────────

class TestMatter:
    def test_commissioning_window_and_code(self):
        transport = FakeMatterTransport(clock=Clock())
        spec = {"node_id": "n1", "device_type": "on_off_light",
                "clusters": {"on_off": {"on_off": False}}}
        with pytest.raises(CapabilityDenied):
            transport.commission(spec, setup_code="12345678901",
                                 now=T0)  # window closed
        transport.open_commissioning_window(now=T0)
        with pytest.raises(CapabilityDenied):
            transport.commission(
                {**spec, "setup_code": "99999999999"},
                setup_code="12345678901", now=T0)  # wrong code
        with pytest.raises(ValidationError):
            transport.commission(spec, setup_code="123", now=T0)
        ok = transport.commission(
            {**spec, "setup_code": "1234-567-8901"},
            setup_code="12345678901", now=T0)
        assert ok["node_id"] == "n1"
        with pytest.raises(ValidationError):
            transport.commission(
                {**spec, "setup_code": "12345678901"},
                setup_code="12345678901", now=T0)  # duplicate

    def test_discovery_scaling_and_capabilities(self):
        hub, _, _, _ = make_hub()
        backend = hub.attach_matter_bridge(matter_transport())
        lamp = hub.registry.resolve("Matter Lamp")
        assert lamp.state["brightness"] == 50       # 127/254
        assert lamp.state["battery_pct"] == 80.0    # 160/2
        assert "set_brightness" in lamp.capabilities
        blind = hub.registry.resolve("Matter Blind")
        assert blind.state["position_pct"] == 75
        assert blind.state["open"] is True
        thermo = hub.registry.resolve("Matter Thermo")
        assert thermo.state["current_temperature"] == 21.5
        assert backend.capabilities().transport == "matter-fake"

    def test_control_gated_before_transport(self):
        hub, _, gate, _ = make_hub()
        transport = matter_transport()
        hub.attach_matter_bridge(transport)
        with pytest.raises(ControlNotEnabledError):
            hub.control("Matter Lamp", "turn_off")
        assert not [e for e in transport.log if e["op"] == "invoke"]
        gate.set_enabled("matter", "node-lamp", True)
        result = hub.control("Matter Lamp", "set_brightness",
                             brightness=50)
        assert result["state"]["brightness"] == 50
        invoke = [e for e in transport.log if e["op"] == "invoke"][-1]
        assert invoke["fields"]["level"] == 127

    def test_lock_thermostat_and_unavailable(self):
        hub, _, gate, _ = make_hub()
        transport = matter_transport()
        hub.attach_matter_bridge(transport)
        for node in ("node-lock", "node-thermo"):
            gate.set_enabled("matter", node, True)
        assert hub.control("Matter Lock", "unlock")["state"][
            "locked"] is False
        heated = hub.control("Matter Thermo", "set_temperature",
                             temperature=23.0)
        assert heated["state"]["temperature"] == 23.0
        transport.set_available("node-lock", False)
        with pytest.raises(NetworkError):
            hub.control("Matter Lock", "lock")

    def test_unknown_cluster_command_refused_by_name(self):
        transport = matter_transport()
        with pytest.raises(ValidationError):
            transport.invoke("node-lamp", "door_lock", "lock_door")
        with pytest.raises(ValidationError):
            transport.invoke("node-lamp", "on_off", "explode")
        with pytest.raises(ValidationError):
            transport.invoke("node-lamp", "level_control",
                             "move_to_level", {})


# ── Home Assistant adapter ───────────────────────────────────────────

class TestHomeAssistant:
    def test_discovery_entities_areas_serial_skip(self):
        hub, _, _, _ = make_hub()
        backend = hub.attach_ha_bridge(ha_transport())
        lamp = hub.registry.resolve("Living Lamp")
        assert lamp.room == "Living"
        assert lamp.serial == "HA-001"
        assert lamp.state["brightness"] == 50       # 128/255
        assert "set_brightness" in lamp.capabilities
        contact = hub.registry.resolve("Door Contact")
        assert contact.state["contact_open"] is False
        meter = hub.registry.resolve("Meter")
        assert meter.state["power_w"] == 450.0
        dead = hub.registry.resolve("Dead Plug")
        assert dead.available is False
        assert "sun.sun" in backend.last_discovery_notes[1]

    def test_service_control_and_readback(self):
        hub, _, gate, _ = make_hub()
        transport = ha_transport()
        hub.attach_ha_bridge(transport)
        gate.set_enabled("homeassistant", "light.living", True)
        gate.set_enabled("homeassistant", "lock.front", True)
        gate.set_enabled("homeassistant", "climate.hall", True)
        result = hub.control("Living Lamp", "set_brightness",
                             brightness=100)
        assert result["state"]["brightness"] == 100
        call = transport.log[-1]
        assert (call["domain"], call["service"]) == ("light", "turn_on")
        assert call["data"]["brightness"] == 255
        assert hub.control("HA Front Lock", "unlock")["state"][
            "locked"] is False
        assert hub.control("HA Thermostat", "set_temperature",
                           temperature=19.5)["state"][
            "temperature"] == 19.5

    def test_unavailable_and_wrong_domain(self):
        hub, _, gate, _ = make_hub()
        transport = ha_transport()
        hub.attach_ha_bridge(transport)
        gate.set_enabled("homeassistant", "switch.dead", True)
        with pytest.raises(NetworkError):
            hub.control("Dead Plug", "turn_on")
        with pytest.raises(ValidationError):
            transport.call_service("lock", "turn_on",
                                   {"entity_id": "lock.front"})
        with pytest.raises(ValidationError):
            transport.call_service("light", "turn_on",
                                   {"entity_id": "lock.front"})

    def test_same_serial_merges_matter_and_ha_routes(self):
        hub, _, gate, _ = make_hub()
        hub.attach_matter_bridge(matter_transport())
        ha = ha_transport()
        ha.devices["light.living"] = {"serial": "MAT-001"}
        hub.attach_ha_bridge(ha)
        lamp = hub.registry.resolve("Matter Lamp")
        backends = {r.backend for r in lamp.routes}
        assert {"matter", "homeassistant"} <= backends
        # Only the HA route is owner-enabled: control must use it.
        gate.set_enabled("homeassistant", "light.living", True)
        result = hub.control(lamp.uid, "turn_off")
        assert result["route"]["backend"] == "homeassistant"

    def test_bridges_surface_export_share_revoke(self):
        hub, _, _, _ = make_hub()
        hub.attach_matter_bridge(matter_transport())
        surface = HomeSurface(hub)
        exported = surface.handle("bridges", op="export",
                                  ecosystem="matter")
        assert exported["exported"] >= 4
        with pytest.raises(CapabilityDenied):
            surface.handle("bridges", op="share", fabric="alexa",
                           devices=["Matter Lamp"], role="guest",
                           principal_name="gwen")
        shared = surface.handle("bridges", op="share", fabric="alexa",
                                devices=["Matter Lamp"])
        assert shared["code"].startswith("shr_")
        revoked = surface.handle("bridges", op="revoke",
                                 fabric="alexa")
        assert revoked["revoked"] == 1


# ── Security patrol ──────────────────────────────────────────────────

class TestPatrol:
    def patrol(self):
        return SecurityPatrol(clock=Clock(), exit_delay_s=60,
                              entry_delay_s=45)

    def test_disarmed_ignores_motion_hazard_always(self):
        patrol = self.patrol()
        assert patrol.ingest_event("motion", uid="m1", room="Hall",
                                   now=T0)["verdict"] == "ignored"
        hazard = patrol.ingest_event("smoke", uid="s1", now=T0)
        assert hazard["verdict"] == "hazard"
        assert hazard["incident"]["severity"] == "critical"

    def test_exit_delay_then_entry_delay_disarm(self):
        patrol = self.patrol()
        patrol.arm("away", now=T0)
        assert patrol.ingest_event("motion", room="Hall",
                                   now=T0 + 10)["reason"] == \
            "exit_delay"
        entry = patrol.ingest_event("contact_open", uid="d1",
                                    room="Entry", now=T0 + 120)
        assert entry["verdict"] == "entry_delay"
        # Follower: interior motion during entry delay does not alarm.
        follower = patrol.ingest_event("motion", room="Hall",
                                       now=T0 + 130)
        assert follower["verdict"] == "entry_delay"
        disarmed = patrol.disarm(now=T0 + 140)
        assert disarmed["cancelled_entry_delay"] is True
        assert patrol.tick(now=T0 + 300)["expired_entry"] is None

    def test_entry_delay_expiry_is_intrusion(self):
        patrol = self.patrol()
        patrol.arm("away", exit_delay_s=0, now=T0)
        patrol.ingest_event("contact_open", uid="d1", now=T0 + 10)
        tick = patrol.tick(now=T0 + 100)
        assert tick["expired_entry"]["verdict"] == "intrusion"
        assert any(step["action"] == "siren"
                   for step in tick["expired_entry"]["plan"])
        assert not any(step["action"] in ("unlock", "open")
                       for step in tick["expired_entry"]["plan"])

    def test_single_motion_suspicious_two_zones_intrusion(self):
        patrol = self.patrol()
        patrol.arm("away", exit_delay_s=0, now=T0)
        first = patrol.ingest_event("motion", uid="m1", room="Hall",
                                    now=T0 + 10)
        assert first["verdict"] == "suspicious"
        assert not any(s["action"] == "siren" for s in first["plan"])
        second = patrol.ingest_event("motion", uid="m2",
                                     room="Kitchen", now=T0 + 40)
        assert second["verdict"] == "intrusion"
        assert second["corroborated_by"]

    def test_camera_person_and_second_perimeter_confirm(self):
        patrol = self.patrol()
        patrol.arm("vacation", exit_delay_s=0, now=T0)
        assert patrol.ingest_event("camera_person", uid="c1",
                                   now=T0 + 5)["verdict"] == "intrusion"
        patrol2 = self.patrol()
        patrol2.arm("away", exit_delay_s=0, now=T0)
        patrol2.ingest_event("contact_open", uid="d1", now=T0 + 5)
        assert patrol2.ingest_event("glass_break", uid="g1",
                                    now=T0 + 10)["verdict"] == \
            "intrusion"

    def test_night_perimeter_only_and_bypass_expiry(self):
        patrol = self.patrol()
        patrol.arm("night", exit_delay_s=0, now=T0)
        assert patrol.ingest_event("motion", room="Hall",
                                   now=T0 + 10)["reason"] == \
            "night_interior"
        patrol.bypass("d1", minutes=30, reason="faulty contact",
                      now=T0)
        patrol.arm("away", exit_delay_s=0, now=T0)
        assert patrol.ingest_event("contact_open", uid="d1",
                                   now=T0 + 60)["reason"] == "bypassed"
        # Hazard from a bypassed sensor still alarms.
        assert patrol.ingest_event("smoke", uid="d1",
                                   now=T0 + 70)["verdict"] == "hazard"
        # Bypass expires: the door counts again.
        assert patrol.ingest_event("contact_open", uid="d1",
                                   now=T0 + 31 * 60)["verdict"] == \
            "entry_delay"

    def test_sweep_findings_coverage_blind_spots(self):
        hub, backend, _, clock = make_hub()
        backend.set_state("lock1", locked=False)
        hub.discover_all()
        hub.patrol.arm("away", exit_delay_s=0, now=T0)
        sweep = hub.patrol_sweep(now=T0)
        kinds = {f["kind"] for f in sweep["findings"]}
        assert "unlocked" in kinds
        assert "sensor_battery_low" in kinds
        assert sweep["secure"] is False
        assert sweep["coverage"]["entry_points"] >= 1
        assert "Bedroom" in sweep["coverage"]["blind_spot_rooms"]
        # Stale patrol is itself reported.
        tick = hub.patrol.tick(now=T0 + 2000)
        assert tick["patrol_stale"] is True

    def test_noisy_sensor_suggestion_never_auto_bypass(self):
        patrol = self.patrol()
        patrol.arm("away", exit_delay_s=0, now=T0)
        for i in range(3):
            result = patrol.ingest_event(
                "motion", uid="m1", room="Hall", now=T0 + i * 1000)
            patrol.resolve(result["incident"]["id"],
                           false_alarm=True, now=T0 + i * 1000)
        assert patrol.noisy_sensors()[0]["uid"] == "m1"
        assert patrol.status(now=T0)["bypasses"] == []

    def test_hub_auto_respond_executes_never_unlocks(self):
        hub, backend, _, _ = make_hub()
        hub.patrol.arm("away", exit_delay_s=0, now=T0)
        result = hub.ingest_security_event("camera_person",
                                           uid="cam1", now=T0 + 5)
        assert result["verdict"] == "intrusion"
        assert "response" not in result  # plan only, no opt-in
        assert backend.read_state("lamp1")["on"] is False
        hub.patrol_auto_respond = True
        result = hub.ingest_security_event("camera_person",
                                           uid="cam1", now=T0 + 10)
        assert backend.read_state("lamp1")["on"] is True
        assert backend.read_state("sir1")["on"] is True
        assert backend.read_state("lock1")["locked"] is True
        assert not [c for c in backend.control_log
                    if c["action"] in ("unlock", "open")]

    def test_security_surface_authorization(self):
        hub, _, _, _ = make_hub()
        surface = HomeSurface(hub)
        with pytest.raises(CapabilityDenied):
            surface.handle("security", op="arm", mode="away",
                           role="guest", principal_name="gwen")
        armed = surface.handle("security", op="arm", mode="night",
                               role="member", principal_name="sam")
        assert armed["mode"] == "night"
        with pytest.raises(CapabilityDenied):
            surface.handle("security", op="bypass",
                           device="Hall Motion", role="member",
                           principal_name="sam")
        bypass = surface.handle("security", op="bypass",
                                device="Hall Motion", minutes=30)
        assert bypass["uid"]
        with pytest.raises(CapabilityDenied):
            surface.handle("security", op="event", kind="motion",
                           role="tenant", principal_name="tina")


# ── Energy arbitrage ─────────────────────────────────────────────────

class TestArbitrage:
    def test_import_export_spread_profit(self):
        plan = EnergyArbitrage().plan(
            market([0.10, 0.50], export=[0.05, 0.40]),
            capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0)
        assert plan["savings"] == pytest.approx(0.30, abs=0.01)
        assert plan["export_kwh"] == pytest.approx(1.0)
        assert plan["equivalent_full_cycles"] == pytest.approx(0.5)
        assert plan["end_soc_kwh"] >= plan["start_soc_kwh"]

    def test_degradation_kills_thin_spread(self):
        plan = EnergyArbitrage().plan(
            market([0.10, 0.50], export=[0.05, 0.40]),
            capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0,
            degradation_per_kwh=0.20)
        assert plan["reason"] == "no_profitable_spread"
        assert plan["actions"] == []
        assert plan["savings"] == 0.0

    def test_reserve_floor_and_export_cap(self):
        plan = EnergyArbitrage().plan(
            market([0.50], export=[0.40]), capacity_kwh=2,
            soc_kwh=2, reserve_kwh=1.5, discharge_w=2000,
            efficiency=1.0, terminal_soc_kwh=1.5)
        assert plan["export_kwh"] <= 0.5 + 1e-9
        assert plan["end_soc_kwh"] >= 1.5
        capped = EnergyArbitrage().plan(
            market([0.50], export=[0.40]), capacity_kwh=4,
            soc_kwh=4, discharge_w=4000, efficiency=1.0,
            export_cap_w=500, terminal_soc_kwh=0)
        assert capped["export_kwh"] <= 0.5 + 1e-9

    def test_solar_curtailed_free_vs_opportunity_cost(self):
        slots = [MarketSlot(T0, 60, 0.30, 0.30, solar_w=2000),
                 MarketSlot(T0 + 3600, 60, 0.35, 0.10,
                            baseline_w=1000)]
        stored = EnergyArbitrage().plan(
            slots, capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0)
        # Storing solar forgoes 0.30 export to save 0.35: thin.
        assert stored["savings"] == pytest.approx(0.05, abs=0.01)
        curtailed = EnergyArbitrage().plan(
            slots, capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0, export_cap_w=0)
        assert curtailed["solar_curtailed_avoided_kwh"] > 0
        assert curtailed["savings"] > stored["savings"] + 0.2

    def test_negative_price_and_cycle_budget(self):
        plan = EnergyArbitrage().plan(
            market([-0.10, 0.50], export=[0.0, 0.40]),
            capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0)
        assert plan["savings"] == pytest.approx(0.50, abs=0.01)
        budgeted = EnergyArbitrage().plan(
            market([0.10, 0.50, 0.10, 0.50],
                   export=[0.05, 0.40, 0.05, 0.40]),
            capacity_kwh=2, soc_kwh=0, charge_w=2000,
            discharge_w=2000, efficiency=1.0, max_cycles=0.25)
        assert budgeted["equivalent_full_cycles"] <= 0.25 + 1e-9
        assert budgeted["within_cycle_budget"] is True

    def test_ev_departure_soc_hard_constraint(self):
        slots = market([0.10, 0.50, 0.10, 0.50],
                       export=[0.05, 0.40, 0.05, 0.40])
        plan = EnergyArbitrage().ev_v2g_plan(
            slots, departure_index=2, departure_soc_kwh=1.5,
            capacity_kwh=2, soc_kwh=0.5, charge_w=2000,
            discharge_w=2000, efficiency=1.0)
        assert plan["planned"] is True
        assert plan["end_soc_kwh"] >= 1.5
        assert all(a["start"] < T0 + 2 * 3600
                   for a in plan["actions"])
        unreachable = EnergyArbitrage().ev_v2g_plan(
            slots, departure_index=0, departure_soc_kwh=1.5,
            capacity_kwh=2, soc_kwh=0.5, efficiency=1.0)
        assert unreachable["planned"] is False
        assert unreachable["reason"] == "departure_soc_unreachable"

    def test_compare_strategies_and_hub_surface(self):
        slots = market([0.10, 0.50], export=[0.05, 0.40],
                       baseline_w=0)
        compared = EnergyArbitrage().compare_strategies(
            slots, capacity_kwh=2, soc_kwh=0, charge_w=1000,
            discharge_w=1000, efficiency=1.0)
        assert compared["best"] == "arbitrage"
        assert compared["strategies"]["arbitrage"]["savings"] >= \
            compared["strategies"]["self_consumption"]["savings"]
        hub, _, _, _ = make_hub()
        hub.energy.tariffs = [Tariff("cheap", 0, 12, 0.10),
                              Tariff("dear", 12, 24, 0.50)]
        surface = HomeSurface(hub)
        op, kw = parse_tokens("energy", ["arbitrage", "10", "5",
                                         "1", "0.05"])
        result = surface.handle("energy", op=op, **kw)
        assert result["planned"] is True
        assert result["reserve_kwh"] == 1.0


# ── Multi-home tenants ───────────────────────────────────────────────

class TestTenants:
    def two_homes(self):
        hub, backend, gate, clock = make_hub()
        home_a = hub.create_home("Flat A", owner="alice")
        home_b = hub.create_home("House B", owner="bob")
        lamp = hub.registry.resolve("Entry Lamp")
        bed = hub.registry.resolve("Bedroom Lamp")
        lock = hub.registry.resolve("Front Door")
        hub.assign_device_to_home(lamp.uid, home_a["id"], by="alice")
        hub.assign_device_to_home(lock.uid, home_a["id"], by="alice")
        hub.assign_device_to_home(bed.uid, home_b["id"], by="bob")
        return hub, backend, home_a, home_b

    def test_cross_home_owner_has_no_rights(self):
        hub, backend, home_a, home_b = self.two_homes()
        # Alice is sovereign in A…
        assert hub.control("Entry Lamp", "turn_on",
                           principal=Principal("alice", "owner")
                           )["status"] == "ok"
        # …and a stranger in B, owner role notwithstanding.
        with pytest.raises(CapabilityDenied):
            hub.control("Bedroom Lamp", "turn_on",
                        principal=Principal("alice", "owner"))
        assert backend.read_state("bed1")["on"] is False
        assert hub.control("Bedroom Lamp", "turn_on",
                           principal=Principal("bob", "owner")
                           )["status"] == "ok"

    def test_tenant_room_allowance_and_critical_scope(self):
        hub, backend, home_a, _ = self.two_homes()
        hub.tenants.add_member(home_a["id"], by="alice", name="tina",
                               role="tenant", rooms=["Entry"])
        assert hub.control("Entry Lamp", "turn_on",
                           principal=Principal("tina", "tenant")
                           )["status"] == "ok"
        # Critical without owner-granted scope: denied by tenancy.
        with pytest.raises(CapabilityDenied):
            hub.control("Front Door", "unlock",
                        principal=Principal("tina", "tenant"))
        # Scoped tenant still confirm-gated by the interlocks.
        hub.tenants.add_member(home_a["id"], by="alice", name="tina",
                               role="tenant", rooms=["Entry"],
                               scopes=["lock"])
        pending = hub.control("Front Door", "unlock",
                              principal=Principal("tina", "tenant"))
        assert pending["status"] == "needs_confirmation"
        done = hub.control("Front Door", "unlock",
                           principal=Principal("tina", "tenant"),
                           confirm_token=pending["confirm_token"])
        assert done["status"] == "ok"

    def test_visibility_isolation(self):
        hub, _, home_a, home_b = self.two_homes()
        records = [r.to_dict() for r in hub.registry.all()]
        assert hub.tenants.visible_devices("alice", home_b["id"],
                                           records) == []
        visible = hub.tenants.visible_devices("alice", home_a["id"],
                                              records)
        assert {r["name"] for r in visible} == \
            {"Entry Lamp", "Front Door"}
        surface = HomeSurface(hub)
        with pytest.raises(CapabilityDenied):
            surface.handle("homes", op="members", home=home_b["id"],
                           role="owner", principal_name="alice")

    def test_invite_lifecycle_and_expiry(self):
        clock = Clock()
        tenants = HomeTenancy(clock=clock)
        home = tenants.create_home("Flat", owner="alice")
        with pytest.raises(CapabilityDenied):
            tenants.invite(home["id"], by="mallory", role="tenant")
        invite = tenants.invite(home["id"], by="alice",
                                role="tenant", rooms=["Bedroom"],
                                membership_days=30, now=T0)
        assert invite["code"].startswith("inv_")
        joined = tenants.accept_invite(invite["code"], name="tina",
                                       now=T0)
        assert joined["membership"]["role"] == "tenant"
        with pytest.raises(CapabilityDenied):
            tenants.accept_invite(invite["code"], name="tom",
                                  now=T0)  # single-use
        expired = tenants.sweep_expired(now=T0 + 31 * 86400)
        assert expired == [{"home": home["id"], "principal": "tina",
                            "role": "tenant"}]
        assert tenants.membership(home["id"], "alice",
                                  now=T0 + 999 * 86400) is not None

    def test_quotas_land_grab_and_audit_isolation(self):
        tenants = HomeTenancy(clock=Clock())
        home_a = tenants.create_home("A", owner="alice",
                                     max_devices=1)
        home_b = tenants.create_home("B", owner="bob")
        tenants.assign_device("dev-1", home_a["id"], by="alice")
        with pytest.raises(CapabilityDenied):
            tenants.assign_device("dev-2", home_a["id"], by="alice")
        with pytest.raises(CapabilityDenied):
            tenants.assign_device("dev-1", home_b["id"], by="bob")
        with pytest.raises(CapabilityDenied):
            tenants.audit(home_a["id"], by="bob")
        assert tenants.audit(home_a["id"], by="alice")

    def test_platform_operator_lists_but_cannot_control(self):
        tenants = HomeTenancy(clock=Clock(),
                              platform_operator="operator")
        home = tenants.create_home("Flat", owner="alice")
        tenants.assign_device("dev-1", home["id"], by="alice")
        listed = tenants.homes_for("operator")
        assert listed[0]["your_role"] == "platform_operator"
        assert listed[0]["members"] == []
        decision = tenants.authorize(
            Principal("operator", "owner"), uid="dev-1",
            device_type="light", room="Entry", action="turn_on")
        assert decision["decision"] == "deny"

    def test_homes_surface_onboarding(self):
        hub, _, _, _ = make_hub()
        surface = HomeSurface(hub)
        # A guest creates their own home and is sovereign there.
        created = surface.handle("homes", op="create",
                                 name="Gwen Flat", role="guest",
                                 principal_name="gwen")
        assert created["owner"] == "gwen"
        listed = surface.handle("homes", op="list", role="guest",
                                principal_name="gwen")
        assert listed["homes"][0]["your_role"] == "owner"
        invite = surface.handle("homes", op="invite",
                                home=created["id"], role="guest",
                                principal_name="gwen")
        # invite op role kwarg is membership role via parse; direct
        # handle passes principal role — owner check is by name.
        assert invite["code"].startswith("inv_")


# ── Chat grammar parity ──────────────────────────────────────────────

class TestChatGrammar:
    def test_parse_tokens_wave35(self):
        assert parse_tokens("security", ["arm", "night"]) == \
            ("arm", {"mode": "night"})
        assert parse_tokens("security", ["patrol"])[0] == "patrol"
        assert parse_tokens("away", ["patrol"])[0] == "patrol"
        op, kw = parse_tokens("security",
                              ["bypass", "Hall", "Motion", "30"])
        assert (op, kw["device"], kw["minutes"]) == \
            ("bypass", "Hall Motion", 30.0)
        op, kw = parse_tokens("bridges",
                              ["share", "alexa", "Matter", "Lamp"])
        assert op == "share" and kw["fabric"] == "alexa"
        op, kw = parse_tokens("homes",
                              ["assign", "Front", "Door", "to",
                               "flat-a-1"])
        assert (op, kw["device"], kw["home"]) == \
            ("assign", "Front Door", "flat-a-1")
        op, kw = parse_tokens("energy",
                              ["arbitrage", "10", "5", "1", "0.05"])
        assert op == "arbitrage" and kw["export_price"] == 0.05

    def test_surface_round_trip_security_and_homes(self):
        hub, _, _, _ = make_hub()
        surface = HomeSurface(hub)
        op, kw = parse_tokens("security", ["arm", "away"])
        assert surface.handle("security", op=op, **kw)["mode"] == \
            "away"
        op, kw = parse_tokens("away", ["patrol"])
        sweep = surface.handle("away", op=op, **kw)
        assert "coverage" in sweep
        op, kw = parse_tokens("homes", ["create", "My", "Flat"])
        created = surface.handle("homes", op=op, **kw)
        assert created["name"] == "My Flat"
        status = surface.handle("status")
        assert status["security"]["mode"] == "away"
        assert status["tenancy"]["homes"] == 1
        assert "parity" in status["bridges"]

    def test_tick_reports_patrol_and_expiry(self):
        hub, _, _, clock = make_hub()
        hub.patrol.arm("away", exit_delay_s=0, now=T0)
        hub.patrol.ingest_event("contact_open", uid="d1", now=T0)
        clock.t = T0 + 120
        tick = hub.tick(now=T0 + 120)
        assert tick["security_patrol"]["expired_entry"]["verdict"] \
            == "intrusion"
        assert tick["expired_memberships"] == []
