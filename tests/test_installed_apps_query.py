"""Wave 143: installed_apps_query + /v1/devon/installed-apps.
Fake organ leg."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import installed_apps as iat
from nomorals.tools.installed_apps import (
    format_installed_apps_query, installed_apps_query)


def _organ(calls):
    def run(action, **kw):
        calls.append((action, kw))
        if action in ("list", "search"):
            apps = [{"name": f"App{i}", "version": "1.0",
                     "source": "desktop"} for i in range(5)]
            if action == "search":
                apps = [a for a in apps
                        if kw["query"].lower() in a["name"].lower()]
            return {"ok": True, "apps": apps, "count": len(apps),
                    "cache": {"stale": True, "count": 5}}
        if action == "status":
            return {"ok": True, "cache": {"stale": False,
                                          "count": 5},
                    "platform": "linux", "ttl_seconds": 3600}
        if action == "running":
            return {"ok": True, "app": kw.get("name") or None,
                    "instances": [{"app": "App0", "pid": 11},
                                  {"app": "App1", "pid": 12}],
                    "count": 2, "note": ""}
        if action == "refresh":
            return {"ok": True, "count": 5,
                    "scanned_at": "2026-12-25T00:00:00",
                    "platform": "linux", "sources": {}, "errors": []}
        if action == "launch":
            if kw["name"] == "Nope":
                return {"ok": False,
                        "error": "no installed app matches 'Nope'"}
            if kw["name"] == "App":
                return {"ok": False,
                        "error": "'App' matches several installed apps",
                        "candidates": ["App0", "App1"]}
            return {"ok": True, "summary": f"launched {kw['name']}"}
        if action in ("focus", "kill"):
            return {"ok": True, "summary": f"{action} {kw['target']}"}
        raise AssertionError(action)
    return run


def test_home_actions_paging_no_touch():
    calls = []
    for a in ("home", "actions"):
        out = installed_apps_query(a, limit=3, organ=_organ(calls))
        assert out["ok"] and out["total"] == 8 and out["has_more"]
    assert calls == []
    seen, offset = [], 0
    while True:
        page = installed_apps_query("actions", limit=3,
                                    offset=offset)
        seen += [s["name"] for s in page["catalogue"]]
        if not page["has_more"]:
            break
        offset += 3
    assert len(seen) == len(set(seen)) == 8
    assert "launch —" in format_installed_apps_query(
        installed_apps_query("home"))


def test_validation_before_touch():
    calls = []
    organ = _organ(calls)
    for kw in ({"action": "bogus"},
               {"action": "list", "limit": True},
               {"action": "list", "offset": -1},
               {"action": "search"},
               {"action": "launch"},
               {"action": "kill"},
               {"action": "list", "include_hidden": "yes"},
               {"action": "launch", "name": "App0",
                "args": [1]},
               {"action": "status", "organ": 42}):
        kw.setdefault("organ", organ)
        assert installed_apps_query(**kw)["error_kind"] == "bad_input"
    assert calls == []


def test_list_search_paging_stale_named():
    seen, offset = [], 0
    while True:
        page = installed_apps_query("list", limit=2, offset=offset,
                                    organ=_organ([]))
        seen += [a["name"] for a in page["apps"]]
        assert page["cache"]["stale"] is True
        if not page["has_more"]:
            break
        offset += 2
    assert seen == [f"App{i}" for i in range(5)]
    out = installed_apps_query("search", query="app1",
                               organ=_organ([]))
    assert out["total"] == 1
    text = format_installed_apps_query(
        installed_apps_query("list", organ=_organ([])))
    assert "5 installed apps (cache stale)" in text
    empty = installed_apps_query(
        "search", query="zzz", organ=_organ([]))
    assert format_installed_apps_query(empty) == \
        "No installed apps match."


def test_status_running_refresh():
    out = installed_apps_query("status", organ=_organ([]))
    assert "5 apps on linux, fresh" in \
        format_installed_apps_query(out)
    out = installed_apps_query("running", limit=1, organ=_organ([]))
    assert out["total"] == 2 and out["has_more"]
    assert out["count"] == 1
    assert "App0 pid=11" in format_installed_apps_query(
        installed_apps_query("running", organ=_organ([])))
    out = installed_apps_query("refresh", organ=_organ([]))
    assert out["write"] is True and out["count"] == 5
    assert "Re-scanned linux: 5 apps" in \
        format_installed_apps_query(out)


def test_launch_focus_kill_and_error_kinds():
    out = installed_apps_query("launch", name="App0",
                               organ=_organ([]))
    assert out["ok"] and out["write"] is True
    assert format_installed_apps_query(out) == "launched App0"
    missing = installed_apps_query("launch", name="Nope",
                                   organ=_organ([]))
    assert missing["error_kind"] == "not_found"
    amb = installed_apps_query("launch", name="App",
                               organ=_organ([]))
    assert amb["error_kind"] == "bad_input"
    assert amb["candidates"] == ["App0", "App1"]
    for a in ("focus", "kill"):
        out = installed_apps_query(a, target="App0",
                                   organ=_organ([]))
        assert format_installed_apps_query(out) == f"{a} App0"


def test_upstream_and_value_error_honest():
    def boom(action, **kw):
        raise RuntimeError("inventory down")
    out = installed_apps_query("list", organ=boom)
    assert out["error_kind"] == "upstream"
    assert "inventory down" in out["error"]

    def bad(action, **kw):
        raise ValueError("search needs a query")
    out = installed_apps_query("search", query="x", organ=bad)
    assert out["error_kind"] == "bad_input"


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_post_and_error_kinds(monkeypatch):
    fake = _organ([])
    monkeypatch.setattr(iat, "installed_apps", fake)
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_installed_apps(
        _req("GET", {"action": "list", "limit": "2",
                     "offset": "4"}))
    assert status == 200 and b'"total": 5' in body
    status, _, body = ep.h_devon_installed_apps(
        _req("GET", {"action": "search", "query": "app1"}))
    assert status == 200 and b'"total": 1' in body
    for a in ("refresh", "launch", "focus", "kill"):
        with pytest.raises(HttpError) as e:
            ep.h_devon_installed_apps(
                _req("GET", {"action": a, "name": "App0",
                             "target": "App0"}))
        assert e.value.status == 400
    status, _, body = ep.h_devon_installed_apps(_req(
        "POST", body={"action": "launch", "name": "App0"}))
    assert status == 200 and b"launched App0" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_installed_apps(_req(
            "POST", body={"action": "launch", "name": "Nope"}))
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        ep.h_devon_installed_apps(
            _req("GET", {"action": "bogus"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_installed_apps(
            _req("GET", {"action": "list", "limit": "x"}))
    assert e.value.status == 400
    assert iat.INSTALLED_APPS_QUERY_ACTIONS[0] == "status"
