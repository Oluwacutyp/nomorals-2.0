"""Wave 294: builders parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.builders.query import (
    builders_is_write, builders_query, format_builders_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = builders_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = builders_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Builders actions" in format_builders_query(actions)
    specialists = builders_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = builders_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    templates = builders_query("templates", home=home, limit=2)
    assert templates["total"] == 6
    assert templates["templates_total"] == 6
    assert builders_query("modules", home=home)["total"] >= 10
    assert "Builders:" in format_builders_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert builders_is_write("outcome_record")
    assert builders_is_write("proof")
    assert not builders_is_write("describe")
    assert not builders_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = builders_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = builders_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = builders_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_describe_banner_spinner_zero_named(tmp_path):
    home = str(tmp_path / "home")
    described = builders_query("describe", home=home,
                               kind="cli_tool", **WHO)
    assert described["ok"]
    assert described["describe"]["kind"] == "cli_tool"
    assert described["describe"]["file_count"] >= 1
    assert "path" not in described["describe"]
    banner = builders_query("banner", home=home, text="Hello",
                            width=20, **WHO)
    assert banner["ok"] and "Hello" in banner["banner"]
    spinner = builders_query("spinner", home=home, **WHO)
    assert spinner["ok"] and len(spinner["spinner"]["frames"]) == 10
    line = builders_query("spinner", home=home, style="line", **WHO)
    assert len(line["spinner"]["frames"]) == 4
    dumped = json.dumps(described)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = builders_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert builders_query("health", home=home, **WHO)["health"]["ok"]
    assert builders_query("doctor", home=home, **WHO)["ok"]
    qa = builders_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = builders_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = builders_query("outcome_record", home=home,
                          name="describe", success=False,
                          detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = builders_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = builders_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = builders_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("describe", {"kind": "nope"}),
        ("describe", {"kind": 123}),
        ("describe", {}),
        ("banner", {"text": "Hi", "width": 0}),
        ("banner", {"text": "Hi", "width": "false"}),
        ("banner", {"text": "Hi", "width": True}),
        ("banner", {}),
        ("spinner", {"style": "nope"}),
        ("spinner", {"style": 123}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = builders_query(action,
                             **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not builders_query(123, home=home)["ok"]
    assert not builders_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.builders.department import (
        build_many, builders_sizing, record_builders_outcome,
        run_builders_department, speed_proof, validate_many)
    from nomorals.builders.scaffold import template_dir
    from nomorals.builders.style import banner, spinner_frames
    assert len(spinner_frames("dots")) == 10
    with pytest.raises(ValueError):
        spinner_frames(123)
    with pytest.raises(ValueError):
        banner("Hi", width=0)
    with pytest.raises(ValueError):
        banner(123)
    with pytest.raises(Exception):
        template_dir(123)
    with pytest.raises(ValueError):
        build_many("cli_tool")
    with pytest.raises(ValueError):
        validate_many("/tmp/project")
    with pytest.raises(ValueError):
        record_builders_outcome("describe", "false")
    with pytest.raises(ValueError):
        builders_sizing(123)
    with pytest.raises(ValueError):
        speed_proof(projects=0)
    assert run_builders_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = builders_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = builders_query("outcome_record", home=str(home),
                           name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = builders_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = builders_query("command", home=home,
                           text="builders specialists scaffold",
                           **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = builders_query("dispatch", home=home,
                                text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.builders.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Builders actions" in capsys.readouterr().out
    assert _main(["describe", "--kind", "cli_tool",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["describe"]["kind"] == "cli_tool"
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.tools.builders_department import register

    class _Registry:
        def __init__(self):
            self.fns = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool = registry.fns["builders_department"]
    tool_out = tool("describe", kind="cli_tool", home=home)
    assert tool_out["ok"]
    assert tool_out["describe"]["kind"] == "cli_tool"
    legacy_tool = tool("metrics")
    assert "actions" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/builders",
            "devon_builders") in EP_ROUTES
    assert ("POST", "/v1/devon/builders",
            "devon_builders") in EP_ROUTES
    assert "GET /v1/devon/builders" in ROUTE_DOCS
    assert "POST /v1/devon/builders" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_builders(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders(req("GET",
                                     query={"action": "describe"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders(req("POST",
                                     body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_builders(req(
        "POST", body={"action": "spinner", "style": "arc", **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert len(payload["spinner"]["frames"]) == 4
    assert "tenant-secret" not in raw.decode()
