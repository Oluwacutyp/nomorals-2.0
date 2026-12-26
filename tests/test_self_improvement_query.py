"""Wave 264: self_improvement parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.self_improvement.query import (
    format_self_improvement_query, self_improvement_is_write,
    self_improvement_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = self_improvement_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] == 13
    assert out["stats"]["pipeline_stages"] == 8
    actions = self_improvement_query("actions", root=root, limit=2)
    assert actions["total"] == 22 and len(actions["items"]) == 2
    assert "Self-improvement actions" in \
        format_self_improvement_query(actions)
    specialists = self_improvement_query(
        "specialists", root=root, limit=3)
    assert specialists["total"] == 13 and specialists["has_more"]
    caps = self_improvement_query("capabilities", root=root)
    assert caps["total"] == 7 and caps["specialists"] == 13
    assert not os.path.exists(tmp_path / "home")
    assert self_improvement_is_write("record")
    assert self_improvement_is_write("search-demo")
    assert not self_improvement_is_write("brief")
    assert not self_improvement_is_write(123)


def test_pipeline_brief_targets_scoped_paged(tmp_path):
    root = str(tmp_path)
    unscoped = self_improvement_query("brief", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    pipeline = self_improvement_query(
        "pipeline", root=root, limit=3, **WHO)
    assert pipeline["ok"] and pipeline["total"] == 8
    assert len(pipeline["items"]) == 3 and pipeline["has_more"]
    brief = self_improvement_query(
        "brief", root=root, limit=2, timeout_s=0, **WHO)
    assert brief["ok"] and "target_count" in brief["brief"]
    assert set(brief["brief"]["sources"]) == {
        "failure_digest", "department_learning", "deep_eval"}
    targets = self_improvement_query(
        "targets", root=root, limit=2, **WHO)
    assert targets["ok"] and targets["total"] <= 2
    dumped = json.dumps(brief)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_deep_eval_and_verification_honest(tmp_path):
    root = str(tmp_path)
    evidence = self_improvement_query("deep_eval", root=root, **WHO)
    assert evidence["ok"]
    assert evidence["deep_eval"]["verified"] is False
    assert "UNVERIFIED" in evidence["reply"]
    forced = self_improvement_query(
        "verification", root=root, gate_passed=True,
        promoted=True, forced=True, **WHO)
    assert forced["verification"]["status"] == "forced"
    assert forced["verification"]["verified"] is False
    unverified = self_improvement_query(
        "verification", root=root, gate_passed=True,
        promoted=True, **WHO)
    assert unverified["verification"]["status"] == \
        "promoted_unverified"
    experiments = self_improvement_query(
        "experiments", root=root, limit=2, **WHO)
    assert experiments["ok"] and experiments["total"] == 3


def test_record_search_demo_and_metrics(tmp_path):
    root = str(tmp_path)
    recorded = self_improvement_query(
        "record", root=root, outcome_action="wave264_probe",
        success=True, detail="sekrit-detail", **WHO)
    assert recorded["ok"] and recorded["detail_chars"] == 13
    assert "sekrit-detail" not in json.dumps(recorded)
    failed = self_improvement_query(
        "record", root=root, outcome_action="wave264_probe",
        success=False, **WHO)
    assert failed["ok"]
    metrics = self_improvement_query("metrics", root=root, **WHO)
    assert metrics["ok"] and metrics["metrics"]["calls"] >= 2
    assert "store" not in json.dumps(metrics)
    demo = self_improvement_query("search_demo", root=root, **WHO)
    assert demo["ok"] and "search" in demo
    assert "regression" in demo
    workers = self_improvement_query(
        "workers", root=root, workers=0, **WHO)
    assert workers["ok"] and workers["unlimited"]
    assert workers["workers"] >= 1


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("record", {"outcome_action": "x",
                    "success": "false", **WHO}),
        ("record", {"success": True, **WHO}),
        ("record", {"outcome_action": "x", **WHO}),
        ("verification", {"gate_passed": "false", **WHO}),
        ("verification", {"promoted": "false", **WHO}),
        ("brief", {"timeout_s": -1, **WHO}),
        ("brief", {"workers": True, **WHO}),
        ("deep_eval", {"threshold": "high", **WHO}),
        ("proof", {"full": "false", **WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = self_improvement_query(
            action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    # Sibling strictness in the department itself.
    from nomorals.self_improvement import department as _d
    with pytest.raises(TypeError):
        _d.record_outcome("self_improvement", "x", "false")
    with pytest.raises(TypeError):
        _d.evolution_targets(True)
    with pytest.raises(TypeError):
        _d.evolution_brief(limit="5")


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    store_dir = root / "self_improvement"
    store_dir.mkdir(parents=True)
    store = store_dir / "department-metrics.json"
    store.write_text(json.dumps({"actions": {
        "x": {"calls": True, "success": 0, "failure": 0}}}),
        encoding="utf-8")
    before = store.read_text(encoding="utf-8")
    out = self_improvement_query("metrics", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    named = self_improvement_query("store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_rows"] == 1
    assert store.read_text(encoding="utf-8") == before
    store.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    store.symlink_to(outside)
    out = self_improvement_query("store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_metrics_health_qa_learning(tmp_path):
    root = str(tmp_path)
    health = self_improvement_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in json.dumps(health)
    qa = self_improvement_query("qa", root=root, **WHO)
    assert qa["ok"] and qa["qa"]["ok"]
    learning = self_improvement_query("learning", root=root, **WHO)
    assert learning["ok"] and "local" in learning["learning"]


def test_command_main_brain_tool_and_nm_home_seam(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = self_improvement_query(
        "command", root=root, text="self improvement pipeline",
        **WHO)
    assert plain["ok"] and plain["action"] == "pipeline"
    assert plain["total"] == 8
    from nomorals.self_improvement.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Self-improvement:" in capsys.readouterr().out
    assert main(["pipeline", "--root", root, "--limit", "2"]) == 0
    assert "Self-improvement pipeline" in capsys.readouterr().out
    # Legacy verbs keep their shapes with no query flags.
    assert main(["health"]) == 0
    assert "specialists" in capsys.readouterr().out
    # Brain tool: legacy shapes + query reads, writes refused.
    from nomorals.tools import self_improvement as tool_mod
    registered = {}

    class _Registry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    tool = tool_mod.register(_Registry())
    assert tool("health")["ok"]
    listed = tool("pipeline", limit=2, **WHO)
    assert listed["ok"] and listed["total"] == 8
    refused = tool("record", outcome_action="x", success=True,
                   **WHO)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_get_post_honesty_and_proof(tmp_path,
                                              monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/self-improvement",
            "devon_self_improvement") in ROUTES
    assert "GET /v1/devon/self-improvement" in ROUTE_DOCS
    assert "POST /v1/devon/self-improvement" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_self_improvement(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 13
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_self_improvement(
            req("GET", query={"action": "record"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_self_improvement(
            req("GET", query={"action": "status",
                              "detail": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_self_improvement(
            req("POST", body={"action": "brief"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_self_improvement(req(
        "POST", body={"action": "pipeline", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 8
    assert "tenant-secret" not in raw.decode()
    proof = self_improvement_query(
        "proof", root=str(tmp_path), **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    assert proof["proof"]["full"] is False
