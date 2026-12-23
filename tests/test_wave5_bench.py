"""Wave 5: bench department corporation.

Registry/sizing invariant, owner-extensible benchmarks, serial +
parallel lanes, failure isolation, honesty QA, durable baseline +
history with recovery, regression comparison, pipeline, doctor,
standalone self-test/speed proof, department learning true labels.
"""

from __future__ import annotations

import json
import time

import pytest

from nomorals import bench


@pytest.fixture(autouse=True)
def _clean_custom():
    yield
    for name in list(bench._CUSTOM_BENCHMARKS):
        bench.unregister_benchmark(name)


def test_registry_covers_every_capability():
    registry = bench.specialist_registry()
    assert registry["department"] == "bench"
    assert registry["unowned_capabilities"] == []
    assert set(registry["capabilities"]) == set(bench.CAPABILITIES)
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.bench")


def test_capability_invariant_across_profiles():
    matrix = bench.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    termux = matrix["profiles"]["termux"]
    workstation = matrix["profiles"]["workstation"]
    assert termux["capabilities"] == list(bench.CAPABILITIES)
    assert termux["benchmarks"] == workstation["benchmarks"]
    # Scheduling adapts; capability does not.
    assert workstation["workers"] >= termux["workers"]


def test_owner_sizing_override_unlimited(monkeypatch):
    monkeypatch.setenv("NM_BENCH_WORKERS", "64")
    monkeypatch.setenv("NM_BENCH_OWNER_RESERVE", "7")
    sizing = bench.bench_sizing()
    assert sizing["workers"] == 64
    assert sizing["owner_reserve"] == 7
    assert sizing["capabilities"] == list(bench.CAPABILITIES)


def test_register_custom_benchmark_owner_surface():
    bench.register_benchmark(
        "probe", lambda quick: {"probe": {"python_ms": 2.0,
                                          "native_ms": 1.0,
                                          "speedup": 2.0,
                                          "backend": "synthetic"}})
    with pytest.raises(ValueError):
        bench.register_benchmark("probe", lambda quick: {})
    bench.register_benchmark("probe", lambda quick: {"probe": 1},
                             replace=True)  # owner override
    assert bench.unregister_benchmark("probe") is True
    assert bench.unregister_benchmark("probe") is False
    with pytest.raises(ValueError):
        bench.register_benchmark("", lambda quick: {})


def test_run_benchmarks_serial_and_parallel_same_surface():
    bench.register_benchmark(
        "probe", lambda quick: {"probe": {"value": 42}})
    serial = bench.run_benchmarks(quick=True)
    parallel = bench.run_benchmarks(quick=True, parallel=True)
    expected = {"vector_topk", "bpe_train", "bpe_encode",
                "train_batch", "mem_extract", "ulid", "json", "probe"}
    assert expected <= set(serial)
    assert set(serial) == set(parallel)
    assert serial["probe"] == {"value": 42}
    assert bench.honest_speedup_report(serial)["honest"] is True
    assert bench.honest_speedup_report(parallel)["honest"] is True


def test_failure_isolation_and_true_label_learning():
    def boom(quick):
        raise RuntimeError("synthetic unit failure")

    bench.register_benchmark("boom", boom)
    results = bench.run_benchmarks(quick=True, parallel=True)
    assert "error" in results["boom"]
    assert "ulid" in results  # one bad unit never sinks the run
    stats = bench.learning_stats()
    assert stats["known"] is True
    assert stats["total"] > 0
    actions = {a["action"] for a in stats["actions"]}
    assert "benchmark:boom" in actions
    boom_action = next(a for a in stats["actions"]
                       if a["action"] == "benchmark:boom")
    assert boom_action["failures"] >= 1  # failure taught as failure


def test_baseline_atomic_save_load_and_corrupt_recovery(
        tmp_path, monkeypatch):
    target = tmp_path / "bench.json"
    monkeypatch.setattr(bench, "baseline_path", lambda: target)
    results = {"ulid": {"per_1k": 1.5}}
    bench.save_baseline(results, quick=True)
    assert bench.load_baseline(quick=True) == results
    assert bench.load_baseline(quick=False) is None  # workload guard
    assert not target.with_suffix(".json.tmp").exists()
    target.write_text("{corrupt", encoding="utf-8")
    assert bench.load_baseline(quick=True) is None
    quarantined = list(tmp_path.glob("bench.json.corrupt-*"))
    assert len(quarantined) == 1  # recovered, evidence kept


def test_history_store_and_corrupt_line_recovery(tmp_path, monkeypatch):
    target = tmp_path / "history.jsonl"
    monkeypatch.setattr(bench, "history_path", lambda: target)
    bench.record_run({"ulid": {"per_1k": 1.0}}, quick=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write("{torn line\n")
    bench.record_run({"ulid": {"per_1k": 2.0}}, quick=True,
                     parallel=True)
    history = bench.run_history()
    assert history["total"] == 2
    assert history["corrupt_lines"] == 1
    assert history["runs"][0]["parallel"] is True  # newest first


def test_compare_to_baseline_regression_and_improvement(
        tmp_path, monkeypatch):
    target = tmp_path / "bench.json"
    monkeypatch.setattr(bench, "baseline_path", lambda: target)
    bench.save_baseline(
        {"vector_topk": {"python_ms": 100.0, "native_ms": 10.0}},
        quick=True)
    comparison = bench.compare_to_baseline(
        {"vector_topk": {"python_ms": 150.0, "native_ms": 5.0}},
        quick=True, regression_pct=20.0)
    assert comparison["baseline_present"] is True
    assert "vector_topk.python_ms" in comparison["regressions"]
    assert "vector_topk.native_ms" in comparison["improvements"]


def test_run_department_pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "history_path",
                        lambda: tmp_path / "history.jsonl")
    monkeypatch.setattr(bench, "baseline_path",
                        lambda: tmp_path / "bench.json")
    report = bench.run_department(quick=True, parallel=True,
                                  save=True)
    assert report["department"] == "bench"
    assert [s["stage"] for s in report["stages"]] == [
        "intake-plan", "execute", "qa-honesty", "compare-baseline",
        "save-baseline", "record-history"]
    assert all(s["ok"] for s in report["stages"])
    assert report["honesty"]["honest"] is True
    assert report["history_total"] == 1
    assert bench.load_baseline(quick=True) is not None


def test_doctor_status_metrics():
    doctor = bench.doctor()
    assert doctor["ok"] is True, doctor["checks"]
    status = bench.department_status()
    assert status["capability_invariant_holds"] is True
    assert status["registry"]["unowned_capabilities"] == []
    metrics = bench.metrics()
    assert metrics["department"] == "bench"
    assert "learning" in metrics


def test_speed_proof_lanes_and_owner_lane():
    proof = bench.speed_proof(units=6, workers=4, unit_s=0.03)
    assert proof["lane_batch_s"] < proof["serial_s"]
    assert proof["speedup"] > 1.5
    assert proof["owner_result"] == "owner-done"
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_self_test_standalone():
    result = bench.self_test()
    assert result["standalone"] is True
    assert result["ok"] is True, result["checks"]


def test_main_doctor_cli(capsys):
    assert bench.main(["doctor"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["department"] == "bench"
    assert payload["ok"] is True
