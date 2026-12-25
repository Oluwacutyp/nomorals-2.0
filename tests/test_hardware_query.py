"""Wave 141: hardware_query + /v1/devon/hardware. Fake organ leg."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import hardware as hw
from nomorals.tools.hardware import format_hardware_query, hardware_query


def _organ(calls):
    def run(action, params=None):
        calls.append((action, params))
        base = {"ok": True, "host": {"system": "TestOS"}}
        if action == "kinect":
            return {**base, "kinect": {"sdk_present": False,
                                       "device_count": 0,
                                       "sdk_error": "no sdk"}}
        if action == "robot":
            return {**base, "robots": {"robots": [
                {"name": f"r{i}", "simulated": i % 2 == 0}
                for i in range(5)]}}
        return {**base,
                "kinect": {"sdk_present": True, "device_count": 1},
                "robots": {"robots": [{"name": "r0",
                                       "simulated": False}]},
                "serial": {"available": True, "ports": [],
                           "note": "no serial ports found"},
                "present": ["Kinect: 1 device(s)", "robots: 1"],
                "missing": ["serial ports (none)"],
                "summary": "present: Kinect. missing: serial."}
    return run


def test_home_subsystems_paging_no_probe_touch():
    calls = []
    for a in ("home", "subsystems"):
        out = hardware_query(a, limit=2, organ=_organ(calls))
        assert out["ok"] and out["total"] == 6 and out["has_more"]
        assert out["subsystems"][0]["name"] == "host"
    assert calls == []
    seen, offset = [], 0
    while True:
        page = hardware_query("subsystems", limit=2, offset=offset)
        seen += [s["name"] for s in page["subsystems"]]
        if not page["has_more"]:
            break
        offset += 2
    assert len(seen) == len(set(seen)) == 6
    assert "kinect —" in format_hardware_query(
        hardware_query("home", limit=20))


def test_validation_before_touch():
    calls = []
    organ = _organ(calls)
    assert hardware_query("bogus", organ=organ)["error_kind"] \
        == "bad_input"
    assert hardware_query("status", limit=True,
                          organ=organ)["error_kind"] == "bad_input"
    assert hardware_query("status", offset=-1,
                          organ=organ)["error_kind"] == "bad_input"
    assert hardware_query("probe", frames=-1,
                          organ=organ)["error_kind"] == "bad_input"
    assert hardware_query("probe", frames=True,
                          organ=organ)["error_kind"] == "bad_input"
    assert hardware_query("status", frames=3,
                          organ=organ)["error_kind"] == "bad_input"
    assert hardware_query("status", organ=42)["error_kind"] \
        == "bad_input"
    assert calls == []


def test_status_probe_present_missing():
    calls = []
    out = hardware_query("status", organ=_organ(calls))
    assert out["ok"] and out["summary"].startswith("present:")
    assert out["present"] and out["missing"]
    assert out["total"] == 1 and out["robots"][0]["name"] == "r0"
    assert "present: Kinect" in format_hardware_query(out)
    probe = hardware_query("probe", frames=4, organ=_organ(calls))
    assert probe["ok"] and calls[-1] == ("probe", {"frames": 4})
    present = hardware_query("present", limit=1, organ=_organ(calls))
    assert present["present"] == ["Kinect: 1 device(s)"]
    assert present["has_more"] and present["total"] == 2
    missing = hardware_query("missing", organ=_organ(calls))
    assert missing["missing"] == ["serial ports (none)"]
    assert format_hardware_query(missing) == "serial ports (none)"


def test_kinect_missing_reported_never_faked():
    out = hardware_query("kinect", organ=_organ([]))
    assert out["ok"] and out["kinect"]["sdk_present"] is False
    assert format_hardware_query(out) == "Kinect missing — no sdk"


def test_robots_paging_no_repeat_skip():
    seen, offset = [], 0
    while True:
        page = hardware_query("robots", limit=2, offset=offset,
                              organ=_organ([]))
        seen += [r["name"] for r in page["robots"]]
        if not page["has_more"]:
            break
        offset += 2
    assert seen == [f"r{i}" for i in range(5)]
    text = format_hardware_query(
        hardware_query("robot", limit=2, organ=_organ([])))
    assert "r0 (simulated)" in text and "r1" in text


def test_serial_paging_and_unavailable_named(monkeypatch):
    monkeypatch.setattr(hw, "_serial_ports", lambda: {
        "available": True, "note": "",
        "ports": [{"device": f"/dev/tty{i}", "description": "usb"}
                  for i in range(3)]})
    out = hardware_query("serial", limit=2, offset=2)
    assert out["ok"] and out["total"] == 3 and not out["has_more"]
    assert out["ports"][0]["device"] == "/dev/tty2"
    monkeypatch.setattr(hw, "_serial_ports", lambda: {
        "available": False, "ports": [],
        "note": "pyserial is not installed"})
    out = hardware_query("serial")
    assert out["ok"] and out["available"] is False
    assert format_hardware_query(out) == "pyserial is not installed"


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_post_and_error_kinds(monkeypatch):
    monkeypatch.setattr(
        hw, "hardware",
        lambda action="status", **kw: _organ([])(action, kw.get("params")))
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_hardware(
        _req("GET", {"action": "subsystems", "limit": "2",
                     "offset": "2"}))
    assert status == 200 and b'"total": 6' in body
    status, _, body = ep.h_devon_hardware(
        _req("GET", {"action": "status"}))
    assert status == 200 and b"present: Kinect" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_hardware(_req("GET", {"action": "probe",
                                         "frames": "2"}))
    assert e.value.status == 400
    status, _, body = ep.h_devon_hardware(_req(
        "POST", body={"action": "probe", "frames": 2}))
    assert status == 200
    with pytest.raises(HttpError) as e:
        ep.h_devon_hardware(_req("GET", {"action": "bogus"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_hardware(_req("GET", {"action": "status",
                                         "limit": "x"}))
    assert e.value.status == 400
