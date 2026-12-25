"""Wave 133: location_query composition over consent/fence organ."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import location as location_mod
from nomorals.tools.location import format_location_query, location_query


def _no_organ(monkeypatch):
    def boom(tail, root=None, person="owner"):
        raise AssertionError(f"organ touched: {tail}")
    monkeypatch.setattr(location_mod, "_run_control", boom)


def test_home_no_organ_touch(monkeypatch):
    _no_organ(monkeypatch)
    monkeypatch.delenv("NM_LOCATION_MAX_SHARE_S", raising=False)
    out = location_query("home")
    assert out["ok"] and "pin" in out["actions"]
    assert out["scopes"] == ["geofence", "reminders", "live-share"]
    assert out["share_ceiling_s"] == 0
    assert out["share_ceiling"] == "unlimited"
    assert "never tracking" in format_location_query(out)


def test_validation_before_organ(monkeypatch):
    _no_organ(monkeypatch)
    assert location_query("bogus")["error_kind"] == "bad_input"
    assert location_query("fences", limit=True)["ok"] is False
    assert location_query("fences", offset=-1)["ok"] is False
    assert location_query("grant", scope="gps")["ok"] is False
    assert location_query("grant")["ok"] is False
    assert location_query("fence", sub="bogus")["ok"] is False
    assert location_query("fence_add", shape="hexagon")["ok"] is False
    assert location_query(
        "fence_add", shape="circle", point="91,3.3",
        radius_m=500)["ok"] is False
    assert location_query(
        "fence_add", shape="circle", point="6.5,3.3",
        radius_m=0)["ok"] is False
    assert location_query(
        "fence_add", shape="circle", point="6.5,3.3",
        radius_m=True)["ok"] is False
    assert location_query(
        "fence_add", shape="polygon",
        points="6.5,3.3;6.6,3.4")["ok"] is False
    assert location_query("pin", point="6.5,181")["ok"] is False
    assert location_query("pin", lat=True, lon=3.3)["ok"] is False
    assert location_query("remind", fence="home",
                          fire_on="near", message="hi")["ok"] is False
    assert location_query("share_start", chat="telegram:1",
                          minutes=0)["ok"] is False
    assert location_query("share_start", chat="telegram:1",
                          minutes=True)["ok"] is False
    assert location_query("share_start", chat="a b",
                          minutes=60)["ok"] is False
    assert location_query("share_start", chat="telegram:1",
                          minutes=60,
                          precision="street")["ok"] is False


def test_scopes_and_precisions_paged(monkeypatch):
    _no_organ(monkeypatch)
    page = location_query("scopes", limit=2)
    assert page["ok"] and page["count"] == 2
    assert page["total"] == 3 and page["has_more"] is True
    rest = location_query("scopes", limit=1, offset=2)
    names = [r["name"] for r in page["scopes"] + rest["scopes"]]
    assert names == ["geofence", "reminders", "live-share"]
    precisions = location_query("precisions")
    assert precisions["total"] == 3
    assert "neighborhood" in format_location_query(precisions)


def test_real_organ_loop(tmp_path):
    root = str(tmp_path / "loc")
    added = location_query(
        "fence_add", shape="circle", point="6.5244,3.3792",
        radius_m=500, label="home", root=root)
    assert added["ok"] and "saved" in added["text"]
    fences = location_query("fences", root=root)
    assert fences["ok"] and fences["total"] == 1
    assert "home" in fences["fences"][0]
    consent = location_query("consent", root=root)
    assert any("geofence: ✅ granted" in row
               for row in consent["consent"])
    rem = location_query("remind", fence="home", fire_on="enter",
                         message="welcome home", root=root)
    assert rem["ok"] and "saved" in rem["text"]
    assert location_query("reminders", root=root)["total"] == 1
    location_query("pin", point="6.6000,3.5000", root=root)
    pin = location_query("pin", point="6.5244,3.3792", root=root)
    assert pin["ok"] and "welcome home" in pin["text"]
    assert "welcome home" in format_location_query(pin)


def test_fences_paged(monkeypatch):
    rows = "\n".join(f"  • fence{i} `id{i}` — circle (inside)"
                     for i in range(5))
    monkeypatch.setattr(
        location_mod, "_run_control",
        lambda tail, root=None, person="owner":
        f"📍 5 fence(s):\n{rows}")
    page = location_query("fences", limit=2, offset=2)
    assert page["ok"] and page["count"] == 2
    assert page["total"] == 5 and page["has_more"] is True
    assert page["fences"][0].startswith("fence2")
    assert "fence4" not in page["text"]
    assert "location fences (5)" in format_location_query(
        location_query("fences"))


def test_not_found_refused_upstream(monkeypatch):
    replies = {
        "fence remove nope": "no fence 'nope' — `/location fence list`.",
        "pin 6.5,3.3": "📍 pin 6.50000,3.30000 not evaluated: "
                       "no consent — grant consent first",
        "share start telegram:1 60 exact":
            "live sharing is off — set NM_MAPS_LIVE_SHARE=1",
    }
    monkeypatch.setattr(
        location_mod, "_run_control",
        lambda tail, root=None, person="owner": replies[tail])
    gone = location_query("fence_remove", ref="nope")
    assert gone["error_kind"] == "not_found"
    pin = location_query("pin", point="6.5,3.3")
    assert pin["error_kind"] == "refused"
    share = location_query("share_start", chat="telegram:1",
                           minutes=60)
    assert share["error_kind"] == "refused"
    assert "live sharing is off" in format_location_query(share)
    monkeypatch.setattr(
        location_mod, "_run_control",
        lambda tail, root=None, person="owner":
        "couldn't evaluate that pin: store exploded")
    bad = location_query("pin", point="6.5,3.3")
    assert bad["error_kind"] == "upstream"


def test_endpoint_get_reads_post_mutations(monkeypatch):
    service = object.__new__(DevonEndpoints)
    seen = {}

    def fake_query(**kw):
        seen.update(kw)
        if kw["action"] == "fence_remove":
            return {"ok": False, "error_kind": "not_found",
                    "error": "no fence 'nope'"}
        return {"ok": True, "action": kw["action"]}

    monkeypatch.setattr(location_mod, "location_query", fake_query)

    def request(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, _raw = service.h_devon_location(
        request("GET", query={"action": "fences", "limit": "2"}))
    assert status == 200 and seen["limit"] == 2
    for query in ({"action": "pin", "point": "6.5,3.3"},
                  {"action": "share", "sub": "start"},
                  {"action": "consent", "sub": "grant"}):
        with pytest.raises(HttpError) as caught:
            service.h_devon_location(request("GET", query=query))
        assert caught.value.status == 400
    status, _ctype, _raw = service.h_devon_location(request(
        "POST", body={"action": "fence_add", "shape": "circle",
                      "point": "6.5,3.3", "radius_m": 500,
                      "person": "someone-else"}))
    assert status == 200 and seen["radius_m"] == 500
    assert "person" not in seen["params"]
    with pytest.raises(HttpError) as caught:
        service.h_devon_location(request(
            "POST", body={"action": "fence_remove", "ref": "nope"}))
    assert caught.value.status == 404
