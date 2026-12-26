"""Wave 272: cognition parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.cognition.query import (
    cognition_is_write, cognition_query, format_cognition_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = cognition_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 20
    actions = cognition_query("actions", home=home, limit=2)
    assert actions["total"] == 36 and len(actions["items"]) == 2
    assert "Cognition actions" in format_cognition_query(actions)
    specialists = cognition_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 20 and specialists["has_more"]
    caps = cognition_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 20
    assert "Cognition:" in format_cognition_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert cognition_is_write("trajectory_record")
    assert cognition_is_write("proof")
    assert not cognition_is_write("failures")
    assert not cognition_is_write(123)


def test_missing_db_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = cognition_query("failures", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    overview = cognition_query("overview", home=home, **WHO)
    assert overview["ok"] and overview["store_state"] == "missing"
    failures = cognition_query("failures", home=home, **WHO)
    assert failures["ok"] and failures["total"] == 0
    strategies = cognition_query("strategies", home=home, **WHO)
    assert strategies["ok"] and strategies["total"] == 0
    store = cognition_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    assert not os.path.exists(tmp_path / "home")


def test_record_trajectory_calibration_and_read_back(tmp_path):
    home = str(tmp_path / "home")
    made = cognition_query(
        "trajectory_record", home=home, task_kind="research",
        capability="search", model_id="model-a", success=False,
        latency_s=0, cost=0, error="timeout after 30s", **WHO)
    assert made["ok"] and made["recorded"]
    cognition_query(
        "trajectory_record", home=home, task_kind="research",
        capability="search", model_id="model-b", success=True,
        **WHO)
    clusters = cognition_query("clusters", home=home, **WHO)
    assert clusters["ok"] and clusters["total"] >= 1
    ranked = cognition_query(
        "rank", home=home, task_kind="research",
        capability="search", candidates=["model-a", "model-b"],
        **WHO)
    assert ranked["ok"] and ranked["rank"][0] == "model-b"
    rec = cognition_query(
        "recommend", home=home, task_kind="research",
        capability="search", candidates=["model-a", "model-b"],
        **WHO)
    assert rec["ok"] and rec["recommend"]["best"] == "model-b"
    trend = cognition_query("trend", home=home,
                            task_kind="research", **WHO)
    assert trend["ok"] and "direction" in trend["trend"]
    calib = cognition_query(
        "calibration_record", home=home, task="research",
        model="model-a", confidence=0, success=False, ts=0, **WHO)
    assert calib["ok"]
    assert calib["calibration_record"]["predicted"] == 0
    records = cognition_query("calibration_records", home=home,
                              **WHO)
    assert records["total"] == 1
    surface = cognition_query("calibration", home=home, **WHO)
    assert surface["ok"]
    dumped = json.dumps(clusters)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_failures_lessons_proposals_thresholds_thinking(tmp_path):
    home = str(tmp_path / "home")
    for _ in range(3):
        cognition_query(
            "trajectory_record", home=home, task_kind="deploy",
            capability="ship", model_id="model-a", success=False,
            error="connection refused", **WHO)
    failures = cognition_query("failures", home=home, limit=2,
                               **WHO)
    assert failures["ok"] and failures["total"] >= 1
    lessons = cognition_query("lessons", home=home, **WHO)
    assert lessons["ok"]
    proposals = cognition_query("proposals", home=home, **WHO)
    assert proposals["ok"]
    thresholds = cognition_query("thresholds", home=home, **WHO)
    assert thresholds["ok"]
    thinking = cognition_query("thinking", home=home, **WHO)
    assert thinking["ok"] and thinking["total"] == 0
    trajectories = cognition_query("trajectories", home=home,
                                   **WHO)
    assert trajectories["ok"]


def test_failure_note_and_proposal_approve_honest(tmp_path):
    home = str(tmp_path / "home")
    for _ in range(3):
        cognition_query(
            "trajectory_record", home=home, task_kind="deploy",
            capability="ship", model_id="model-a", success=False,
            error="connection refused", **WHO)
    clusters = cognition_query("clusters", home=home, **WHO)
    from nomorals.cognition.trajectories import cluster_key_for
    row = clusters["items"][0]
    key = cluster_key_for(row["task_kind"],
                          row["error_signature"])
    noted = cognition_query("failure_note", home=home,
                            cluster_key=key,
                            note="check the deploy target", **WHO)
    assert noted["ok"] and noted["note_id"]
    approved = cognition_query("proposal_approve", home=home,
                               cluster_key=key, **WHO)
    assert approved["ok"]
    assert "handed_off" in approved["proposal"]
    missing = cognition_query("proposal_approve", home=home,
                              cluster_key="nope::nope", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_department_health_metrics_learning_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = cognition_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 20
    health = cognition_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["ok"]
    doctor = cognition_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = cognition_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = cognition_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = cognition_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    strategy = cognition_query("strategy", home=home,
                               name="nope", **WHO)
    assert strategy["error_kind"] == "not_found"


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("trajectory_record", {"task_kind": "x",
                               "capability": "y",
                               "success": "false"}),
        ("trajectory_record", {"task_kind": "x",
                               "capability": "y"}),
        ("calibration_record", {"task": "x", "model": "m",
                                "confidence": True,
                                "success": True}),
        ("calibration_record", {"task": "x", "model": "m",
                                "confidence": 2, "success": True}),
        ("rank", {"task_kind": "x", "candidates": "model-a"}),
        ("rank", {"task_kind": "x", "candidates": [123]}),
        ("rank", {"task_kind": "x", "candidates": ["a"],
                  "kind": "banana"}),
        ("status", {"workers": -1}),
        ("proposal_approve", {}),
        ("failure_note", {"cluster_key": "k"}),
        ("strategy", {}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = cognition_query(action,
                              **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not cognition_query(123, home=home)["ok"]
    assert not cognition_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.cognition.calibration import CalibrationStore
    from nomorals.cognition.strategies import _clean_strs
    from nomorals.cognition.trajectories import TrajectoryStore
    assert _clean_strs("media") == ["media"]
    with pytest.raises(ValueError):
        CalibrationStore().record("t", "m", 0.5, "false")
    with pytest.raises(ValueError):
        TrajectoryStore().record(task_kind="t", capability="c",
                                 success="false", sync=True)


def test_corrupt_and_symlink_db_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    db_path = home / "data" / "nomorals.db"
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"not a database at all")
    store = cognition_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = cognition_query(
        "trajectory_record", home=str(home), task_kind="x",
        capability="y", success=True, **WHO)
    assert not write["ok"]
    assert write["error_kind"] == "unavailable"
    assert db_path.read_bytes() == b"not a database at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = cognition_query("failures", home=str(link_home),
                              **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                                monkeypatch,
                                                capsys):
    home = str(tmp_path / "home")
    plain = cognition_query("command", home=home,
                            text="cognition failures", **WHO)
    assert plain["ok"] and plain["action"] == "failures"
    dispatched = cognition_query("dispatch", home=home,
                                 text="strategies", **WHO)
    assert dispatched["ok"]
    from nomorals.cognition.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "Cognition:" in capsys.readouterr().out
    assert main(["failures", "--home", home, "--limit", "2",
                 "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "failures"
    # Legacy shapes preserved without query flags.
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "cognition"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.cognition.department import register_tool
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register_tool(_Registry())
    tool = captured["cognition_department"]
    assert tool("health")["ok"]
    assert tool("failures")["ok"]
    assert not tool("trajectory_record")["ok"]
    assert not tool(123)["ok"]
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/cognition",
            "devon_cognition") in ROUTES
    assert "GET /v1/devon/cognition" in ROUTE_DOCS
    assert "POST /v1/devon/cognition" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_cognition(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] == "missing"
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_cognition(
            req("GET", query={"action": "trajectory_record"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_cognition(
            req("GET", query={"action": "status",
                              "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_cognition(
            req("POST", body={"action": "failures"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_cognition(req(
        "POST", body={"action": "failures", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 0
    assert "tenant-secret" not in raw.decode()
