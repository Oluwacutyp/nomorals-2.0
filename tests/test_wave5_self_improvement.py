"""Wave-5 self_improvement corporation: evolution consumption,
honest verified/unverified, owner force, learning, proof."""

import inspect

import pytest

from nomorals.self_improvement import (
    SPECIALISTS,
    SelfImprovementJob,
    TrainingJobResult,
    deep_eval_evidence,
    evolution_brief,
    health,
    learning_stats,
    metrics,
    qa_self_check,
    record_outcome,
    resolve_workers,
    self_proof,
    verification_summary,
)


def test_specialists_and_health():
    assert len(SPECIALISTS) >= 8
    report = health()
    assert report["department"] == "self_improvement"
    assert report["pipeline"][0]["department"] == "evolution_brief"
    assert report["lanes"]["workers"] >= 1


def test_deep_eval_unverified_honest():
    no_responder = deep_eval_evidence(None)
    assert no_responder["verified"] is False
    assert no_responder["ok"] is None
    assert "UNVERIFIED" in no_responder["report"]
    mock = deep_eval_evidence(lambda p: "answer", measurable=False)
    assert mock["verified"] is False and mock["ok"] is None


def test_deep_eval_measured_failure_is_verified():
    bad = deep_eval_evidence(lambda p: "")
    assert bad["verified"] is True
    assert bad["ok"] is False


def test_verification_summary_never_flatters():
    unverified = deep_eval_evidence(None)
    promoted = verification_summary(
        gate_passed=True, deep_eval=unverified, promoted=True)
    assert promoted["status"] == "promoted_unverified"
    assert promoted["verified"] is False
    verified = verification_summary(
        gate_passed=True,
        deep_eval={"verified": True, "ok": True, "status": "pass"},
        promoted=True)
    assert verified["status"] == "verified"
    assert verified["verified"] is True
    forced = verification_summary(
        gate_passed=False,
        deep_eval={"verified": True, "ok": False,
                   "status": "regression"},
        promoted=True, forced=True)
    assert forced["status"] == "forced"
    assert forced["verified"] is False
    rejected = verification_summary(
        gate_passed=False, deep_eval=unverified, promoted=False)
    assert rejected["status"] == "rejected"


def test_evolution_brief_consumes_all_sources(tmp_path):
    brief = evolution_brief(tmp_path / "missing.db", limit=5)
    assert brief["ok"]
    assert set(brief["sources"]) == {
        "failure_digest", "department_learning", "deep_eval"}
    assert brief["workers"] >= 1
    # missing DB is honest empty, never created
    assert not (tmp_path / "missing.db").exists()
    assert brief["sources"]["failure_digest"]["empty"] is True


def test_owner_force_surface_preserved():
    params = inspect.signature(SelfImprovementJob.run).parameters
    for name in ("force", "owner_force_promote", "approver",
                 "reason", "confirmation_token"):
        assert name in params
    init = inspect.signature(SelfImprovementJob.__init__).parameters
    assert "deep_eval_responder" in init


def test_result_carries_verification():
    result = TrainingJobResult(
        status="done", promoted=True,
        verification={"status": "promoted_unverified"},
        deep_eval={"verified": False, "status": "unmeasurable"})
    payload = result.to_dict()
    assert payload["verification"]["status"] == "promoted_unverified"
    assert payload["deep_eval"]["verified"] is False


def test_learning_success_failure_and_pending(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm"))
    record_outcome("self_improvement", "probe_run", True,
                   detail="pipeline done")
    record_outcome("self_improvement", "probe_run", False,
                   detail="errored: boom", status="errored")
    record_outcome("self_improvement", "probe_run", False,
                   detail="policy skip; pending", status="pending")
    stats = learning_stats()["shared"]
    assert stats["successes"] >= 1
    assert stats["failures"] >= 1
    assert stats["pending"] >= 1
    assert metrics()["actions"]["probe_run"]["calls"] >= 3
    assert resolve_workers(0, items=500) >= 500


def _make_job(tmp_path, **job_kwargs):
    from nomorals.agents.context import build_context
    from nomorals.core.config import Settings
    from nomorals.training.policy import RetrainingPolicy

    context = build_context(
        Settings(home=str(tmp_path)),
        with_executor=False, with_router=False,
        with_memory=False, with_tools=False)
    context.__enter__()
    for index in range(8):
        context.db.insert("memories", {
            "id": f"memory-{index}", "kind": "episode",
            "content": "A durable training example with a distinct "
                       f"useful topic {index}.",
            "created_at": float(index + 1),
            "updated_at": float(index + 1)})
    context.settings.training.epochs = 1
    context.settings.training.eval_split = 0.2
    job = SelfImprovementJob(
        context,
        policy=RetrainingPolicy(dataset_growth_threshold=1,
                                interval_seconds=0),
        **job_kwargs)
    return context, job


def test_pipeline_run_honest_unverified_and_brief(tmp_path,
                                                   monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm"))
    context, job = _make_job(tmp_path / "live")
    try:
        result = job.run(force=True, backend="native")
        assert result.ok, result.error
        # no deep-eval responder: honest unverified, never verified
        assert result.deep_eval["verified"] is False
        assert result.verification["verified"] is False
        if result.promoted:
            assert result.verification["status"] == \
                "promoted_unverified"
        mission = job.store.get(result.mission_id)
        brief = mission.state["pipeline"]["evolution_brief"]
        assert brief["ok"] is True
        assert set(brief["sources"]) == {
            "failure_digest", "department_learning", "deep_eval"}
        status = job.status()
        assert status["department"] == "self_improvement"
        assert "learning" in status
    finally:
        context.__exit__(None, None, None)


def test_pipeline_verified_deep_eval_failure_blocks(tmp_path,
                                                    monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm"))
    context, job = _make_job(
        tmp_path / "live",
        deep_eval_responder=lambda prompt: "",
        deep_eval_measurable=True)
    try:
        result = job.run(force=True, backend="native")
        assert result.deep_eval["verified"] is True
        assert result.deep_eval["ok"] is False
        assert result.promoted is False
        assert result.verification["status"] == "rejected"
        run = job.runs.get(result.run_id)
        assert run.gate_passed is False
        assert run.metadata.get("deep_eval_blocked") is True
    finally:
        context.__exit__(None, None, None)


def test_qa_and_light_proof():
    qa = qa_self_check()
    assert qa["ok"], qa
    proof = self_proof(full=False)
    assert proof["ok"] and proof["full"] is False
