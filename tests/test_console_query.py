"""Wave 278: console parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.console.query import (
    console_is_write, console_query, format_console_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
SNAPSHOT = {"uptime_s": 3660, "adapters": {"telegram": {
    "running": True, "received": 3, "sent": 2}},
    "traffic": {"messages": 42, "replies": 40, "errors": 0},
    "llm": {"active": "demo-model", "chain": ["demo-model"]},
    "scheduler": {"running": True, "jobs": [
        {"name": "digest", "enabled": True}]},
    "games": {"players": 7, "active_tables": 1}}
EVENTS = [{"seq": 0, "ts": 1700000000, "kind": "command",
           "payload": "status"},
          {"seq": 1, "ts": 1700000060, "kind": "output",
           "payload": "all organs green"}]


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NM_CONSOLE_THEME", "ocean")
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = console_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 13
    assert out["stats"]["commands"] >= 20
    actions = console_query("actions", home=home, limit=2)
    assert actions["total"] == 35 and len(actions["items"]) == 2
    assert "Console actions" in format_console_query(actions)
    specialists = console_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 13 and specialists["has_more"]
    caps = console_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 35
    assert "Console:" in format_console_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert console_is_write("run") and console_is_write("proof")
    assert not console_is_write("themes")
    assert not console_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = console_query("failures", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = console_query("store", home=home, **WHO)
    assert store["ok"] and store["store"]["state"] == "missing"
    assert "lanes" in store and "events" in store
    missing = console_query("recording_load", home=home,
                            name="nope", **WHO)
    assert missing["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_commands_search_themes_run(tmp_path, monkeypatch):
    home = str(tmp_path / "home")
    commands = console_query("commands", home=home, limit=3, **WHO)
    assert commands["ok"] and commands["total"] >= 20
    help_one = console_query("commands", home=home,
                             name="dashboard", **WHO)
    assert help_one["ok"] and "dashboard" in help_one["help"]
    unknown = console_query("commands", home=home,
                            name="frobnicate", **WHO)
    assert unknown["error_kind"] == "not_found"
    found = console_query("search", home=home, query="dash", **WHO)
    assert "dashboard" in found["items"][0]["hits"]
    completed = console_query("search", home=home,
                              prefixes=["da", "/th"], **WHO)
    assert completed["items"][0]["candidates"]
    assert completed["items"][1]["candidates"] == ["/theme"]
    themes = console_query("themes", home=home, **WHO)
    assert themes["ok"] and themes["total"] >= 7
    described = console_query("themes", home=home, name="violet",
                              color=False, **WHO)
    assert described["ok"] and described["problems"] == []
    assert "\x1b" not in described["preview"]
    ran = console_query("run", home=home, text="status",
                        snapshot=SNAPSHOT, **WHO)
    assert ran["ok"] and "adapters 1/1" in ran["output"]
    many = console_query("run", home=home,
                         commands=["status", "help", "frobnicate"],
                         snapshot=SNAPSHOT, workers=0, **WHO)
    assert many["ok"] and many["total"] == 3
    assert many["unknown"] == 1
    not_console = console_query("run", home=home,
                                text="frobnicate", **WHO)
    assert not_console["error_kind"] == "not_found"
    for terminal in ("console", "dashboard --watch", "clear",
                     "export /tmp/x"):
        refused = console_query("run", home=home, text=terminal,
                                **WHO)
        assert refused["error_kind"] == "refused", terminal
    switched = console_query("theme_set", home=home,
                             name="violet", **WHO)
    assert switched["ok"] and switched["persisted"] is False
    assert os.environ["NM_CONSOLE_THEME"] == "violet"
    dumped = json.dumps(ran)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_views_dashboard_banner_widgets(tmp_path):
    home = str(tmp_path / "home")
    views = console_query("views", home=home,
                          views=["status", "jobs", "health"],
                          snapshot=SNAPSHOT, color=False,
                          workers=0, **WHO)
    assert views["ok"] and views["total"] == 3
    assert all(i["text"] for i in views["items"])
    bad_view = console_query("views", home=home, views=["nope"],
                             **WHO)
    assert bad_view["error_kind"] == "bad_input"
    for mode in ("dashboard", "status_line", "summary",
                 "statusbar", "plain", "termux", "cockpit"):
        rendered = console_query(
            "dashboard", home=home, mode=mode,
            snapshot=SNAPSHOT, color=False,
            state={"missions": [{"id": "m1", "name": "digest",
                                 "status": "running",
                                 "goal": "ship it"}],
                   "organs": [{"name": "brain",
                               "enabled": True}]},
            **WHO)
        assert rendered["ok"] and rendered["render"], mode
    banner = console_query("banner", home=home, style="mini",
                           adapters=["telegram"], seed=0,
                           color=False, **WHO)
    assert banner["ok"] and "telegram" in banner["render"]
    avatar = console_query("banner", home=home, mode="avatar",
                           style="mini", color=False, **WHO)
    assert avatar["ok"] and avatar["size"]["height"] > 0
    tip = console_query("banner", home=home, mode="tip", seed=0,
                        **WHO)
    assert tip["ok"] and tip["tip"]
    gauge = console_query("widgets", home=home, mode="gauge",
                          value=0, color=False, **WHO)
    assert gauge["ok"] and "0.0%" in gauge["render"]
    spark = console_query("widgets", home=home, mode="sparkline",
                          values=[1, 3, 2], width=3,
                          color=False, **WHO)
    assert spark["ok"] and spark["render"]
    table = console_query("widgets", home=home, mode="table",
                          headers=["a", "b"], rows=[[1, 2]],
                          color=False, **WHO)
    assert table["ok"] and "a" in table["render"]
    width = console_query("widgets", home=home, mode="width",
                          text="hello", **WHO)
    assert width["visible_width"] == 5


def test_transcript_recording_export_failures(tmp_path):
    home = str(tmp_path / "home")
    exported = console_query("transcript", home=home,
                             events=EVENTS, format="markdown",
                             width=0, **WHO)
    assert exported["ok"] and "all organs green" \
        in exported["transcript"]
    assert exported["stats"]["events"] == 2
    saved = console_query("recording_save", home=home,
                          name="session-1", events=EVENTS, **WHO)
    assert saved["ok"] and saved["events"] == 2
    loaded = console_query("recording_load", home=home,
                           name="session-1", limit=1, **WHO)
    assert loaded["ok"] and loaded["total"] == 2
    assert loaded["has_more"]
    traversal = console_query("recording_load", home=home,
                              name="../escape", **WHO)
    assert traversal["error_kind"] == "bad_input"
    snap = console_query("export", home=home, name="snap-1",
                         snapshot=SNAPSHOT, **WHO)
    assert snap["ok"] and snap["bytes"] > 0
    assert str(tmp_path) not in json.dumps(snap)
    recorded = console_query("failure_record", home=home,
                             name="wave278.test",
                             text="synthetic failure", **WHO)
    assert recorded["ok"] and recorded["failure_total"] >= 1
    failures = console_query("failures", home=home, limit=50,
                             **WHO)
    assert failures["ok"]
    assert any(i["site"] == "wave278.test"
               for i in failures["items"])


def test_debug_alerts_cost_department(tmp_path):
    home = str(tmp_path / "home")
    debug = console_query("debug", home=home, mode="stats", **WHO)
    assert debug["ok"] and "captured" in debug["debug"]
    levels = console_query("debug", home=home, mode="levels",
                           **WHO)
    assert levels["ok"]
    rules = console_query("alerts", home=home, **WHO)
    assert rules["ok"] and rules["total"] == 4
    decision = console_query("alerts", home=home, mode="decision",
                             severity="warning",
                             text="disk warm", **WHO)
    assert decision["ok"] and decision["decision"] == "send"
    assert decision["delivered"] == {}
    assert "nothing was delivered" in decision["reply"]
    cost = console_query(
        "cost", home=home,
        entries=[{"organ": "brain", "tokens": 100, "ngn": 5.0},
                 {"organ": "brain", "tokens": 0, "ngn": 0},
                 {"organ": "tools", "tokens": 50, "ngn": 1.5}],
        **WHO)
    assert cost["ok"] and cost["total_tokens"] == 150
    assert cost["total_calls"] == 3 and cost["total"] == 2
    dept = console_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 13
    health = console_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = console_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = console_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = console_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = console_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 3


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        console_query(123, home=home),
        console_query("bogus", home=home),
        console_query("run", home=home, commands="status", **WHO),
        console_query("search", home=home, queries="dash", **WHO),
        console_query("views", home=home, views="status", **WHO),
        console_query("themes", home=home, color="false", **WHO),
        console_query("widgets", home=home, mode="gauge",
                      value=True, **WHO),
        console_query("widgets", home=home, mode="sparkline",
                      values="123", **WHO),
        console_query("transcript", home=home, events="x", **WHO),
        console_query("dashboard", home=home, snapshot="x", **WHO),
        console_query("outcome_record", home=home, name="x",
                      success="false", latency_ms=0, **WHO),
        console_query("cost", home=home,
                      entries=[{"organ": "brain",
                                "tokens": True}], **WHO),
        console_query("status", home="  "),
        console_query("status", home=home, bogus_field=1),
        console_query("themes", home=home, tenant_id="a/b",
                       owner_id="o"),
        console_query("export", home=home, name="a/b", **WHO),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    recorded = console_query("outcome_record", home=home,
                             name="wave278", success=False,
                             latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True


def test_corrupt_and_symlink_store_and_command_proof(tmp_path):
    home = tmp_path / "home"
    ledger_dir = home / "failures"
    ledger_dir.mkdir(parents=True)
    broken = ledger_dir / "console.json"
    broken.write_text("{corrupt", encoding="utf-8")
    store = console_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    listed = console_query("failures", home=str(home), **WHO)
    assert listed["error_kind"] == "unavailable"
    write = console_query("failure_record", home=str(home),
                          name="x", text="y", **WHO)
    assert write["error_kind"] == "unavailable"
    assert broken.read_text(encoding="utf-8") == "{corrupt"
    broken.unlink()
    recordings = home / "data" / "console" / "recordings"
    recordings.mkdir(parents=True)
    target = tmp_path / "elsewhere.json"
    target.write_text("[]", encoding="utf-8")
    (recordings / "linked.json").symlink_to(target)
    refused = console_query("recording_load", home=str(home),
                            name="linked", **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "[]"
    (recordings / "linked.json").unlink()
    plain = console_query("command", home=str(home),
                          text="console status", **WHO)
    assert plain["ok"] and plain["action"] == "status"
    searched = console_query("command", home=str(home),
                             text="/console search dash", **WHO)
    assert searched["ok"] and searched["action"] == "search"
    dispatched = console_query("dispatch", home=str(home),
                               text="themes", **WHO)
    assert dispatched["ok"] and dispatched["action"] == "themes"
    bogus = console_query("command", home=str(home),
                          text="console frobnicate", **WHO)
    assert not bogus["ok"]
    proof = console_query("proof", home=str(home), **WHO)
    assert proof["ok"] and "proof" in proof


def test_cli_legacy_tool_and_endpoint(tmp_path, capsys):
    from nomorals.console.__main__ import main

    assert main(["tool-spec"]) == 0
    spec = json.loads(capsys.readouterr().out)
    assert spec["name"] == "console_department"
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert "commands" in legacy and "views" in legacy
    assert main(["status", "--json-out"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["action"] == "status"
    assert main(["themes", "--limit", "2"]) == 0
    assert "Themes:" in capsys.readouterr().out
    assert main(["search", "dash"]) == 0
    assert "Search:" in capsys.readouterr().out

    from nomorals.tools.console_department import register

    tools = {}

    class Registry:
        def register(self, name, **_kw):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(Registry())
    tool = tools["console_department"]
    assert tool("health")["ok"]
    assert tool("themes")["ok"]
    assert not tool(123)["ok"]

    from nomorals.console.tools import run_console_tool
    assert run_console_tool("themes")["ok"]
    assert run_console_tool("status")["ok"]

    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/console", "devon_console") in ROUTES
    assert ("POST", "/v1/devon/console", "devon_console") in ROUTES
    assert "GET /v1/devon/console" in ROUTE_DOCS
    assert "POST /v1/devon/console" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_console(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] == "missing"
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_console(req("GET", query={"action": "themes"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_console(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_console(req("POST", body={"action": "themes"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_console(req(
        "POST", body={"action": "themes", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 7
    assert "tenant-secret" not in raw.decode()
