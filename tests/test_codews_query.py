"""Wave 289: codews parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.codews.query import codews_is_write, codews_query, format_codews_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
DIFF = ("--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n"
        "-old-secret-line\n+new-secret-line\n")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = codews_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = codews_query("actions", home=home, limit=2)
    assert actions["total"] == 27 and len(actions["items"]) == 2
    assert "Codews actions" in format_codews_query(actions)
    specialists = codews_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = codews_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 20
    formats = codews_query("formats", home=home, limit=2)
    assert formats["total"] >= 10 and "beautify" in formats["operations"]
    docs = codews_query("man_docs", home=home, limit=2)
    assert docs["ok"] and docs["total"] >= 1
    assert "Codews:" in format_codews_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert codews_is_write("outcome_record")
    assert codews_is_write("proof")
    assert not codews_is_write("compute")
    assert not codews_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = codews_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = codews_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = codews_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_transform_detect_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    comp = codews_query("compute", home=home, text="0.1 + 0.2",
                        **WHO)
    assert comp["ok"] and comp["computation"]["result"] == "0.3"
    assert comp["computation"]["rung"] == "stdlib"
    zero = codews_query("compute", home=home, text="0", **WHO)
    assert zero["computation"]["ok"]
    assert zero["computation"]["result"] == "0"
    unanswered = codews_query("compute", home=home,
                              text="bogus ???", **WHO)
    assert unanswered["ok"]
    assert unanswered["computation"]["ok"] is False
    assert "never faked" in unanswered["reply"]
    pretty = codews_query(
        "transform", home=home, text='{"a":1}',
        operation="beautify", format_in="json", **WHO)
    assert pretty["transform"]["ok"]
    assert '"a": 1' in pretty["transform"]["text"]
    bad = codews_query(
        "transform", home=home, text="not json",
        operation="validate", format_in="json", **WHO)
    assert bad["ok"] and bad["transform"]["ok"] is False
    assert bad["transform"]["diagnostics"]
    detected = codews_query("detect", home=home, text='{"a":1}',
                            **WHO)
    assert detected["transform"]["text"] == "json"
    dumped = json.dumps(comp)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_explain_and_patch_preview_only(tmp_path):
    home = str(tmp_path / "home")
    parsed = codews_query(
        "explain_parse", home=home,
        command_text="ls -la /tmp | grep x", **WHO)
    assert parsed["ok"] and parsed["total"] >= 4
    assert "nothing executed" in parsed["reply"]
    review = codews_query("patch_review", home=home, diff=DIFF,
                          **WHO)
    assert review["ok"] and review["total"] == 1
    assert review["totals"]["additions"] == 1
    assert "nothing applied" in review["reply"]
    split = codews_query("patch_split", home=home, diff=DIFF,
                         **WHO)
    assert split["ok"] and split["items"][0]["name"] == "f.txt"
    assert "old-secret-line" not in json.dumps(split)
    garbage = codews_query("patch_review", home=home,
                           diff="not a diff", **WHO)
    assert not garbage["ok"]
    assert garbage["error_kind"] == "bad_input"


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = codews_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    health = codews_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = codews_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = codews_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = codews_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"]
    assert sizing["sizing"]["requested_workers"] == 0
    assert sizing["sizing"]["capabilities"]


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = codews_query("outcome_record", home=home,
                        name="compute", success=False,
                        detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = codews_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = codews_query("proof", home=home, **WHO)
    assert proof["ok"] and "proof" in proof
    store = codews_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("compute", {}),
        ("compute", {"text": 123}),
        ("transform", {"text": "{}", "operation": "explode"}),
        ("transform", {"text": "{}", "operation": "convert"}),
        ("transform", {"operation": "beautify"}),
        ("explain_parse", {}),
        ("patch_review", {}),
        ("patch_split", {"diff": 123}),
        ("status", {"workers": -1}),
        ("status", {"workers": "false"}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
        ("sizing", {"profile_kind": 123}),
    ]
    for action, fields in cases:
        out = codews_query(action,
                           **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not codews_query(123, home=home)["ok"]
    assert not codews_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.codews.department import (
        batch_jobs,
        codews_sizing,
        record_codews_outcome,
        run_codews_department,
        run_job,
        speed_proof,
        synthetic_jobs,
        workspace_snapshot,
    )
    with pytest.raises(ValueError):
        record_codews_outcome("compute", "false")
    with pytest.raises(ValueError):
        record_codews_outcome("compute", True, latency_ms=True)
    with pytest.raises(ValueError):
        codews_sizing(123)
    with pytest.raises(ValueError):
        synthetic_jobs(True)
    assert synthetic_jobs(0) == []
    with pytest.raises(ValueError):
        run_job("compute")
    with pytest.raises(ValueError):
        batch_jobs("compute")
    with pytest.raises(ValueError):
        workspace_snapshot(123)
    with pytest.raises(ValueError):
        speed_proof(count=0)
    with pytest.raises(ValueError):
        run_codews_department(123)


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = codews_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = codews_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    comp = codews_query("compute", home=str(home), text="2+2",
                        **WHO)
    assert not comp["ok"] and comp["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = codews_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = codews_query("command", home=home,
                         text="codews compute 2 + 2", **WHO)
    assert plain["ok"] and plain["action"] == "compute"
    assert plain["computation"]["result"] == "4"
    dispatched = codews_query("dispatch", home=home,
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.codews.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Codews actions" in capsys.readouterr().out
    assert _main(["compute", "0.1 + 0.2", "--home", home,
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["computation"]["result"] == "0.3"
    assert _main(["specialists", "--home", home, "--limit", "2",
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert _main(["qa"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "codews"
    # Brain tool parity delegation, legacy shapes preserved.
    from nomorals.tools.codews_department import register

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
    tool = registry.fns["codews_department"]
    tool_out = tool("compute", text="2+2", home=home)
    assert tool_out["ok"]
    assert tool_out["computation"]["result"] == "4"
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import ROUTE_DOCS, DevonEndpoints, HttpError
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/codews", "devon_codews") in EP_ROUTES
    assert "GET /v1/devon/codews" in ROUTE_DOCS
    assert "POST /v1/devon/codews" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_codews(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_codews(req("GET", query={"action": "compute"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_codews(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_codews(req("POST", body={
            "action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_codews(req(
        "POST", body={"action": "compute", "text": "2+2", **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["computation"]["result"] == "4"
    assert "tenant-secret" not in raw.decode()
