"""Wave 180: connectors parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.core.errors import ToolError
from nomorals.tools import connectors as conn_tool
from nomorals.tools.connectors import (ConnectorRegistry,
                                       connectors_is_write,
                                       connectors_query,
                                       format_connectors_query)


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status = status
        self.ok = status < 400
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class _Http:
    """Fake leg: records URLs, answers by substring."""

    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def get(self, url, headers=None):
        self.urls.append(url)
        for needle, payload in self.routes.items():
            if needle in url:
                return _Resp(payload)
        return _Resp({"error": "no route"}, status=404)

    def post_json(self, url, body, headers=None):
        self.urls.append(url)
        return _Resp({"echo": body})


def test_catalogue_and_list_paged_nothing_touched():
    seen = []
    for offset in range(0, 8, 3):
        out = connectors_query("actions", limit=3, offset=offset)
        assert out["ok"] and out["total"] == 8
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 8
    assert out["post_only"] == ["call"]
    assert connectors_is_write("call")
    assert not connectors_is_write("list")
    names = []
    for offset in range(0, 6, 2):
        out = connectors_query("list", limit=2, offset=offset)
        assert out["ok"] and out["total"] == 6
        names += [r["name"] for r in out["connectors"]]
    assert names == ["fx", "github", "http_api", "ip_info",
                     "weather", "wikipedia"]
    assert "Connectors (6):" in format_connectors_query(
        connectors_query("list"))
    assert "Provenance:" in format_connectors_query(
        connectors_query("status"))
    assert not connectors_query("nope")["ok"]


def test_show_and_params_reads():
    out = connectors_query("show", name="github")
    assert out["ok"] and out["connector"]["required"] == ["query"]
    assert out["connector"]["needs_network"] is True
    out = connectors_query("params", name="weather", limit=2)
    assert out["ok"] and out["total"] == 3 and out["has_more"]
    assert all(not r["required"] for r in out["params"])
    out = connectors_query("show", name="ghost")
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "weather" in out["error"]
    assert "github: GitHub search" in format_connectors_query(
        connectors_query("show", name="github"))


def test_validation_before_network():
    http = _Http({})
    bad = [
        ("call", {}),
        ("call", {"name": "github"}),               # missing query
        ("call", {"name": "github",
                  "params": {"query": "x", "bogus": 1}}),
        ("call", {"name": "github", "params": "not json {"}),
        ("call", {"name": "github", "params": [1]}),
        ("call", {"name": 3, "params": {}}),
        ("show", {}),
        ("list", {"limit": True}),
        ("list", {"offset": -1}),
        ("list", {"limit": 0}),
    ]
    for act, kw in bad:
        out = connectors_query(act, http=http, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            (act, kw, out)
    assert http.urls == []  # nothing touched the network
    out = connectors_query("call", name="ghost", http=http)
    assert out["error_kind"] == "not_found" and http.urls == []


def test_call_roundtrip_and_upstream_honest():
    http = _Http({"api.github.com": {
        "total_count": 1,
        "items": [{"full_name": "a/b", "stargazers_count": 5,
                   "description": "d", "html_url": "u",
                   "language": "Python"}]}})
    out = connectors_query(
        "call", name="github",
        params={"query": "language:python sandboxing"}, http=http)
    assert out["ok"] and out["result"]["results"][0]["name"] == "a/b"
    assert "q=language%3Apython+sandboxing" in http.urls[0]
    assert "github result:" in format_connectors_query(out)
    # params as JSON string (brain-tool shape) also works
    out = connectors_query(
        "call", name="github",
        params='{"query": "x"}', http=http)
    assert out["ok"]
    # dead upstream: named, never faked
    out = connectors_query("call", name="wikipedia",
                           params={"title": "Nowhere"},
                           http=_Http({}))
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "404" in out["error"]


def test_isolated_registry_and_token_never_echoed():
    reg = ConnectorRegistry()

    @reg.register_connector("echo", "echo back",
                            params={"token": "str — secret",
                                    "q": "str (optional)"})
    def _echo(params, http):
        return {"q": params.get("q")}

    out = connectors_query("call", name="echo",
                           params={"token": "s3cr3t", "q": "hi"},
                           registry=reg, http=_Http({}))
    assert out["ok"] and out["result"] == {"q": "hi"}
    assert "s3cr3t" not in json.dumps(out)
    assert "s3cr3t" not in format_connectors_query(out)
    # registry itself now refuses unknown params before the fn runs
    with pytest.raises(ToolError, match="unknown params"):
        reg.call("echo", {"token": "x", "nope": 1}, _Http({}))
    assert reg.manifest()[0]["needs_network"] is True


def test_organ_garbage_root_fixes():
    # weather at 0,0 (Gulf of Guinea) is a real place, not missing
    http = _Http({"api.open-meteo.com": {"current": {
        "temperature_2m": 28.0, "weather_code": 0,
        "time": "2026-12-25T12:00"}}})
    out = connectors_query("call", name="weather",
                           params={"lat": 0, "lon": 0}, http=http)
    assert out["ok"] and out["result"]["condition"] == "clear sky"
    assert "latitude=0.0&longitude=0.0" in http.urls[0]
    # out-of-range / garbage coords named before network
    for params in ({"lat": 91, "lon": 0}, {"lat": "x", "lon": 0}):
        out = connectors_query("call", name="weather",
                               params=params, http=_Http({}))
        assert not out["ok"] and out["error_kind"] == "bad_input"
    # city with spaces/& is encoded, not query injection
    http = _Http({"geocoding-api": {"results": [
        {"latitude": 6.5, "longitude": 3.3, "name": "Lagos"}]},
        "api.open-meteo.com": {"current": {"weather_code": "junk"}}})
    out = connectors_query("call", name="weather",
                           params={"city": "Lagos & Sons"}, http=http)
    assert out["ok"] and "name=Lagos+%26+Sons" in http.urls[0]
    assert out["result"]["condition"] == "code junk"  # no crash
    # fx: symbols with no match named, not silently other rates
    http = _Http({"open.er-api.com": {"rates": {"NGN": 1500.0},
                                      "time_last_update_utc": "t"}})
    out = connectors_query("call", name="fx",
                           params={"symbols": "XXX"}, http=http)
    assert not out["ok"] and "XXX" in out["error"]
    out = connectors_query("call", name="fx",
                           params={"base": "US"}, http=_Http({}))
    assert not out["ok"] and out["error_kind"] == "bad_input"
    # wikipedia title encoded
    http = _Http({"wikipedia.org": {"title": "A/B",
                                    "extract": "e"}})
    out = connectors_query("call", name="wikipedia",
                           params={"title": "A/B testing"}, http=http)
    assert out["ok"] and "A%2FB_testing" in http.urls[0]


def test_endpoint_reads_and_post_only():
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_connectors(
        req({"action": "list", "limit": "2", "offset": "2"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 2 and out["total"] == 6
    status, _ctype, raw = svc.h_devon_connectors(
        req({"action": "show", "name": "weather"}))
    assert status == 200
    with pytest.raises(HttpError) as exc:  # call is POST-only
        svc.h_devon_connectors(req({"action": "call",
                                    "name": "weather"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # unknown connector
        svc.h_devon_connectors(req({"action": "show",
                                    "name": "ghost"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:  # missing required param
        svc.h_devon_connectors(req(
            body={"action": "call", "name": "github", "params": {}},
            command="POST"))
    assert exc.value.status == 400
    assert conn_tool.connectors.names()  # organ untouched
