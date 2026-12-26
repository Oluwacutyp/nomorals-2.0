"""Wave 290: health parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.health.query import (
    format_health_query, health_is_write, health_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_HEALTH_DB", raising=False)
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = health_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = health_query("actions", home=home, limit=2)
    assert actions["total"] == 30 and len(actions["items"]) == 2
    assert "Health actions" in format_health_query(actions)
    specialists = health_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = health_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    events = health_query("event_types", home=home, limit=2)
    assert events["total"] >= 5
    groups = health_query("muscle_groups", home=home, limit=2)
    assert groups["total"] == 6
    assert "Health:" in format_health_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert health_is_write("outcome_record")
    assert health_is_write("proof")
    assert not health_is_write("sleep")
    assert not health_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = health_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = health_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = health_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_sleep_readiness_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    sleep = health_query("sleep", home=home, hours=6, **WHO)
    assert sleep["ok"] and sleep["sleep"]["need_hours"] == 8.0
    assert sleep["sleep"]["score"] == 75.0
    zero = health_query("sleep", home=home, hours=0, **WHO)
    assert zero["sleep"]["hours"] == 0
    assert zero["sleep"]["score"] == 0.0
    need = health_query("sleep", home=home, recent_avg_hours=6,
                        workouts_48h=2, **WHO)
    assert need["sleep"]["need_hours"] == 10.0
    ready = health_query("readiness", home=home, sleep_hours=8,
                         hrv_ratio=1.0, **WHO)
    assert ready["readiness"]["level"] == "full"
    assert ready["readiness"]["score"] == 100.0
    unknown = health_query("readiness", home=home, **WHO)
    assert unknown["readiness"]["level"] == "unknown"
    assert unknown["readiness"]["has_data"] is False
    assert "never faked" in unknown["reply"]
    dumped = json.dumps(sleep)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_measurement_note_sparkline_angle_plan_groups(tmp_path):
    home = str(tmp_path / "home")
    bp = health_query("measurement", home=home, text="120/80",
                      **WHO)
    assert bp["ok"] and bp["total"] == 2
    assert bp["items"][0]["value"] == 120.0
    none = health_query("measurement", home=home,
                        text="feeling fine", **WHO)
    assert none["total"] == 0 and "named" in none["reply"]
    note = health_query(
        "parse_note", home=home,
        text="headache secret-words severity 3", **WHO)
    assert note["note"]["event_type"] == "symptom"
    assert note["note"]["severity"] == 3
    assert "secret-words" not in json.dumps(note)
    spark = health_query("sparkline", home=home,
                         values=[1, 2, 3], **WHO)
    assert spark["ok"] and spark["count"] == 3
    assert spark["sparkline"]
    angle = health_query(
        "joint_angle", home=home,
        points=[[1, 0], [0, 0], [0, 1]], **WHO)
    assert angle["angle_degrees"] == 90.0
    degenerate = health_query(
        "joint_angle", home=home,
        points=[[0, 0], [0, 0], [0, 1]], **WHO)
    assert degenerate["angle_degrees"] is None
    plan = health_query("plan", home=home, goal="strength",
                        weeks=2, limit=2, **WHO)
    assert plan["ok"] and plan["plan"]["effective_weeks"] == 2
    assert plan["total"] == 14
    long_plan = health_query("plan", home=home, weeks=52,
                             limit=1, **WHO)
    assert long_plan["plan"]["requested_weeks"] == 52
    assert long_plan["plan"]["effective_weeks"] == 24
    groups = health_query("exercise_groups", home=home,
                          name="squat", **WHO)
    assert groups["known"] and groups["total"] == 1
    unknown = health_query("exercise_groups", home=home,
                           name="nope", **WHO)
    assert unknown["known"] is False and unknown["total"] == 0
    limits = health_query("limits", home=home, limit=2, **WHO)
    assert limits["ok"] and limits["total"] >= 5
    assert "db_override" not in json.dumps(limits)
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = health_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    health = health_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = health_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = health_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = health_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = health_query("outcome_record", home=home,
                        name="sleep", success=False,
                        detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = health_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = health_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = health_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("sleep", {"hours": "false"}),
        ("sleep", {"hours": True}),
        ("sleep", {"hours": -1}),
        ("readiness", {"sleep_hours": "8"}),
        ("measurement", {}),
        ("measurement", {"text": 120}),
        ("parse_note", {}),
        ("sparkline", {"values": "123"}),
        ("sparkline", {"values": [1, True]}),
        ("sparkline", {"values": [1, "false"]}),
        ("joint_angle", {"points": "123"}),
        ("joint_angle", {"points": [[1, 0], [0, 0]]}),
        ("joint_angle", {"points": [[True, 0], [0, 0], [0, 1]]}),
        ("plan", {"weeks": 0}),
        ("plan", {"weeks": "false"}),
        ("exercise_groups", {}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = health_query(action,
                           **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not health_query(123, home=home)["ok"]
    assert not health_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.health.coach import progress_bar, sleep_need
    from nomorals.health.department import (
        evolution_targets, parallel_map, record_health_outcome,
        resolve_workers, run_health_batch, run_health_department,
        speed_proof)
    from nomorals.health.timeline import (
        parse_measurement, sparkline)
    from nomorals.health.training import (
        generate_plan, muscle_groups_for)
    with pytest.raises(ValueError):
        record_health_outcome("sleep", "false")
    with pytest.raises(ValueError):
        resolve_workers(True)
    with pytest.raises(ValueError):
        evolution_targets("false")
    with pytest.raises(ValueError):
        parallel_map("abc", lambda x: x)
    with pytest.raises(ValueError):
        run_health_batch("status")
    with pytest.raises(ValueError):
        speed_proof(items=0)
    assert run_health_department(123)["ok"] is False
    assert sparkline("123") == ""
    assert sparkline([1, True]) == ""
    assert parse_measurement(120) == []
    assert progress_bar(True) == ""
    assert sleep_need(workouts_48h=True) == 8.0
    assert muscle_groups_for(123) == ()
    assert generate_plan(123, weeks="false").weeks == 12


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = health_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = health_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = health_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = health_query("command", home=home,
                         text="health measurement 120/80", **WHO)
    assert plain["ok"] and plain["action"] == "measurement"
    assert plain["total"] == 2
    dispatched = health_query("dispatch", home=home,
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.health.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Health actions" in capsys.readouterr().out
    assert _main(["sleep", "--hours", "6", "--home", home,
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["sleep"]["score"] == 75.0
    assert _main(["specialists", "--home", home, "--limit", "2",
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "health"
    # Brain tool parity delegation, legacy shapes preserved.
    from nomorals.tools.health_department import register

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
    tool = registry.fns["health_department"]
    tool_out = tool("sleep", hours=6, home=home)
    assert tool_out["ok"] and tool_out["sleep"]["score"] == 75.0
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/health", "devon_health") in EP_ROUTES
    assert "GET /v1/devon/health" in ROUTE_DOCS
    assert "POST /v1/devon/health" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_health(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_health(req("GET", query={"action": "sleep"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_health(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_health(req("POST", body={
            "action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_health(req(
        "POST", body={"action": "sleep", "hours": 6, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["sleep"]["score"] == 75.0
    assert "tenant-secret" not in raw.decode()
