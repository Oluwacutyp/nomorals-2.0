"""Wave 297: planning parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.planning.query import (
    format_planning_query, planning_is_write, planning_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
STEPS = [
    {"id": "a", "optimistic": 0, "most_likely": 10,
     "pessimistic": 20},
    {"id": "b", "optimistic": 5, "most_likely": 10,
     "pessimistic": 20, "depends_on": ["a"]},
]


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = planning_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = planning_query("actions", home=home, limit=2)
    assert actions["total"] == 25 and len(actions["items"]) == 2
    assert "Planning actions" in format_planning_query(actions)
    specialists = planning_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = planning_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = planning_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 4 and len(owner_caps["items"]) == 2
    assert owner_caps["caps_total"] == 4
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    assert planning_query("modules", home=home)["total"] >= 10
    assert "Planning:" in format_planning_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert planning_is_write("outcome_record")
    assert planning_is_write("proof")
    assert not planning_is_write("pert")
    assert not planning_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = planning_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = planning_query(
        "pert", home=home, optimistic=1, most_likely=2,
        pessimistic=3)
    assert not unscoped_compute["ok"]
    store = planning_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = planning_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_over_caller_steps_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    pert = planning_query("pert", home=home, optimistic=0,
                          most_likely=10, pessimistic=20, **WHO)
    assert pert["ok"] and pert["pert"]["expected"] == 10.0
    assert pert["pert"]["zero_estimate_honoured"] is True
    mc = planning_query("montecarlo", home=home, steps=STEPS,
                        iterations=0, seed=0, **WHO)
    assert mc["ok"] and mc["montecarlo"]["p50"] > 0
    assert mc["montecarlo"]["iterations_defaulted"] is True
    assert mc["montecarlo"]["seed"] == 0
    verdict = planning_query(
        "verdict", home=home, goal="secret goal",
        steps=[{"id": "a"}, {"id": "b", "depends_on": ["a"]}],
        **WHO)
    assert verdict["ok"]
    assert verdict["verdict"]["levels"] == [["a"], ["b"]]
    cyclic = planning_query(
        "verdict", home=home, goal="g",
        steps=[{"id": "x", "depends_on": ["y"]},
               {"id": "y", "depends_on": ["x"]}], **WHO)
    assert cyclic["ok"]
    assert cyclic["verdict"]["status"] == "invalid"
    logistics = planning_query(
        "logistics", home=home, name="parcel",
        origin="Secretville", destination="Hidden Town",
        weight_kg=2.0, distance_km=0, **WHO)
    assert logistics["ok"]
    assert logistics["logistics"]["estimated"] is True
    assert logistics["logistics"]["distance_km"] == 0
    dumped = json.dumps([pert, mc, verdict, logistics])
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert "secret goal" not in dumped
    assert "Secretville" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = planning_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert planning_query("health", home=home, **WHO)["health"]["ok"]
    assert planning_query("doctor", home=home, **WHO)["ok"]
    qa = planning_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = planning_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = planning_query("outcome_record", home=home, name="pert",
                          success=False, detail="boom",
                          latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = planning_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = planning_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = planning_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("pert", {"optimistic": "false", "most_likely": 2,
                  "pessimistic": 3}),
        ("pert", {"optimistic": -1, "most_likely": 2,
                  "pessimistic": 3}),
        ("pert", {"optimistic": 20, "most_likely": 10,
                  "pessimistic": 5}),
        ("pert", {"optimistic": 1, "most_likely": 2}),
        ("montecarlo", {"steps": "a;b"}),
        ("montecarlo", {"steps": ["garbage"]}),
        ("montecarlo", {"steps": [
            {"id": "a", "optimistic": 1, "most_likely": 2,
             "pessimistic": 3, "depends_on": "b"}]}),
        ("montecarlo", {"steps": STEPS, "iterations": -1}),
        ("montecarlo", {"steps": STEPS, "seed": "false"}),
        ("verdict", {"steps": [{"id": "a"}]}),
        ("verdict", {"goal": "g", "steps": [
            {"id": "a"}, {"id": "a"}]}),
        ("logistics", {"name": "x", "weight_kg": 0}),
        ("logistics", {"name": "x", "weight_kg": "false"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = planning_query(action, **{"home": home, **WHO,
                                        **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not planning_query(123, home=home)["ok"]
    assert not planning_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.planning.department import (
        planning_sizing, record_planning_outcome,
        run_planning_department)
    with pytest.raises(ValueError):
        record_planning_outcome("pert", "false")
    with pytest.raises(ValueError):
        record_planning_outcome("pert", True, latency_ms=-1)
    with pytest.raises(ValueError):
        planning_sizing(123)
    assert run_planning_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    graph = home / "planning" / "world_graph.db"
    graph.parent.mkdir(parents=True)
    graph.write_text("not sqlite at all", encoding="utf-8")
    store = planning_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    assert store["store"]["graph_present"] is True
    write = planning_query("outcome_record", home=str(home),
                           name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert graph.read_text(encoding="utf-8") == "not sqlite at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = planning_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = planning_query("command", home=home,
                           text="planning specialists estimates",
                           **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = planning_query("dispatch", home=home,
                                text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.planning.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Planning actions" in capsys.readouterr().out
    assert _main(["pert", "--optimistic", "0",
                  "--most-likely", "10", "--pessimistic", "20",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["pert"]["expected"] == 10.0
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.tools.planning_standalone import planning_tool
    tool_out = planning_tool("verdict", {
        "goal": "g", "home": home,
        "steps": [{"id": "a"}, {"id": "b", "depends_on": ["a"]}]})
    assert tool_out["ok"]
    assert tool_out["verdict"]["levels"] == [["a"], ["b"]]
    assert planning_tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/planning", "devon_planning") in EP_ROUTES
    assert ("POST", "/v1/devon/planning", "devon_planning") in EP_ROUTES
    assert "GET /v1/devon/planning" in ROUTE_DOCS
    assert "POST /v1/devon/planning" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_planning(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_planning(req("GET", query={"action": "pert"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_planning(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_planning(req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_planning(req(
        "POST", body={"action": "pert", "optimistic": 0,
                      "most_likely": 10, "pessimistic": 20, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["pert"]["expected"] == 10.0
    assert "tenant-secret" not in raw.decode()
