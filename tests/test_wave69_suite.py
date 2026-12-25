"""Wave 69 suite: post-plan campaign coverage + measured weights.

The frozen 2,279-file campaign gained 663 post-plan files; wave 68
could append them, but a frozen campaign finishing all its chunks
still verdicted GREEN with those files outside the plan, measured
weights came only from the >=60s slow ledger, extension chunks
balanced ignoring remaining frozen work, and --plan-only could
clobber a frozen plan.json.  These pin the root fixes.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def _ss():
    spec = importlib.util.spec_from_file_location(
        "suite_shards_w69", ROOT / "scripts" / "suite_shards.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _tree(base: Path, names: list[str]) -> Path:
    (base / "tests").mkdir(parents=True)
    for name in names:
        (base / "tests" / name).write_text(
            f"def test_{name[5:-3]}():\n    assert True\n")
    return base


def test_coverage_known_total_and_subset_never_green(tmp_path):
    ss = _ss()
    root = _tree(tmp_path / "repo",
                 ["test_a.py", "test_b.py", "test_c.py"])
    # Duplicates collapse; the excluded file is named, not silent.
    plan = ss.build_plan(root, 1, 15, files=[
        "tests/test_b.py", "tests/test_a.py", "tests/test_a.py"])
    assert plan.files == ["tests/test_a.py", "tests/test_b.py"]
    assert plan.coverage["known"] == 2
    assert plan.coverage["total"] == 3
    assert plan.coverage["excluded_files"] == ["tests/test_c.py"]
    assert plan.to_json()["coverage"]["complete"] is False
    result = ss.run_campaign(plan, tmp_path / "out",
                             Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=None,
                             resume=False)
    # Every planned chunk passed, yet coverage is partial.
    assert result["chunks_done"] == result["chunks_planned"]
    assert result["complete"] is False
    assert result["green"] is False
    assert result["verdict"] == "INCOMPLETE"
    assert result["coverage"]["known"] == 2
    assert result["coverage"]["total"] == 3


def test_frozen_campaign_with_post_plan_files_never_green(tmp_path):
    ss = _ss()
    root = _tree(tmp_path / "repo", ["test_a.py"])
    out = tmp_path / "out"
    ss.run_campaign(ss.build_plan(root, 1, 15), out,
                    Path(sys.executable), 1, [], chunk_timeout=60,
                    deadline_seconds=None, resume=False)
    (root / "tests" / "test_b.py").write_text(
        "def test_b():\n    assert True\n")
    frozen = ss.run_campaign(ss.build_plan(root, 1, 15), out,
                             Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=None,
                             resume=True)
    assert frozen["green"] is False
    assert frozen["complete"] is False
    assert frozen["coverage"] == {
        "known": 1, "total": 2, "excluded": 1,
        "excluded_files": ["tests/test_b.py"], "complete": False,
        "measured_weight_files": 0}
    extended = ss.run_campaign(ss.build_plan(root, 1, 15), out,
                               Path(sys.executable), 1, [],
                               chunk_timeout=60, deadline_seconds=None,
                               resume=True, extend_plan=True)
    assert extended["coverage"]["known"] == 2
    assert extended["coverage"]["total"] == 2
    assert extended["complete"] is True
    assert extended["green"] is True
    assert extended["extensions"][0]["coverage_before"] == {
        "known": 1, "total": 2}
    assert extended["extensions"][0]["coverage_after"] == {
        "known": 2, "total": 2}


def test_measured_weights_harvest_all_files_not_only_slow(tmp_path):
    ss = _ss()
    campaign = tmp_path / "campaign"
    campaign.mkdir()
    (campaign / "shard0-chunk000.summary.json").write_text(json.dumps({
        "file_durations": {
            "tests/test_fast.py": {"seconds": 0.4, "tests": 3},
            "tests/test_mid.py": {"seconds": 12.2, "tests": 2},
            "tests/test_bad.py": {"seconds": "nope", "tests": 1}},
        "subchunks": [{"file_durations": {
            "tests/test_mid.py": {"seconds": 20.0, "tests": 2}}}]}))
    (campaign / "slow_files.json").write_text(json.dumps([
        {"file": "tests/test_slow.py", "seconds": 90.5}]))
    weights = ss.load_duration_weights(campaign)
    assert weights == {"tests/test_fast.py": 1,
                       "tests/test_mid.py": 20,
                       "tests/test_slow.py": 91}
    # campaign.json shape harvests the same way.
    record = tmp_path / "campaign.json"
    record.write_text(json.dumps({"chunks": [{"file_durations": {
        "tests/test_mid.py": {"seconds": 7.1}}}],
        "slow_files": [{"file": "tests/test_slow.py",
                        "seconds": 61}]}))
    assert ss.load_duration_weights(record) == {
        "tests/test_mid.py": 8, "tests/test_slow.py": 61}
    root = _tree(tmp_path / "repo", ["test_mid.py", "test_fast.py"])
    plan = ss.build_plan(root, 2, 15, duration_weights=weights)
    assert plan.weights["tests/test_mid.py"] == 20
    assert plan.coverage["measured_weight_files"] == 2
    assert plan.to_json()["measured_weight_files"] == [
        "tests/test_fast.py", "tests/test_mid.py"]


def test_extension_balances_against_remaining_load(tmp_path):
    ss = _ss()
    existing = [ss.ChunkPlan(0, 0, ["tests/test_a.py"], 100),
                ss.ChunkPlan(1, 0, ["tests/test_b.py"], 1)]
    gained = [f"tests/test_g{i}.py" for i in range(4)]
    weights = {f: 10 for f in gained}
    # Shard 0 still owes 100: all gained work lands on shard 1
    # until its load catches up (it never does with 40 total).
    chunks = ss.extension_chunks(existing, 2, 15, gained, weights,
                                 initial_loads=[100, 0])
    assert {c.shard for c in chunks} == {1}
    assert sorted(f for c in chunks for f in c.files) == gained
    # Deterministic: same inputs, byte-identical chunk map.
    again = ss.extension_chunks(existing, 2, 15, gained, weights,
                                initial_loads=[100, 0])
    assert [(c.slug, c.files, c.weight) for c in chunks] == \
        [(c.slug, c.files, c.weight) for c in again]
    with pytest.raises(ValueError):
        ss.assign_lpt(gained, weights, 2, initial_loads=[1])


def test_only_chunks_slice_is_honest_and_validated(tmp_path):
    ss = _ss()
    root = _tree(tmp_path / "repo",
                 ["test_a.py", "test_b.py", "test_c.py"])
    out = tmp_path / "out"
    plan = ss.build_plan(root, 1, 1)
    slugs = [c.slug for c in plan.chunks]
    result = ss.run_campaign(plan, out, Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=None,
                             resume=False, only_chunks={slugs[1]})
    assert result["only_chunks"] == [slugs[1]]
    assert result["chunks_done"] == 1
    assert result["chunks_planned"] == 3
    assert sorted(result["chunks_incomplete"]) == sorted(
        [slugs[0], slugs[2]])
    assert result["verdict"] == "INCOMPLETE"
    assert result["green"] is False
    assert result["coverage"]["known"] == 3
    assert result["coverage"]["total"] == 3
    with pytest.raises(SystemExit, match="unknown chunk"):
        ss.run_campaign(ss.build_plan(root, 1, 1), tmp_path / "out2",
                        Path(sys.executable), 1, [], chunk_timeout=60,
                        deadline_seconds=None, resume=False,
                        only_chunks={"shard9-chunk999"})


def test_plan_only_preview_and_clobber_guard(tmp_path, capsys):
    ss = _ss()
    root = _tree(tmp_path / "repo", ["test_a.py"])
    out = tmp_path / "out"
    argv = ["--root", str(root), "--out", str(out), "--shards", "1",
            "--chunk-files", "15", "--plan-only"]
    assert ss.main(argv) == 0
    frozen = (out / "plan.json").read_text()
    (root / "tests" / "test_b.py").write_text(
        "def test_b():\n    assert True\n")
    # Plain --plan-only must not clobber the frozen plan.
    assert ss.main(argv) == 3
    assert (out / "plan.json").read_text() == frozen
    # --resume --extend-plan --plan-only previews, no mutation.
    assert ss.main(argv + ["--resume", "--extend-plan"]) == 0
    assert (out / "plan.json").read_text() == frozen
    preview = json.loads((out / "plan.preview.json").read_text())
    assert preview["coverage"]["known"] == 2
    assert preview["coverage"]["total"] == 2
    assert preview["file_count"] == 2
    assert len(preview["chunks"]) == 2
    assert "coverage" in capsys.readouterr().out
    # Preview is deterministic in its chunk map.
    assert ss.main(argv + ["--resume", "--extend-plan"]) == 0
    again = json.loads((out / "plan.preview.json").read_text())
    assert again["chunks"] == preview["chunks"]


def test_build_env_cpu_budget_lane_share(tmp_path):
    ss = _ss()
    env = ss.build_env(tmp_path, 0, Path(sys.executable), cpu_budget=2)
    assert env["NM_CPU_BUDGET"] == "2"
    env = ss.build_env(tmp_path, 0, Path(sys.executable), cpu_budget=0)
    assert env["NM_CPU_BUDGET"] == "1"
