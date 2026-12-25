"""Wave 134: smarthome_query composition over WeMo/HomeHub organ."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from nomorals.integrations.home import ControlGate, WemoBackend
from nomorals.integrations.home.emulators import (
    WemoEmulator,
    WemoEmulatorTransport,
)
from nomorals.integrations.smarthome_integration import (
    SmartHomeIntegration,
)
from nomorals.tools import smarthome as tool
from nomorals.tools.smarthome import (
    format_smarthome_query,
    smarthome_query,
)

PLUG = {"host": "192.168.1.50:49152", "name": "Kitchen Plug",
        "model": "Socket", "serial": "AAA1", "binary_state": 0}
LAMP = {"host": "192.168.1.51:49152", "name": "Desk Lamp",
        "model": "Dimmer", "serial": "BBB2", "binary_state": 1,
        "brightness": 128}


@pytest.fixture()
def wired():
    emulator = WemoEmulator([PLUG, LAMP])
    gate = ControlGate()
    backend = WemoBackend(
        gate=gate, transport=WemoEmulatorTransport(emulator))
    creds = MagicMock()
    creds.get_credential.side_effect = KeyError("not configured")
    integration = SmartHomeIntegration(
        creds, MagicMock(), wemo_backend=backend,
        control_gate=gate)
    tool.init_smarthome(integration)
    yield emulator
    tool.init_smarthome(None)


def test_home_and_catalogues_no_backend_touch():
    out = smarthome_query("home")
    assert out["ok"] and "devices" in out["hub_actions"]
    assert "owner enables" in format_smarthome_query(out) or \
        "Home ready" in format_smarthome_query(out)
    page = smarthome_query("backends", limit=2, offset=0)
    assert page["ok"] and page["count"] == 2
    assert page["has_more"] is True and page["total"] == 4
    rest = smarthome_query("backends", limit=2, offset=2)
    names = [r["name"] for r in page["backends"] + rest["backends"]]
    assert len(names) == len(set(names)) == 4


def test_validation_before_touch():
    assert smarthome_query("bogus")["error_kind"] == "bad_input"
    assert smarthome_query("list", limit=True)["ok"] is False
    assert smarthome_query("list", offset=-1)["ok"] is False
    assert smarthome_query("on")["ok"] is False
    assert smarthome_query(
        "brightness", device_id="x", value=True)["ok"] is False
    assert smarthome_query(
        "brightness", device_id="x", value=101)["ok"] is False
    assert smarthome_query(
        "devices", role="intruder")["ok"] is False
    assert smarthome_query(
        "subscribe", device_id="x",
        timeout_s=0)["ok"] is False
    assert smarthome_query("unsubscribe")["ok"] is False


def test_discover_list_paged(wired):
    out = smarthome_query("discover", limit=1, offset=0)
    assert out["ok"] and out["total"] == 2 and out["count"] == 1
    assert out["has_more"] is True
    page2 = smarthome_query("list", limit=1, offset=1)
    assert page2["ok"] and page2["count"] == 1
    assert "smarthome list (2)" in format_smarthome_query(
        smarthome_query("list"))


def test_control_refused_until_owner_enables(wired):
    smarthome_query("discover")
    refused = smarthome_query("on", device_id="Kitchen Plug")
    assert refused["ok"] is False
    assert refused["error_kind"] == "refused"
    assert wired.control_calls() == []
    gate = smarthome_query("gate")
    assert gate["ok"]
    device = smarthome_query("device", device_id="Kitchen Plug")
    assert device["ok"] and device["is_on"] is False
    assert device["control_enabled"] is False


def test_enable_then_control_and_brightness(wired):
    found = smarthome_query("discover")
    plug = next(d for d in found["devices"]
                if d["name"] == "Kitchen Plug")
    enabled = smarthome_query(
        "enable", device_id=plug["device_id"], backend="wemo")
    assert enabled["ok"]
    on = smarthome_query("on", device_id="Kitchen Plug")
    assert on["ok"] and on["is_on"] is True
    assert "now on" in format_smarthome_query(on)
    lamp = next(d for d in found["devices"]
                if d["name"] == "Desk Lamp")
    smarthome_query("enable", device_id=lamp["device_id"])
    dim = smarthome_query(
        "brightness", device_id="Desk Lamp", value=40)
    assert dim["ok"]
    smarthome_query("disable", device_id=plug["device_id"])
    again = smarthome_query("off", device_id="Kitchen Plug")
    assert again["error_kind"] == "refused"


def test_no_backend_unavailable_named():
    creds = MagicMock()
    creds.get_credential.side_effect = KeyError("not configured")
    tool.init_smarthome(SmartHomeIntegration(creds, MagicMock()))
    try:
        out = smarthome_query("discover")
        assert out["ok"] is False
        assert out["error_kind"] in ("unavailable", "upstream")
        status = smarthome_query("status")
        assert status["ok"]  # health reports, never faked empty
    finally:
        tool.init_smarthome(None)


def test_hub_group_delegates(wired):
    smarthome_query("discover")
    out = smarthome_query("devices")
    assert out["ok"] and out["count"] == 2
    sun = smarthome_query("sun")
    assert "ok" in sun or "configured" in sun
