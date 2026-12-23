"""Wave 12B: native + self_improvement departments to God tier.

Native: corporation surface, parallel batch lanes, honest
verified/unverified parity, quarantine/recovery, kernel-entry
validation guards (C++ over-read shapes), partial-build re-probe,
durable metrics, standalone proof with isolated build.
Self-improvement: evolution-brief merge/timeout, durable label-aware
metrics, parallel resume claim-leak fix, evaluate-reuse deep-eval,
stale-gate invalidation, owner-force labels/surface.
"""
from __future__ import annotations

import array
import json
import os
import threading
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals import native
from nomorals.native import department as native_dept
from nomorals.self_improvement import department as si_dept


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm"))
    monkeypatch.delenv("NM_NATIVE_LIB_DIR", raising=False)
    yield


@pytest.fixture()
def _saved_libs():
    saved = dict(native._LIBS)
    quarantine = dict(native._QUARANTINE)
    yield
    with native._LOAD_LOCK:
        native._LIBS.update(saved)
        native._QUARANTINE.clear()
        native._QUARANTINE.update(quarantine)
        native._CONFIGURED.clear()


# ---------------------------------------------------------------- native

def test_native_specialists_health_and_tool():
    assert len(native_dept.SPECIALISTS) >= 8
    health = native_dept.health()
    assert health["department"] == "native"
    assert set(health["kernels"]) == {"vec", "mlp", "bpe", "mem"}
    # Loaded is not verified: no parity run, no verification claim.
    assert all(k["verified"] is False
               for k in health["kernels"].values())
    assert health["biometric"]["verified"] is False

    registered = {}

    class Registry:
        def register(self, name, description="", capability=""):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    native_dept.register_tool(Registry())
    tool = registered["native_department"]
    assert tool("health")["ok"] is True
    assert tool("metrics")["ok"] is True
    assert tool("bogus")["ok"] is False


def test_native_batch_lanes_ordered_and_unlimited():
    matrix = [[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]]
    queries = [[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]]
    batch = native_dept.topk_batch(matrix, queries, 2, workers=3)
    assert [hits[0][1] for hits in batch] == [0, 1, 2]
    assert native_dept.dot_batch(
        [([1.0, 2.0], [3.0, 4.0]), ([1.0, 0.0], [0.0, 1.0])],
        workers=2) == [11.0, 0.0]
    norms = native_dept.normalize_batch([[3.0, 4.0], [0.0, 0.0]])
    assert abs(sum(v * v for v in norms[0]) - 1.0) < 1e-6
    assert norms[1] == [0.0, 0.0]
    assert native.resolve_workers(0, items=500) >= 500
    assert native.topk_batch is native_dept.topk_batch


def test_native_kernel_entry_guards(_saved_libs):
    # Ragged / k<=0 / dim contracts hold on BOTH backends.
    assert native.topk([[1.0, 0.0]], [1.0, 0.0], 0) == []
    assert native.topk([[1.0, 0.0]], [1.0, 0.0], -3) == []
    assert len(native.topk([[1.0, 0.0], [0.0, 1.0]],
                           [1.0, 0.0], 99)) == 2
    with pytest.raises(ValueError):
        native.topk([[1.0, 0.0], [1.0]], [1.0, 0.0], 1)
    with pytest.raises(ValueError):
        native.topk(array.array("d", [1.0, 0.0]), [1.0, 0.0], 1)
    with pytest.raises(ValueError):
        native.topk_flat(array.array("d", [1.0]), 1, [1.0], 1)
    # BPE freq mismatch is a C++ over-read shape: refused in Python.
    with pytest.raises(ValueError):
        native.bpe_train(["hi", "yo"], [1], target_merges=1,
                         min_frequency=1)
    with pytest.raises(ValueError):
        native.bpe_train(["hi"], [-1], target_merges=1,
                         min_frequency=1)
    # Malformed merge stream: honest fallback signal, never C++ trust.
    assert native.bpe_encode_word(
        "hi", array.array("i", [99])) is None
    assert native.bpe_encode_word(
        "hi", array.array("i", [0])) is None  # odd blob count
    with pytest.raises(ValueError):
        native.bpe_unpack(array.array("i", [5, 1]), 2)
    with pytest.raises(ValueError):
        native.benchmark(n=0)


def test_native_mlp_shape_guards(_saved_libs):
    native._LIBS["mlp"] = SimpleNamespace()  # pretend loaded
    buf = lambda n: array.array("d", [0.01] * n)  # noqa: E731
    with pytest.raises(ValueError):  # embedding too short: over-read
        native.mlp_batch(array.array("i", [1, 2, 3]),
                         array.array("i", [3]),
                         buf(3), buf(16), buf(4), buf(32), buf(8),
                         context=2)
    with pytest.raises(ValueError):  # lens sum != seqs
        native.mlp_batch(array.array("i", [1, 2]),
                         array.array("i", [3]),
                         buf(32), buf(16), buf(4), buf(32), buf(8),
                         context=2)


def test_native_verify_honest_unverified_without_libs(_saved_libs):
    for slot in native._LIBS:
        native._LIBS[slot] = None
    result = native_dept.verify_kernels()
    assert result["status"] == "unverified"
    assert result["verified"] is False
    assert result["ok"] is None
    assert all(k["ok"] is None for k in result["kernels"].values())
    bench = native.benchmark(n=40, dim=8)
    assert bench["status"] == "unverified"
    assert bench["ok"] is None and bench["verified"] is False


def test_native_quarantine_and_owner_reset(_saved_libs):
    native._LIBS["vec"] = None
    out = native.quarantine_kernel("vec", "parity failure probe")
    assert out["quarantined"] is True
    assert native.load() is None
    assert native.info()["quarantine"]["vec"]
    out = native.reset_kernel("vec")
    assert out["quarantined"] is False
    with pytest.raises(ValueError):
        native.quarantine_kernel("nope")


def test_native_partial_build_reprobes_built_slots(
        tmp_path, monkeypatch, _saved_libs):
    monkeypatch.setattr(native, "_HERE", tmp_path)
    sources = []
    for stem in ("libvecsim", "libmlptrain", "libbpe",
                 "libmemextract"):
        src = tmp_path / f"{stem}.cpp"
        src.touch()
        sources.append((src, stem))
    monkeypatch.setattr(native, "BUILD_TARGETS", tuple(sources))
    for slot in native._LIBS:
        native._LIBS[slot] = None  # cached absent from an old probe

    def fake_run(argv, **_kw):
        target = argv[argv.index("-o") + 1]
        if "libbpe" in " ".join(argv):
            return SimpleNamespace(returncode=1, stdout="",
                                   stderr="boom")
        from pathlib import Path
        Path(target).touch()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        native, "detect_compiler",
        lambda: native.Compiler(path="/usr/bin/g++", kind="gcc"))
    with mock.patch("subprocess.run", fake_run):
        ok, _msg = native.build(force=True)
    assert ok is False  # partial build is honestly not ok
    # ...but the three that DID build are re-probed, not stuck absent.
    assert native._LIBS["vec"] is native._NOT_GIVEN
    assert native._LIBS["mlp"] is native._NOT_GIVEN
    assert native._LIBS["mem"] is native._NOT_GIVEN
    assert native._LIBS["bpe"] is None


def test_native_failed_rebuild_restores_working_lib(
        tmp_path, monkeypatch, _saved_libs):
    monkeypatch.setattr(native, "_HERE", tmp_path)
    sources = []
    for stem in ("libvecsim", "libmlptrain", "libbpe",
                 "libmemextract"):
        src = tmp_path / f"{stem}.cpp"
        src.touch()
        sources.append((src, stem))
        (tmp_path / native._lib_name(stem)).write_bytes(b"working")
    monkeypatch.setattr(native, "BUILD_TARGETS", tuple(sources))

    def fake_run(argv, **_kw):
        target = argv[argv.index("-o") + 1]
        from pathlib import Path
        Path(target).write_bytes(b"corrupt-partial")
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(
        native, "detect_compiler",
        lambda: native.Compiler(path="/usr/bin/g++", kind="gcc"))
    with mock.patch("subprocess.run", fake_run):
        ok, _msg = native.build(force=True)
    assert ok is False
    for stem in ("libvecsim", "libmlptrain", "libbpe",
                 "libmemextract"):
        assert (tmp_path / native._lib_name(stem)).read_bytes() \
            == b"working"


def test_native_durable_metrics_label_aware(tmp_path, monkeypatch):
    native_dept.record_outcome("native", "probe", True,
                               detail="done")
    native_dept.record_outcome("native", "probe", False,
                               detail="unverified", status="pending")
    native_dept.record_outcome("native", "probe", False,
                               detail="errored: boom", status="errored")
    row = native_dept.metrics()["actions"]["probe"]
    assert row["calls"] >= 3
    assert row["success"] >= 1 and row["failure"] >= 1
    assert row["other"] >= 1  # pending is neither success nor failure
    store = tmp_path / "nm" / "native" / "department-metrics.json"
    assert json.loads(store.read_text())["department"] == "native"


def test_native_standalone_proof_isolated_build(_saved_libs):
    proof = native_dept.self_proof(full=True)
    assert proof["ok"] is True
    assert proof["qa"]["ok"] is True
    if native.detect_compiler() is not None:
        assert proof["build_leg"]["status"] == "verified"
        assert set(proof["build_leg"]["kernels"]) == {
            "vec", "mlp", "bpe", "mem"}
    else:
        assert proof["build_leg"]["status"] == "unverified"
    # Package tree untouched: no library dir override leaked.
    assert "NM_NATIVE_LIB_DIR" not in os.environ


def test_biometric_status_never_prompts():
    from nomorals.native.biometric import biometric_status

    status = biometric_status()
    assert status["verified"] is False
    assert "lockout_remaining_s" in status
    assert status["max_denials"] >= 0


# ------------------------------------------------------- self_improvement

def test_si_evolution_brief_merge_keeps_same_kind_targets(monkeypatch):
    targets = [
        {"kind": "skill", "name": "a", "shape": "x", "priority": 0.9},
        {"kind": "skill", "name": "b", "shape": "y", "priority": 0.8},
        {"kind": "skill", "name": "a", "shape": "x", "priority": 0.5},
        {"kind": "tool_access", "name": "c", "shape": "z",
         "priority": "not-a-number"},
        "not-a-dict",
    ]
    monkeypatch.setattr(
        si_dept, "_failure_digest_source",
        lambda ctx, limit: {"ok": True, "targets": targets})
    monkeypatch.setattr(
        si_dept, "_department_learning_source",
        lambda limit: {"ok": True, "targets": [], "weakest": []})
    monkeypatch.setattr(
        si_dept, "_deep_eval_source",
        lambda: {"ok": True, "status": {}})
    brief = si_dept.evolution_brief(None, limit=10)
    names = [t["name"] for t in brief["targets"]]
    assert names[:2] == ["a", "b"]  # same-kind distinct targets kept
    assert brief["target_count"] == 3


def test_si_evolution_brief_hung_source_times_out(monkeypatch):
    def hang(ctx, limit):
        time.sleep(5)
        return {"ok": True, "targets": []}

    monkeypatch.setattr(si_dept, "_failure_digest_source", hang)
    monkeypatch.setattr(
        si_dept, "_department_learning_source",
        lambda limit: {"ok": True, "targets": [], "weakest": []})
    monkeypatch.setattr(
        si_dept, "_deep_eval_source",
        lambda: {"ok": True, "status": {}})
    started = time.perf_counter()
    brief = si_dept.evolution_brief(None, limit=5, timeout_s=0.2)
    assert time.perf_counter() - started < 3
    assert brief["ok"] is True  # other sources still consumed
    assert "timeout" in brief["sources"]["failure_digest"]["error"]


def test_si_durable_metrics_label_aware(tmp_path):
    si_dept.record_outcome("self_improvement", "probe12", True,
                           detail="done")
    si_dept.record_outcome("self_improvement", "probe12", False,
                           detail="forced", status="permission")
    row = si_dept.metrics()["actions"]["probe12"]
    assert row["success"] >= 1 and row["other"] >= 1
    store = (tmp_path / "nm" / "self_improvement"
             / "department-metrics.json")
    assert json.loads(store.read_text())["department"] \
        == "self_improvement"


def test_si_resume_claims_never_leak_on_raise():
    from nomorals.self_improvement import pipeline as pipe

    job = object.__new__(pipe.SelfImprovementJob)
    job._owner_force = {}
    job.context = SimpleNamespace()
    job.policy = None
    job.provider = "mock"
    job.collector = None
    job.deep_eval_responder = None
    job.deep_eval_baseline = None
    job.deep_eval_measurable = False
    job.store = SimpleNamespace()
    pipe._IN_FLIGHT.update({"m-bad", "m-good"})
    try:
        def fake_clone():
            clone = object.__new__(pipe.SelfImprovementJob)
            clone.context = job.context
            clone.store = job.store
            clone._owner_force = {}
            clone.status = lambda: {"decision": {}}
            clone._result = lambda mr, dec: pipe.TrainingJobResult(
                status="done", mission_id=mr.mission_id)
            return clone

        job._clone = fake_clone

        class Runner:
            def __init__(self, job_, ctx, store=None):
                pass

            def resume(self, mission_id, max_iterations=8,
                       reflect=True):
                if mission_id == "m-bad":
                    raise RuntimeError("boom")
                return SimpleNamespace(mission_id=mission_id,
                                       status="done", steps=[],
                                       error="")

        with mock.patch.object(pipe, "_PipelineRunner", Runner):
            results = job._drive_resumes(
                ["m-bad", "m-good"], max_iterations=8)
        assert [r.mission_id for r in results] == ["m-bad", "m-good"]
        assert results[0].status == "failed"
        assert results[1].status == "done"
        assert "m-bad" not in pipe._IN_FLIGHT
        assert "m-good" not in pipe._IN_FLIGHT
    finally:
        pipe._IN_FLIGHT.discard("m-bad")
        pipe._IN_FLIGHT.discard("m-good")


def test_si_evaluate_reuse_still_runs_deep_eval():
    from nomorals.self_improvement import pipeline as pipe

    job = object.__new__(pipe.SelfImprovementJob)
    job.deep_eval_responder = lambda prompt: ""  # measured failure
    job.deep_eval_baseline = None
    job.deep_eval_measurable = True
    job._last_deep_eval = {}
    run = SimpleNamespace(
        id="run-1", status=pipe.RunStatus.DONE, gate_passed=True,
        metadata={}, metrics={}, output_path="", backend="native",
        error="")
    job.runs = SimpleNamespace(get=lambda rid: run,
                               save=lambda r: r)
    mission = SimpleNamespace(state={"pipeline": {"run_id": "run-1"}})
    result = job._step_evaluate(mission)
    # Gate was reused, but verified deep-eval failure still blocks.
    assert result["reused"] is True
    assert result["gate_passed"] is False
    assert result["deep_eval_verified"] is True
    assert run.gate_passed is False


def test_si_owner_force_surface_and_no_sticky_force():
    import inspect

    from nomorals.self_improvement.pipeline import SelfImprovementJob

    for name in ("run", "resume", "resume_all"):
        params = inspect.signature(
            getattr(SelfImprovementJob, name)).parameters
        assert "owner_force_promote" in params, name
        assert "confirmation_token" in params, name


def test_si_verification_summary_forced_never_verified():
    summary = si_dept.verification_summary(
        gate_passed=False,
        deep_eval={"verified": True, "ok": False},
        promoted=True, forced=True)
    assert summary["status"] == "forced"
    assert summary["verified"] is False


def test_si_qa_and_health_parallel():
    qa = si_dept.qa_self_check()
    assert qa["ok"] is True, qa
    health = si_dept.health()
    assert health["status"] in ("ok", "degraded")
    assert health["lanes"]["workers"] >= 1
    assert si_dept.resolve_workers(0, items=500) >= 500
