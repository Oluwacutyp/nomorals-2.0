"""Wave 291: learn parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.learn.query import (
    format_learn_query, learn_is_write, learn_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = learn_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = learn_query("actions", home=home, limit=2)
    assert actions["total"] == 25 and len(actions["items"]) == 2
    assert "Learn actions" in format_learn_query(actions)
    specialists = learn_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = learn_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    assert learn_query("bands", home=home)["total"] == 9
    assert learn_query("lessons", home=home)["total"] == 6
    assert learn_query("modules", home=home)["total"] >= 10
    assert "Learn:" in format_learn_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert learn_is_write("outcome_record")
    assert learn_is_write("proof")
    assert not learn_is_write("grade")
    assert not learn_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = learn_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = learn_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = learn_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_grade_diagnose_fsrs_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    grade = learn_query("grade", home=home, score=74.5, **WHO)
    assert grade["ok"] and grade["grade"]["band"] == "B2"
    zero = learn_query("grade", home=home, score=0, **WHO)
    assert zero["grade"] == {"score": 0, "band": "F9"}
    diag = learn_query("diagnose", home=home, text="42 secret",
                       expected="42", **WHO)
    assert diag["ok"] and "verdict" in diag["diagnosis"]
    assert "secret" not in json.dumps(diag)
    fsrs = learn_query("fsrs", home=home, rating=3, **WHO)
    assert fsrs["ok"] and fsrs["fsrs"]["stability_days"] > 0
    dumped = json.dumps(grade)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = learn_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert learn_query("health", home=home, **WHO)["health"]["ok"]
    assert learn_query("doctor", home=home, **WHO)["ok"]
    qa = learn_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = learn_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = learn_query("outcome_record", home=home, name="grade",
                       success=False, detail="boom",
                       latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = learn_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = learn_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = learn_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("grade", {}), ("grade", {"score": "false"}),
        ("grade", {"score": True}),
        ("diagnose", {"text": "42"}),
        ("diagnose", {"text": 42, "expected": "42"}),
        ("fsrs", {"rating": 0}), ("fsrs", {"rating": "false"}),
        ("fsrs", {"rating": True}), ("fsrs", {"rating": 9}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = learn_query(action,
                          **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not learn_query(123, home=home)["ok"]
    assert not learn_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.learn.curriculum import waec_grade
    from nomorals.learn.department import (
        learn_sizing, record_learn_outcome, run_learn_department,
        run_parallel, speed_proof)
    from nomorals.learn.flashcards import FSRS, FSRSCardState
    assert waec_grade("false") == "F9"
    assert waec_grade(True) == "F9"
    assert waec_grade(0) == "F9"
    with pytest.raises(ValueError):
        FSRS().review(FSRSCardState(), "false")
    with pytest.raises(ValueError):
        FSRS().review(FSRSCardState(), 0)
    with pytest.raises(ValueError):
        record_learn_outcome("grade", "false")
    with pytest.raises(ValueError):
        learn_sizing(123)
    with pytest.raises(ValueError):
        run_parallel("abc", lambda x: x)
    with pytest.raises(ValueError):
        speed_proof(items=0)
    assert run_learn_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = learn_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = learn_query("outcome_record", home=str(home),
                        name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = learn_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = learn_query("command", home=home,
                        text="learn specialists tutor", **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = learn_query("dispatch", home=home,
                             text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.learn.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Learn actions" in capsys.readouterr().out
    assert _main(["grade", "--score", "74.5", "--home", home,
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["grade"]["band"] == "B2"
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "learn"
    from nomorals.tools.learn_department import register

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
    tool = registry.fns["learn_department"]
    tool_out = tool("grade", score=74.5, home=home)
    assert tool_out["ok"] and tool_out["grade"]["band"] == "B2"
    legacy_tool = tool("metrics")
    assert "actions" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/learn", "devon_learn") in EP_ROUTES
    assert ("POST", "/v1/devon/learn", "devon_learn") in EP_ROUTES
    assert "GET /v1/devon/learn" in ROUTE_DOCS
    assert "POST /v1/devon/learn" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_learn(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_learn(req("GET", query={"action": "grade"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_learn(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_learn(req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_learn(req(
        "POST", body={"action": "grade", "score": 0, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["grade"]["band"] == "F9"
    assert "tenant-secret" not in raw.decode()
