"""Wave 287: native parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.native.query import (
    format_native_query, native_is_write, native_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = native_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 8
    actions = native_query("actions", home=home, limit=2)
    assert actions["total"] == 27 and len(actions["items"]) == 2
    assert "Native actions" in format_native_query(actions)
    specialists = native_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 8 and specialists["has_more"]
    caps = native_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 8
    assert "Native:" in format_native_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert native_is_write("outcome_record")
    assert native_is_write("verify")
    assert native_is_write("benchmark")
    assert not native_is_write("dot")
    assert not native_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = native_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = native_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = native_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert "store" not in json.dumps(metrics["metrics"])
    assert not os.path.exists(tmp_path / "home")


def test_dot_normalize_topk_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    dot = native_query("dot", home=home,
                       pairs=[[[1, 2], [3, 4]], [[0, 0], [5, 5]]],
                       workers=0, **WHO)
    assert dot["ok"] and dot["items"][0]["dot"] == 11.0
    assert dot["items"][1]["dot"] == 0.0
    norm = native_query("normalize", home=home,
                        vectors=[[3, 4], [0, 0]], **WHO)
    assert norm["items"][0]["vector"] == [0.6, 0.8]
    assert norm["items"][1]["vector"] == [0.0, 0.0]
    topk = native_query(
        "topk", home=home,
        matrix=[[1, 0], [0, 1], [0.6, 0.8]],
        queries=[[1, 0]], k=2, **WHO)
    assert topk["ok"]
    assert topk["items"][0]["hits"][0]["index"] == 0
    zero_k = native_query(
        "topk", home=home, matrix=[[1, 0]],
        queries=[[1, 0]], k=0, **WHO)
    assert zero_k["ok"] and zero_k["items"][0]["hits"] == []
    dumped = json.dumps(dot)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_bpe_and_mem_fallback_honest(tmp_path):
    home = str(tmp_path / "home")
    bpe = native_query("bpe_encode", home=home, words=["hello"],
                       merges=[["h", "e"]], **WHO)
    assert bpe["ok"] and bpe["total"] == 1
    assert bpe["items"][0]["fallback"] is (
        bpe["items"][0]["symbols"] is None)
    mem = native_query("mem_extract", home=home,
                       texts=["remember the launch is Friday"],
                       **WHO)
    assert mem["ok"] and mem["total"] == 1
    assert mem["items"][0]["fallback"] is (
        mem["items"][0]["memories"] is None)
    assert not os.path.exists(tmp_path / "home")


def test_kernels_sizing_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    kernels = native_query("kernels", home=home, limit=2, **WHO)
    assert kernels["ok"] and kernels["total"] == 4
    assert "loaded is not verified" in kernels["reply"]
    dumped = json.dumps(kernels)
    assert "lib_dir" not in dumped and "library" not in dumped
    sizing = native_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["capability_invariant"] is True
    dept = native_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 8
    health = native_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["status"] in (
        "ok", "degraded")
    doctor = native_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = native_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_verify_benchmark_outcome_and_learning(tmp_path):
    home = str(tmp_path / "home")
    verify = native_query("verify", home=home, workers=0, **WHO)
    assert verify["ok"]
    assert verify["verification"]["status"] in (
        "verified", "partially_verified", "unverified",
        "verified_failure")
    bench = native_query("benchmark", home=home, n=20, dim=4,
                         **WHO)
    assert bench["ok"] and bench["benchmark"]["vectors"] == 20
    made = native_query("outcome_record", home=home,
                        name="dot", success=False, detail="boom",
                        latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = native_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    store = native_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("dot", {"pairs": "123"}),
        ("dot", {"pairs": [[[1, True], [1, 2]]]}),
        ("dot", {"pairs": [[[1, 2], [1]]]}),
        ("normalize", {"vectors": "123"}),
        ("normalize", {"vectors": [["false", 1]]}),
        ("topk", {"matrix": [[1, 0]], "queries": [[1]],
                  "k": 1}),
        ("topk", {"matrix": [[1, 0]], "queries": [[1, 0]],
                  "k": True}),
        ("topk", {"matrix": "123", "queries": [[1, 0]]}),
        ("bpe_encode", {"words": "hello"}),
        ("bpe_encode", {"words": ["hi"], "merges": "he"}),
        ("mem_extract", {"texts": "remember this"}),
        ("benchmark", {"n": 0}), ("benchmark", {"dim": 0}),
        ("benchmark", {"n": "false"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = native_query(action,
                           **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not native_query(123, home=home)["ok"]
    assert not native_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals import native
    from nomorals.native.department import (
        bpe_encode_batch, mem_batch, record_outcome, topk_batch,
        verification_summary)
    with pytest.raises(ValueError):
        record_outcome("native", "dot", "false")
    with pytest.raises(ValueError):
        native.dot("123", [1, 2, 3])
    with pytest.raises(ValueError):
        native.dot([True, 2], [1, 2])
    with pytest.raises(ValueError):
        native.python_dot("12", [1, 2])
    with pytest.raises(ValueError):
        native.resolve_workers(True)
    with pytest.raises(ValueError):
        native.benchmark(n=0)
    with pytest.raises(ValueError):
        native.quarantine_kernel("bogus")
    with pytest.raises(ValueError):
        verification_summary({"vec": {"verified": "false"}})
    with pytest.raises(ValueError):
        topk_batch([[1, 0]], [[1, 0]], True)
    with pytest.raises(ValueError):
        bpe_encode_batch("hello", native.bpe_pack_stream([]))
    with pytest.raises(ValueError):
        mem_batch("remember this")
    assert native.normalize([0.0, 0.0]) == [0.0, 0.0]


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = native_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = native_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = native_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = native_query("command", home=home,
                         text="native kernels", **WHO)
    assert plain["ok"] and plain["action"] == "kernels"
    dispatched = native_query("dispatch", home=home,
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.native.__main__ import _main
    assert _main(["status", "--home", home]) == 0
    assert "Native:" in capsys.readouterr().out
    assert _main(["dot", "--home", home,
                  "--pairs", "[[[1,2],[3,4]]]"]) == 0
    assert "dot" in capsys.readouterr().out
    assert _main(["specialists", "--home", home, "--limit", "2",
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "native"
    # Brain tool parity delegation, legacy shapes preserved.
    from nomorals.native.department import register_tool

    class _Registry:
        def __init__(self):
            self.fns = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register_tool(registry)
    tool = registry.fns["native_department"]
    tool_out = tool("dot", pairs=[[[1, 2], [3, 4]]], home=home)
    assert tool_out["ok"] and tool_out["items"][0]["dot"] == 11.0
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    assert tool("health", verify="false")["ok"] is False
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/native", "devon_native") in EP_ROUTES
    assert "GET /v1/devon/native" in ROUTE_DOCS
    assert "POST /v1/devon/native" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_native(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_native(req("GET", query={"action": "dot"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_native(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_native(req("POST", body={
            "action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_native(req(
        "POST", body={"action": "dot",
                      "pairs": [[[1, 2], [3, 4]]], **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["items"][0]["dot"] == 11.0
    assert "tenant-secret" not in raw.decode()
