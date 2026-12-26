"""Crash-resumable automatic self-improvement pipeline.

This is the orchestration boundary between L3 training and L6 missions,
and one specialist of the self_improvement department corporation
(see :mod:`nomorals.self_improvement.department` for specialists,
evolution-brief consumption, metrics, health, QA and the standalone
proof).  The pipeline is represented as a normal
:class:`MissionRunner` mission, so each of collect, curate, train,
evaluate, and promote is checkpointed in SQLite.  A SIGKILL may
repeat the step that was in flight, but completed steps are skipped
from their persisted state and a training run is reused rather than
duplicated.

Department wiring: every run first consumes the evolution brief
(failure digest + department learning + deep-eval status, parallel
lanes) into mission state; evaluate folds golden grading, the
regression gate and deep-eval evidence (honest verified/unverified:
a measured regression blocks, unverified never blocks and is never
recorded as verification); promote preserves the owner's
force-promotion path (approver/reason/token, token in memory only);
every outcome — success, failure, and policy/in-flight skips as
``pending`` — records into the shared department-learning contract
under its true label.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from ..core.logging_setup import get_logger
from ..missions import (
    MissionRunner,
    MissionStatus,
    MissionStore,
    StepOutcome,
    mission_liveness,
)
from ..training.collect import CollectionResult, TrainingCollector
from ..training.dataset import DatasetRegistry
from ..training.policy import PolicyDecision, RetrainingPolicy, policy_status
from ..training.preprocess import prepare
from ..training.registry import RunStatus, TrainingRegistry
from .department import (
    deep_eval_evidence,
    evolution_brief,
    learning_stats,
    record_outcome,
    resolve_workers,
    verification_summary,
)
from .department import (
    metrics as department_metrics,
)

_log = get_logger(__name__)

__all__ = [
    "PIPELINE_STEPS",
    "TrainingJobResult",
    "SelfImprovementJob",
    "AutomaticTrainingJob",
]

PIPELINE_STEPS = ("collect", "curate", "train", "evaluate", "promote")

#: Serializes the check→claim sequence in `SelfImprovementJob.run()`:
#: liveness check, resume-claim, create-claim, all atomically
#: (2026-12-04: three concurrent ticks each saw live={} and each
#: created an automatic-training mission). Driving happens OUTSIDE the
#: lock — a train run is long and must not serialize other claims
#: behind it. Module-level, not per-instance: the live shape is three
#: concurrent ticks each constructing their OWN job on one context.
_RUN_LOCK = threading.Lock()

#: Pipeline mission ids claimed by a `run()` / `resume()` in this
#: process but not yet visible to liveness (a just-created mission has
#: no heartbeat until its runner writes one). `_live_pipeline_mission_ids`
#: unions this set in, so a mission is live from the moment it is
#: claimed, not from its first heartbeat. An id leaves the set when its
#: runner finishes (or raises).
_IN_FLIGHT: set[str] = set()

#: The pipeline tag every automatic-training mission carries.
_PIPELINE_TAG = "collect-curate-train-evaluate-promote"


@dataclass
class TrainingJobResult:
    """Stable result shape for CLI, schedulers, and offline tests."""

    status: str
    mission_id: str = ""
    run_id: str = ""
    dataset_id: str = ""
    promoted: bool = False
    skipped: bool = False
    reason: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    decision: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    #: Honest verification verdict (see department.verification_summary):
    #: verified only with gate + verified deep-eval evidence;
    #: promoted_unverified / forced / rejected stated, never flattered.
    verification: dict[str, Any] = field(default_factory=dict)
    #: Deep-eval gate evidence (ok/verified/status/report) or {}.
    deep_eval: dict[str, Any] = field(default_factory=dict)
    #: Every mission a resume leg drove (run() resuming several
    #: interrupted pipelines reports all of them, never just [0]).
    resumed: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.skipped or self.status == MissionStatus.DONE

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "ok": self.ok,
            "mission_id": self.mission_id,
            "run_id": self.run_id,
            "dataset_id": self.dataset_id,
            "promoted": self.promoted,
            "skipped": self.skipped,
            "reason": self.reason,
            "steps": self.steps,
            "decision": self.decision,
            "error": self.error,
            "verification": self.verification,
            "deep_eval": self.deep_eval,
            "resumed": self.resumed,
        }


class _PipelineRunner(MissionRunner):
    """MissionRunner with idempotent, persisted pipeline step handlers."""

    def __init__(self, job: "SelfImprovementJob", *args: Any, **kwargs: Any) -> None:
        self.job = job
        super().__init__(*args, **kwargs)
        self.stop_on_failure = True

    def _execute_step(self, mission: Any, step: Any) -> StepOutcome:
        started = self._clock()
        handler = getattr(self.job, f"_step_{step.name}", None)
        if handler is None:
            return StepOutcome(step=step.name, ok=False, detail=f"unknown training step {step.name}")
        try:
            payload = handler(mission) or {}
            if not isinstance(payload, dict):
                payload = {"value": payload}
            # Persist the side effect before returning.  MissionRunner also saves
            # after this method; this inner save closes the crash window between a
            # durable artifact and the normal checkpoint.
            self.store.save(mission)
            return StepOutcome(
                step=step.name,
                ok=True,
                seconds=self._clock() - started,
                payload={k: v for k, v in list(payload.items())[:20]},
            )
        except Exception as exc:  # noqa: BLE001 - a pipeline step is a mission result
            return StepOutcome(
                step=step.name,
                ok=False,
                detail=f"{type(exc).__name__}: {exc}",
                seconds=self._clock() - started,
            )


class SelfImprovementJob:
    """Run the complete loop when :class:`RetrainingPolicy` says it is due."""

    def __init__(
        self,
        context: Any,
        *,
        policy: RetrainingPolicy | None = None,
        provider: str = "mock",
        collector: TrainingCollector | None = None,
        deep_eval_responder: Any = None,
        deep_eval_baseline: Any = None,
        deep_eval_measurable: bool | None = None,
    ) -> None:
        self.context = context
        self.db = context.db
        self.policy = policy or RetrainingPolicy()
        self.provider = provider or "mock"
        self.collector = collector or TrainingCollector(self.db)
        self.datasets = DatasetRegistry(self.db)
        self.runs = TrainingRegistry(self.db)
        self.store = MissionStore(self.db)
        self._collection: CollectionResult | None = None
        #: Deep-eval gate wiring: responder is any prompt->str
        #: callable grading the candidate; None/mock is honest
        #: UNVERIFIED evidence, never verification.
        self.deep_eval_responder = deep_eval_responder
        self.deep_eval_baseline = deep_eval_baseline
        self.deep_eval_measurable = (
            self.provider != "mock" if deep_eval_measurable is None
            else bool(deep_eval_measurable))
        self._last_deep_eval: dict[str, Any] = {}
        #: Owner force-promotion, in memory only (token never
        #: persisted into mission state; a crash-resume without it
        #: honestly cannot force).
        self._owner_force: dict[str, Any] = {}

    def _clone(self) -> "SelfImprovementJob":
        """Per-mission job for parallel resume lanes: shared context/
        policy/provider/deep-eval/owner-force, private mutable state
        (collection, last deep-eval) so lanes never race each other."""
        clone = SelfImprovementJob(
            self.context, policy=self.policy, provider=self.provider,
            collector=self.collector,
            deep_eval_responder=self.deep_eval_responder,
            deep_eval_baseline=self.deep_eval_baseline,
            deep_eval_measurable=self.deep_eval_measurable)
        clone._owner_force = dict(self._owner_force)
        return clone

    def _drive_resumes(self, mission_ids: list[str], *,
                       max_iterations: int,
                       ) -> list[TrainingJobResult]:
        """Resume claimed missions on parallel lanes, input order.

        Every claim is released in a finally per mission — one
        mission raising can never leak the others' claims into
        _IN_FLIGHT and starve every future run as "already in
        flight".  A raising mission becomes its own failed result;
        the rest still drive.  Width is profile-aware with the
        unlimited owner override (resolve_workers).
        """
        def _one(mission_id: str) -> TrainingJobResult:
            job = self._clone()
            runner = _PipelineRunner(job, job.context, store=job.store)
            try:
                mission_result = runner.resume(
                    mission_id, max_iterations=max_iterations,
                    reflect=True)
                return job._result(
                    mission_result, job.status()["decision"])
            except Exception as exc:  # noqa: BLE001 - per-mission result
                return TrainingJobResult(
                    status="failed", mission_id=mission_id,
                    error=f"{type(exc).__name__}: {exc}")
            finally:
                _IN_FLIGHT.discard(mission_id)

        if len(mission_ids) <= 1:
            return [_one(m) for m in mission_ids]
        width = resolve_workers(items=len(mission_ids))
        if width == 1:
            return [_one(m) for m in mission_ids]
        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="self-improvement-resume", work_kind="unknown") as pool:
            return list(pool.map(_one, mission_ids))

    @property
    def data_dir(self) -> Path:
        settings = self.context.settings
        return settings.resolve(settings.training.data_dir)

    @property
    def output_dir(self) -> Path:
        settings = self.context.settings
        return settings.resolve(settings.training.output_dir)

    def status(self) -> dict[str, Any]:
        # Independent probes on parallel lanes; status is called
        # under the run-claim lock, so it must never queue serially.
        probes = {
            "policy": lambda: policy_status(self.db, policy=self.policy),
            "runs": self.runs.stats,
            "learning": lambda: learning_stats().get("shared", {}),
            "department_metrics": department_metrics,
        }
        width = resolve_workers(items=len(probes))
        if width == 1:
            values = {name: fn() for name, fn in probes.items()}
        else:
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="self-improvement-status", work_kind="unknown") as pool:
                futures = {name: pool.submit(fn)
                           for name, fn in probes.items()}
                values = {name: fut.result()
                          for name, fut in futures.items()}
        state = values["policy"]
        decision: PolicyDecision = state.pop("decision")
        state["policy"] = dict(vars(self.policy))
        state.update(
            {
                "decision": decision.to_dict(),
                "runs": values["runs"],
                "provider": self.provider,
                "department": "self_improvement",
                "learning": values["learning"],
                "department_metrics": values["department_metrics"],
                "deep_eval": self._last_deep_eval or {
                    "verified": False, "status": "not_run",
                    "report": "deep-eval UNVERIFIED: not run yet"},
            }
        )
        return state

    def evolution_brief(self, *, limit: int = 10) -> dict[str, Any]:
        """Consume failure digest + department learning + deep-eval
        status in parallel lanes (department corporation surface)."""
        return evolution_brief(self.context, limit=limit)

    def health(self) -> dict[str, Any]:
        """Department health with this job's pipeline status."""
        from .department import health as _health

        return _health(self)

    def collect(self, *, limit: int = 0) -> CollectionResult:
        """Expose the safe harvest for ``nm train --collect``."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        result = self.collector.collect(
            limit=limit,
            output_dir=self.data_dir,
            name=f"collected-{time.time_ns()}",
            register=True,
        )
        self._collection = result
        return result

    def _live_pipeline_mission_ids(self) -> set[str]:
        """Ids of automatic-training missions genuinely still running.

        ``MissionStore.resumable()`` returns every non-terminal mission,
        including one another thread is driving right now.  Resuming — or
        duplicating — a live pipeline would double-drive the train step and
        burn CPU twice, so liveness (fresh runner heartbeat or a live
        runner process) decides, not the status column alone.  A mission
        whose runner died (stale heartbeat, gone process) is *not* live:
        that one is a crash victim and stays resumable.
        """
        live: set[str] = set(_IN_FLIGHT)
        candidates = [
            m for m in self.store.list(active_only=True)
            if (m.metadata or {}).get("pipeline") == _PIPELINE_TAG]

        def _alive(mission: Any) -> str | None:
            try:
                return mission.id if mission_liveness(
                    mission).get("alive") else None
            except Exception:  # noqa: BLE001 - bad row never blocks
                return None

        if len(candidates) > 1:
            width = resolve_workers(items=len(candidates))
            if width > 1:
                with ThreadPoolExecutor(
                        max_workers=width,
                        thread_name_prefix="self-improvement-live", work_kind="unknown") as pool:
                    found = list(pool.map(_alive, candidates))
            else:
                found = [_alive(m) for m in candidates]
        else:
            found = [_alive(m) for m in candidates]
        live.update(mid for mid in found if mid)
        return live

    def run(
        self,
        *,
        force: bool = False,
        max_iterations: int = 8,
        budget_wall: float = 0.0,
        budget_tokens: int = 0,
        dataset_id: str = "",
        backend: str = "",
        base_model: str = "",
        owner_force_promote: bool = False,
        approver: str = "",
        reason: str = "",
        confirmation_token: str = "",
    ) -> TrainingJobResult:
        """Create and execute one durable pipeline mission.

        ``force`` bypasses only the trigger policy.  It never bypasses the model
        regression gate; promotion remains controlled by ``TrainingRegistry``.

        A pipeline that is already running is never duplicated: when another
        thread (or an earlier tick) is driving a live training mission, this
        returns a skipped result instead of resuming it a second time or
        starting a concurrent run.

        ``dataset_id`` seeds the mission with a specific registered corpus
        (e.g. an account-history export) instead of collecting live-use rows.

        ``backend`` selects the training engine (``native`` | ``unsloth`` |
        ``llama_factory``); empty falls back to ``TrainingSettings.backend``.
        ``base_model`` is the HF id the external backends finetune; required
        for anything but ``native``.

        ``owner_force_promote`` preserves the owner's force-promotion
        path through the promote step (registry gate modes still
        apply: approval mode needs ``approver`` + ``reason`` +
        ``confirmation_token``; the token is held in memory only,
        never persisted).  Force is recorded as forced, never as
        verified.
        """
        # Force is per-call, never sticky: a skipped/failed call must
        # not leave a live confirmation token armed for the next run
        # on this job instance.
        self._owner_force = ({
            "approver": approver, "reason": reason,
            "confirmation_token": confirmation_token}
            if owner_force_promote else {})
        started = time.perf_counter()
        # Claim exactly one pipeline under the run lock (2026-12-04):
        # liveness check, resume-claim, create-claim, all atomically.
        # Without the lock, concurrent ticks each saw live={} and each
        # created an automatic-training mission. Driving happens OUTSIDE
        # the lock — a train run is long and must not serialize other
        # claims behind it. The claim is visible to liveness from the
        # moment it is made (`_IN_FLIGHT`), not from the runner's
        # first heartbeat.
        to_resume: list[str] = []
        mission = None
        decision: dict[str, Any] | None = None
        with _RUN_LOCK:
            # Never double-drive a live pipeline: an overlapping
            # scheduler tick or a manual ``nm train --run`` while the
            # automatic run is in flight must wait, not burn a second
            # CPU-heavy train beside the first.
            live = self._live_pipeline_mission_ids()
            if live:
                record_outcome(
                    "self_improvement", "run", False,
                    detail="training already in flight "
                           f"(mission {sorted(live)[0]}); pending, "
                           "not success",
                    status="pending")
                return TrainingJobResult(
                    status="skipped",
                    skipped=True,
                    reason="training already in flight "
                    f"(mission {sorted(live)[0]})",
                    decision=self.status()["decision"],
                )
            # A scheduler invocation after a process restart first gives
            # interrupted pipeline missions their durable continuation.
            # This is important when the dataset was created just before
            # the crash: trigger metrics alone cannot tell an unfinished
            # run from a completed one.
            resumable = [m for m in self.store.resumable()
                         if (m.metadata or {}).get("pipeline") == _PIPELINE_TAG
                         and m.id not in live]
            if resumable:
                for m in resumable:
                    _IN_FLIGHT.add(m.id)
                to_resume = [m.id for m in resumable]
            else:
                status = self.status()
                decision = status["decision"]
                if not decision["data_available"] or (not force and not decision["should_retrain"]):
                    record_outcome(
                        "self_improvement", "run", False,
                        detail="policy skip: "
                               + "; ".join(decision["reasons"])
                               + "; pending, not success",
                        status="pending")
                    return TrainingJobResult(
                        status="skipped",
                        skipped=True,
                        reason="; ".join(decision["reasons"]),
                        decision=decision,
                    )
                self.data_dir.mkdir(parents=True, exist_ok=True)
                self.output_dir.mkdir(parents=True, exist_ok=True)
                store = self.store
                # A forced corpus (e.g. an account-history export) is
                # seeded straight into the pipeline state; _step_collect
                # reuses it without collecting. A backend/base model
                # pinned for this run rides the same state so a
                # crash-resume re-runs the SAME engine, not whatever the
                # config says.
                pipeline_state: dict[str, Any] = {"raw_dataset_id": dataset_id} if dataset_id else {}
                if backend:
                    pipeline_state["backend"] = backend
                if base_model:
                    pipeline_state["base_model"] = base_model
                mission = store.create_new(
                    "self-improvement training loop",
                    name="automatic-training",
                    budget_wall=budget_wall,
                    budget_tokens=budget_tokens,
                    state={"plan": _pipeline_plan(), "pipeline": pipeline_state, "provider": self.provider},
                    metadata={"pipeline": _PIPELINE_TAG, "provider": self.provider},
                )
                _IN_FLIGHT.add(mission.id)
        # Drive outside the lock, on parallel lanes: several
        # interrupted pipelines resume concurrently (per-mission job
        # clones), every claim released even if one raises, and
        # every result reported — never just the first.
        if to_resume:
            try:
                results = self._drive_resumes(
                    to_resume, max_iterations=max_iterations)
            finally:
                self._owner_force = {}
            head = results[0]
            head.resumed = [r.to_dict() for r in results]
            if len(results) > 1 and any(
                    r.status != MissionStatus.DONE for r in results):
                head.error = head.error or "; ".join(
                    f"{r.mission_id}: {r.status} {r.error}".strip()
                    for r in results
                    if r.status != MissionStatus.DONE)
            return self._finish(head, "run_resume", started)
        # `mission` and `decision` are set here: the lock block returns
        # on every other path (live skip, policy skip) or sets them.
        runner = _PipelineRunner(self, self.context, store=self.store)
        try:
            mission_result = runner.run(mission, max_iterations=max_iterations, reflect=True)
        finally:
            _IN_FLIGHT.discard(mission.id)
            self._owner_force = {}
        return self._finish(
            self._result(mission_result, decision), "run", started)

    def resume(self, mission_id: str, *, max_iterations: int = 8,
               owner_force_promote: bool = False,
               approver: str = "", reason: str = "",
               confirmation_token: str = "") -> TrainingJobResult:
        """Resume a previously interrupted pipeline mission after a crash.

        A mission another call already claimed (in flight) is not
        driven twice: the caller gets a skipped result instead.
        Owner force can be supplied fresh on resume (the token is
        never persisted, so a crash-resume honestly needs it again);
        it is per-call and cleared afterwards, never sticky.
        """
        self._owner_force = ({
            "approver": approver, "reason": reason,
            "confirmation_token": confirmation_token}
            if owner_force_promote else {})
        with _RUN_LOCK:
            if mission_id in _IN_FLIGHT:
                self._owner_force = {}
                record_outcome(
                    "self_improvement", "resume", False,
                    detail=f"training already in flight (mission "
                           f"{mission_id}); pending, not success",
                    status="pending")
                return TrainingJobResult(
                    status="skipped",
                    skipped=True,
                    reason="training already in flight "
                    f"(mission {mission_id})",
                    decision=self.status()["decision"],
                )
            _IN_FLIGHT.add(mission_id)
        started = time.perf_counter()
        runner = _PipelineRunner(self, self.context, store=self.store)
        try:
            mission_result = runner.resume(mission_id, max_iterations=max_iterations, reflect=True)
        finally:
            _IN_FLIGHT.discard(mission_id)
            self._owner_force = {}
        return self._finish(
            self._result(mission_result, self.status()["decision"]),
            "resume", started)

    def resume_all(self, *, max_iterations: int = 8,
                   owner_force_promote: bool = False,
                   approver: str = "", reason: str = "",
                   confirmation_token: str = "",
                   ) -> list[TrainingJobResult]:
        """Resume every interrupted automatic-training mission, newest first.

        Missions that are genuinely still running (fresh heartbeat / live
        runner — see :meth:`_live_pipeline_mission_ids`) are left alone:
        resuming one would drive it twice. The claim is atomic under the
        run lock, so two concurrent callers cannot resume the same
        mission.
        """
        self._owner_force = ({
            "approver": approver, "reason": reason,
            "confirmation_token": confirmation_token}
            if owner_force_promote else {})
        live = self._live_pipeline_mission_ids()
        with _RUN_LOCK:
            targets = [m for m in self.store.resumable()
                       if (m.metadata or {}).get("pipeline") == _PIPELINE_TAG
                       and m.id not in live
                       and m.id not in _IN_FLIGHT]
            for m in targets:
                _IN_FLIGHT.add(m.id)
        try:
            # Parallel lanes, per-mission clones, every claim
            # released and every result returned even if one raises.
            return self._drive_resumes(
                [m.id for m in targets],
                max_iterations=max_iterations)
        finally:
            self._owner_force = {}

    # ── pipeline steps -----------------------------------------------------
    def _step_collect(self, mission: Any) -> dict[str, Any]:
        prior = mission.state.get("pipeline") or {}
        if "evolution_brief" not in prior:
            # Consume what the system has learned before training:
            # failure digest + department learning + deep-eval
            # status, parallel lanes, recorded into mission state
            # so the run is visibly informed by prior failures.
            # Fail-open: a brief failure never blocks collection.
            try:
                brief = evolution_brief(self.context, limit=5)
                prior["evolution_brief"] = {
                    "ok": brief["ok"],
                    "target_count": brief["target_count"],
                    "targets": [
                        {"kind": t.get("kind"), "name": t.get("name"),
                         "priority": t.get("priority"),
                         "lever": t.get("lever"),
                         "source": t.get("brief_source")}
                        for t in brief["targets"]],
                    "weakest_departments":
                        brief["weakest_departments"],
                    "sources": {k: v.get("ok") for k, v in
                                brief["sources"].items()},
                }
            except Exception as exc:  # noqa: BLE001 - fail-open
                prior["evolution_brief"] = {
                    "ok": False, "error": f"{type(exc).__name__}: {exc}"}
            mission.state["pipeline"] = prior
        if prior.get("raw_dataset_id"):
            dataset = self.datasets.get(prior["raw_dataset_id"])  # NotFound -> clear error
            if dataset.rows <= 0:
                raise ValueError(f"dataset {dataset.name!r} has no examples to train on")
            return {"dataset_id": dataset.id, "reused": True}
        result = self.collector.collect(
            output_dir=self.data_dir,
            name=f"collected-{mission.id}",
            register=True,
        )
        if not result.dataset_id:
            # A manual ``--collect`` may have already registered every source
            # row.  Reuse the newest durable corpus for an initial run instead
            # of manufacturing a duplicate; subsequent runs are controlled by
            # the policy and still receive the promotion gate.
            available = self.datasets.list(limit=1)
            if not available:
                raise ValueError("collection produced no new examples")
            prior["raw_dataset_id"] = available[0].id
            prior["collected"] = result.to_dict()
            mission.state["pipeline"] = prior
            return {"dataset_id": available[0].id, "count": 0, "reused": True}
        self._collection = result
        prior["raw_dataset_id"] = result.dataset_id
        prior["collected"] = result.to_dict()
        mission.state["pipeline"] = prior
        return {"dataset_id": result.dataset_id, "count": result.count}

    def _step_curate(self, mission: Any) -> dict[str, Any]:
        pipeline = mission.state.setdefault("pipeline", {})
        if pipeline.get("train_dataset_id"):
            return {"dataset_id": pipeline["train_dataset_id"], "reused": True}
        raw = self.datasets.get(pipeline["raw_dataset_id"])
        train, evaluation, stats = prepare(
            raw.examples(),
            eval_fraction=float(self.context.settings.training.eval_split),
            seed=1234,
        )
        if not train:
            raise ValueError("curation produced an empty training split")
        train_ds = self.datasets.register_examples(
            f"curated-train-{mission.id}",
            train,
            self.data_dir,
            metadata={"curated": True, "source_dataset": raw.id, "stats": stats.to_dict()},
        )
        eval_id = ""
        if evaluation:
            eval_ds = self.datasets.register_examples(
                f"curated-eval-{mission.id}",
                evaluation,
                self.data_dir,
                kind="eval",
                metadata={"curated": True, "source_dataset": raw.id, "stats": stats.to_dict()},
            )
            eval_id = eval_ds.id
        pipeline.update({"train_dataset_id": train_ds.id, "eval_dataset_id": eval_id, "curate_stats": stats.to_dict()})
        return {"dataset_id": train_ds.id, "eval_dataset_id": eval_id, "stats": stats.to_dict()}

    def _step_train(self, mission: Any) -> dict[str, Any]:
        from ..training.backends import get_backend

        pipeline = mission.state.setdefault("pipeline", {})
        train_ds = self.datasets.get(pipeline["train_dataset_id"])
        eval_ds = self.datasets.get(pipeline["eval_dataset_id"]) if pipeline.get("eval_dataset_id") else None
        run_id = pipeline.get("run_id")
        run = self.runs.get(run_id) if run_id else None
        model_dir = self.output_dir / mission.id / "model"
        # A DONE run with any artifact is reused on resume — model.json for the
        # native backend, adapter dirs / GGUF for the external ones.
        if run is not None and run.status == RunStatus.DONE and _dir_has_artifact(model_dir):
            return {"run_id": run.id, "model_path": str(model_dir), "reused": True}

        settings = self.context.settings.training
        backend_name = (
            pipeline.get("backend") or settings.backend or "native"
        ).strip().lower()
        base_model_override = (
            pipeline.get("base_model") or settings.base_model or ""
        ).strip()

        if run is None:
            active = self.runs.models.active()
            base_model = base_model_override or (
                active.name if active else (self.context.settings.llm.active_model or self.provider)
            )
            run = self.runs.start(
                f"auto-{mission.id}",
                base_model=base_model,
                output_model=f"personal-{mission.id}",
                dataset_id=train_ds.id,
                backend=backend_name,
                config={"provider": self.provider},
                metadata={"mission_id": mission.id, "automatic": True},
            )
            pipeline["run_id"] = run.id
            self.store.save(mission)

        train_examples = list(train_ds.examples())
        eval_examples = list(eval_ds.examples()) if eval_ds is not None else []

        # External backends finetune an HF base model — a local model NAME is
        # not a loadable id, so require an explicit one rather than letting the
        # HF API explain the mistake.
        if backend_name != "native" and not base_model_override:
            error = (
                f"backend {backend_name!r} needs a base model id (HF): set "
                "NM_TRAINING_BASE_MODEL or pass --base-model, e.g. "
                "cognitivecomputations/dolphin-2.9-llama3-8b"
            )
            self.runs.fail(run, error=error)
            raise RuntimeError(error)

        backend = get_backend(backend_name)
        ok, reason = backend.available()
        if not ok:
            error = f"backend {backend_name!r} is not available on this machine: {reason}"
            self.runs.fail(run, error=error)
            raise RuntimeError(error)

        # Retraining an existing run invalidates every downstream
        # verdict: a stale gate_passed/deep-eval from the previous
        # artifact must never be reused for the new model.
        if run.gate_passed is not None or pipeline.get("deep_eval"):
            run.gate_passed = None
            run.error = ""
            for key in ("deep_eval", "gate_passed", "promoted",
                        "forced_promotion"):
                pipeline.pop(key, None)
            mission.state["pipeline"] = pipeline
            self.runs.save(run)
            self.store.save(mission)
        try:
            result = backend.train(
                train_examples, eval_examples,
                output_dir=model_dir,
                base_model=base_model_override or run.base_model,
                settings=settings,
            )
        except Exception as exc:
            # A measured training failure is recorded on the run
            # (errored), not left RUNNING forever; a crash-resume
            # can still retrain it (complete() resurrects FAILED).
            try:
                self.runs.fail(
                    run, error=f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001 - settled run: keep cause
                pass
            raise
        self.runs.complete(run, metrics=result.metrics, output_path=result.output_path)
        pipeline["run_id"] = run.id
        pipeline["model_path"] = result.output_path
        return {
            "run_id": run.id,
            "model_path": result.output_path,
            "metrics": result.metrics,
            "info": result.info,
        }

    def _deep_eval_gate(self, run: Any, pipeline: dict[str, Any],
                        passed: bool,
                        deep: dict[str, Any] | None = None) -> bool:
        """Deep-eval gate evidence (honest verified/unverified): a
        measured regression/below-bar run is verified failure and
        blocks promotion; no responder / mock / partial is
        UNVERIFIED — recorded, never blocking, never recorded as
        verification.  Owner force at promote is preserved."""
        if deep is None:
            deep = deep_eval_evidence(
                self.deep_eval_responder, self.deep_eval_baseline,
                measurable=self.deep_eval_measurable)
        self._last_deep_eval = deep
        pipeline["deep_eval"] = deep
        run.metadata["deep_eval"] = {
            k: deep.get(k) for k in
            ("ok", "verified", "status", "report", "score")}
        if deep.get("verified") and deep.get("ok") is False:
            passed = False
            run.gate_passed = False
            run.metadata["deep_eval_blocked"] = True
            record_outcome(
                "self_improvement", "deep_eval_gate", False,
                detail=f"errored: verified deep-eval failure: "
                       f"{deep.get('report', '')[:200]}",
                status="errored")
        elif deep.get("verified") and deep.get("ok"):
            record_outcome(
                "self_improvement", "deep_eval_gate", True,
                detail="verified deep-eval pass")
        else:
            record_outcome(
                "self_improvement", "deep_eval_gate", False,
                detail=f"deep-eval unverified ({deep.get('status')}): "
                       "pending evidence, not success",
                status="pending")
        self.runs.save(run)
        pipeline["gate_passed"] = passed
        return passed

    def _step_evaluate(self, mission: Any) -> dict[str, Any]:
        pipeline = mission.state.setdefault("pipeline", {})
        run = self.runs.get(pipeline["run_id"])
        if run.status == RunStatus.FAILED:
            # a failed training run must surface WHY it failed, not a fresh
            # "no metrics to evaluate" complaint from the gate machinery
            raise RuntimeError(f"training failed: {run.error}")
        if run.gate_passed is not None:
            # Reuse the regression gate, but deep-eval evidence must
            # still exist: a crash between runs.evaluate() persisting
            # gate_passed and the deep-eval leg used to skip deep-eval
            # forever, so a measured regression could never block.
            deep = pipeline.get("deep_eval") or (
                run.metadata or {}).get("deep_eval") or {}
            if deep:
                self._last_deep_eval = deep
                pipeline["deep_eval"] = deep
                pipeline["gate_passed"] = run.gate_passed
                return {"run_id": run.id,
                        "gate_passed": run.gate_passed,
                        "deep_eval_status": deep.get("status"),
                        "deep_eval_verified": deep.get("verified"),
                        "reused": True}
            passed = self._deep_eval_gate(run, pipeline,
                                          bool(run.gate_passed))
            return {"run_id": run.id, "gate_passed": passed,
                    "deep_eval_status":
                        pipeline["deep_eval"].get("status"),
                    "deep_eval_verified":
                        pipeline["deep_eval"].get("verified"),
                    "reused": True}
        # Evaluation gate (AA-07): the run's "score" used to come from
        # training loss alone — the golden battery (objective checks
        # on the trained model's own generations) and the unified gate
        # scores in training/evaluate.py had no production caller, so
        # nothing ever graded WHAT the fine-tune actually produces.
        # For the native backend the artifact is local: grade the
        # standing golden cases against its greedy completions and
        # fold the result into the run's metrics via build_gate_scores
        # BEFORE the registry gate ranks on "score". Non-native
        # backends (remote inference) cannot be graded from here —
        # they keep the loss-only score and the skip is RECORDED on
        # the run, not silent. A grading failure degrades to the
        # loss-only score, recorded the same way.
        golden_payload: dict[str, Any] = {}
        # Deep-eval evidence is independent of golden grading: run
        # it on its own lane concurrently instead of serially after
        # the golden battery (no starving evaluate behind either).
        deep_pool = ThreadPoolExecutor(
            max_workers=max(2, resolve_workers(items=2)),
            thread_name_prefix="self-improvement-deep-eval", work_kind="unknown")
        deep_future = deep_pool.submit(
            deep_eval_evidence, self.deep_eval_responder,
            self.deep_eval_baseline,
            measurable=self.deep_eval_measurable)
        if run.output_path:
            if (run.backend or "").strip().lower() == "native":
                try:
                    from ..training.evaluate import (
                        build_gate_scores,
                        default_golden_cases,
                        grade_golden_set,
                        native_generator,
                    )

                    golden = grade_golden_set(
                        default_golden_cases(),
                        native_generator(run.output_path))
                    scores = build_gate_scores(
                        train_loss=run.metrics.get("train_loss"),
                        eval_loss=run.metrics.get("eval_loss"),
                        perplexity=run.metrics.get("perplexity"),
                        golden=golden,
                        steps=int(run.metrics.get("steps") or 0),
                        backend=run.backend)
                    run.metrics.update(scores)
                    # build_gate_scores folds the golden signal into
                    # the blended score + basis but does not echo the
                    # raw battery result — record it on the run too.
                    run.metrics["golden_score"] = golden.get("golden_score")
                    run.metrics["golden_passed"] = golden.get("golden_passed")
                    run.metrics["golden_total"] = golden.get("golden_total")
                    run.metadata["golden_report"] = golden
                    golden_payload = {
                        "golden_score": golden.get("golden_score"),
                        "score_basis": scores.get("score_basis"),
                        "golden_failures": scores.get("golden_failures"),
                    }
                except Exception as exc:  # noqa: BLE001 - recorded above
                    _log.warning("golden grading failed for run %s: %s",
                                 run.id, exc)
                    run.metadata["golden_error"] = str(exc)
                    golden_payload = {"golden_error": str(exc)}
            else:
                reason = (f"golden grading not run: backend {run.backend!r} "
                          "has no local artifact loader")
                run.metadata["golden_skipped"] = reason
                golden_payload = {"golden_skipped": reason}
        try:
            passed = self.runs.evaluate(
                run,
                metric="score",
                tolerance=float(
                    self.context.settings.training.regression_tolerance),
            )
            deep = deep_future.result()
        finally:
            deep_pool.shutdown(wait=False, cancel_futures=True)
        passed = self._deep_eval_gate(run, pipeline, bool(passed),
                                      deep=deep)
        return {"run_id": run.id, "gate_passed": passed,
                "metrics": run.metrics,
                "deep_eval_status": deep.get("status"),
                "deep_eval_verified": deep.get("verified"),
                **golden_payload}

    def _step_promote(self, mission: Any) -> dict[str, Any]:
        pipeline = mission.state.setdefault("pipeline", {})
        run = self.runs.get(pipeline["run_id"])
        if run.status == RunStatus.FAILED:
            raise RuntimeError(f"training failed: {run.error}")
        if run.status == RunStatus.PROMOTED:
            pipeline["promoted"] = True
            return {"run_id": run.id, "promoted": True, "reused": True}
        if run.status == RunStatus.REJECTED:
            pipeline["promoted"] = False
            return {"run_id": run.id, "promoted": False, "rejected": True, "reused": True}
        if not run.gate_passed and self._owner_force:
            # Owner force preserved: registry gate modes apply
            # (strict refuses, approval needs approver/reason/
            # token, disabled ignores the gate); the override is
            # audited on the run and recorded here as forced,
            # never as verified.
            promoted = self.runs.promote(
                run, force=True,
                approver=self._owner_force.get("approver", ""),
                reason=self._owner_force.get("reason", ""),
                confirmation_token=self._owner_force.get(
                    "confirmation_token", ""))
            pipeline["promoted"] = promoted
            pipeline["forced_promotion"] = bool(promoted)
            if promoted:
                # Force/permission is never success and never
                # verified: it grades only the access path.
                record_outcome(
                    "self_improvement", "force_promote", False,
                    detail="owner force-promoted despite gate; "
                           "forced, not verified",
                    status="permission")
            else:
                record_outcome(
                    "self_improvement", "force_promote", False,
                    detail="denied: registry gate mode refused "
                           "owner force",
                    status="denied")
            return {"run_id": run.id, "promoted": promoted,
                    "gate_passed": run.gate_passed, "forced": True}
        promoted = self.runs.promote(run)
        pipeline["promoted"] = promoted
        if promoted:
            record_outcome(
                "self_improvement", "promote", True,
                detail="promoted through regression gate")
        elif run.gate_passed is False:
            record_outcome(
                "self_improvement", "promote", False,
                detail="errored: promotion rejected by gate",
                status="errored")
        elif run.gate_passed:
            record_outcome(
                "self_improvement", "promote", False,
                detail="errored: gate passed but promotion refused",
                status="errored")
        else:
            record_outcome(
                "self_improvement", "promote", False,
                detail="promotion pending: gate not evaluated; "
                       "pending, not success",
                status="pending")
        return {"run_id": run.id, "promoted": promoted, "gate_passed": run.gate_passed}

    def _finish(self, result: TrainingJobResult, action: str,
                started: float) -> TrainingJobResult:
        """Record the run outcome under its true label and return it.

        A completed pipeline is success; a failed/errored mission
        is failure (errored); promotion state rides the detail so
        evolution sees gate/promotion outcomes, not just completion.
        Skips are recorded at their skip sites as pending.
        """
        latency_ms = (time.perf_counter() - started) * 1000
        if result.status == MissionStatus.DONE:
            record_outcome(
                "self_improvement", action, True,
                detail=f"pipeline done promoted={result.promoted} "
                       f"verification="
                       f"{result.verification.get('status')}",
                latency_ms=latency_ms)
        else:
            record_outcome(
                "self_improvement", action, False,
                detail=f"errored: status={result.status} "
                       f"error={result.error}",
                latency_ms=latency_ms, status="errored")
        return result

    def _result(self, mission_result: Any, decision: dict[str, Any]) -> TrainingJobResult:
        mission = self.store.get(mission_result.mission_id)
        pipeline = mission.state.get("pipeline") or {}
        deep = pipeline.get("deep_eval") or {}
        gate_passed = pipeline.get("gate_passed")
        promoted = bool(pipeline.get("promoted"))
        forced = bool(pipeline.get("forced_promotion"))
        return TrainingJobResult(
            status=mission_result.status,
            mission_id=mission_result.mission_id,
            run_id=str(pipeline.get("run_id") or ""),
            dataset_id=str(pipeline.get("train_dataset_id") or pipeline.get("raw_dataset_id") or ""),
            promoted=promoted,
            decision=decision,
            steps=[step.to_dict() for step in mission_result.steps],
            error=mission_result.error,
            verification=verification_summary(
                gate_passed=gate_passed, deep_eval=deep,
                promoted=promoted, forced=forced),
            deep_eval=deep,
        )


AutomaticTrainingJob = SelfImprovementJob


def _dir_has_artifact(model_dir: Path) -> bool:
    """True when a trained model has been persisted into ``model_dir``.

    The native backend writes ``model.json``; external backends write a PEFT
    adapter directory, a tokenizer, or a GGUF.  Any non-empty directory
    counts, which keeps crash-resume from retraining a run that already
    produced an artifact.
    """
    if not model_dir.is_dir():
        return False
    return any(model_dir.iterdir())


def _pipeline_plan() -> list[dict[str, Any]]:
    # Dependency-ordered stages: each step consumes the previous
    # step's checkpointed state (raw -> train/eval -> run -> gate
    # -> promotion), so the plan declares the chain honestly.
    # With empty depends_on the runner's parallel batch execution
    # races curate/train against collect's state writes.
    return [
        {"name": name, "goal": f"{name} training pipeline stage",
         "role": "training", "kind": "cpu",
         "depends_on": [PIPELINE_STEPS[i - 1]] if i else []}
        for i, name in enumerate(PIPELINE_STEPS)
    ]
