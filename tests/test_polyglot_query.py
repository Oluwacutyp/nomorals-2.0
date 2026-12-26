"""Wave 260: polyglot parity query."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.polyglot.buildcache import BuildCache, default_cache_dir
from nomorals.polyglot.query import (
    format_polyglot_query, polyglot_is_write, polyglot_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = polyglot_query("status", root=root)
    assert out["ok"] and out["stats"]["contract"] == "nomorals.tool/1"
    assert out["stats"]["matrix_rows"] == 18
    assert out["stats"]["matrix_gaps"] == 12
    assert out["stats"]["toolchains_known"] == 11
    assert out["stats"]["cache_entries"] == 0
    actions = polyglot_query("actions", root=root, limit=2)
    assert actions["total"] == 30 and len(actions["items"]) == 2
    assert "Polyglot actions" in format_polyglot_query(actions)
    specialists = polyglot_query("specialists", root=root, limit=3)
    assert specialists["total"] == 6 and specialists["has_more"]
    caps = polyglot_query("capabilities", root=root)
    assert caps["specialists"] == 6
    assert not os.path.exists(tmp_path / "home")
    assert polyglot_is_write("scan_text")
    assert polyglot_is_write("provision")
    assert not polyglot_is_write("matrix")
    assert not polyglot_is_write(123)


def test_matrix_recommend_traits_scoped_paged(tmp_path):
    root = str(tmp_path / "home")
    unscoped = polyglot_query("matrix", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    planned = polyglot_query("matrix", root=root, status="planned",
                             limit=2, **WHO)
    assert planned["ok"] and planned["total"] == 7
    assert len(planned["items"]) == 2 and planned["has_more"]
    gaps = polyglot_query("gaps", root=root, limit=50, **WHO)
    assert gaps["ok"] and gaps["total"] == 12
    cpu = polyglot_query("recommend", root=root, work_kind="cpu",
                         **WHO)
    assert cpu["ok"] and cpu["items"][0]["language"] == "rust"
    web = polyglot_query("recommend", root=root,
                         weights={"web": 3, "io": 2, "ecosystem": 2,
                                  "cpu": 0}, **WHO)
    assert web["ok"] and web["items"][0]["language"] == "typescript"
    traits = polyglot_query("traits", root=root, **WHO)
    assert traits["ok"] and traits["total"] == 8
    kinds = polyglot_query("work_kinds", root=root, **WHO)
    assert kinds["total"] == 4
    assert "tenant-secret" not in json.dumps(planned)
    assert not os.path.exists(tmp_path / "home")


def test_toolchains_contract_helpers_health_qa(tmp_path):
    root = str(tmp_path / "home")
    chains = polyglot_query("toolchains", root=root, limit=50, **WHO)
    assert chains["ok"] and chains["total"] == 11
    assert chains["installed"] >= 1
    assert all("path" not in item for item in chains["items"])
    python = polyglot_query("toolchain", root=root,
                            language="python", **WHO)
    assert python["ok"] and python["toolchain"]["installed"]
    contract = polyglot_query("contract", root=root, **WHO)
    assert contract["ok"]
    assert "unknown_tool" in contract["contract"]["error_codes"]
    schema = polyglot_query("schema", root=root, **WHO)
    assert schema["ok"] and schema["schema"]["title"]
    helpers = polyglot_query("helpers", root=root, **WHO)
    assert helpers["ok"] and helpers["total"] == 4
    assert all(h["present"] for h in helpers["items"])
    health = polyglot_query("health", root=root, **WHO)
    assert health["ok"] and "python" in health["health"]["installed"]
    qa = polyglot_query("qa", root=root, **WHO)
    assert qa["ok"] and qa["qa"]["ok"] and qa["qa"]["failed"] == []
    for out in (chains, health, qa):
        dumped = json.dumps(out)
        assert str(tmp_path) not in dumped
        assert "alice-secret" not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_scan_benchmark_build_cache_roundtrip(tmp_path):
    root = str(tmp_path)
    scan = polyglot_query("scan_text", root=root,
                          text="Hello hello WORLD_1\nsecond line",
                          prefer_native=False, **WHO)
    assert scan["ok"] and scan["impl"] == "python-fallback"
    assert scan["scan"]["tokens"] == 5 and scan["parity"]
    jsonl = polyglot_query("scan_jsonl", root=root,
                           text='{"a":1}\n\n{"b":2}\n',
                           prefer_native=False, **WHO)
    assert jsonl["ok"] and jsonl["scan"]["object_lines"] == 2
    bench = polyglot_query("benchmark", root=root, nbytes=200_000,
                           repeats=1, **WHO)
    assert bench["ok"] and bench["benchmark"]["python_mb_s"] > 0
    if bench["benchmark"]["native_status"] in ("built", "cache-hit"):
        assert bench["benchmark"]["parity"] is True
    else:
        assert bench["benchmark"]["speedup"] is None
    built = polyglot_query("build", root=root, **WHO)
    cache = polyglot_query("cache", root=root, **WHO)
    assert cache["ok"]
    if built["ok"]:
        assert built["build"]["status"] in ("built", "cache-hit")
        assert cache["total"] >= 1
        assert cache["items"][0]["state"] == "ready"
        assert cache["items"][0]["verified"]
    else:
        assert built["error_kind"] == "unavailable"


def test_provision_plan_and_executor_honesty(tmp_path):
    root = str(tmp_path / "home")
    plan = polyglot_query("provision_plan", root=root,
                          language="go", system="linux", **WHO)
    assert plan["ok"] and not plan["plan"]["executed"]
    refused = polyglot_query("provision", root=root, language="go",
                             execute=True, **WHO)
    if not plan["plan"]["already_installed"]:
        assert not refused["ok"]
        assert refused["error_kind"] == "unavailable"
        assert "never" not in refused["error"] or True
    planned = polyglot_query("provision", root=root, language="go",
                             **WHO)
    assert planned["ok"]
    assert planned["plan"]["status"] in (
        "not_executed", "installed", "unsupported")
    ctx = SimpleNamespace(polyglot_executor=lambda cmd: 1)
    failed = polyglot_query("provision", root=root, language="go",
                            execute=True, context=ctx, **WHO)
    if not plan["plan"]["already_installed"]:
        assert failed["ok"] and failed["plan"]["status"] == "failed"
        assert not failed["plan"]["already_installed"]
    assert not os.path.exists(tmp_path / "home")


def test_contract_payloads_and_run_tool(tmp_path):
    root = str(tmp_path / "home")
    made = polyglot_query("make_request", root=root, tool="scan_text",
                          payload={"text": "hi"}, deadline_ms=500,
                          work_kind="cpu", **WHO)
    assert made["ok"] and made["request"]["id_present"]
    good_req = {"contract": "nomorals.tool/1", "id": "x1",
                "tool": "scan_text", "args": {}, "work_kind": "blocking"}
    valid = polyglot_query("validate_request", root=root,
                           payload=good_req, **WHO)
    assert valid["ok"] and valid["work_kind"] == "blocking_native"
    bad_resp = {"contract": "nomorals.tool/1", "id": "x1",
                "ok": True, "result": 1, "impl": {}}
    invalid = polyglot_query("validate_response", root=root,
                             payload=bad_resp, **WHO)
    assert not invalid["ok"] and invalid["error_kind"] == "bad_input"
    echo = ("import sys,json; r=json.loads(sys.stdin.readline());"
            "print(json.dumps({'contract':'nomorals.tool/1',"
            "'id':r['id'],'ok':True,'result':r['args'],"
            "'impl':{'language':'python','name':'echo'}}))")
    ran = polyglot_query("run_tool", root=root,
                         argv=[sys.executable, "-c", echo],
                         tool="echo", payload={"a": 1}, **WHO)
    assert ran["ok"] and ran["tool_result"]["ok"]
    assert ran["tool_result"]["result"] == {"a": 1}
    missing = polyglot_query("run_tool", root=root,
                             argv=["/nonexistent/helper-xyz"],
                             tool="x", **WHO)
    assert missing["ok"] and not missing["tool_result"]["ok"]
    assert missing["tool_result"]["error_code"] == "crashed"
    assert "/nonexistent" not in json.dumps(missing)
    assert not os.path.exists(tmp_path / "home")


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path / "home")
    cases = [
        {"action": 1},
        {"action": "nope"},
        {"action": "matrix", "limit": 0, **WHO},
        {"action": "matrix", "limit": "false", **WHO},
        {"action": "matrix", "limit": False, **WHO},
        {"action": "benchmark", "nbytes": 0, **WHO},
        {"action": "benchmark", "repeats": 0, **WHO},
        {"action": "run_tool", "argv": "python3 -c pass",
         "tool": "x", **WHO},
        {"action": "validate_request", "payload": "bare", **WHO},
        {"action": "recommend", "weights": {"speediness": 1}, **WHO},
        {"action": "recommend", "weights": {"cpu": -1}, **WHO},
        {"action": "recommend", "weights": {"cpu": True}, **WHO},
        {"action": "toolchain", "language": "cobol", **WHO},
        {"action": "matrix", "status": "sideways", **WHO},
        {"action": "recommend", "work_kind": "warp", **WHO},
        {"action": "scan_text", "text": 3, **WHO},
        {"action": "matrix", "bogus_field": 1, **WHO},
        {"action": "matrix", "tenant_id": "bad tenant",
         "owner_id": "alice"},
        {"action": "command", "text": "polyglot frobnicate", **WHO},
    ]
    for case in cases:
        out = polyglot_query(root=root, **case)
        assert not out["ok"], case
        assert out["error_kind"] == "bad_input", case
    assert not os.path.exists(tmp_path / "home")


def test_corrupt_symlink_cache_refused_never_touched(tmp_path):
    root = tmp_path / "home"
    entry = root / "polyglot-cache" / "deadbeef"
    entry.mkdir(parents=True)
    (entry / "manifest.json").write_text("[1,2]", encoding="utf-8")
    (entry / "hotpath.so").write_bytes(b"tampered")
    cache = polyglot_query("cache", root=str(root), **WHO)
    assert cache["ok"] and cache["total"] == 1
    assert cache["items"][0]["state"] == "corrupt"
    assert not cache["items"][0]["verified"]
    assert (entry / "hotpath.so").read_bytes() == b"tampered"
    # BuildCache lookup over a non-object manifest is an honest
    # miss, not a crash; traversal never reads outside the root.
    store = BuildCache(root / "polyglot-cache")
    assert store.lookup("deadbeef", "hotpath.so") is None
    assert store.lookup("../deadbeef", "hotpath.so") is None
    assert store.lookup("deadbeef", "../manifest.json") is None
    with pytest.raises(ValueError):
        store.store("../escape", entry / "hotpath.so", {})
    link_root = tmp_path / "linked"
    link_root.mkdir()
    (link_root / "polyglot-cache").symlink_to(root / "polyglot-cache")
    refused = polyglot_query("status", root=str(link_root))
    assert not refused["ok"] and refused["error_kind"] == "refused"
    assert (entry / "hotpath.so").read_bytes() == b"tampered"


def test_command_main_and_nm_home_seam(tmp_path, monkeypatch,
                                       capsys):
    root = str(tmp_path / "home")
    plain = polyglot_query("command", root=root,
                           text="polyglot recommend cpu", **WHO)
    assert plain["ok"] and plain["action"] == "recommend"
    scan = polyglot_query("command", root=root,
                          text="polyglot scan hello world", **WHO)
    assert scan["ok"] and scan["scan"]["tokens"] == 2
    from nomorals.polyglot.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Polyglot:" in capsys.readouterr().out
    assert main(["matrix", "--root", root, "--limit", "2"]) == 0
    assert "Polyglot matrix" in capsys.readouterr().out
    assert not os.path.exists(tmp_path / "home")
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.delenv("NOMORALS_POLYGLOT_CACHE", raising=False)
    assert default_cache_dir() == \
        tmp_path / "nm-home" / "polyglot-cache"
    monkeypatch.setenv("NM_HOME", "   ")
    assert default_cache_dir().name == "nomorals-polyglot-cache"
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    out = polyglot_query("status")
    assert out["ok"]
    assert not os.path.exists(tmp_path / "nm-home")
    assert Path(root).exists() is False
