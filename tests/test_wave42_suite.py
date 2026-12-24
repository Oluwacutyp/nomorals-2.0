"""Wave 42 suite: frozen-plan campaign resume (a refreshed tree --
new test files, edited weights -- must not abort or reshuffle a
campaign under its recorded results) + capability-context queue
class root-fix pins."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def _suite_shards():
    spec = importlib.util.spec_from_file_location(
        "suite_shards_w42", ROOT / "scripts" / "suite_shards.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _tree(tmp_path, files):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    for name, body in files.items():
        (root / "tests" / name).write_text(body)
    return root


def test_frozen_plan_resume_tolerates_tree_refresh(tmp_path,
                                                    capsys):
    ss = _suite_shards()
    root = _tree(tmp_path, {
        "test_a.py": "def test_a():\n    assert True\n",
        "test_b.py": "def test_b():\n    assert True\n"})
    out = tmp_path / "campaign"
    plan = ss.build_plan(root, 1, 15)
    # First campaign writes the frozen plan; deadline 0 = no
    # chunk launches, plan identity is what we prove.
    ss.run_campaign(plan, out, Path(sys.executable), 1, [],
                    chunk_timeout=60, deadline_seconds=0,
                    resume=False)
    frozen = json.loads((out / "plan.json").read_text())
    # Tree refresh: new file + edited weight in an old file.
    (root / "tests" / "test_c.py").write_text(
        "def test_c():\n    assert True\n")
    (root / "tests" / "test_a.py").write_text(
        "def test_a():\n    assert True\n"
        "def test_a2():\n    assert True\n")
    plan2 = ss.build_plan(root, 1, 15)
    assert plan2.files != frozen["files"]  # would have aborted
    result = ss.run_campaign(plan2, out, Path(sys.executable), 1,
                             [], chunk_timeout=60,
                             deadline_seconds=0, resume=True)
    printed = capsys.readouterr().out
    assert "frozen plan" in printed
    assert "test_c.py" in printed
    # Campaign identity unchanged: same files/chunks as frozen.
    assert result["files_planned"] == len(frozen["files"])
    assert result["chunks_planned"] == len(frozen["chunks"])


def test_frozen_plan_resume_shape_change_refuses(tmp_path):
    ss = _suite_shards()
    root = _tree(tmp_path, {
        "test_a.py": "def test_a():\n    assert True\n"})
    out = tmp_path / "campaign"
    ss.run_campaign(ss.build_plan(root, 1, 15), out,
                    Path(sys.executable), 1, [], chunk_timeout=60,
                    deadline_seconds=0, resume=False)
    with pytest.raises(SystemExit, match="shard shape"):
        ss.run_campaign(ss.build_plan(root, 2, 15), out,
                        Path(sys.executable), 1, [],
                        chunk_timeout=60, deadline_seconds=0,
                        resume=True)


def test_frozen_plan_resume_missing_file_refuses(tmp_path):
    ss = _suite_shards()
    root = _tree(tmp_path, {
        "test_a.py": "def test_a():\n    assert True\n",
        "test_b.py": "def test_b():\n    assert True\n"})
    out = tmp_path / "campaign"
    ss.run_campaign(ss.build_plan(root, 1, 15), out,
                    Path(sys.executable), 1, [], chunk_timeout=60,
                    deadline_seconds=0, resume=False)
    (root / "tests" / "test_b.py").unlink()
    with pytest.raises(SystemExit, match="absent"):
        ss.run_campaign(ss.build_plan(root, 1, 15), out,
                        Path(sys.executable), 1, [],
                        chunk_timeout=60, deadline_seconds=0,
                        resume=True)


def test_capability_context_queue_class_fixed():
    # The deny-closed registry refusing security/designcraft tool
    # calls was a missing owner grant in test contexts, not a
    # product allow: contexts now carry CapabilitySet.all()
    # explicitly (materialcraft sibling shape).
    for name in ("test_gapfix_security_batch_wire.py",
                 "test_gapfix_designcraft.py",
                 "test_gapfix_materialcraft.py"):
        text = (ROOT / "tests" / name).read_text()
        assert "capabilities=CapabilitySet.all()" in text, name
