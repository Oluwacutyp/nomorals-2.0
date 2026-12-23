"""Wave-5 execbox department: corporation surface, lanes, learning.

The execbox department (package conversion of the flat module) must
keep every flat-module import working, run real code, fan batches
out on parallel lanes with per-key ordering and error isolation,
record success AND failure into department learning under true
labels, and prove itself standalone.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

import nomorals.execbox as execbox
from nomorals.execbox import (
    SPECIALISTS,
    CodeRunner,
    Language,
    execbox_health,
    learning_stats,
    metrics,
    parallel_map,
    qa_self_check,
    resolve_workers,
)


def _box() -> CodeRunner:
    return CodeRunner(SimpleNamespace(router=None))


def test_flat_module_imports_preserved():
    # Every name the flat module exported still resolves on the package.
    for name in ("CodeRunner", "Language", "register", "MAX_OUTPUT",
                 "MAX_TIMEOUT", "brain_for"):
        assert hasattr(execbox, name), name
    assert execbox.MAX_OUTPUT == 50_000


def test_specialists_registry_covers_corporation():
    for dept in ("language_registry", "runner_pipeline", "repair_loop",
                 "project_green", "batch_lanes", "metrics_learning",
                 "tool_surface", "corporation"):
        assert dept in SPECIALISTS
        assert SPECIALISTS[dept]["module"].startswith("nomorals.execbox")
        assert SPECIALISTS[dept]["responsibility"]


def test_languages_registry_and_cache():
    box = _box()
    langs = box.languages()
    assert len(langs) >= 16
    assert langs["python"].available
    assert isinstance(langs["python"], Language)
    # Cached second call returns an equal registry.
    assert box.languages()["python"].binary == langs["python"].binary
    assert box.languages(refresh=True)["python"].available


def test_detect_language_surface():
    box = _box()
    assert box.detect_language("", "x.rs") == "rust"
    assert box.detect_language("#!/usr/bin/env bash\necho hi") == "bash"
    assert box.detect_language("def f():\n    print(1)") == "python"


def test_run_success_and_failure_record_learning():
    box = _box()
    before = metrics()["actions"].get("run", {"calls": 0, "success": 0,
                                              "failure": 0})
    ok = box.run("print(40 + 2)", lang="python")
    assert ok["ok"] and ok["stdout"].strip() == "42"
    bad = box.run("raise SystemExit(3)", lang="python")
    assert not bad["ok"] and bad["exit_code"] == 3
    after = metrics()["actions"]["run"]
    assert after["calls"] >= before["calls"] + 2
    assert after["success"] >= before["success"] + 1
    assert after["failure"] >= before["failure"] + 1
    shared = learning_stats()["shared"]
    assert shared["known"] and shared["graded"] >= 2


def test_run_errored_records_failure():
    box = _box()
    before = metrics()["actions"].get("run", {"failure": 0})["failure"]
    with pytest.raises(Exception):
        box.run("print(1)", lang="no_such_language_xyz")
    after = metrics()["actions"]["run"]["failure"]
    assert after >= before + 1


def test_run_many_parallel_ordered_and_error_isolated():
    box = _box()
    jobs = [
        {"code": "print('a')", "lang": "python"},
        {"code": "raise SystemExit(2)", "lang": "python"},
        {"code": "print('c')", "lang": "python"},
        {"code": "print(1)", "lang": "no_such_language_xyz"},
    ]
    out = box.run_many(jobs, workers=4)
    assert out["jobs"] == 4 and out["ok"] == 2 and out["failed"] == 2
    results = out["results"]
    assert results[0]["stdout"].strip() == "a"
    assert results[1]["exit_code"] == 2
    assert results[2]["stdout"].strip() == "c"
    assert results[3]["ok"] is False and "error" in results[3]


def test_run_many_lanes_beat_serial_sleep_jobs():
    box = _box()
    code = "import time; time.sleep(0.3); print('done')"
    jobs = [{"code": code, "lang": "python"} for _ in range(6)]
    t0 = time.perf_counter()
    serial = [box.run(code, lang="python") for _ in range(6)]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = box.run_many(jobs, workers=6)
    parallel_s = time.perf_counter() - t0
    assert parallel["ok"] == 6
    assert [r["stdout"] for r in parallel["results"]] == \
        [r["stdout"] for r in serial]
    assert parallel_s < serial_s


def test_until_green_honest_red_without_model():
    box = _box()
    before = metrics()["actions"].get(
        "run_until_green", {"failure": 0})["failure"]
    out = box.run_until_green("raise SystemExit(1)", lang="python",
                              max_rounds=2)
    assert out["green"] is False and out["history"]
    after = metrics()["actions"]["run_until_green"]["failure"]
    assert after >= before + 1


def test_parallel_map_order_and_owner_unlimited():
    assert parallel_map(lambda n: n * n, range(50), workers=8) == \
        [n * n for n in range(50)]
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    assert captured[0] == 1 and captured[1]["ok"] is False
    assert resolve_workers(0, items=500) >= 500
    assert resolve_workers(7, items=100) == 7


def test_health_and_qa():
    health = execbox_health(_box())
    assert health["department"] == "execbox"
    assert health["status"] == "ok"
    assert "python" in health["languages"]["available"]
    assert health["lanes"]["owner_override_env"] == "NM_EXECBOX_WORKERS"
    qa = qa_self_check()
    assert qa["ok"], qa


def test_register_tool_actions():
    calls = {}

    class _Registry:
        context = SimpleNamespace(router=None)

        def register(self, name, description="", capability=None):
            def deco(fn):
                calls[name] = fn
                return fn
            return deco

    execbox.register(_Registry())
    run_code = calls["run_code"]
    assert run_code(action="languages")["languages"]
    out = run_code(action="run", code="print(7)", lang="python")
    assert out["ok"] and out["stdout"].strip() == "7"
    batch = run_code(action="batch",
                     jobs=[{"code": "print(1)", "lang": "python"}])
    assert batch["ok"] == 1
    assert run_code(action="health")["status"] == "ok"
    assert "metrics" in run_code(action="metrics")


def test_standalone_main_doctor(capsys):
    assert execbox.main(["doctor"]) == 0
    assert "qa" in capsys.readouterr().out


def test_main_module_entry_importable():
    import nomorals.execbox.__main__ as entry

    assert callable(entry.main)
