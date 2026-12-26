"""Wave 298: workspace parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.workspace.query import (
    format_workspace_query, workspace_is_write, workspace_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = workspace_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = workspace_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Workspace actions" in format_workspace_query(actions)
    specialists = workspace_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = workspace_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = workspace_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 5
    assert len(owner_caps["items"]) == 2
    assert owner_caps["caps_total"] == 5
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    aging_cap = workspace_query("caps", home=home,
                                contains="AGING")
    assert aging_cap["items"][0]["zero_means"] == "aging off"
    assert workspace_query("modules", home=home)["total"] >= 10
    assert "Workspace:" in format_workspace_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert workspace_is_write("outcome_record")
    assert workspace_is_write("proof")
    assert not workspace_is_write("aging")
    assert not workspace_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = workspace_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = workspace_query(
        "aging", home=home, priority=0, waited_s=10)
    assert not unscoped_compute["ok"]
    store = workspace_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = workspace_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_hermetic_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    aging = workspace_query("aging", home=home, priority=0,
                            waited_s=60, **WHO)
    assert aging["ok"]
    assert aging["aging"]["effective_priority"] == 9.0
    assert aging["aging"]["zero_priority_honoured"] is True
    owner = workspace_query("aging", home=home, priority=10,
                            waited_s=0, **WHO)
    assert owner["aging"]["owner_band"] is True
    assert owner["aging"]["effective_priority"] == 10.0
    profile = workspace_query("profile", home=home, kind="vps",
                              **WHO)
    assert profile["ok"] and profile["profile"]["kind"] == "vps"
    assert profile["profile"]["capability_invariant"] is True
    farm = workspace_query("farm", home=home, values=[0, 3, 4],
                           workers=0, **WHO)
    assert farm["ok"] and farm["farm"]["squares"] == [0, 9, 16]
    assert farm["farm"]["zero_value_honoured"] is True
    assert farm["farm"]["workers_defaulted"] is True
    dumped = json.dumps([aging, profile, farm])
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = workspace_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert workspace_query("health", home=home, **WHO)["health"]["ok"]
    assert workspace_query("doctor", home=home, **WHO)["ok"]
    qa = workspace_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = workspace_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = workspace_query("outcome_record", home=home, name="aging",
                           success=False, detail="boom",
                           latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = workspace_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = workspace_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = workspace_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("aging", {"priority": "false", "waited_s": 1}),
        ("aging", {"waited_s": 1}),
        ("aging", {"priority": 0, "waited_s": -1}),
        ("profile", {"kind": "bogus-kind"}),
        ("profile", {"kind": 123}),
        ("farm", {"values": "0,3,4"}),
        ("farm", {"values": [0, "false", 4]}),
        ("farm", {"values": [0, True, 4]}),
        ("farm", {"values": []}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = workspace_query(action, **{"home": home, **WHO,
                                         **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not workspace_query(123, home=home)["ok"]
    assert not workspace_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.workspace.department import (
        record_workspace_outcome, run_workspace_department,
        workspace_sizing)
    with pytest.raises(ValueError):
        record_workspace_outcome("aging", "false")
    with pytest.raises(ValueError):
        record_workspace_outcome("aging", True, latency_ms=-1)
    with pytest.raises(ValueError):
        workspace_sizing(123)
    assert run_workspace_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all", encoding="utf-8")
    store = workspace_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = workspace_query("outcome_record", home=str(home),
                            name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = workspace_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = workspace_query("command", home=home,
                            text="workspace specialists vcpu",
                            **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = workspace_query("dispatch", home=home,
                                 text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.workspace.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Workspace actions" in capsys.readouterr().out
    assert _main(["aging", "--priority", "0", "--waited-s", "60",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["aging"]["effective_priority"] == 9.0
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.workspace.tools import workspace_department_tool
    tool_out = workspace_department_tool("aging", {
        "priority": 0, "waited_s": 60, "home": home})
    assert tool_out["ok"]
    assert tool_out["aging"]["effective_priority"] == 9.0
    assert workspace_department_tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/workspace",
            "devon_workspace") in EP_ROUTES
    assert ("POST", "/v1/devon/workspace",
            "devon_workspace") in EP_ROUTES
    assert "GET /v1/devon/workspace" in ROUTE_DOCS
    assert "POST /v1/devon/workspace" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_workspace(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_workspace(req("GET", query={"action": "aging"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_workspace(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_workspace(
            req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_workspace(req(
        "POST", body={"action": "aging", "priority": 0,
                      "waited_s": 60, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["aging"]["effective_priority"] == 9.0
    assert "tenant-secret" not in raw.decode()
