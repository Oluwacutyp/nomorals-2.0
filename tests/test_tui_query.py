"""Wave 274: tui parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.tui.query import format_tui_query, tui_is_write, tui_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = tui_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 13
    actions = tui_query("actions", home=home, limit=2)
    assert actions["total"] == 32 and len(actions["items"]) == 2
    assert "TUI actions" in format_tui_query(actions)
    specialists = tui_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 13 and specialists["has_more"]
    caps = tui_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 13
    assert "TUI:" in format_tui_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert tui_is_write("session_save") and tui_is_write("proof")
    assert not tui_is_write("themes") and not tui_is_write(123)


def test_missing_session_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = tui_query("session", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    session = tui_query("session", home=home, **WHO)
    assert session["ok"] and session["total"] == 0
    assert session["store_state"] == "missing"
    store = tui_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    transcript = tui_query("transcript", home=home, **WHO)
    assert transcript["ok"] and transcript["transcript"] == ""
    assert not os.path.exists(tmp_path / "home")


def test_session_save_read_search_transcript(tmp_path):
    home = str(tmp_path / "home")
    saved = tui_query("session_save", home=home, buffer="draft",
                      history=["alpha", "beta"],
                      lines=["hello transcript", "second line"],
                      **WHO)
    assert saved["ok"] and saved["saved"] and saved["lines"] == 2
    session = tui_query("session", home=home, **WHO)
    assert session["total"] == 2
    assert session["session"]["buffer"] == "draft"
    assert session["session"]["history"] == ["alpha", "beta"]
    found = tui_query("search", home=home, text="HELLO", **WHO)
    assert found["ok"] and found["total"] == 1
    transcript = tui_query("transcript", home=home, **WHO)
    assert "hello transcript" in transcript["transcript"]
    dumped = json.dumps(session)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_themes_keybindings_fuzzy_width_wrap(tmp_path):
    home = str(tmp_path / "home")
    themes = tui_query("themes", home=home, limit=2, **WHO)
    assert themes["ok"] and themes["total"] >= 4
    theme = tui_query("theme", home=home, name="mono", **WHO)
    assert theme["ok"] and theme["theme_detail"]["name"] == "mono"
    missing = tui_query("theme", home=home, name="nope", **WHO)
    assert missing["error_kind"] == "not_found"
    keys = tui_query("keybindings", home=home, limit=2, **WHO)
    assert keys["ok"] and keys["total"] >= 5
    parsed = tui_query("parse_key", home=home, notation="ctrl-p",
                       **WHO)
    assert parsed["ok"] and parsed["raw_repr"] == repr("\x10")
    fuzzy = tui_query("fuzzy", home=home, text="hlp", **WHO)
    assert fuzzy["ok"] and fuzzy["total"] >= 1
    width = tui_query("width", home=home, text="你好a", **WHO)
    assert width["display_width"] == 5
    wrap = tui_query("wrap", home=home, text="hello world foo",
                     width=5, **WHO)
    assert wrap["ok"] and wrap["total"] == 3
    commands = tui_query("commands", home=home, limit=2, **WHO)
    assert commands["ok"] and commands["total"] >= 5
    assert not os.path.exists(tmp_path / "home")


def test_theme_register_unregister_honest(tmp_path):
    home = str(tmp_path / "home")
    made = tui_query("theme_register", home=home,
                     name="wave274-test",
                     colors={"error": "red"}, **WHO)
    assert made["ok"] and made["persisted"] is False
    theme = tui_query("theme", home=home, name="wave274-test",
                      **WHO)
    assert theme["ok"]
    removed = tui_query("theme_unregister", home=home,
                        name="wave274-test", **WHO)
    assert removed["ok"] and removed["removed"] is True
    kept = tui_query("theme_unregister", home=home, name="default",
                     **WHO)
    assert kept["ok"] and kept["removed"] is False


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = tui_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 13
    health = tui_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = tui_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = tui_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = tui_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = tui_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("session_save", {"history": "alpha"}),
        ("session_save", {"lines": [123]}),
        ("theme_register", {"name": "x",
                            "colors": {"error": 123}}),
        ("theme_register", {"name": "x"}),
        ("parse_key", {}),
        ("fuzzy", {}),
        ("status", {"workers": -1}),
        ("wrap", {"text": "x", "width": True}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = tui_query(action, **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not tui_query(123, home=home)["ok"]
    assert not tui_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.tui.department import record_outcome
    from nomorals.tui.keybindings import parse_notation
    from nomorals.tui.session import state_from_snapshot
    from nomorals.tui.themes import register_theme, validate_theme
    with pytest.raises(ValueError):
        record_outcome("render", "false")
    with pytest.raises(ValueError):
        parse_notation(123)
    with pytest.raises(ValueError):
        validate_theme({"error": 123})
    with pytest.raises(ValueError):
        register_theme(123, {"error": "red"})
    with pytest.raises(ValueError):
        state_from_snapshot({"history": "alpha"})
    with pytest.raises(ValueError):
        state_from_snapshot(
            {"settings": {"markdown": "false"}})


def test_corrupt_and_symlink_session_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    path = home / "tui" / "session.json"
    path.parent.mkdir(parents=True)
    path.write_text("{corrupt", encoding="utf-8")
    store = tui_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = tui_query("session_save", home=str(home),
                      lines=["x"], **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert path.read_text(encoding="utf-8") == "{corrupt"
    read = tui_query("session", home=str(home), **WHO)
    assert not read["ok"] and read["error_kind"] == "unavailable"
    assert path.read_text(encoding="utf-8") == "{corrupt"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = tui_query("session", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_cli_and_endpoint(
        tmp_path, monkeypatch, capsys):
    home = str(tmp_path / "home")
    plain = tui_query("command", home=home, text="tui themes",
                      **WHO)
    assert plain["ok"] and plain["action"] == "themes"
    dispatched = tui_query("dispatch", home=home, text="themes",
                           **WHO)
    assert dispatched["ok"]
    from nomorals.tui.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "TUI:" in capsys.readouterr().out
    assert main(["themes", "--home", home, "--limit", "2",
                 "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "themes"
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "tui"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.tools.tui import register
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = captured["tui_department"]
    assert tool("health")["ok"]
    assert tool("themes")["ok"]
    assert not tool("session_save")["ok"]
    assert not tool(123)["ok"]
    # nm tui <action> delegates; bare nm tui still launches.
    from nomorals.cmdline.commands.tui import _cmd_tui
    args = SimpleNamespace(action="themes", limit=2,
                           max_history=None, max_lines=None)
    assert _cmd_tui(args, SimpleNamespace()) == 0
    assert "TUI themes" in capsys.readouterr().out
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/tui", "devon_tui") in ROUTES
    assert "GET /v1/devon/tui" in ROUTE_DOCS
    assert "POST /v1/devon/tui" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_tui(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] == "missing"
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_tui(req("GET", query={"action": "themes"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tui(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tui(req("POST", body={"action": "themes"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_tui(req(
        "POST", body={"action": "themes", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 4
    assert "tenant-secret" not in raw.decode()
