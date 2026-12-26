import json
import os
from types import SimpleNamespace

from nomorals.triggers.query import (format_triggers_query,
                                     triggers_is_write,
                                     triggers_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def _create(root, name="Deploy watch", **extra):
    return triggers_query(
        "create", root=root, name=name, source="message",
        condition={"pattern": "deploy finished"},
        trigger_action="notify",
        action_params={"title": "Deploy", "body": "{{matched}}"},
        **WHO, **extra)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = triggers_query("status", root=root)
    assert out["ok"] and out["stats"]["triggers"] == 0
    assert "capability identical" in out["stats"]["profile"]
    actions = triggers_query("actions", root=root, limit=2)
    assert actions["total"] == 25 and len(actions["items"]) == 2
    assert "Triggers actions" in format_triggers_query(actions)
    specialists = triggers_query("specialists", root=root, limit=3)
    assert specialists["total"] >= 10
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    templates = triggers_query("templates", root=root, limit=2)
    assert templates["total"] >= 5 and templates["has_more"]
    sources = triggers_query("sources", root=root)
    names = {i["name"] for i in sources["items"]}
    assert {"schedule", "webhook", "notify", "parallel"} <= names
    listed = triggers_query("list", root=root, **WHO)
    assert listed["ok"] and listed["total"] == 0
    assert not os.path.exists(tmp_path / "home")
    assert triggers_is_write("create") and triggers_is_write("run")
    assert not triggers_is_write("list")
    assert not triggers_is_write(123)


def test_create_list_show_enable_disable_remove(tmp_path):
    root = str(tmp_path)
    created = _create(root)
    assert created["ok"] and created["trigger"]["enabled"] is True
    assert "tenant-secret" not in json.dumps(created)
    assert "alice-secret" not in json.dumps(created)
    tid = created["trigger"]["id"]
    listed = triggers_query("list", root=root, **WHO)
    assert listed["total"] == 1
    assert listed["items"][0]["name"] == "Deploy watch"
    shown = triggers_query("show", root=root, ref="Deploy watch",
                           **WHO)
    assert shown["ok"] and shown["trigger"]["id"] == tid
    disabled = triggers_query("disable", root=root, ref=tid, **WHO)
    assert disabled["trigger"]["enabled"] is False
    refused = triggers_query("run", root=root, ref=tid, **WHO)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    enabled = triggers_query("enable", root=root, ref=tid[:16],
                             **WHO)
    assert enabled["trigger"]["enabled"] is True
    removed = triggers_query("remove", root=root, ref=tid, **WHO)
    assert removed["ok"] and removed["removed"] is True
    gone = triggers_query("show", root=root, ref=tid, **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"
    status = triggers_query("status", root=root)
    assert status["stats"]["triggers"] == 0


def test_template_create_and_webhook_secret_once(tmp_path):
    root = str(tmp_path)
    made = triggers_query(
        "create_template", root=root, template="price_alert",
        params={"symbol": "BTC", "direction": "below",
                "value": "60000"}, **WHO)
    assert made["ok"]
    assert made["trigger"]["name"] == "Price alert: BTC below 60000"
    hook = triggers_query(
        "create_template", root=root, template="webhook_relay",
        params={"chat": "owner"}, **WHO)
    assert hook["ok"] and hook["generated_secret"]
    assert hook["generated_secret"] not in json.dumps(
        hook["trigger"])
    listed = triggers_query("list", root=root, **WHO)
    assert hook["generated_secret"] not in json.dumps(listed)
    bad = triggers_query(
        "create", root=root, template="price_alert",
        source="price", trigger_action="notify", **WHO)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"


def test_run_history_tick_and_command(tmp_path):
    root = str(tmp_path)
    created = _create(root)
    tid = created["trigger"]["id"]
    ran = triggers_query("run", root=root, ref=tid, **WHO)
    assert ran["ok"] and ran["outcome"]
    history = triggers_query("history", root=root, ref=tid, **WHO)
    assert history["total"] >= 1
    assert "detail" not in json.dumps(history)
    assert "error" not in history["items"][0]
    tick = triggers_query("tick", root=root, workers=0, **WHO)
    assert tick["ok"] and "evaluated" in tick["tick"]
    listed = triggers_query("command", root=root,
                            text="triggers list", **WHO)
    assert listed["ok"] and listed["total"] == 1
    shown = triggers_query("command", root=root,
                           text=f"/trigger show {tid}", **WHO)
    assert shown["ok"] and shown["trigger"]["id"] == tid
    junk = triggers_query("command", root=root,
                          text="delete everything", **WHO)
    assert not junk["ok"] and junk["error_kind"] == "bad_input"


def test_validation_before_store_touch(tmp_path):
    root = str(tmp_path / "home")
    for kwargs in (
            {"condition": "bare-string"},
            {"condition": {"pattern": "x"}, "enabled": "false"},
            {"condition": {"pattern": "x"}, "enabled": 0},
            {"condition": {"pattern": "x"}, "cooldown_s": "5"},
            {"condition": {"pattern": "x"}, "cooldown_s": True},
            {"condition": {"pattern": "x"}, "conditions": "rate"},
            {"condition": {"pattern": "x"}, "mode": "sometimes"},
            {"condition": {"pattern": "x"}, "source": "telepathy"},
            {"condition": {"pattern": "x"}, "workers": -1},
            {"condition": {"pattern": "x"}, "limit": "2"},
            {"condition": {"pattern": "x"}, "bogus": 1}):
        fields = {"name": "x", "source": "message",
                  "trigger_action": "notify", **WHO, **kwargs}
        out = triggers_query("create", root=root, **fields)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input"
    unscoped = triggers_query("list", root=root)
    assert not unscoped["ok"]
    assert unscoped["error_kind"] == "bad_input"
    assert not os.path.exists(tmp_path / "home")


def test_ambiguous_ref_named_not_guessed(tmp_path):
    root = str(tmp_path)
    _create(root, name="Same name")
    _create(root, name="Same name")
    out = triggers_query("show", root=root, ref="Same name", **WHO)
    assert not out["ok"] and out["error_kind"] == "bad_input"
    assert "ambiguous" in out["error"]
    listed = triggers_query("list", root=root, **WHO)
    assert listed["total"] == 2  # nothing guessed or removed


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    db = home / "nomorals.db"
    db.write_bytes(b"not a database at all")
    out = triggers_query("list", root=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert db.read_bytes() == b"not a database at all"
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    out = triggers_query("list", root=str(link), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert str(link) not in json.dumps(out)


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = service.h_devon_triggers(
        request("GET", query={"action": "templates", "limit": "2"}))
    assert status == 200
    data = json.loads(raw)
    assert data["total"] >= 5 and "items" not in data
    assert "reply" not in data
    for query in ({"action": "list"},
                  {"action": "create"},
                  {"action": "status", "tenant_id": "t"},
                  {"action": "status", "limit": "false"}):
        try:
            service.h_devon_triggers(request("GET", query=query))
        except HttpError as exc:
            assert exc.status == 400
        else:  # pragma: no cover
            raise AssertionError(query)
    status, _ctype, raw = service.h_devon_triggers(request(
        "POST", body={"action": "create", "name": "Hook",
                      "source": "webhook", "condition": {},
                      "trigger_action": "notify",
                      "action_params": {"title": "hi"}, **WHO}))
    assert status == 200
    data = json.loads(raw)
    assert "generated_secret" not in data
    assert "open webhook" in data["warning"]
    assert "tenant-secret" not in raw.decode()
