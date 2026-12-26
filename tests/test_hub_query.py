"""Wave 233: hub parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.hub.query import HUB_QUERY_ACTIONS, hub_is_write, hub_query


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_missing_db_creates_nothing(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = hub_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(HUB_QUERY_ACTIONS) == 27
    names = []
    for offset in range(0, 27, 5):
        page = hub_query("actions", context=ctx, limit=5,
                         offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(HUB_QUERY_ACTIONS)
    for write in ("route", "gateway_call", "openapi_import",
                  "openapi_unregister", "call_openapi",
                  "serve_skill", "serve", "stop"):
        assert hub_is_write(write)
    assert not hub_is_write("routes")
    assert not hub_is_write(42)
    status = hub_query("status", context=ctx)
    assert status["ok"] and status["ready"] is False
    assert status["db_state"] == "missing"
    assert hub_query("routes", context=ctx, limit=2)["count"] == 2
    assert hub_query("config", context=ctx)["ok"]
    assert hub_query("receipts", context=ctx)["ready"] is False
    assert hub_query("doctor", context=ctx)["doctor"][
        "db_state"] == "missing"
    assert hub_query("health", context=ctx)["ok"]
    assert hub_query("discover", context=ctx)["ok"]
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert hub_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert hub_query("home")["home"] == str(tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_touch(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        (42, {}), ("bogus-secret", {}),
        ("routes", {"limit": 0}), ("routes", {"limit": True}),
        ("routes", {"limit": "2"}), ("routes", {"offset": -1}),
        ("routes", {"goal": "x"}), ("route", {}),
        ("route", {"goal": "x", "execute": "false"}),
        ("route", {"goal": "x", "args": "bare"}),
        ("gateway_call", {"server": "s"}),
        ("openapi_import", {"doc": "bare-string"}),
        ("openapi_import", {}),
        ("call_openapi", {"doc": {}, "tool": "t"}),
        ("serve", {"port": 70000}), ("serve", {"port": True}),
        ("serve", {"port": "8861"}),
        ("serve", {"max_body_bytes": -1}),
        ("serve", {"token": 42}),
        ("stop", {}), ("stop", {"confirm": "false"}),
        ("describe", {"kind": "bogus", "name": "x"}),
        ("describe", {"kind": "tool"}),
        ("status", {"actor": "mallory"}),
        ("status", {"actor": "  "}),
        ("status", {"home": "  "}),
    ]
    for action, kw in bad:
        out = hub_query(action, context=ctx, **kw)
        assert not out["ok"], (action, kw)
        assert "secret" not in out["error"]
        assert "mallory" not in out["error"]
    assert list(tmp_path.iterdir()) == []


def test_openapi_import_unregister_roundtrip(tmp_path):
    ctx = _ctx(tmp_path)
    doc = {"openapi": "3.0.0",
           "info": {"title": "Demo", "version": "1"},
           "servers": [{"url": "https://example.invalid"}],
           "paths": {"/ping": {"get": {
               "operationId": "ping",
               "responses": {"200": {"description": "ok"}}}}}}
    out = hub_query("openapi_import", context=ctx, doc=doc,
                    name="demo233")
    assert out["ok"] and out["server"] == "demo233"
    assert out["total"] >= 1
    listed = hub_query("openapi_servers", context=ctx,
                       query="demo233")
    assert listed["servers"] == ["demo233"]
    gone = hub_query("openapi_unregister", context=ctx,
                     name="demo233")
    assert gone["ok"]
    missing = hub_query("openapi_unregister", context=ctx,
                        name="demo233")
    assert missing["error_kind"] == "not_found"


def test_serve_port_zero_and_stop(tmp_path):
    ctx = _ctx(tmp_path)
    out = hub_query("serve", context=ctx, host="127.0.0.1",
                    port=0, token="tok-secret-233")
    assert out["ok"] and out["running"]
    assert out["port"] not in (0, 8861)  # ephemeral, not laundered
    assert "tok-secret-233" not in json.dumps(out)
    status = hub_query("status", context=ctx)
    assert status["running"] is True
    stopped = hub_query("stop", context=ctx, confirm=True)
    assert stopped["ok"] and stopped["stopped"] is True
    again = hub_query("stop", context=ctx, confirm=True)
    assert again["ok"] and not again.get("stopped")


def test_corrupt_and_symlink_db(tmp_path):
    ctx = _ctx(tmp_path)
    (tmp_path / "nomorals.db").write_bytes(b"not a database")
    out = hub_query("status", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert (tmp_path / "nomorals.db").read_bytes() == \
        b"not a database"  # never quarantined/emptied
    assert hub_query("routes", context=ctx)["ok"]
    link_home = tmp_path / "linkhome"
    link_home.symlink_to(tmp_path, target_is_directory=True)
    out = hub_query("status", home=str(link_home))
    assert out["error_kind"] == "refused"


def test_describe_and_route_honest(tmp_path):
    ctx = _ctx(tmp_path)
    out = hub_query("describe", context=ctx, kind="tool",
                    name="nosuchtool233")
    assert out["error_kind"] in ("not_found", "unavailable")
    assert "nosuchtool233" not in out["error"]
    routed = hub_query("route", context=ctx,
                       goal="frobnicate the widget233")
    assert routed["ok"] or routed["error_kind"] in (
        "not_found", "refused")
    assert "widget233" not in json.dumps(routed.get("error", ""))


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_hub(request)

    status, _c, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["ready"] is False
    assert str(tmp_path) not in body.decode()
    assert list(tmp_path.iterdir()) == []
    for command, src, want in (
            ("GET", {"action": "serve", "port": "0"}, 400),
            ("GET", {"action": "route", "goal": "secret"}, 400),
            ("GET", {"action": "status", "token": "secret"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "routes", "limit": "0"}, 400),
            ("GET", {"action": "routes", "limit": "false"}, 400),
            ("POST", {"action": "stop", "confirm": "false"}, 400),
            ("POST", {"action": "openapi_import",
                      "doc": "bare"}, 400),
            ("POST", {"action": "serve", "port": True}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value).lower()
    status, _c, body = call("GET", {"action": "routes",
                                    "limit": "2", "offset": "2"})
    assert status == 200
    assert json.loads(body)["count"] == 2


def test_hub_server_sibling_root_fixes(tmp_path, monkeypatch):
    from nomorals.tools.hub_server import hub_server, hub_server_sync
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    for action, kw in ((42, {}), ("serve", {"params": "bare"}),
                       ("serve", {"params": {"port": "8861"}}),
                       ("serve", {"params": {"port": True}}),
                       ("serve", {"params": {"token": 42}}),
                       ("serve", {"params": {"max_body_bytes": -1}})):
        out = hub_server_sync(action, **kw)
        assert not out["ok"], (action, kw)
    assert hub_server("config")["ok"]
    assert list(tmp_path.iterdir()) == []
