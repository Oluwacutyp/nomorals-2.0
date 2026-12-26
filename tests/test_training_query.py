"""Wave 292: training parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.training.query import (
    format_training_query, training_is_write, training_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = training_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 20
    actions = training_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Training actions" in format_training_query(actions)
    specialists = training_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 20 and specialists["has_more"]
    caps = training_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 20
    golden = training_query("golden", home=home, limit=2)
    assert golden["total"] >= 1 and golden["golden_total"] >= 1
    assert training_query("modules", home=home)["total"] >= 20
    assert "Training:" in format_training_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert training_is_write("outcome_record")
    assert training_is_write("proof")
    assert not training_is_write("gate")
    assert not training_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = training_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = training_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = training_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_gate_wilson_caps_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    train_only = training_query("gate", home=home,
                                train_loss=0.5, **WHO)
    assert train_only["ok"]
    assert train_only["gate"]["verified"] is False
    held = training_query("gate", home=home, eval_loss=0.4, **WHO)
    assert held["gate"]["verified"] is True
    zero_loss = training_query("gate", home=home, eval_loss=0,
                               **WHO)
    assert zero_loss["ok"]
    wilson = training_query("wilson", home=home, passed=3,
                            total=4, **WHO)
    assert wilson["wilson"]["rate"] == 0.75
    empty = training_query("wilson", home=home, passed=0,
                           total=0, **WHO)
    assert empty["wilson"]["rate"] is None
    assert empty["wilson"]["verified"] is False
    caps = training_query("caps", home=home, limit=2, **WHO)
    assert caps["ok"] and caps["total"] >= 1
    dumped = json.dumps(held)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = training_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 20
    assert training_query("health", home=home, **WHO)["health"]["ok"]
    assert training_query("doctor", home=home, **WHO)["ok"]
    qa = training_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = training_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = training_query("outcome_record", home=home, name="gate",
                          success=False, detail="boom",
                          latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = training_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = training_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = training_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("gate", {"train_loss": "false"}),
        ("gate", {"eval_loss": True}),
        ("wilson", {"passed": 5, "total": 4}),
        ("wilson", {"passed": "false", "total": 4}),
        ("wilson", {"passed": True, "total": 4}),
        ("wilson", {"passed": -1, "total": 4}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = training_query(action,
                             **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not training_query(123, home=home)["ok"]
    assert not training_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.training.department import (
        record_training_outcome, run_parallel,
        run_training_department, speed_proof, training_sizing)
    from nomorals.training.evaluate import wilson_interval
    assert wilson_interval(0, 0)["rate"] is None
    with pytest.raises(ValueError):
        wilson_interval("false", 4)
    with pytest.raises(ValueError):
        wilson_interval(5, 4)
    with pytest.raises(ValueError):
        record_training_outcome("gate", "false")
    with pytest.raises(ValueError):
        training_sizing(123)
    with pytest.raises(ValueError):
        run_parallel("abc", lambda x: x)
    with pytest.raises(ValueError):
        speed_proof(items=0)
    assert run_training_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = training_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = training_query("outcome_record", home=str(home),
                           name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = training_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = training_query("command", home=home,
                           text="training specialists corpus", **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = training_query("dispatch", home=home,
                                text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.training.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Training actions" in capsys.readouterr().out
    assert _main(["wilson", "--passed", "3", "--total", "4",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["wilson"]["rate"] == 0.75
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "training"
    from nomorals.tools.training_department import register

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
    tool = registry.fns["training_department"]
    tool_out = tool("wilson", passed=3, total=4, home=home)
    assert tool_out["ok"] and tool_out["wilson"]["rate"] == 0.75
    legacy_tool = tool("metrics")
    assert "actions" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/training",
            "devon_training") in EP_ROUTES
    assert ("POST", "/v1/devon/training",
            "devon_training") in EP_ROUTES
    assert "GET /v1/devon/training" in ROUTE_DOCS
    assert "POST /v1/devon/training" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_training(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_training(req("GET",
                                     query={"action": "gate"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_training(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_training(req("POST",
                                     body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_training(req(
        "POST", body={"action": "wilson", "passed": 0,
                      "total": 0, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["wilson"]["rate"] is None
    assert "tenant-secret" not in raw.decode()
