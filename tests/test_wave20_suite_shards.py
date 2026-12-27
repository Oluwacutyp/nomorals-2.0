"""Wave-20: deterministic sharded suite runner (scripts/suite_shards.py).

Pins the contract the full-suite campaign relies on: every file in
exactly one shard, weight-balanced deterministic assignment, scrubbed
per-shard env, truthful junit/log counts, chunked resume, and a verdict
that can never call a partial run green.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "suite_shards", ROOT / "scripts" / "suite_shards.py")
suite_shards = importlib.util.module_from_spec(_spec)
sys.modules["suite_shards"] = suite_shards
_spec.loader.exec_module(suite_shards)


def _fake_tree(tmp_path: Path, spec: dict[str, int]) -> Path:
    """spec: filename -> number of test defs (0 = no defs)."""
    tests = tmp_path / "tests"
    tests.mkdir(parents=True)
    for name, n in spec.items():
        body = "".join(f"def test_{name[:-3]}_{i}():\n    assert True\n"
                       for i in range(n))
        (tests / name).write_text(body or "# no tests here\n", encoding="utf-8")
    return tmp_path


def test_sharding_is_deterministic_complete_and_disjoint(tmp_path):
    spec = {f"test_{c}.py": n for c, n in
            zip("abcdefghij", [50, 1, 30, 2, 20, 3, 10, 4, 5, 6])}
    root = _fake_tree(tmp_path, spec)
    plan_a = suite_shards.build_plan(root, shards=4, chunk_files=0)
    plan_b = suite_shards.build_plan(root, shards=4, chunk_files=0)
    assert plan_a.to_json() == plan_b.to_json()
    assigned = [f for c in plan_a.chunks for f in c.files]
    assert sorted(assigned) == sorted(f"tests/{n}" for n in spec)
    assert len(assigned) == len(set(assigned))
    # LPT balance: heaviest shard within one largest-file of the mean.
    weights = plan_a.to_json()["shard_weights"]
    assert max(weights) - min(weights) <= 50
    assert sum(weights) == sum(spec.values())


def test_chunking_balances_and_covers_shard(tmp_path):
    spec = {f"test_{i:02d}.py": (i % 7) + 1 for i in range(40)}
    root = _fake_tree(tmp_path, spec)
    plan = suite_shards.build_plan(root, shards=2, chunk_files=6)
    for shard in range(2):
        chunks = [c for c in plan.chunks if c.shard == shard]
        files = [f for c in chunks for f in c.files]
        assert len(files) == len(set(files)) == 20
        assert all(c.files == sorted(c.files) for c in chunks)
        assert len(chunks) == 4  # ceil(20/6)


def test_weight_floor_for_files_without_defs(tmp_path):
    root = _fake_tree(tmp_path, {"test_empty.py": 0, "test_one.py": 1})
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    assert plan.weights == {"tests/test_empty.py": 1, "tests/test_one.py": 1}


def test_env_is_scrubbed_and_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "must-not-leak")
    monkeypatch.setenv("NM_RUN_INTEGRATION", "1")
    env = suite_shards.build_env(tmp_path / "out", shard=2,
                                 python=Path(sys.executable))
    assert "SOME_API_KEY" not in env
    assert "NM_RUN_INTEGRATION" not in env
    for key in ("HOME", "NM_HOME", "TMPDIR"):
        assert env[key].startswith(str(tmp_path / "out"))
        assert Path(env[key]).is_dir()
    assert env["PYTHONHASHSEED"] == "0"


def test_parse_junit_and_collected(tmp_path):
    junit = tmp_path / "j.xml"
    junit.write_text(
        '<testsuites><testsuite tests="99" failures="9" errors="9" '
        'skipped="1">'
        '<testcase classname="tests.test_a" name="test_ok" file="tests/test_a.py"/>'
        '<testcase classname="tests.test_a" name="test_bad" file="tests/test_a.py">'
        '<failure type="AssertionError" message="assert 1 == 2 at /tmp/x">x</failure>'
        '</testcase>'
        '<testcase classname="tests.test_b.SomeTests" name="test_err">'
        '<error type="RuntimeError" message="boom 42">x</error></testcase>'
        '<testcase classname="tests.test_b" name="test_skip" file="tests/test_b.py">'
        '<skipped/></testcase>'
        "</testsuite></testsuites>", encoding="utf-8")
    parsed = suite_shards.parse_junit(junit)
    assert parsed["executed"] == 4
    assert (parsed["passed"], parsed["failed"], parsed["errors"],
            parsed["skipped"]) == (1, 1, 1, 1)
    assert parsed["failing_nodes"][0]["file"] == "tests/test_a.py"
    assert parsed["failing_nodes"][1]["file"] == "tests/test_b.py"
    assert [n["node"] for n in parsed["failing_nodes"]] == [
        "tests.test_a::test_bad", "tests.test_b.SomeTests::test_err"]
    # Numbers/paths normalized so one root cause groups into one class.
    assert "N" in parsed["failing_nodes"][1]["class"]
    assert suite_shards.parse_junit(tmp_path / "missing.xml") is None
    log = tmp_path / "c.log"
    log.write_text("collected 123 items\n....\n", encoding="utf-8")
    assert suite_shards.parse_log_collected(log) == 123


def test_end_to_end_campaign_and_resume(tmp_path):
    root = _fake_tree(tmp_path / "repo", {
        "test_a.py": 3, "test_b.py": 2, "test_c.py": 1, "test_d.py": 1})
    # One real failure, to prove counts/verdict are not decorative.
    (root / "tests" / "test_b.py").write_text(
        "def test_b_0():\n    assert True\n"
        "def test_b_1():\n    assert False, 'planted failure'\n",
        encoding="utf-8")
    out = tmp_path / "campaign"
    plan = suite_shards.build_plan(root, shards=2, chunk_files=1)
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=2, extra_args=[],
        chunk_timeout=120, deadline_seconds=None, resume=False)
    assert campaign["complete"] is True
    assert campaign["green"] is False
    assert campaign["verdict"] == "COMPLETE-NOT-GREEN"
    t = campaign["totals"]
    assert (t["executed"], t["passed"], t["failed"], t["errors"]) == (7, 6, 1, 0)
    assert t["collected"] == 7
    assert campaign["failure_classes"][0]["count"] == 1
    failures = json.loads((out / "failures.json").read_text(encoding="utf-8"))
    assert failures[0]["node"].endswith("::test_b_1")
    # Resume reuses finished chunks verbatim (no re-execution): corrupt a
    # log and confirm the resumed counts are unchanged.
    for log in out.glob("*.log"):
        log.write_text("corrupted\n", encoding="utf-8")
    again = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=2, extra_args=[],
        chunk_timeout=120, deadline_seconds=None, resume=True)
    assert again["totals"] == campaign["totals"]
    assert again["verdict"] == "COMPLETE-NOT-GREEN"


def test_deadline_yields_incomplete_never_green(tmp_path):
    root = _fake_tree(tmp_path / "repo",
                      {"test_a.py": 1, "test_b.py": 1})
    out = tmp_path / "campaign"
    plan = suite_shards.build_plan(root, shards=1, chunk_files=1)
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=120, deadline_seconds=0, resume=False)
    assert campaign["complete"] is False
    assert campaign["green"] is False
    assert campaign["verdict"] == "INCOMPLETE"
    assert campaign["chunks_done"] == 0
    assert len(campaign["chunks_incomplete"]) == 2


def test_recompute_summaries_from_artifacts(tmp_path):
    root = _fake_tree(tmp_path / "repo", {"test_a.py": 2})
    out = tmp_path / "campaign"
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=120, deadline_seconds=None, resume=False)
    summary = out / "shard0-chunk000.summary.json"
    data = json.loads(summary.read_text(encoding="utf-8"))
    data["executed"] = 9999  # simulate a parser bug in the original run
    summary.write_text(json.dumps(data), encoding="utf-8")
    assert suite_shards.recompute_summaries(plan, out) == 1
    fixed = json.loads(summary.read_text(encoding="utf-8"))
    assert fixed["executed"] == 2
    assert fixed["wall_seconds"] == data["wall_seconds"]  # preserved


def test_build_cmd_shape_and_faulthandler(tmp_path):
    chunk = suite_shards.ChunkPlan(shard=0, chunk=0,
                                   files=["tests/test_a.py"], weight=1)
    cmd = suite_shards.build_cmd(Path(sys.executable), chunk,
                                 tmp_path / "j.xml", ["-k", "x"], 700)
    assert cmd[1:4] == ["-m", "pytest", "tests/test_a.py"]
    assert "-o" in cmd and "addopts=" in cmd
    assert "faulthandler_timeout=350" in cmd
    assert cmd[-2:] == ["-k", "x"]
    no_timeout = suite_shards.build_cmd(Path(sys.executable), chunk,
                                        tmp_path / "j.xml", [], None)
    assert not any("faulthandler" in a for a in no_timeout)


def test_shrinking_pytest_args_and_garbage_build_refused_no_echo(tmp_path):
    root = _fake_tree(tmp_path, {"test_a.py": 2})
    for bad in (["-k", "test_a"], ["-mfoo"], ["--deselect=x"],
                ["--ignore=tests/test_a.py"], ["--collect-only"],
                ["-o", "addopts=-k x"], ["-p", "evil"], ["-x"],
                ["--maxfail=1"], ["tests/test_a.py"]):
        try:
            suite_shards.validate_pytest_args(bad)
        except ValueError as exc:
            assert str(exc) == "bad_input:pytest_args"
        else:
            raise AssertionError(bad)
    assert suite_shards.validate_pytest_args(["--tb=long"]) == ["--tb=long"]
    try:
        suite_shards.build_plan(root, 1, 0, build_sha="secret-shaped!!")
    except ValueError as exc:
        assert str(exc) == "bad_input:build_sha"
        assert "secret" not in str(exc)
    else:
        raise AssertionError("garbage build accepted")
    plan = suite_shards.build_plan(root, 1, 0, build_sha="d3910116")
    assert plan.to_json()["build_sha"] == "d3910116"
    assert plan.to_json()["build_identity_status"] == "configured"
    assert suite_shards.build_plan(root, 1, 0).to_json()[
        "build_identity_status"] == "unconfigured"


def test_zero_executed_campaign_never_green(tmp_path):
    root = _fake_tree(tmp_path / "repo", {"test_a.py": 2})
    plan = suite_shards.build_plan(root, 1, 0, build_sha="d3910116")
    result = suite_shards.ChunkResult(
        slug="shard0-chunk000", shard=0, chunk=0, files=1, weight=2,
        status="failed", exit_code=1, wall_seconds=0.0, collected=None,
        executed=0, passed=0, failed=0, errors=0, skipped=0,
        log="x.log", junit="x.xml", file_list=["tests/test_a.py"])
    campaign = suite_shards.aggregate(
        plan, [result], tmp_path, suite_shards.utc_now(), 0.0, None)
    assert campaign["complete"] is False
    assert campaign["green"] is False
    assert campaign["verdict"] == "INCOMPLETE"
    assert campaign["zero_executed_chunks"] == ["shard0-chunk000"]
    assert campaign["build_sha"] == "d3910116"
