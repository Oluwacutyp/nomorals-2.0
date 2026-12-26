"""Wave 263: execbox parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.execbox.query import (
    execbox_is_write, execbox_query, format_execbox_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = execbox_query("status", root=root)
    assert out["ok"] and out["stats"]["languages_registered"] >= 30
    assert out["stats"]["specialists"] == 11
    actions = execbox_query("actions", root=root, limit=2)
    assert actions["total"] == 21 and len(actions["items"]) == 2
    assert "Execbox actions" in format_execbox_query(actions)
    specialists = execbox_query("specialists", root=root, limit=3)
    assert specialists["total"] == 11 and specialists["has_more"]
    caps = execbox_query("capabilities", root=root)
    assert caps["total"] == 8 and caps["specialists"] == 11
    assert not os.path.exists(tmp_path / "home")
    assert execbox_is_write("run")
    assert execbox_is_write("run-many")
    assert not execbox_is_write("languages")
    assert not execbox_is_write(123)


def test_languages_language_detect_scoped_paged(tmp_path):
    root = str(tmp_path)
    unscoped = execbox_query("languages", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    listed = execbox_query("languages", root=root, limit=2, **WHO)
    assert listed["ok"] and listed["total"] >= 30
    assert len(listed["items"]) == 2 and listed["has_more"]
    assert "binary" not in json.dumps(listed)
    avail = execbox_query("languages", root=root,
                          status="available", contains="pyth",
                          **WHO)
    assert avail["total"] == 1
    assert avail["items"][0]["name"] == "python"
    one = execbox_query("language", root=root, lang="py", **WHO)
    assert one["ok"] and one["language"]["name"] == "python"
    missing = execbox_query("language", root=root,
                            lang="cobol99", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    detected = execbox_query("detect", root=root,
                             filename="x.rs", **WHO)
    assert detected["ok"] and detected["language"] == "rust"
    version = execbox_query("version", root=root, lang="python",
                            **WHO)
    assert version["ok"] and "version" in version["language"]
    dumped = json.dumps(listed)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_run_batch_until_green_and_failure_truth(tmp_path):
    root = str(tmp_path)
    out = execbox_query("run", root=root, lang="python",
                        code="print(sum(range(10)))", **WHO)
    assert out["ok"] and out["result"]["stdout"].strip() == "45"
    assert out["result"]["exit_code"] == 0
    assert "workdir" not in json.dumps(out)
    assert "binary" not in json.dumps(out)
    failed = execbox_query("run", root=root, lang="python",
                           code="raise SystemExit(3)", **WHO)
    assert failed["ok"] and failed["result"]["exit_code"] == 3
    batch = execbox_query(
        "run_many", root=root, workers=0,
        jobs=[{"code": "print(1)", "lang": "python"},
              {"code": "raise SystemExit(2)", "lang": "python"}],
        **WHO)
    assert batch["ok"] and batch["batch"]["jobs"] == 2
    assert batch["batch"]["ok"] == 1
    assert batch["items"][0]["stdout"].strip() == "1"
    green = execbox_query("until_green", root=root, lang="python",
                          code="print('ok')", max_rounds=1, **WHO)
    assert green["ok"] and green["result"]["green"]
    red = execbox_query("until_green", root=root, lang="python",
                        code="raise SystemExit(1)", max_rounds=1,
                        **WHO)
    assert red["ok"] and not red["result"]["green"]


def test_caps_workers_zero_named_never_dropped(tmp_path):
    root = str(tmp_path)
    caps = execbox_query("caps", root=root, timeout_s=0,
                         max_rounds=0, workers=0, **WHO)
    assert caps["ok"]
    assert caps["caps"]["timeout_requested_s"] == 0
    assert caps["caps"]["timeout_effective_s"] > 0
    assert caps["caps"]["rounds_effective"] >= 0
    workers = execbox_query("workers", root=root, workers=0,
                            jobs=[{"code": "print(1)"}] * 3,
                            **WHO)
    assert workers["ok"] and workers["unlimited"]
    assert workers["workers"] == 3


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("languages", {"refresh": "false", **WHO}),
        ("languages", {"available_only": "false", **WHO}),
        ("languages", {"status": "maybe", **WHO}),
        ("run", {"code": 123, **WHO}),
        ("run", {"code": "print(1)", "argv": "ab", **WHO}),
        ("run", {"code": "print(1)", "timeout_s": -1, **WHO}),
        ("run", {"code": "print(1)", "timeout_s": True, **WHO}),
        ("run_many", {"jobs": "print(1)", **WHO}),
        ("run_many", {"jobs": [{"code": 1}], **WHO}),
        ("run_many", {"jobs": [{"code": "x", "env": {}}], **WHO}),
        ("run", {"code": "print(1)", "file": "/etc/passwd", **WHO}),
        ("run", {"code": "print(1)", "env": {"A": "b"}, **WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = execbox_query(action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    # Sibling strictness in the runner itself.
    from nomorals.core.errors import ToolError
    from nomorals.execbox import CodeRunner
    with pytest.raises(ToolError):
        CodeRunner(None).run_many("print(1)")
    with pytest.raises(ToolError):
        CodeRunner(None).run("print(1)", lang="python", args="ab")


def test_unknown_language_and_unavailable_named(tmp_path):
    root = str(tmp_path)
    out = execbox_query("run", root=root, lang="cobol99",
                        code="print(1)", **WHO)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "cobol99" not in out["error"]


def test_metrics_health_qa_learning(tmp_path):
    root = str(tmp_path)
    execbox_query("run", root=root, lang="python",
                  code="print(1)", **WHO)
    metrics = execbox_query("metrics", root=root, **WHO)
    assert metrics["ok"] and metrics["metrics"]["calls"] >= 1
    health = execbox_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in json.dumps(health)
    qa = execbox_query("qa", root=root, **WHO)
    assert qa["ok"] and qa["qa"]["ok"]
    learning = execbox_query("learning", root=root, **WHO)
    assert learning["ok"] and "local" in learning["learning"]


def test_command_main_brain_tool_and_nm_home_seam(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = execbox_query("command", root=root,
                          text="execbox languages", **WHO)
    assert plain["ok"] and plain["action"] == "languages"
    assert plain["total"] >= 30
    from nomorals.execbox.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Execbox:" in capsys.readouterr().out
    assert main(["languages", "--root", root, "--limit", "2"]) == 0
    assert "Execbox languages" in capsys.readouterr().out
    assert main(["run", "--root", root, "--lang", "python",
                 "--code", "print(7)"]) == 0
    assert "exit 0" in capsys.readouterr().out
    # Legacy proof verbs keep their shapes with no query flags.
    assert main(["languages"]) == 0
    assert "languages" in capsys.readouterr().out
    # Brain tool: legacy shapes + query reads, writes refused.
    from nomorals.tools import execbox as tool_mod
    registered = {}

    class _Registry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    tool = tool_mod.register(_Registry())
    assert tool("health")["ok"]
    listed = tool("languages", limit=2, **WHO)
    assert listed["ok"] and listed["total"] >= 30
    refused = tool("run", code="print(1)", **WHO)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_get_post_honesty_and_proof(tmp_path,
                                              monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/execbox", "devon_execbox") in ROUTES
    assert "GET /v1/devon/execbox" in ROUTE_DOCS
    assert "POST /v1/devon/execbox" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_execbox(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 11
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_execbox(
            req("GET", query={"action": "run"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_execbox(
            req("GET", query={"action": "status",
                              "code": "print(1)"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_execbox(
            req("POST", body={"action": "languages"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_execbox(req(
        "POST", body={"action": "run", "lang": "python",
                      "code": "print(42)", **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["result"]["stdout"].strip() == "42"
    assert "tenant-secret" not in raw.decode()
    assert "print(42)" not in raw.decode()
    with pytest.raises(HttpError) as exc:
        service.h_devon_execbox(req(
            "POST", body={"action": "language",
                          "lang": "cobol99", **WHO}))
    assert exc.value.status == 404
    proof = execbox_query("proof", root=str(tmp_path),
                          proof_jobs=4, sleep_s=0.01, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
