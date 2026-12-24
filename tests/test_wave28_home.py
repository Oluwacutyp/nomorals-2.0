"""Wave 28 home: HomeHub chat/CLI/tool wiring, NOAA sun feed, energy
ingest polling.  Fake backends + injected clocks only — no sockets,
no network, no real sleeping.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
from datetime import date, datetime, timedelta, timezone

import pytest

from nomorals.core.errors import CapabilityDenied
from nomorals.integrations.home import (
    ControlGate,
    FakeHomeBackend,
    HomeHub,
    HomeSurface,
    SunTimesProvider,
    provider_from_env,
    sun_times,
)
from nomorals.integrations.home.energy_poll import EnergyPoller, extract_watts
from nomorals.integrations.home.surface import parse_tokens

DEVICES = [
    {"device_id": "lock1", "name": "Front Door", "type": "lock",
     "room": "Entry", "state": {"locked": True}},
    {"device_id": "plug1", "name": "Kitchen Plug", "type": "switch",
     "room": "Kitchen",
     "state": {"on": True, "current_power_mw": 120_000}},
    {"device_id": "lamp1", "name": "Desk Lamp", "type": "light",
     "room": "Office", "state": {"on": True, "brightness": 80}},
    {"device_id": "frz1", "name": "Freezer", "type": "freezer",
     "room": "Garage", "state": {"on": True, "power_w": 90.0,
                                 "temperature_c": -18}},
]


class Clock:
    def __init__(self, t=1_700_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_hub(clock=None, sun=None):
    clock = clock or Clock()
    gate = ControlGate()
    backend = FakeHomeBackend(copy.deepcopy(DEVICES), gate=gate)
    hub = HomeHub({"fake": backend}, gate=gate, clock=clock,
                  sun_provider=sun)
    hub.discover_all()
    for d in DEVICES:
        gate.set_enabled("fake", d["device_id"], True)
    return hub, backend, gate, clock


# ── sun provider (NOAA, local) ───────────────────────────────────────

class TestSun:
    def test_known_times_within_a_minute(self):
        nyc = sun_times(40.7128, -74.0060, date(2024, 6, 21),
                        utc_offset_hours=-4)
        assert nyc["sunrise"] in ("05:24", "05:25", "05:26")
        assert nyc["sunset"] in ("20:30", "20:31", "20:32")
        london = sun_times(51.5074, -0.1278, date(2024, 12, 21))
        assert london["sunrise"] in ("08:03", "08:04", "08:05")
        assert london["sunset"] in ("15:52", "15:53", "15:54")
        assert london["day_length_minutes"] < nyc["day_length_minutes"]

    def test_polar_day_and_night_are_data(self):
        summer = sun_times(69.6492, 18.9553, date(2024, 6, 21),
                           utc_offset_hours=2)
        assert summer["polar"] == "day" and summer["sunrise"] is None
        winter = sun_times(69.6492, 18.9553, date(2024, 12, 21),
                           utc_offset_hours=1)
        assert winter["polar"] == "night"
        assert winter["day_length_minutes"] == 0.0

    def test_engine_feed_and_env(self):
        provider = SunTimesProvider(6.5244, 3.3792, 1)
        feed = provider.engine_feed(date(2024, 3, 20))
        assert set(feed) == {"sunrise", "sunset"}
        assert provider_from_env({}) is None
        assert provider_from_env(
            {"NM_HOME_LATITUDE": "6.5"}) is None
        built = provider_from_env(
            {"NM_HOME_LATITUDE": "6.5", "NM_HOME_LONGITUDE": "3.3",
             "NM_HOME_TZ_OFFSET_HOURS": "1"})
        assert built.latitude == 6.5
        with pytest.raises(ValueError):
            provider_from_env({"NM_HOME_LATITUDE": "999",
                               "NM_HOME_LONGITUDE": "0"})
        with pytest.raises(ValueError):
            SunTimesProvider(91, 0)

    def test_hub_feeds_engine_and_reports_absence(self):
        hub, *_ = make_hub(sun=SunTimesProvider(40.7128, -74.006, -4))
        assert set(hub.routines.sun_times) == {"sunrise", "sunset"}
        assert hub.sun_status()["configured"] is True
        bare, *_ = make_hub()
        assert bare.sun_status()["configured"] is False
        assert "NM_HOME_LATITUDE" in bare.sun_status()["reason"]


# ── energy ingest polling ────────────────────────────────────────────

class TestEnergyPoll:
    def test_extract_watts_units(self):
        assert extract_watts({"current_power_mw": 120_000}) == 120.0
        assert extract_watts({"power_w": 90}) == 90.0
        assert extract_watts({"on": True}) is None
        assert extract_watts({"power": 50}) is None  # ambiguous unit

    def test_poll_once_samples_metered_skips_rest(self):
        hub, *_ = make_hub()
        report = hub.poll_energy()
        assert {s["name"] for s in report["sampled"]} == {
            "Kitchen Plug", "Freezer"}
        assert report["total_watts"] == 210.0
        assert {s["reason"] for s in report["skipped"]} == {
            "no_meter_reading"}
        assert report["errors"] == {}

    def test_poll_feeds_ledger_kwh_and_protects_critical(self):
        hub, backend, _gate, clock = make_hub()
        hub.poll_energy()
        clock.t += 3600
        hub.poll_energy()
        summary = hub.energy.summary(end=clock.t)
        assert summary["kwh"] == pytest.approx(0.21, abs=0.001)
        assert summary["rooms"]["Kitchen"]["kwh"] == pytest.approx(0.12)
        shed = hub.energy.load_shed_plan(target_watts=200)
        assert [s["uid"] for s in shed["shed"]] == [
            hub.registry.resolve("Kitchen Plug").uid]
        assert hub.registry.resolve("Freezer").uid in \
            shed["protected_critical"]

    def test_read_failure_is_named_and_sweep_continues(self):
        hub, backend, *_ = make_hub()
        backend.fail_reads = 1
        report = hub.poll_energy()
        assert len(report["errors"]) == 1
        assert report["sampled"]  # the rest still landed
        assert report["all_failed"] is False

    def test_loop_cycles_backoff_and_reset(self):
        hub, backend, *_ = make_hub()
        waits = []
        poller = EnergyPoller(hub, interval_s=60,
                              sleeper=waits.append)
        backend.fail_reads = 999
        poller.run(cycles=3)
        assert waits == [120.0, 240.0]  # exponential, capped later
        backend.fail_reads = 0
        waits.clear()
        poller.run(cycles=2)
        assert waits == [60.0]  # success resets to plain interval
        assert poller.status()["polls"] == 5


# ── hub tick: sun + presence routines ────────────────────────────────

class TestTick:
    def test_sunset_routine_fires_at_sunset_minute(self):
        provider = SunTimesProvider(40.7128, -74.006, -4)
        day = date(2024, 6, 21)
        sunset = provider.for_date(day)["sunset"]
        hh, mm = (int(x) for x in sunset.split(":"))
        local = datetime(2024, 6, 21, hh, mm,
                         tzinfo=timezone(timedelta(hours=-4)))
        clock = Clock(local.timestamp())
        hub, backend, *_ = make_hub(clock=clock, sun=provider)
        surface = HomeSurface(hub)
        surface.handle("routines", op="add", name="dusk lights",
                       triggers=[{"kind": "sun", "event": "sunset"}],
                       actions=[{"target": "Desk Lamp",
                                 "verb": "turn_off"}])
        result = hub.tick()
        assert [r["routine"] for r in result["routines_fired"]] == [
            "dusk lights"]
        assert backend.read_state("lamp1")["on"] is False

    def test_presence_silence_transition_fires_depart(self):
        hub, backend, _gate, clock = make_hub()
        hub.presence.signal("Steph", home=True, source="manual",
                            now=clock.t)
        clock.t += 10_000  # past away grace
        result = hub.tick()
        assert result["mode"] == "away"
        assert result["presence_transitions"][0]["to"] == "away"


# ── surface commands + authorization ─────────────────────────────────

class TestSurface:
    def test_devices_rooms_assign(self):
        hub, *_ = make_hub()
        surface = HomeSurface(hub)
        devices = surface.handle("devices")
        assert devices["count"] == 4
        rooms = surface.handle("rooms")["rooms"]
        assert {r["room"] for r in rooms} >= {"Kitchen", "Office"}
        surface.handle("rooms", op="assign", device="Desk Lamp",
                       room="Studio")
        studio = surface.handle("rooms", op="devices", room="Studio")
        assert [d["name"] for d in studio["devices"]] == ["Desk Lamp"]

    def test_scenes_capture_and_run(self):
        hub, backend, *_ = make_hub()
        surface = HomeSurface(hub)
        captured = surface.handle("scenes", op="capture", name="now",
                                  room="Office")
        assert captured["plan"]
        backend.set_state("lamp1", on=False, brightness=0)
        result = surface.handle("scenes", op="run", name="now")
        assert result["failed"] == 0
        assert backend.read_state("lamp1")["on"] is True

    def test_owner_unlock_immediate_member_confirms(self):
        hub, backend, *_ = make_hub()
        surface = HomeSurface(hub)
        # Owner sovereignty: no confirm step, ever.
        done = surface.handle("control", op="unlock",
                              device="Front Door")
        assert done["status"] == "ok"
        assert backend.read_state("lock1")["locked"] is False
        backend.set_state("lock1", locked=True)
        # Member: risky action returns a single-use token, device
        # untouched until the token comes back.
        pending = surface.handle("control", op="unlock",
                                 device="Front Door", role="member",
                                 principal_name="Alex")
        assert pending["status"] == "needs_confirmation"
        assert backend.read_state("lock1")["locked"] is True
        confirmed = surface.handle(
            "control", op="unlock", device="Front Door",
            role="member", principal_name="Alex",
            confirm_token=pending["confirm_token"])
        assert confirmed["status"] == "ok"
        assert backend.read_state("lock1")["locked"] is False
        # Token is single-use: replay does not execute.
        backend.set_state("lock1", locked=True)
        replay = surface.handle(
            "control", op="unlock", device="Front Door",
            role="member", principal_name="Alex",
            confirm_token=pending["confirm_token"])
        assert replay["status"] == "needs_confirmation"
        assert backend.read_state("lock1")["locked"] is True

    def test_guest_denied_critical_and_reconfiguration(self):
        hub, backend, *_ = make_hub()
        surface = HomeSurface(hub)
        with pytest.raises(CapabilityDenied):
            surface.handle("control", op="unlock",
                           device="Front Door", role="guest",
                           principal_name="Sam")
        assert backend.control_log == []
        with pytest.raises(CapabilityDenied):
            surface.handle("presence", op="override", mode="vacation",
                           role="guest", principal_name="Sam")
        with pytest.raises(CapabilityDenied):
            surface.handle("away", op="offline", role="member",
                           principal_name="Alex")
        with pytest.raises(CapabilityDenied):
            surface.handle("routines", op="add", name="sneaky",
                           preauthorized=True, role="member",
                           principal_name="Alex", actions=[])

    def test_presence_energy_safety_away_sun(self):
        hub, backend, *_ = make_hub(
            sun=SunTimesProvider(51.5074, -0.1278, 0))
        surface = HomeSurface(hub)
        surface.handle("presence", op="signal", person="Steph",
                       home=True, source="geofence")
        assert surface.handle("presence")["mode"] == "home"
        assert surface.handle("presence", op="override",
                              mode="vacation")["mode"] == "vacation"
        surface.handle("presence", op="override", mode="clear")
        poll = surface.handle("energy", op="poll")
        assert poll["total_watts"] == 210.0
        assert surface.handle("energy")["current_watts"] == 210.0
        safety = surface.handle("safety")
        assert safety["watchdogs"] == []
        hazard = surface.handle("safety", op="hazard", kind="smoke")
        assert hazard["plan"] and hazard["executed"] == []
        # Away: offline control queues, online drains it.
        surface.handle("away", op="offline")
        queued = surface.handle("control", op="turn_off",
                                device="Desk Lamp", origin="remote",
                                idempotency_key="k1")
        assert queued["status"] == "queued"
        assert backend.read_state("lamp1")["on"] is True
        back = surface.handle("away", op="online")
        assert back["drained"]["executed"]
        assert backend.read_state("lamp1")["on"] is False
        assert surface.handle("sun")["configured"] is True

    def test_parse_tokens_grammar(self):
        op, kw = parse_tokens(
            "control", ["unlock", "Front", "Door", "confirm", "tok"])
        assert op == "unlock"
        assert kw == {"device": "Front Door", "confirm_token": "tok"}
        op, kw = parse_tokens("scenes", ["run", "movie", "night",
                                         "--dry-run"])
        assert (op, kw["name"], kw["dry_run"]) == (
            "run", "movie night", True)


# ── tool / chat / CLI wiring ─────────────────────────────────────────

@pytest.fixture()
def wired_tool():
    from nomorals.tools import smarthome as tool
    hub, backend, gate, clock = make_hub(
        sun=SunTimesProvider(40.7128, -74.006, -4))
    tool.init_smarthome(None, hub=hub)
    yield tool, hub, backend
    tool.init_smarthome(None)


class TestSurfaces:
    def test_tool_hub_actions(self, wired_tool):
        tool, hub, backend = wired_tool
        devices = asyncio.run(tool.smarthome(action="devices"))
        assert devices["ok"] and devices["count"] == 4
        energy = asyncio.run(tool.smarthome(action="energy", op="poll"))
        assert energy["total_watts"] == 210.0
        pending = asyncio.run(tool.smarthome(
            action="control", op="unlock", device="Front Door",
            role="member", principal_name="Alex"))
        assert pending["status"] == "needs_confirmation"
        done = asyncio.run(tool.smarthome(
            action="control", op="unlock", device="Front Door",
            role="member", principal_name="Alex",
            confirm_token=pending["confirm_token"]))
        assert done["status"] == "ok"
        sun = asyncio.run(tool.smarthome(action="sun"))
        assert sun["configured"] is True and sun["sunrise"]

    def test_chat_commands(self, wired_tool):
        from nomorals.agents.partner.runtime_smarthome import (
            RuntimeSmarthomeMixin,
        )
        _tool, _hub, backend = wired_tool
        chat = RuntimeSmarthomeMixin()
        assert "Kitchen Plug" in chat._control_smarthome(
            "devices", "owner-chat")
        assert "Kitchen" in chat._control_smarthome("rooms", "c")
        assert "sunrise" in chat._control_smarthome("sun", "c")
        # Owner unlock: immediate.
        out = chat._control_smarthome("control unlock Front Door", "c")
        assert "ok" in out
        assert backend.read_state("lock1")["locked"] is False
        # Member downgrade: confirm token round-trip in chat text.
        backend.set_state("lock1", locked=True)
        out = chat._control_smarthome(
            "as member Alex control unlock Front Door", "c")
        assert "confirmation needed" in out
        token = out.split("`confirm ")[1].split("`")[0]
        out = chat._control_smarthome(
            f"as member Alex control unlock Front Door confirm {token}",
            "c")
        assert "ok" in out
        assert backend.read_state("lock1")["locked"] is False
        assert "energy" in chat._control_smarthome("energy poll", "c")

    def test_cli_hub_commands_and_parser_helper(self, wired_tool,
                                                 capsys):
        from nomorals.cmdline.commands.smarthome import (
            _cmd_smarthome,
            register_hub_subparsers,
        )
        _tool, _hub, backend = wired_tool
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="smarthome_action")
        register_hub_subparsers(sub)
        ns = parser.parse_args(["devices"])
        ns.json = False
        assert _cmd_smarthome(ns, None) == 0
        assert "Kitchen Plug" in capsys.readouterr().out
        ns = parser.parse_args(
            ["control", "unlock", "Front", "Door", "--as", "member",
             "--name", "Alex"])
        ns.json = False
        assert _cmd_smarthome(ns, None) == 0
        out = capsys.readouterr().out
        assert "confirmation needed" in out
        token = out.split("`confirm ")[1].split("`")[0]
        assert backend.read_state("lock1")["locked"] is True
        ns = parser.parse_args(
            ["control", "unlock", "Front", "Door", "confirm", token,
             "--as", "member", "--name", "Alex"])
        ns.json = False
        assert _cmd_smarthome(ns, None) == 0
        assert backend.read_state("lock1")["locked"] is False


def test_tool_register_schema_includes_hub_actions():
    from nomorals.tools import smarthome as tool
    captured = {}

    class Registry:
        context = None

        def register(self, **kw):
            captured.update(kw)

    tool.register(Registry())
    enum = captured["parameters"]["action"]["enum"]
    for action in ("devices", "rooms", "scenes", "routines",
                   "presence", "energy", "safety", "away", "control",
                   "sun", "hub", "tick", "discover", "on"):
        assert action in enum
    assert "confirm_token" in captured["parameters"]
