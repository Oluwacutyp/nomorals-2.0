"""Wave 39 suite: runner preflight + zero-executed retry.

Root cause of the wave-39 resume incident: launching the
campaign with the system python3 (no pytest) marked 145
chunks "failed" with zero executed in 4 seconds, and resume
treated those infrastructure failures as finished verdicts.
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def _suite_shards():
    spec = importlib.util.spec_from_file_location(
        "suite_shards_w39", ROOT / "scripts" / "suite_shards.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _chunk(ss):
    plan = ss.build_plan(ROOT, 1, 15,
                         ["tests/test_plan_spec.py"])
    return plan.chunks[0]


def test_zero_executed_chunk_retries_on_resume(tmp_path):
    ss = _suite_shards()
    chunk = _chunk(ss)
    summary = tmp_path / f"{chunk.slug}.summary.json"
    base = {"slug": chunk.slug, "shard": chunk.shard,
            "chunk": chunk.chunk, "files": len(chunk.files),
            "weight": chunk.weight, "status": "failed",
            "exit_code": 1, "wall_seconds": 0.06,
            "executed": 0, "passed": 0, "failed": 0,
            "errors": 0, "skipped": 0, "collected": None,
            "log": "", "junit": ""}
    summary.write_text(json.dumps(base), encoding="utf-8")
    # infrastructure failure: not a verdict, resume retries
    assert ss.load_resumed(tmp_path, chunk) is None
    base.update(executed=10, passed=9, failed=1)
    summary.write_text(json.dumps(base), encoding="utf-8")
    resumed = ss.load_resumed(tmp_path, chunk)
    assert resumed is not None and resumed.executed == 10


def test_python_without_pytest_is_misuse_not_chunks(tmp_path,
                                                    capsys):
    ss = _suite_shards()
    # /bin/false exists but cannot import pytest
    rc = ss.main(["--root", str(ROOT), "--python", "/bin/false",
                  "--out", str(tmp_path / "campaign"),
                  "--files-from", _files_from(tmp_path)])
    assert rc == 3
    err = capsys.readouterr().err
    assert "cannot import pytest" in err
    # no chunk summaries were minted for a runner mistake
    assert not list((tmp_path / "campaign").glob("*.summary.json")) \
        if (tmp_path / "campaign").exists() else True


def _files_from(tmp_path):
    path = tmp_path / "files.txt"
    path.write_text("tests/test_plan_spec.py\n", encoding="utf-8")
    return str(path)
