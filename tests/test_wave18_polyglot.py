"""Wave 18 builder R: polyglot fitness. Isolated: tmp build cache,
synthetic corpora, no network, no registry/runtime edits exercised."""
from __future__ import annotations

import random
import shutil
import sys
from pathlib import Path

import pytest

from nomorals.polyglot import (CONTRACT, MATRIX, BuildCache, benchmark,
                               build_or_none, content_key, detect, gaps,
                               make_request, provision, recommend,
                               run_subprocess_tool, scan_jsonl_python,
                               scan_text_python, validate_response)
from nomorals.polyglot.contract import ContractError
from nomorals.polyglot.toolchain import ToolchainStatus

HELPERS = Path(__file__).parent.parent / "nomorals" / "polyglot" / "helpers"


@pytest.fixture(scope="module")
def native_handle(tmp_path_factory):
    handle, status = build_or_none(BuildCache(tmp_path_factory.mktemp("cache")))
    if handle is None:
        pytest.skip(f"no C toolchain on this host: {status}")
    return handle


# ---- contract -------------------------------------------------------
def test_contract_roundtrip_and_validation():
    req = make_request("scan_text", {"text": "hi"}, deadline_ms=500)
    assert req["contract"] == CONTRACT and req["id"]
    resp = {"contract": CONTRACT, "id": req["id"], "ok": True, "result": 1,
            "impl": {"language": "go", "name": "x"}}
    assert validate_response(resp, expect_id=req["id"]) is resp
    with pytest.raises(ContractError):
        validate_response({**resp, "id": "other"}, expect_id=req["id"])
    with pytest.raises(ContractError):  # anonymous helper rejected
        validate_response({**resp, "impl": {}})
    with pytest.raises(ContractError):  # unknown error code rejected
        validate_response({**resp, "ok": False,
                           "error": {"code": "wat", "message": "m"}})


def test_subprocess_tool_python_helper_and_failures():
    echo = ("import sys,json; r=json.loads(sys.stdin.readline());"
            "print(json.dumps({'contract':'nomorals.tool/1','id':r['id'],"
            "'ok':True,'result':r['args'],'impl':{'language':'python',"
            "'name':'echo'}}))")
    ok = run_subprocess_tool([sys.executable, "-c", echo], "echo", {"a": 1})
    assert ok.ok and ok.result == {"a": 1} and ok.impl["language"] == "python"
    garbage = run_subprocess_tool([sys.executable, "-c", "print('nope')"], "x")
    assert not garbage.ok and garbage.error_code == "crashed"
    missing = run_subprocess_tool(["/nonexistent/helper-xyz"], "x")
    assert not missing.ok and missing.error_code == "crashed"
    slow = run_subprocess_tool(
        [sys.executable, "-c", "import time; time.sleep(5)"], "x", timeout_s=0.3)
    assert not slow.ok and slow.error_code == "timeout"


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_node_helper_parity_with_python_reference():
    text = "Hello hello WORLD_1\nsecond Line line\n"
    ref = scan_text_python(text.encode())
    r = run_subprocess_tool(["node", str(HELPERS / "scan.mjs")],
                            "scan_text", {"text": text})
    assert r.ok and r.impl["language"] == "javascript"
    assert r.result["tokens"] == ref.tokens
    assert r.result["unique_tokens"] == ref.unique_tokens
    assert int(r.result["checksum"]) == ref.checksum
    assert r.result["lines"] == ref.lines
    bad = run_subprocess_tool(["node", str(HELPERS / "scan.mjs")], "nope", {})
    assert not bad.ok and bad.error_code == "unknown_tool"


def test_go_rust_helpers_present_but_not_claimed_built():
    for name in ("scan.go", "scan.rs", "scan.mjs"):
        src = (HELPERS / name).read_text()
        assert "nomorals.tool/1" in src and "scan_text" in src
    assert "NOT built" in (HELPERS / "scan.go").read_text()
    assert "NOT built" in (HELPERS / "scan.rs").read_text()


# ---- toolchain / provision honesty ----------------------------------
def test_detect_requires_working_version_probe():
    st = detect("python")
    assert st.installed and st.version
    fake = detect("go", which=lambda b: "/bin/true",
                  runner=lambda *a, **k: type("P", (), {
                      "returncode": 1, "stdout": "", "stderr": "boom"})())
    assert not fake.installed  # binary present but broken != installed


def test_provision_without_executor_never_fakes_installed():
    plan = provision("rust") if not detect("rust").installed else None
    if plan is not None:
        assert plan.status == "not_executed" and not plan.executed
        assert not plan.already_installed and plan.command


def test_provision_with_failing_executor_reports_failed():
    if detect("go").installed:
        pytest.skip("go installed here")
    plan = provision("go", executor=lambda cmd: 1)
    assert plan.executed and plan.status == "failed"
    assert not plan.already_installed


# ---- build cache -----------------------------------------------------
def test_build_cache_hit_and_corruption_miss(tmp_path):
    cache = BuildCache(tmp_path)
    art = tmp_path / "x.so"
    art.write_bytes(b"binary-v1")
    key = content_key(b"src", ("-O3",), "cc 13")
    assert key != content_key(b"src", ("-O2",), "cc 13")
    assert key != content_key(b"src2", ("-O3",), "cc 13")
    entry = cache.store(key, art, {"compiler": "cc 13"})
    hit = cache.lookup(key, "x.so")
    assert hit and hit.artifact.read_bytes() == b"binary-v1"
    entry.artifact.write_bytes(b"tampered")
    assert cache.lookup(key, "x.so") is None  # honest miss, rebuild


# ---- hot path parity -------------------------------------------------
CORPORA = [b"", b"\n", b"a", b"Hello hello WORLD_1\nsecond line",
           b"!!! --- \t\r\n", b"x" * 5000, bytes(range(256)) * 40]


def test_scan_parity_fixed_corpora(native_handle):
    for data in CORPORA:
        assert native_handle.scan_text(data).core() == \
            scan_text_python(data).core(), data[:40]
        assert native_handle.scan_jsonl(data).core() == \
            scan_jsonl_python(data).core(), data[:40]


def test_scan_parity_random_corpus(native_handle):
    rng = random.Random(18)
    alphabet = b"abcXYZ019_ \n\t{}:\".,"
    data = bytes(rng.choice(alphabet) for _ in range(200_000))
    assert native_handle.scan_text(data).core() == scan_text_python(data).core()
    assert native_handle.scan_jsonl(data).core() == scan_jsonl_python(data).core()


def test_jsonl_semantics():
    r = scan_jsonl_python(b'{"a":1}\n\n {"b":2} \nnot json\n')
    assert (r.lines, r.nonempty, r.object_lines, r.max_line_len) == (4, 3, 2, 9)
    assert scan_jsonl_python(b"").lines == 0


def test_benchmark_reports_parity_and_honest_speedup():
    b = benchmark(nbytes=1_000_000, repeats=2)
    assert b["python_mb_s"] > 0
    if b["native_status"] in ("built", "cache-hit"):
        assert b["parity"] is True and b["speedup"] > 2
    else:  # never invent a speedup without a native run
        assert b["speedup"] is None and b["parity"] is None


# ---- matrix / fitness ------------------------------------------------
def test_recommend_picks_fit_language():
    assert recommend({"cpu": 3, "concurrency": 3, "io": 2})[0][0] in ("rust", "go")
    assert recommend({"web": 3, "io": 2, "ecosystem": 2})[0][0] == "typescript"
    assert recommend({"ml": 3, "ecosystem": 2})[0][0] == "python"
    with pytest.raises(ValueError):
        recommend({"speediness": 1})


def test_matrix_covers_surfaces_with_evidence():
    assert len(MATRIX) >= 15
    for row in MATRIX:
        assert row.current and row.best_fit and row.route and row.evidence
        assert row.status in ("done", "partial", "planned", "keep")
    modules = " ".join(r.module for r in MATRIX)
    for needle in ("gobridge", "web", "media", "scheduler", "llm"):
        assert needle in modules
    assert gaps()  # honest backlog is non-empty
    done = [r for r in MATRIX if r.status == "done"]
    assert any("polyglot scan" in r.module for r in done)
