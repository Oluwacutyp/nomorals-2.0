"""Wave-21 builder B: timeout-chunk bisection + slow-file ledger.

The wave-20 campaign lost shard1-chunk000 / shard2-chunk000 /
shard0-chunk002 to whole-chunk timeouts twice over: resume
retried the same 25 files at the same budget. These tests pin
the fix: a timed-out chunk bisects (weight-balanced, recursive)
until the slow file is a single-file leaf that times out BY
NAME, every other file still produces counts, resume bisects
immediately instead of retrying whole, and per-file junit
durations feed the slow-file ledger.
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
    tests = tmp_path / "tests"
    tests.mkdir(parents=True)
    for name, n in spec.items():
        body = "".join(f"def test_{name[:-3]}_{i}():\n    assert True\n"
                       for i in range(n))
        (tests / name).write_text(body or "# no tests here\n",
                                  encoding="utf-8")
    return tmp_path


def test_bisect_files_balanced_disjoint_covering():
    files = [f"tests/test_{c}.py" for c in "abcdefghij"]
    weights = {f: w for f, w in zip(files,
                                    [50, 1, 30, 2, 20, 3, 10, 4, 5, 6])}
    left, right = suite_shards.bisect_files(files, weights)
    assert sorted(left + right) == sorted(files)
    assert not set(left) & set(right)
    assert left == sorted(left) and right == sorted(right)
    wl = sum(weights[f] for f in left)
    wr = sum(weights[f] for f in right)
    assert abs(wl - wr) <= 50  # within one largest file
    # Deterministic.
    assert suite_shards.bisect_files(files, weights) == (left, right)
    # Leaf and pair shapes.
    assert suite_shards.bisect_files(["tests/test_a.py"], weights) == (
        ["tests/test_a.py"], [])
    a, b = suite_shards.bisect_files(files[:2], weights)
    assert sorted(a + b) == sorted(files[:2]) and a and b


def test_sub_timeout_proportional_with_floor_and_cap():
    assert suite_shards._sub_timeout(None, 0.5) is None
    assert suite_shards._sub_timeout(700, 0.5) == 525.0
    assert suite_shards._sub_timeout(700, 1.0) == 700.0
    assert suite_shards._sub_timeout(100, 0.01) == 100.0  # cap
    assert suite_shards._sub_timeout(200, 0.01) == 120.0  # floor


def test_parse_junit_file_durations(tmp_path):
    junit = tmp_path / "j.xml"
    junit.write_text(
        '<testsuites><testsuite>'
        '<testcase classname="tests.test_a" name="test_1" '
        'file="tests/test_a.py" time="1.5"/>'
        '<testcase classname="tests.test_a" name="test_2" '
        'file="tests/test_a.py" time="2.5"/>'
        '<testcase classname="tests.test_b" name="test_3" time="0.25"/>'
        "</testsuite></testsuites>", encoding="utf-8")
    parsed = suite_shards.parse_junit(junit)
    assert parsed["file_durations"]["tests/test_a.py"] == {
        "seconds": 4.0, "tests": 2}
    assert parsed["file_durations"]["tests/test_b.py"]["seconds"] == 0.25


def test_slow_file_ledger_threshold_and_timeout_leaves():
    done = suite_shards.ChunkResult(
        slug="shard0-chunk000", shard=0, chunk=0, files=2, weight=2,
        status="passed", exit_code=0, wall_seconds=200.0, collected=2,
        executed=2, passed=2, failed=0, errors=0, skipped=0,
        log="l", junit="j",
        file_durations={
            "tests/test_slow.py": {"seconds": 180.0, "tests": 3},
            "tests/test_fast.py": {"seconds": 1.0, "tests": 5}})
    hung = suite_shards.ChunkResult(
        slug="shard1-chunk000", shard=1, chunk=0, files=25, weight=500,
        status="timeout", exit_code=None, wall_seconds=700.0,
        collected=None, executed=20, passed=20, failed=0, errors=0,
        skipped=0, log="l", junit="j",
        slow_files=["tests/test_hung.py"])
    ledger = suite_shards.slow_file_ledger([done, hung], 60.0)
    assert [e["file"] for e in ledger] == [
        "tests/test_hung.py", "tests/test_slow.py"]
    assert ledger[0]["status"] == "timeout"
    assert ledger[1]["status"] == "slow" and ledger[1]["tests"] == 3


def test_resume_bisects_timeout_chunk_instead_of_retrying_whole(
        tmp_path, monkeypatch):
    """A recorded timeout chunk splits on resume; the hung file
    is named, the rest complete, campaign stays incomplete."""
    root = _fake_tree(tmp_path / "repo", {
        "test_a.py": 2, "test_b.py": 2,
        "test_c.py": 2, "test_hung.py": 2})
    out = tmp_path / "campaign"
    out.mkdir()
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    chunk = plan.chunks[0]
    # Record the wave-20 shape: whole chunk timed out.
    (out / "plan.json").write_text(
        json.dumps(plan.to_json(), indent=1) + "\n", encoding="utf-8")
    (out / f"{chunk.slug}.summary.json").write_text(json.dumps({
        "slug": chunk.slug, "shard": 0, "chunk": 0,
        "files": len(chunk.files), "weight": chunk.weight,
        "status": "timeout", "exit_code": None,
        "wall_seconds": 700.0, "collected": None, "executed": 0,
        "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
        "log": "l", "junit": "j", "failing_nodes": []}),
        encoding="utf-8")

    ran_whole = []
    real_run_chunk = suite_shards.run_chunk

    def spy(plan_, chunk_, out_, python, extra, timeout,
            cpu_budget=1):  # wave-69 timeout-leaf CPU budget
        if len(chunk_.files) == len(chunk.files):
            ran_whole.append(chunk_.slug)
        if chunk_.files == ["tests/test_hung.py"]:
            return suite_shards.ChunkResult(
                slug=chunk_.slug, shard=0, chunk=0, files=1,
                weight=chunk_.weight, status="timeout",
                exit_code=None, wall_seconds=timeout or 0,
                collected=None, executed=0, passed=0, failed=0,
                errors=0, skipped=0, log="l", junit="j",
                slow_files=["tests/test_hung.py"])
        if "tests/test_hung.py" in chunk_.files:
            return suite_shards.ChunkResult(
                slug=chunk_.slug, shard=0, chunk=0,
                files=len(chunk_.files), weight=chunk_.weight,
                status="timeout", exit_code=None,
                wall_seconds=timeout or 0, collected=None,
                executed=0, passed=0, failed=0, errors=0,
                skipped=0, log="l", junit="j")
        return real_run_chunk(plan_, chunk_, out_, python, extra,
                              timeout, cpu_budget)

    monkeypatch.setattr(suite_shards, "run_chunk", spy)
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=700, deadline_seconds=None, resume=True)
    assert ran_whole == []  # never retried whole
    assert campaign["complete"] is False
    assert campaign["verdict"] == "INCOMPLETE"
    # The other three files (6 tests) produced real counts.
    assert campaign["totals"]["executed"] == 6
    assert campaign["totals"]["passed"] == 6
    # The hung file is named in the ledger, on disk too.
    assert campaign["slow_files"][0]["file"] == "tests/test_hung.py"
    assert campaign["slow_files"][0]["status"] == "timeout"
    on_disk = json.loads((out / "slow_files.json").read_text(
        encoding="utf-8"))
    assert on_disk == campaign["slow_files"]
    parent = json.loads((out / f"{chunk.slug}.summary.json").read_text(
        encoding="utf-8"))
    assert parent["status"] == "timeout"
    assert parent["slow_files"] == ["tests/test_hung.py"]
    assert parent["subchunks"]  # bisection tree recorded


def test_fresh_timeout_bisects_in_same_invocation(tmp_path):
    """Real subprocesses: one sleeping file, tiny chunk timeout.
    The chunk bisects, the sleeper leaf times out by name, the
    other files pass with counts."""
    root = _fake_tree(tmp_path / "repo", {
        "test_a.py": 1, "test_b.py": 1, "test_c.py": 1})
    (root / "tests" / "test_sleep.py").write_text(
        "import time\n\ndef test_sleep():\n    time.sleep(30)\n",
        encoding="utf-8")
    out = tmp_path / "campaign"
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    # Budget must clear interpreter+pytest startup on a loaded box
    # (parallel campaign shards): at 2s the PASSING leaves timed
    # out before collection finished and only 1 of 3 passed —
    # a startup race, not a bisection failure. 10s still times
    # the 30s sleeper out at every level.
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=10, deadline_seconds=None, resume=False)
    assert campaign["complete"] is False
    assert campaign["totals"]["passed"] == 3
    assert campaign["slow_files"][0]["file"] == "tests/test_sleep.py"
    assert campaign["slow_files"][0]["status"] == "timeout"


def test_build_cmd_names_slowest_tests(tmp_path):
    chunk = suite_shards.ChunkPlan(shard=0, chunk=0,
                                   files=["tests/test_a.py"], weight=1)
    cmd = suite_shards.build_cmd(Path(sys.executable), chunk,
                                 tmp_path / "j.xml", [], 700)
    assert "--durations=25" in cmd


def test_fresh_crash_bisects_in_same_invocation(tmp_path):
    """Wave-22: a segfaulting chunk (exit by signal, no junit)
    bisects like a timeout — the crashing file is named as the
    leaf, the other files still produce counts."""
    root = _fake_tree(tmp_path / "repo", {
        "test_a.py": 1, "test_b.py": 1, "test_c.py": 1})
    (root / "tests" / "test_crash.py").write_text(
        "import os\n\ndef test_crash():\n    os.abort()\n",
        encoding="utf-8")
    out = tmp_path / "campaign"
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=60, deadline_seconds=None, resume=False)
    assert campaign["complete"] is False
    assert campaign["totals"]["passed"] == 3
    assert campaign["slow_files"][0]["file"] == "tests/test_crash.py"
    assert campaign["slow_files"][0]["status"] == "error"


def test_file_weight_marker_raises_never_lowers(tmp_path):
    """Wave 63: a meta-suite's nested cost is its weight. The
    marker raises the def-count weight, never lowers it."""
    meta = tmp_path / "test_meta.py"
    meta.write_text("# nm-suite-weight: 469\n"
                    "def test_a():\n    assert True\n"
                    "def test_b():\n    assert True\n",
                    encoding="utf-8")
    assert suite_shards.file_weight(meta) == 469
    small = tmp_path / "test_small.py"
    small.write_text("# nm-suite-weight: 1\n"
                     + "".join(f"def test_{i}():\n    assert True\n"
                               for i in range(5)),
                     encoding="utf-8")
    assert suite_shards.file_weight(small) == 5
    plain = tmp_path / "test_plain.py"
    plain.write_text("def test_a():\n    assert True\n",
                     encoding="utf-8")
    assert suite_shards.file_weight(plain) == 1


def test_resume_reuses_finished_subchunks(tmp_path, monkeypatch):
    """Wave 63: bisected leaves that already passed are resumed,
    not re-executed — only the timeout leaf runs again."""
    root = _fake_tree(tmp_path / "repo", {
        "test_a.py": 2, "test_b.py": 2,
        "test_c.py": 2, "test_hung.py": 2})
    out = tmp_path / "campaign"
    out.mkdir()
    plan = suite_shards.build_plan(root, shards=1, chunk_files=0)
    chunk = plan.chunks[0]
    (out / "plan.json").write_text(
        json.dumps(plan.to_json(), indent=1) + "\n", encoding="utf-8")

    def summary(slug, files, weight, status, executed):
        (out / f"{slug}.summary.json").write_text(json.dumps({
            "slug": slug, "shard": 0, "chunk": 0,
            "files": files, "weight": weight, "status": status,
            "exit_code": 0 if status == "passed" else None,
            "wall_seconds": 1.0, "collected": executed,
            "executed": executed, "passed": executed, "failed": 0,
            "errors": 0, "skipped": 0, "log": "l", "junit": "j",
            "failing_nodes": []}), encoding="utf-8")

    summary(chunk.slug, len(chunk.files), chunk.weight, "timeout", 6)
    # Record the bisection tree a prior campaign left: every leaf
    # passed except the hung one. Bisect shape is deterministic.
    left, right = suite_shards.bisect_files(chunk.files, plan.weights)

    def record(files, slug):
        weight = sum(plan.weights[f] for f in files)
        if files == ["tests/test_hung.py"]:
            summary(slug, 1, weight, "timeout", 0)
        elif len(files) == 1:
            summary(slug, 1, weight, "passed", weight)
        else:
            summary(slug, len(files), weight,
                    "timeout" if "tests/test_hung.py" in files
                    else "passed",
                    sum(plan.weights[f] for f in files
                        if f != "tests/test_hung.py"))
            a, b = suite_shards.bisect_files(files, plan.weights)
            record(a, f"{slug}.b0")
            if b:
                record(b, f"{slug}.b1")

    record(left, f"{chunk.slug}.b0")
    record(right, f"{chunk.slug}.b1")

    ran = []

    def spy(plan_, chunk_, out_, python, extra, timeout,
            cpu_budget=1):  # wave-69 timeout-leaf CPU budget
        ran.append(chunk_.files)
        return suite_shards.ChunkResult(
            slug=chunk_.slug, shard=0, chunk=0,
            files=len(chunk_.files), weight=chunk_.weight,
            status="timeout", exit_code=None,
            wall_seconds=timeout or 0, collected=None, executed=0,
            passed=0, failed=0, errors=0, skipped=0, log="l",
            junit="j", slow_files=list(chunk_.files))

    monkeypatch.setattr(suite_shards, "run_chunk", spy)
    campaign = suite_shards.run_campaign(
        plan, out, Path(sys.executable), parallel=1, extra_args=[],
        chunk_timeout=700, deadline_seconds=None, resume=True)
    # Only the hung leaf re-ran; passed leaves were resumed.
    assert ran == [["tests/test_hung.py"]]
    assert campaign["totals"]["executed"] == 6
    assert campaign["totals"]["passed"] == 6
    assert campaign["complete"] is False
