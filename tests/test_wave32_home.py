"""Wave 32 home/away deeper: geofence presence + away planning,
energy optimization, device health, routine learning, surface parity.
Fake backends + injected clocks only — no sockets, no network.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
from datetime import UTC, datetime, timedelta

import pytest

from nomorals.core.errors import CapabilityDenied
from nomorals.integrations.home import (
    AwayPlanner,
    ControlGate,
    DeferrableLoad,
    DeviceHealthMonitor,
    EnergyOptimizer,
    FakeHomeBackend,
    GeofenceEngine,
    HomeHub,
    HomeSurface,
    LocationFix,
    ObservedAction,
    RoutineLearner,
    Slot,
    Tariff,
    Zone,
    haversine_m,
)
from nomorals.integrations.home.geofence import point_in_polygon
from nomorals.integrations.home.surface import parse_tokens

DEVICES = [
    {"device_id": "lock1", "name": "Front Door", "type": "lock",
     "room": "Entry", "state": {"locked": False}},
    {"device_id": "plug1", "name": "Kitchen Plug", "type": "switch",
     "room": "Kitchen", "state": {"on": True, "power_w": 500.0}},
    {"device_id": "lamp1", "name": "Entry Lamp", "type": "light",
     "room": "Entry",
     "state": {"on": True, "brightness": 80, "battery_pct": 20,
               "rssi_dbm": -80}},
    {"device_id": "frz1", "name": "Freezer", "type": "freezer",
     "room": "Garage", "state": {"on": True, "power_w": 90.0}},
    {"device_id": "th1", "name": "Thermostat", "type": "thermostat",
     "room": "Hall", "state": {"temperature": 22}},
    {"device_id": "oven1", "name": "Oven", "type": "oven",
     "room": "Kitchen", "state": {"on": True}},
]
T0 = 1_700_000_000.0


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


def slots(prices, start=T0, **kw):
    return [Slot(start=start + i * 1800, duration_min=30,
                 price_per_kwh=p, **kw) for i, p in enumerate(prices)]


# ── geofence ─────────────────────────────────────────────────────────

class TestGeofence:
    def engine(self, dwell=60.0):
        eng = GeofenceEngine(clock=Clock())
        eng.add_zone(Zone("home", 0.0, 0.0, radius_m=150,
                          exit_margin_m=75, dwell_s=dwell, kind="home"))
        return eng

    def test_haversine_and_polygon(self):
        assert haversine_m(0, 0, 0, 1) == pytest.approx(111_195, rel=0.01)
        square = [(0, 0), (0, 1), (1, 1), (1, 0)]
        assert point_in_polygon(0.5, 0.5, square)
        assert not point_in_polygon(2, 0.5, square)

    def test_dwell_required_before_enter(self):
        eng = self.engine()
        first = eng.ingest(LocationFix("sam", 0, 0, at=T0), now=T0)
        assert first["transitions"] == []  # candidate only
        second = eng.ingest(LocationFix("sam", 0, 0, at=T0 + 30),
                            now=T0 + 30)
        assert second["transitions"] == []
        third = eng.ingest(LocationFix("sam", 0, 0, at=T0 + 61),
                           now=T0 + 61)
        assert third["transitions"][0]["to"] == "enter"
        assert eng.at_home("sam") is True

    def test_accuracy_straddle_is_uncertain_never_transition(self):
        eng = self.engine(dwell=0)
        # ~150 m north, ±50 m accuracy: straddles the 150 m fence.
        result = eng.ingest(
            LocationFix("sam", 0.00135, 0, accuracy_m=50, at=T0), now=T0)
        assert result["evaluations"]["home"]["verdict"] == "uncertain"
        assert result["transitions"] == []
        assert eng.at_home("sam") is None

    def test_exit_hysteresis(self):
        eng = self.engine(dwell=0)
        eng.ingest(LocationFix("sam", 0, 0, at=T0), now=T0)
        # 200 m out: beyond enter radius, inside exit boundary (225).
        near = eng.ingest(LocationFix("sam", 0.0018, 0, accuracy_m=10,
                                      at=T0 + 120), now=T0 + 120)
        assert near["transitions"] == []
        assert eng.at_home("sam") is True
        far = eng.ingest(LocationFix("sam", 0.0027, 0, accuracy_m=10,
                                     at=T0 + 240), now=T0 + 240)
        assert far["transitions"][0]["to"] == "exit"

    def test_stale_and_future_fixes_rejected_by_name(self):
        eng = self.engine(dwell=0)
        stale = eng.ingest(LocationFix("sam", 0, 0, at=T0 - 2000), now=T0)
        assert stale == {**stale, "accepted": False,
                         "reason": "stale_fix"}
        future = eng.ingest(LocationFix("sam", 0, 0, at=T0 + 9999),
                            now=T0)
        assert future["reason"] == "future_fix"
        with pytest.raises(ValueError):
            eng.ingest(LocationFix("sam", 999, 0, at=T0), now=T0)

    def test_teleport_held_until_confirmed(self):
        eng = self.engine(dwell=0)
        eng.ingest(LocationFix("sam", 0, 0, at=T0), now=T0)
        jump = eng.ingest(LocationFix("sam", 1.0, 0, at=T0 + 60),
                          now=T0 + 60)
        assert jump["accepted"] is False
        assert jump["reason"] == "suspicious_jump"
        assert eng.at_home("sam") is True  # held, not believed
        confirm = eng.ingest(LocationFix("sam", 1.0001, 0, at=T0 + 120),
                             now=T0 + 120)
        assert confirm["accepted"] is True
        assert confirm["transitions"][0]["to"] == "exit"

    def test_approach_ring_with_eta(self):
        eng = self.engine(dwell=0)
        # ~1.5 km out, then ~1.0 km a minute later: approaching.
        first = eng.ingest(LocationFix("sam", 0.0135, 0, at=T0), now=T0)
        kinds = [t["kind"] for t in first["transitions"]]
        assert "approaching" in kinds
        second = eng.ingest(LocationFix("sam", 0.009, 0, at=T0 + 60),
                            now=T0 + 60)
        # Already approaching: no duplicate event.
        assert all(t["kind"] != "approaching"
                   for t in second["transitions"])
        assert eng.person_zones("sam")["home"]["approaching"] is True

    def test_status_never_leaks_raw_coordinates(self):
        eng = self.engine(dwell=0)
        eng.ingest(LocationFix("sam", 0.001, 0.001, at=T0), now=T0)
        assert "0.001" not in str(eng.status())


# ── away planning ────────────────────────────────────────────────────

def rec(uid, dtype, state, room="", caps=(), groups=(), available=True):
    return {"uid": uid, "name": uid, "type": dtype, "room": room,
            "state": state, "capabilities": list(caps),
            "groups": list(groups), "available": available,
            "routes": [], "last_seen": T0}


class TestAwayPlanner:
    def test_plan_order_protection_and_skips(self):
        plan = AwayPlanner().away_plan([
            rec("oven", "oven", {"on": True}),
            rec("lamp", "light", {"on": True}),
            rec("off-lamp", "light", {"on": False}),
            rec("fridge", "fridge", {"on": True}),
            rec("server", "switch", {"on": True}, groups=["critical"]),
            rec("lock", "lock", {"locked": False}),
            rec("th", "thermostat", {"temperature": 22}),
        ])
        verbs = [(s["uid"], s["verb"]) for s in plan["steps"]]
        assert verbs[0] == ("oven", "turn_off")      # hazards first
        assert verbs[-1] == ("lock", "lock")          # secure last
        assert ("th", "set_temperature") in verbs
        assert set(plan["protected_critical"]) == {"fridge", "server"}
        assert plan["skipped"] == ["off-lamp"]
        assert plan["checklist"][0]["kind"] == "oven_on"

    def test_unfixable_items_land_on_checklist(self):
        plan = AwayPlanner().away_plan([
            rec("lock", "lock", {"locked": False}, available=False),
            rec("garage", "garage", {"open": True}, caps=["open"]),
        ])
        kinds = {c["kind"] for c in plan["checklist"]}
        assert kinds == {"lock_unavailable", "garage_no_close"}
        assert plan["ready"] is False
        assert plan["steps"] == []

    def test_return_plan_unlock_requires_owner(self):
        records = [rec("lock", "lock", {"locked": True}),
                   rec("th", "thermostat", {"temperature": 16}),
                   rec("porch", "light", {"on": False}, room="Porch")]
        plan = AwayPlanner().return_plan(records, dark=True)
        unlock = next(s for s in plan["steps"] if s["verb"] == "unlock")
        assert unlock["requires_owner"] is True
        confirmed = AwayPlanner().return_plan(
            records, dark=True, owner_confirmed=True)
        unlock = next(s for s in confirmed["steps"]
                      if s["verb"] == "unlock")
        assert unlock["requires_owner"] is False
        assert any(s["uid"] == "porch" for s in plan["steps"])

    def test_simulated_presence_deterministic(self):
        records = [rec(f"lamp{i}", "light", {"on": False},
                       room=f"Room{i}") for i in range(6)]
        planner = AwayPlanner()
        first = planner.simulated_presence(records, seed="trip", days=3)
        again = planner.simulated_presence(records, seed="trip", days=3)
        other = planner.simulated_presence(records, seed="else", days=3)
        assert first == again and first != other
        assert all(2 <= sum(1 for s in first if s["day"] == d) <= 4
                   for d in range(3))


# ── energy optimization ──────────────────────────────────────────────

class TestEnergyOpt:
    def test_cheapest_contiguous_window_and_savings(self):
        opt = EnergyOptimizer()
        load = DeferrableLoad("washer", 1000, 60)
        result = opt.schedule_load(
            load, slots([0.40, 0.40, 0.10, 0.10, 0.40]))
        assert result["scheduled"] is True
        assert result["start"] == T0 + 3600
        assert result["cost"] == pytest.approx(0.10)
        assert result["savings"] == pytest.approx(0.30)

    def test_interruptible_picks_cheapest_slots(self):
        opt = EnergyOptimizer()
        load = DeferrableLoad("ev", 1000, 60, interruptible=True)
        result = opt.schedule_load(load, slots([0.10, 0.50, 0.20, 0.05]))
        starts = [s["start"] for s in result["slots"]]
        assert starts == [T0, T0 + 5400]

    def test_infeasible_named(self):
        opt = EnergyOptimizer()
        short = opt.schedule_load(
            DeferrableLoad("x", 100, 600), slots([0.1, 0.1]))
        assert short["reason"] == "window_too_short"
        capped = opt.schedule_load(
            DeferrableLoad("x", 5000, 30), slots([0.1] * 4),
            peak_cap_w=3000)
        assert capped["reason"] == "peak_cap"
        deadline = opt.schedule_load(
            DeferrableLoad("x", 100, 60, deadline=T0 + 1800),
            slots([0.1] * 4))
        assert deadline["reason"] == "window_too_short"

    def test_solar_surplus_discounts_slot(self):
        opt = EnergyOptimizer()
        sunny = [Slot(T0, 30, 0.40, solar_w=1000),
                 Slot(T0 + 1800, 30, 0.20)]
        result = opt.schedule_load(DeferrableLoad("pump", 1000, 30),
                                   sunny)
        assert result["start"] == T0  # free solar beats cheap grid
        assert result["cost"] == 0.0
        assert result["solar_slots"] == 1

    def test_schedule_many_reserves_capacity(self):
        opt = EnergyOptimizer()
        loads = [DeferrableLoad("a", 2000, 30, priority=1),
                 DeferrableLoad("b", 2000, 30, priority=2)]
        result = opt.schedule_many(loads, slots([0.10, 0.40]),
                                   peak_cap_w=3000)
        assert result["scheduled"] == 2
        starts = [r["start"] for r in result["results"]]
        assert starts[0] != starts[1]  # b pushed off the cheap slot

    def test_battery_arbitrage_respects_reserve_and_terminal_soc(self):
        opt = EnergyOptimizer()
        plan = opt.battery_plan(
            slots([0.10] * 4 + [0.50] * 4), capacity_kwh=10,
            soc_kwh=5, reserve_kwh=2)
        assert plan["planned"] is True
        assert plan["savings"] > 0
        assert plan["end_soc_kwh"] >= plan["start_soc_kwh"]
        actions = [a["action"] for a in plan["actions"]]
        assert actions.index("charge") < actions.index("discharge")

    def test_battery_no_arbitrage_no_fake_saving(self):
        opt = EnergyOptimizer()
        plan = opt.battery_plan(slots([0.20] * 8), capacity_kwh=10,
                                soc_kwh=5, reserve_kwh=2)
        assert plan["savings"] <= 0.001  # losses make cycling pointless

    def test_demand_response_comfort_and_staggered_restore(self):
        result = EnergyOptimizer.demand_response([
            {"uid": "heater", "watts": 2000, "comfort_cost": 10},
            {"uid": "plug", "watts": 500, "comfort_cost": 0.1},
            {"uid": "lamp", "watts": 100, "comfort_cost": 0.1},
            {"uid": "fridge", "watts": 150, "critical": True},
        ], target_watts=550)
        assert result["met"] is True
        # Cheapest comfort-per-watt first: plug (0.1/500W) before
        # lamp (0.1/100W), heater's comfort protects it entirely.
        assert [s["uid"] for s in result["shed"]] == ["plug", "lamp"]
        assert result["protected_critical"] == ["fridge"]
        assert result["restore"][0]["restore_after_min"] == 0
        assert result["restore"][1]["restore_after_min"] == 5.0

    def test_slots_from_tariffs_and_forecast(self):
        opt = EnergyOptimizer(tariffs=[Tariff("peak", 0, 12, 0.4),
                                       Tariff("off", 12, 24, 0.1)])
        built = opt.slots_from_tariffs(
            datetime(2024, 1, 1, tzinfo=UTC).timestamp(),
            hours=24)
        assert {s.price_per_kwh for s in built} == {0.4, 0.1}
        samples = [(T0 + i * 3600, 200.0) for i in range(48)]
        forecast = opt.forecast(samples, start=T0, hours=24)
        assert forecast["expected_kwh"] == pytest.approx(4.8)


# ── device health ────────────────────────────────────────────────────

class TestHealth:
    def test_named_deductions_and_grade(self):
        monitor = DeviceHealthMonitor(clock=Clock())
        record = rec("sensor", "sensor",
                     {"battery_pct": 10, "rssi_dbm": -90})
        record["routes"] = [{"backend": "cloud", "local": False}]
        record["firmware"] = "1.0"
        monitor.firmware_latest["sensor"] = "2.0"
        assessed = monitor.assess(record, now=T0)
        kinds = {d["kind"] for d in assessed["deductions"]}
        assert {"battery_critical", "signal_very_weak",
                "firmware_outdated", "cloud_only_route",
                "single_route"} <= kinds
        assert assessed["status"] in ("degraded", "critical")
        assert assessed["firmware_status"] == "outdated"

    def test_no_data_is_unknown_not_healthy(self):
        monitor = DeviceHealthMonitor(clock=Clock())
        record = rec("ghost", "sensor", {})
        record["last_seen"] = 0
        assessed = monitor.assess(record, now=T0)
        assert assessed["status"] == "unknown"
        assert assessed["grade"] == "?"

    def test_battery_forecast_from_drain(self):
        monitor = DeviceHealthMonitor(clock=Clock())
        for day, pct in [(0, 80), (10, 60), (20, 40)]:
            monitor.observe("s", now=T0 + day * 86400, battery_pct=pct)
        forecast = monitor.battery_forecast("s")
        assert forecast["drain_pct_per_day"] == pytest.approx(2.0)
        assert forecast["days_to_critical"] == pytest.approx(12.5)
        assert monitor.battery_forecast("never") is None

    def test_flapping_and_error_rate(self):
        monitor = DeviceHealthMonitor(clock=Clock())
        for i in range(8):
            monitor.observe("s", now=T0 + i * 60,
                            available=i % 2 == 0,
                            error="boom" if i % 2 else "")
        assessed = monitor.assess(rec("s", "sensor", {}), now=T0 + 480)
        kinds = {d["kind"] for d in assessed["deductions"]}
        assert "flapping" in kinds
        assert assessed["error_rate"] == pytest.approx(0.5)

    def test_fleet_maintenance_prioritized(self):
        monitor = DeviceHealthMonitor(clock=Clock())
        fleet = monitor.fleet([
            rec("a", "sensor", {"battery_pct": 5}),
            rec("b", "sensor", {"battery_pct": 25}),
            rec("c", "light", {"on": True}),
        ], now=T0)
        assert fleet["devices"] == 3
        assert fleet["maintenance"][0]["uid"] == "a"
        assert fleet["maintenance"][0]["priority"] == "critical"
        assert fleet["worst"][0]["uid"] == "a"


# ── routine learning ─────────────────────────────────────────────────

MONDAY = datetime(2024, 1, 1, 7, 0, tzinfo=UTC)  # a Monday


def weekday_events(verb="turn_on", target="lamp", days=5, hour=7,
                   minute=0, source="owner"):
    return [ObservedAction(
        at=(MONDAY + timedelta(days=d, hours=hour - 7,
                               minutes=minute)).timestamp(),
        target=target, verb=verb, source=source) for d in range(days)]


class TestLearning:
    def learner(self, events):
        learner = RoutineLearner(clock=Clock(
            (MONDAY + timedelta(days=7)).timestamp()))
        learner.observe_many(events)
        return learner

    def test_weekday_habit_suggested_with_evidence(self):
        learner = self.learner(weekday_events())
        suggestions = learner.suggestions()
        assert len(suggestions) == 1
        s = suggestions[0]
        assert s["kind"] == "time" and s["at"] == "07:00"
        assert s["day_type"] == "weekday"
        assert s["support_days"] == 5
        assert s["confidence"] > 0.7
        assert "07:00" in s["evidence"]

    def test_same_day_repeats_are_not_a_habit(self):
        events = [ObservedAction(at=MONDAY.timestamp() + i * 300,
                                 target="lamp", verb="turn_on")
                  for i in range(6)]
        assert self.learner(events).suggestions() == []

    def test_automation_never_learned_from(self):
        learner = self.learner(weekday_events(source="automation"))
        assert learner.suggestions() == []
        assert learner.observe(ObservedAction(
            at=MONDAY.timestamp(), target="x", verb="turn_on",
            source="routine")) is False

    def test_sequence_pattern(self):
        events = []
        for d in range(5):
            base = (MONDAY + timedelta(days=d, hours=11)).timestamp()
            events.append(ObservedAction(base, "lock", "unlock"))
            events.append(ObservedAction(base + 180, "porch", "turn_on"))
        suggestions = self.learner(events).suggestions()
        seq = [s for s in suggestions if s["kind"] == "sequence"]
        assert len(seq) == 1
        assert seq[0]["after"] == {"target": "lock", "verb": "unlock"}
        assert seq[0]["confidence"] == 1.0

    def test_rejection_suppresses_until_support_grows(self):
        learner = self.learner(weekday_events())
        sid = learner.suggestions()[0]["id"]
        learner.feedback(sid, "rejected")
        assert learner.suggestions() == []
        learner.observe_many(weekday_events(days=12)[7:10])
        # Support grew by 3 weekdays (next Mon–Wed): it returns.
        assert any(s["id"] == sid for s in learner.suggestions())

    def test_install_disabled_and_never_preauthorized(self):
        from nomorals.integrations.home import RoutineEngine
        learner = self.learner(weekday_events())
        sid = learner.suggestions()[0]["id"]
        engine = RoutineEngine()
        installed = learner.install(engine, sid)
        assert installed["enabled"] is False
        assert installed["preauthorized"] is False
        routine = next(iter(engine.routines.values()))
        assert routine.triggers[0].at == "07:00"

    def test_drift_reported_not_averaged(self):
        events = weekday_events(days=4, hour=7) + [
            ObservedAction(
                at=(MONDAY + timedelta(days=d, hours=2)).timestamp(),
                target="lamp", verb="turn_on") for d in range(4, 8)]
        suggestions = self.learner(events).suggestions()
        assert suggestions
        assert any(s["drift"] for s in suggestions)


# ── hub composition ──────────────────────────────────────────────────

class TestHubWave32:
    def test_geofence_drives_presence_and_auto_away_arms(self):
        hub, backend, _gate, clock = make_hub()
        hub.add_zone("home", 0.0, 0.0, radius_m=150, dwell_s=0,
                     kind="home")
        hub.auto_away = True
        home = hub.ingest_location("sam", 0, 0, at=clock.t)
        assert home["mode"] == "home"
        clock.t += 3600
        away = hub.ingest_location("sam", 0.05, 0, at=clock.t)
        assert away["mode"] == "away"
        assert away["auto_away"]["all_verified"] is True
        assert backend.read_state("lock1")["locked"] is True
        assert backend.read_state("oven1")["on"] is False
        assert backend.read_state("frz1")["on"] is True  # protected

    def test_approaching_never_unlocks(self):
        hub, backend, _gate, clock = make_hub()
        backend.set_state("lock1", locked=True)
        hub.registry.resolve("Front Door").state["locked"] = True
        hub.add_zone("home", 0.0, 0.0, radius_m=150, dwell_s=0,
                     kind="home")
        result = hub.ingest_location("sam", 0.01, 0, at=clock.t)
        assert any(t["kind"] == "approaching"
                   for t in result["transitions"])
        assert backend.read_state("lock1")["locked"] is True
        assert backend.control_log == []

    def test_manual_control_feeds_learner_automation_does_not(self):
        hub, _backend, _gate, _clock = make_hub()
        hub.control("Entry Lamp", "turn_off")
        assert hub.learner.status()["observed_actions"] == 1
        hub.apply_away_plan()  # automation principal
        assert hub.learner.status()["observed_actions"] == 1

    def test_health_and_status_and_tick(self):
        hub, _backend, _gate, _clock = make_hub()
        health = hub.device_health()
        assert health["devices"] == len(DEVICES)
        lamp = hub.device_health("Entry Lamp")
        kinds = {d["kind"] for d in lamp["deductions"]}
        assert "battery_low" in kinds and "signal_weak" in kinds
        status = hub.status()
        for key in ("geofence", "away_plan", "device_health",
                    "learning", "auto_away"):
            assert key in status
        tick = hub.tick()
        assert "device_health" in tick
        assert "learned_suggestions" in tick

    def test_energy_wrappers_use_ledger_tariffs(self):
        hub, _backend, _gate, _clock = make_hub()
        hub.energy.tariffs = [Tariff("peak", 0, 12, 0.4),
                              Tariff("off", 12, 24, 0.1)]
        hub.energy.record("dev-0002", 500, now=T0)
        hub.energy.record("dev-0004", 90, now=T0)
        result = hub.optimize_load(
            {"name": "washer", "power_w": 500, "duration_min": 60})
        assert result["scheduled"] is True
        demand = hub.demand_response(target_watts=100)
        assert demand["shed"][0]["uid"] == "dev-0002"
        assert demand["protected_critical"] == ["dev-0004"]


def test_confirm_tokens_never_look_like_cli_flags():
    from nomorals.integrations.home import InterlockEngine, Principal
    engine = InterlockEngine(clock=Clock())
    member = Principal("Alex", "member")
    tokens = [engine.issue_confirmation(member, "dev-1", "unlock")
              for _ in range(50)]
    assert all(t.startswith("cfm_") for t in tokens)


# ── surface parity (chat grammar / CLI / tool share this layer) ─────

class TestSurfaceParity:
    def test_parse_tokens_wave32_grammar(self):
        assert parse_tokens("devices", ["health", "Entry", "Lamp"]) == (
            "health", {"device": "Entry Lamp"})
        op, kw = parse_tokens(
            "presence", ["zone", "home", "6.5", "3.3", "150", "home"])
        assert op == "zone" and kw["kind"] == "home"
        op, kw = parse_tokens("presence",
                              ["location", "sam", "6.5", "3.3", "20"])
        assert op == "location" and kw["accuracy_m"] == 20.0
        op, kw = parse_tokens("energy",
                              ["optimize", "washer", "500", "60", "8"])
        assert op == "optimize" and kw["deadline_hours"] == 8.0
        assert parse_tokens("away", ["arm", "vacation"])[1]["mode"] \
            == "vacation"
        assert parse_tokens("routines", ["learn"])[0] == "learn"
        op, kw = parse_tokens("routines", ["accept", "abc123"])
        assert op == "accept" and kw["suggestion_id"] == "abc123"

    def test_surface_ops_and_authorization(self):
        hub, backend, _gate, _clock = make_hub()
        surface = HomeSurface(hub)
        assert surface.handle("devices", op="health")["devices"] == 6
        assert surface.handle("away", op="plan")["steps"]
        assert surface.handle("routines", op="learn")["suggestions"] == []
        zone = surface.handle("presence", op="zone", name="home",
                              lat=0.0, lon=0.0, kind="home", dwell_s=0)
        assert zone["zone"]["kind"] == "home"
        located = surface.handle("presence", op="location", person="sam",
                                 lat=0.0, lon=0.0)
        assert located["mode"] == "home"
        # Guests cannot spoof location, configure zones, or arm away.
        for action, kw in [
                ("presence", {"op": "location", "person": "x",
                              "lat": 0, "lon": 0}),
                ("presence", {"op": "zone", "name": "x", "lat": 0,
                              "lon": 0}),
                ("away", {"op": "arm"}),
                ("away", {"op": "auto", "enabled": True})]:
            with pytest.raises(CapabilityDenied):
                surface.handle(action, role="guest",
                               principal_name="g", **kw)
        assert backend.control_log == []  # refusals before transport
        armed = surface.handle("away", op="arm")  # owner: immediate
        assert armed["all_verified"] is True

    def test_learned_accept_enable_is_owner_only(self):
        hub, _backend, _gate, clock = make_hub()
        clock.t = (MONDAY + timedelta(days=7)).timestamp()
        hub.learner.observe_many(weekday_events(
            target=hub.registry.resolve("Entry Lamp").uid))
        surface = HomeSurface(hub)
        suggestions = surface.handle("routines", op="learn")["suggestions"]
        assert suggestions
        sid = suggestions[0]["id"]
        with pytest.raises(CapabilityDenied):
            surface.handle("routines", op="accept", suggestion_id=sid,
                           enabled=True, role="member",
                           principal_name="Alex")
        installed = surface.handle("routines", op="accept",
                                   suggestion_id=sid, role="member",
                                   principal_name="Alex")
        assert installed["enabled"] is False

    def test_tool_chat_cli_same_ops(self, capsys):
        from nomorals.agents.partner.runtime_smarthome import (
            RuntimeSmarthomeMixin,
        )
        from nomorals.cmdline.commands.smarthome import (
            _cmd_smarthome,
            register_hub_subparsers,
        )
        from nomorals.tools import smarthome as tool

        hub, _backend, _gate, _clock = make_hub()
        tool.init_home_hub(hub)
        try:
            health = asyncio.run(tool.smarthome(
                action="devices", op="health"))
            assert health["devices"] == 6
            plan = asyncio.run(tool.smarthome(action="away", op="plan"))
            assert plan["steps"]
            chat = RuntimeSmarthomeMixin()
            assert "device health" in chat._control_smarthome(
                "devices health", "c")
            assert "away plan" in chat._control_smarthome(
                "away plan", "c")
            assert "learned routines" in chat._control_smarthome(
                "routines learn", "c")
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="smarthome_action")
            register_hub_subparsers(sub)
            ns = parser.parse_args(["devices", "health", "--json"]
                                   if False else ["devices", "health"])
            ns.json = True
            assert _cmd_smarthome(ns, None) == 0
            assert '"devices": 6' in capsys.readouterr().out
        finally:
            tool.init_home_hub(None)
