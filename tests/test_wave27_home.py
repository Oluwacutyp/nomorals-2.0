"""Wave 27 home department: registry, presence, energy, safety,
scenes/routines, ecosystem bridges, away parity, composed hub.

Isolated: fake backends/transports, injected clocks, no sockets.
"""
from __future__ import annotations

import pytest

from nomorals.core.errors import (
    AmbiguousRef,
    CapabilityDenied,
    NotFound,
    StorageError,
)
from nomorals.integrations.home import (
    Action,
    Command,
    CommandQueue,
    ControlGate,
    DeviceRegistry,
    EnergyLedger,
    FakeEcosystemTransport,
    FakeHomeBackend,
    HomeDevice,
    HomeHub,
    InterlockEngine,
    MultiAdmin,
    PresenceTracker,
    Principal,
    Routine,
    RoutineEngine,
    Scene,
    StateSync,
    Tariff,
    Trigger,
    export_devices,
    import_devices,
    parity_report,
)
from nomorals.integrations.home.errors import ControlNotEnabledError


def dev(backend="wemo", device_id="a1", name="Kitchen Lamp",
        dtype="light", room="Kitchen", serial="", **kw):
    address = {"serial": serial} if serial else {}
    address.update(kw.pop("address", {}))
    return HomeDevice(backend=backend, device_id=device_id, name=name,
                      device_type=dtype, room=room, address=address, **kw)


# ── registry ─────────────────────────────────────────────────────────

class TestRegistry:
    def test_multi_route_dedupe_by_serial(self):
        reg = DeviceRegistry(clock=lambda: 1000.0)
        r1 = reg.ingest([dev(serial="SN1")], now=1000)
        r2 = reg.ingest([dev(backend="homeassistant", device_id="light.k",
                             name="Kitchen light renamed", serial="sn1")],
                        now=1010)
        assert (r1["added"], r2["merged"]) == (1, 1)
        (rec,) = reg.all()
        assert len(rec.routes) == 2 and rec.serial == "SN1"

    def test_dedupe_by_name_type_room_without_serial(self):
        reg = DeviceRegistry()
        reg.ingest([dev()], now=1)
        reg.ingest([dev(backend="alexa", device_id="x")], now=2)
        assert len(reg.all()) == 1
        # cloud route is not preferred over local
        assert reg.all()[0].best_route().backend == "wemo"

    def test_best_route_prefers_gate_enabled(self):
        reg = DeviceRegistry()
        reg.ingest([dev(), dev(backend="alexa", device_id="x")], now=1)
        rec = reg.all()[0]
        route = rec.best_route(
            enabled=lambda b, d: b == "alexa")
        assert route.backend == "alexa"

    def test_resolve_alias_ambiguity_and_rooms(self):
        reg = DeviceRegistry()
        reg.ingest([dev(), dev(device_id="a2", name="Kitchen Plug",
                               dtype="switch")], now=1)
        uid = reg.resolve("kitchen lamp").uid
        reg.add_alias(uid, "cooking light")
        assert reg.resolve("Cooking Light").uid == uid
        with pytest.raises(AmbiguousRef):
            reg.resolve("kitchen")
        with pytest.raises(NotFound):
            reg.resolve("garage door")
        assert reg.rooms()[0]["devices"] == 2
        reg.set_group(uid, "evening")
        assert [r.uid for r in reg.by_group("Evening")] == [uid]

    def test_stale_and_persistence_roundtrip(self, tmp_path):
        path = tmp_path / "registry.json"
        reg = DeviceRegistry(path, clock=lambda: 0.0)
        reg.ingest([dev(serial="S9")], now=0)
        assert reg.status(now=2000)["stale"]
        again = DeviceRegistry(path)
        assert again.resolve("kitchen lamp").serial == "S9"
        path.write_text("{corrupt")
        with pytest.raises(StorageError):
            DeviceRegistry(path)


# ── presence ─────────────────────────────────────────────────────────

class TestPresence:
    def test_hysteresis_weak_away_then_silence(self):
        p = PresenceTracker(away_grace_s=600)
        p.signal("Steph", home=True, source="wifi", now=0)
        assert p.mode() == "home"
        p.signal("Steph", home=False, source="wifi", now=60)
        assert p.mode() == "home"  # weak vote does not flip the house
        assert p.tick(now=500) == []
        (event,) = p.tick(now=700)
        assert event["to"] == "away" and event["source"] == "silence"
        assert p.mode() == "away"

    def test_strong_signals_and_overrides(self):
        p = PresenceTracker()
        p.signal("A", home=True, source="geofence", now=0)
        p.signal("B", home=True, source="manual", now=0)
        p.signal("A", home=False, source="geofence", now=10)
        assert p.mode() == "home"  # B still home
        p.set_override("vacation")
        assert p.mode() == "vacation" and not p.anyone_home()
        p.set_override("guest")
        assert p.anyone_home()
        with pytest.raises(ValueError):
            p.set_override("party")

    def test_room_occupancy_ttl(self):
        p = PresenceTracker(occupancy_ttl_s=300)
        p.motion("Kitchen", now=0)
        assert p.occupied_rooms(now=299) == ["Kitchen"]
        assert p.occupied_rooms(now=301) == []


# ── energy ───────────────────────────────────────────────────────────

class TestEnergy:
    def test_trapezoidal_kwh_and_tariff_cost(self):
        # 100W for 1h then 0: trapezoid over two segments = 0.1 kWh
        e = EnergyLedger(tariffs=[Tariff("peak", 17, 21, 0.40),
                                  Tariff("off", 21, 17, 0.10)])
        base = 18 * 3600.0  # 18:00 UTC, peak
        e.record("lamp", 100, now=base, room="Kitchen")
        e.record("lamp", 100, now=base + 3600, room="Kitchen")
        assert e.kwh("lamp", end=base + 3600) == pytest.approx(0.1)
        cost = e.cost("lamp", end=base + 3600)
        assert cost["cost"] == pytest.approx(0.04)
        assert cost["by_tariff"] == {"peak": pytest.approx(0.04)}

    def test_summary_budget_anomalies_shed(self):
        e = EnergyLedger()
        for uid, watts, room, crit in [
                ("fridge", 150, "Kitchen", True),
                ("heater", 1500, "Bedroom", False),
                ("tv", 8, "Lounge", False)]:
            for t in (0, 3600, 7200, 10800):
                e.record(uid, watts, now=t, room=room, critical=crit)
        e.record("heater", 9000, now=14400)  # spike
        summary = e.summary(end=10800, budget_kwh=1.0)
        assert summary["budget"]["over_budget"] is True
        assert summary["rooms"]["Kitchen"]["kwh"] == pytest.approx(0.45)
        kinds = {(a["uid"], a["kind"]) for a in e.anomalies()}
        assert ("tv", "always_on") in kinds
        plan = e.load_shed_plan(target_watts=1000)
        assert plan["met"] and plan["shed"][0]["uid"] == "heater"
        assert "fridge" in plan["protected_critical"]
        assert all(s["uid"] != "fridge" for s in plan["shed"])


# ── safety ───────────────────────────────────────────────────────────

class TestSafety:
    def setup_method(self):
        self.eng = InterlockEngine(clock=lambda: 100.0)

    def test_owner_sovereignty_never_denied(self):
        for mode in ("home", "away", "vacation"):
            d = self.eng.evaluate(Principal("Steph", "owner"), uid="u1",
                                  device_type="lock", action="unlock",
                                  mode=mode, now=100)
            assert d["decision"] == "allow"

    def test_member_confirm_token_single_use_and_expiry(self):
        member = Principal("Sam", "member")
        d = self.eng.evaluate(member, uid="u1", device_type="lock",
                              action="unlock", mode="away", now=100)
        assert d["decision"] == "confirm" and d["confirm_token"]
        ok = self.eng.evaluate(member, uid="u1", device_type="lock",
                               action="unlock", mode="away", now=110,
                               confirm_token=d["confirm_token"])
        assert ok["decision"] == "allow"
        reuse = self.eng.evaluate(member, uid="u1", device_type="lock",
                                  action="unlock", now=111,
                                  confirm_token=d["confirm_token"])
        assert reuse["decision"] == "confirm"  # token consumed
        expired = self.eng.evaluate(
            member, uid="u1", device_type="lock", action="unlock",
            now=100 + 10_000, confirm_token=reuse["confirm_token"])
        assert expired["decision"] == "confirm"

    def test_guest_tenant_automation_and_egress(self):
        guest = Principal("Guest", "guest")
        d = self.eng.evaluate(guest, uid="u1", device_type="lock",
                              action="unlock", now=100)
        assert d["decision"] == "deny"
        scoped = Principal("Tenant", "tenant", frozenset({"lock"}))
        assert self.eng.evaluate(scoped, uid="u1", device_type="lock",
                                 action="unlock", now=100
                                 )["decision"] == "confirm"
        auto = Principal("routine", "automation")
        assert self.eng.evaluate(auto, uid="u1", device_type="garage",
                                 action="open", now=100
                                 )["decision"] == "deny"
        assert self.eng.evaluate(auto, uid="u1", device_type="garage",
                                 action="open", preauthorized=True, now=100
                                 )["decision"] == "allow"
        # egress: anyone, always
        assert self.eng.evaluate(guest, uid="u1", device_type="lock",
                                 action="unlock", params={"inside": True},
                                 now=100)["decision"] == "allow"
        assert len(self.eng.audit) == 5

    def test_hazard_plans_and_watchdogs(self):
        smoke = InterlockEngine.hazard_plan("smoke")
        assert smoke[1]["action"] == "unlock"  # egress early
        with pytest.raises(ValueError):
            InterlockEngine.hazard_plan("meteor")
        devices = [
            {"uid": "g", "type": "garage",
             "state": {"open": True, "since": 0}, "last_seen": 0},
            {"uid": "o", "type": "oven", "state": {"on": True},
             "last_seen": 0},
            {"uid": "l", "type": "lock", "state": {"locked": False},
             "last_seen": 0},
            {"uid": "f", "type": "freezer",
             "state": {"temperature_c": -5}, "last_seen": 0}]
        kinds = {a["kind"] for a in self.eng.watchdogs(
            devices, mode="away", now=5000)}
        assert kinds == {"garage_open", "oven_unattended",
                         "unlocked_away", "freezer_warm"}


# ── scenes / routines ────────────────────────────────────────────────

class TestScenesRoutines:
    def test_scene_capture_dry_run_partial_failure(self):
        records = [
            {"uid": "l1", "type": "light",
             "state": {"on": True, "brightness": 40}},
            {"uid": "lk", "type": "lock", "state": {"locked": True}}]
        scene = Scene.capture("night", records)
        calls = []

        def ctl(target, verb, params):
            calls.append((target, verb))
            if target == "lk":
                raise RuntimeError("jammed")
            return {"status": "ok"}

        dry = scene.apply(ctl, dry_run=True)
        assert dry["succeeded"] == 2 and calls == []
        real = scene.apply(ctl)
        assert real["succeeded"] == 1 and real["failed"] == 1
        assert real["results"][1]["status"] == "error"

    def test_routine_triggers_conditions_cooldown_sun(self):
        eng = RoutineEngine(clock=lambda: 0.0,
                            sun_times={"sunset": "19:30"})
        eng.add_routine(Routine(
            name="dusk", triggers=[Trigger(kind="sun", event="sunset",
                                           offset_min=-30)],
            actions=[Action("lamp", "turn_on")],
            conditions=[{"kind": "presence_mode", "modes": ["home"]}],
            cooldown_s=3600))
        calls = []
        ctl = lambda t, v, p: calls.append((t, v)) or {"status": "ok"}  # noqa: E731
        # 19:00 tick = sunset-30; away -> condition skip reported
        out = eng.fire({"kind": "time", "at": "19:00"}, ctl,
                       context={"mode": "away"}, now=0)
        assert out[0]["status"] == "skipped"
        out = eng.fire({"kind": "time", "at": "19:00"}, ctl,
                       context={"mode": "home"}, now=10)
        assert out[0]["status"] == "ran" and calls == [("lamp", "turn_on")]
        out = eng.fire({"kind": "time", "at": "19:00"}, ctl,
                       context={"mode": "home"}, now=20)
        assert out[0]["reason"] == "cooldown"

    def test_presence_and_state_triggers(self):
        eng = RoutineEngine()
        eng.add_routine(Routine(
            name="welcome",
            triggers=[Trigger(kind="presence", event="arrive")],
            actions=[Action("hall", "turn_on")]))
        eng.add_routine(Routine(
            name="leak",
            triggers=[Trigger(kind="state", target="sensor1",
                              key="wet", equals=True)],
            actions=[Action("valve", "close")]))
        calls = []
        ctl = lambda t, v, p: calls.append(v) or {"status": "ok"}  # noqa: E731
        eng.fire({"kind": "presence", "event": "arrive",
                  "person": "Steph"}, ctl, now=0)
        eng.fire({"kind": "state", "target": "sensor1", "key": "wet",
                  "value": True}, ctl, now=1)
        assert calls == ["turn_on", "close"]


# ── bridges ──────────────────────────────────────────────────────────

RECORDS = [
    {"uid": "dev-1", "name": "Lamp", "type": "light", "room": "Kitchen",
     "capabilities": ["turn_on", "set_brightness", "party_mode"],
     "serial": "S1"},
    {"uid": "dev-2", "name": "Lock", "type": "lock", "room": "Hall",
     "capabilities": ["lock", "unlock"], "serial": "S2"},
    {"uid": "dev-3", "name": "Odd", "type": "hologram", "room": "",
     "capabilities": [], "serial": ""},
]


class TestBridges:
    def test_export_parity_and_losses(self):
        matter = export_devices(RECORDS, "matter")
        assert matter["exported"] == 2
        assert matter["devices"][0]["external_type"] == "dimmable_light"
        assert matter["devices"][0]["lost_capabilities"] == ["party_mode"]
        assert matter["unsupported"][0]["type"] == "hologram"
        report = parity_report(RECORDS)
        assert set(report) == {"matter", "homekit", "alexa", "google",
                               "homeassistant"}
        assert all(r["coverage"] == pytest.approx(2 / 3, abs=1e-3)
                   for r in report.values())
        with pytest.raises(ValueError):
            export_devices(RECORDS, "zigbee-plus")

    def test_import_merges_via_serial(self):
        reg = DeviceRegistry()
        reg.ingest([dev(serial="S1")], now=0)
        sightings = import_devices("matter", [
            {"id": "matter-9", "name": "Lamp", "external_type":
             "dimmable_light", "room": "Kitchen", "serial": "S1"}])
        reg.ingest(sightings, now=1)
        assert len(reg.all()) == 1
        assert {r.backend for r in reg.all()[0].routes} == \
            {"wemo", "matter"}

    def test_multi_admin_share_redeem_revoke(self):
        ma = MultiAdmin(clock=lambda: 0.0)
        share = ma.share("alexa", ["dev-1"], now=0)
        assert ma.redeem(share["code"], now=10)["uids"] == ["dev-1"]
        with pytest.raises(CapabilityDenied):
            ma.redeem(share["code"], now=11)  # single use
        share2 = ma.share("google", ["dev-2"], ttl_s=60, now=0)
        with pytest.raises(CapabilityDenied):
            ma.redeem(share2["code"], now=61)  # expired
        assert ma.revoke("google") == 1

    def test_fake_transport_log_and_failure(self):
        fake = FakeEcosystemTransport("homekit")
        assert fake.send("dev-1", "on=true")["ok"]
        fake.fail_next = "hub unreachable"
        with pytest.raises(ConnectionError):
            fake.send("dev-1", "on=false")
        assert len(fake.log) == 2


# ── away parity ──────────────────────────────────────────────────────

class TestAway:
    def test_queue_idempotency_ttl_priority_retry(self):
        q = CommandQueue(clock=lambda: 0.0, max_retries=1)
        cmd = Command("lamp", "turn_on", idempotency_key="k1")
        assert q.enqueue(cmd, now=0)["queued"]
        assert q.enqueue(Command("lamp", "turn_on",
                                 idempotency_key="k1"),
                         now=0)["duplicate"]
        q.enqueue(Command("lock", "unlock", idempotency_key="stale",
                          ttl_s=60), now=0)
        q.enqueue(Command("lamp", "turn_off", idempotency_key="later",
                          priority=1), now=0)
        ran = []
        report = q.drain(lambda c: ran.append(c.idempotency_key) or {},
                         now=120)
        assert report["expired"] == ["stale"]  # late unlock never fires
        assert ran == ["later", "k1"]  # priority first
        # duplicate after completion still deduped
        assert q.enqueue(Command("lamp", "turn_on",
                                 idempotency_key="k1"),
                         now=130)["duplicate"]

    def test_queue_retry_then_dead_letter(self):
        q = CommandQueue(max_retries=1)
        q.enqueue(Command("x", "turn_on", idempotency_key="k"), now=0)

        def boom(cmd):
            raise ConnectionError("down")

        assert q.drain(boom, now=1)["failed"]
        report = q.drain(boom, now=2)
        assert report["dead_letter"] and report["pending"] == 0

    def test_state_sync_convergence_and_conflicts(self):
        hub, phone = StateSync("hub"), StateSync("phone")
        hub.set("lamp", {"on": True})
        phone.merge(hub.snapshot())
        phone.set("lamp", {"on": False})
        result = hub.merge(phone.snapshot())
        assert result["applied"] == ["lamp"]
        assert hub.snapshot()[0]["state"] == {"on": False}
        # divergent same-version writes conflict, winner deterministic
        a, b = StateSync("aaa"), StateSync("bbb")
        a.set("x", {"v": 1})
        b.set("x", {"v": 2})
        merged = a.merge(b.snapshot())
        assert merged["conflicts"][0]["winner"] == "bbb"
        assert StateSync.diff([], a.snapshot())[0]["uid"] == "x"


# ── composed hub ─────────────────────────────────────────────────────

def make_hub():
    gate = ControlGate()
    backend = FakeHomeBackend([
        {"device_id": "lamp1", "name": "Kitchen Lamp", "type": "light",
         "room": "Kitchen", "state": {"on": False},
         "address": {"serial": "S1"}},
        {"device_id": "lock1", "name": "Front Lock", "type": "lock",
         "room": "Hall", "state": {"locked": True}},
        {"device_id": "valve1", "name": "Main Valve", "type": "valve",
         "room": "Utility", "state": {"open": True}},
    ], gate=gate)
    hub = HomeHub({"fake": backend}, gate=gate, clock=lambda: 1000.0)
    hub.discover_all(now=1000)
    return hub, backend, gate


class TestHub:
    def test_gate_still_refuses_before_transport(self):
        hub, backend, gate = make_hub()
        with pytest.raises(ControlNotEnabledError):
            hub.control("Kitchen Lamp", "turn_on")
        assert backend.control_log == []
        gate.set_enabled("fake", "lamp1", True, by="owner")
        out = hub.control("kitchen lamp", "turn_on", origin="remote")
        assert out["status"] == "ok" and out["state"]["on"] is True
        assert out["origin"] == "remote"  # away parity, same API

    def test_member_unlock_needs_confirmation_guest_denied(self):
        hub, backend, gate = make_hub()
        gate.set_enabled("fake", "lock1", True, by="owner")
        member = Principal("Sam", "member")
        out = hub.control("Front Lock", "unlock", principal=member)
        assert out["status"] == "needs_confirmation"
        assert backend.control_log == []
        out = hub.control("Front Lock", "unlock", principal=member,
                          confirm_token=out["confirm_token"])
        assert out["state"]["locked"] is False
        with pytest.raises(CapabilityDenied):
            hub.control("Front Lock", "unlock",
                        principal=Principal("G", "guest"))
        # owner: immediate, no confirmation dance
        assert hub.control("Front Lock", "lock")["status"] == "ok"

    def test_offline_queue_then_drain_and_expiry(self):
        hub, backend, gate = make_hub()
        gate.set_enabled("fake", "lamp1", True, by="owner")
        hub.online = False
        out = hub.control("Kitchen Lamp", "turn_on", origin="remote",
                          idempotency_key="away-1", now=1000)
        assert out["status"] == "queued" and backend.control_log == []
        hub.online = True
        report = hub.drain_queue(now=1100)
        assert len(report["executed"]) == 1
        assert backend.control_log[0]["action"] == "turn_on"

    def test_scene_routine_hazard_and_status(self):
        hub, backend, gate = make_hub()
        for device_id in ("lamp1", "lock1", "valve1"):
            gate.set_enabled("fake", device_id, True, by="owner")
        hub.routines.add_scene(Scene("evening", [
            Action("Kitchen Lamp", "turn_on"),
            Action("Front Lock", "lock")]))
        # scene runs as automation: lock (standard) ok, no critical
        result = hub.run_scene("evening")
        assert result["failed"] == 0
        # routine with critical action needs owner pre-authorization
        hub.routines.add_routine(Routine(
            name="arrive-unlock",
            triggers=[Trigger(kind="presence", event="arrive")],
            actions=[Action("Front Lock", "unlock")]))
        out = hub.fire({"kind": "presence", "event": "arrive"})
        assert out[0]["results"][0]["status"] == "error"  # denied
        hub.routines.routines["arrive-unlock"].preauthorized = True
        out = hub.fire({"kind": "presence", "event": "arrive"})
        assert out[0]["results"][0]["status"] == "ok"
        # hazard plan + execution closes the valve on leak
        hazard = hub.hazard("water_leak", execute=True)
        assert any(e.get("status") == "ok" for e in hazard["executed"])
        status = hub.status(now=1000)
        assert status["registry"]["devices"] == 3
        assert status["ecosystem_parity"]["matter"]["exported"] == 2
        assert status["presence"]["mode"] == "unknown"

    def test_discovery_partial_failure_degrades_named(self):
        hub, backend, gate = make_hub()
        broken = FakeHomeBackend([], gate=gate, name="broken")
        broken.fail_discovery = True
        hub.add_backend(broken)
        report = hub.discover_all(now=1000)
        assert "broken" in report["errors"]
        assert report["registry"]["devices"] == 3
