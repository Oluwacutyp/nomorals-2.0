"""Wave 299: visuals parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.visuals.query import (
    format_visuals_query, visuals_is_write, visuals_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = visuals_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = visuals_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Visuals actions" in format_visuals_query(actions)
    specialists = visuals_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = visuals_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = visuals_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 19
    assert owner_caps["caps_total"] == 19
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    assert visuals_query("modules", home=home)["total"] >= 10
    assert "Visuals:" in format_visuals_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert visuals_is_write("outcome_record")
    assert visuals_is_write("proof")
    assert not visuals_is_write("flight")
    assert not visuals_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = visuals_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = visuals_query(
        "flight", home=home, x1=0, y1=0, x2=1, y2=1)
    assert not unscoped_compute["ok"]
    store = visuals_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = visuals_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_hermetic_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    profile = visuals_query("profile", home=home, kind="diagram",
                            **WHO)
    assert profile["ok"]
    assert profile["profile"]["target"] == "chat"
    assert profile["profile"]["capability_invariant"] is True
    live = visuals_query("profile", home=home, kind="scene",
                         surface="live", **WHO)
    assert live["profile"]["target"] == "live"
    spec = visuals_query("spec", home=home,
                         nodes=["alpha-secret", "beta-secret"],
                         edges=[["alpha-secret", "beta-secret"]],
                         **WHO)
    assert spec["ok"] and spec["spec"]["nodes"] == 2
    assert spec["spec"]["edges"] == 1
    assert spec["spec"]["laid_out"] is True
    flight = visuals_query("flight", home=home, x1=0, y1=0,
                           x2=1, y2=1, workers=0, **WHO)
    assert flight["ok"] and flight["flight"]["frames"] > 1
    assert flight["flight"]["zero_coord_honoured"] is True
    assert flight["flight"]["duration_s"] > 0
    dumped = json.dumps([profile, spec, flight])
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert "alpha-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = visuals_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert visuals_query("health", home=home, **WHO)["health"]["ok"]
    assert visuals_query("doctor", home=home, **WHO)["ok"]
    qa = visuals_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = visuals_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = visuals_query("outcome_record", home=home, name="flight",
                         success=False, detail="boom",
                         latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = visuals_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = visuals_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = visuals_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("flight", {"x1": "false", "y1": 0, "x2": 1, "y2": 1}),
        ("flight", {"x1": True, "y1": 0, "x2": 1, "y2": 1}),
        ("flight", {"x1": 0, "y1": 0, "x2": 2, "y2": 1}),
        ("flight", {"x1": 0, "y1": 0, "x2": 1}),
        ("profile", {"kind": "bogus-kind"}),
        ("profile", {"kind": "diagram", "surface": "bogus"}),
        ("profile", {"kind": 123}),
        ("spec", {"nodes": "alpha,beta"}),
        ("spec", {"nodes": ["a", "a"]}),
        ("spec", {"nodes": ["a"], "edges": [["a", "ghost"]]}),
        ("spec", {"nodes": []}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = visuals_query(action, **{"home": home, **WHO,
                                       **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not visuals_query(123, home=home)["ok"]
    assert not visuals_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.visuals.department import (
        record_visuals_outcome, run_visuals_department,
        visuals_sizing)
    from nomorals.visuals.spec import (
        SceneSpecError, validate_scene_spec)
    with pytest.raises(ValueError):
        record_visuals_outcome("flight", "false")
    with pytest.raises(ValueError):
        record_visuals_outcome("flight", True, latency_ms=-1)
    with pytest.raises(ValueError):
        visuals_sizing(123)
    assert run_visuals_department(123)["ok"] is False
    with pytest.raises(SceneSpecError):
        validate_scene_spec({"kind": "diagram", "nodes": [
            {"id": "a", "x": True, "y": 0}]})


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all", encoding="utf-8")
    store = visuals_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = visuals_query("outcome_record", home=str(home),
                          name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = visuals_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = visuals_query("command", home=home,
                          text="visuals specialists render",
                          **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = visuals_query("dispatch", home=home,
                               text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.visuals.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Visuals actions" in capsys.readouterr().out
    assert _main(["flight", "--x1", "0", "--y1", "0",
                  "--x2", "1", "--y2", "1",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["flight"]["zero_coord_honoured"] is True
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.visuals.department import run_visuals_department
    tool_out = run_visuals_department(
        "flight", x1=0, y1=0, x2=1, y2=1, home=home)
    assert tool_out["ok"]
    assert tool_out["flight"]["frames"] > 1
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/visuals",
            "devon_visuals") in EP_ROUTES
    assert ("POST", "/v1/devon/visuals",
            "devon_visuals") in EP_ROUTES
    assert "GET /v1/devon/visuals" in ROUTE_DOCS
    assert "POST /v1/devon/visuals" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_visuals(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_visuals(req("GET", query={"action": "flight"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_visuals(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_visuals(
            req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_visuals(req(
        "POST", body={"action": "flight", "x1": 0, "y1": 0,
                      "x2": 1, "y2": 1, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["flight"]["zero_coord_honoured"] is True
    assert "tenant-secret" not in raw.decode()
