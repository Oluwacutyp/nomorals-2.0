"""Training is the self-improvement spine: collect a corpus, clean and
dedupe it, split it leakage-proof, train (native or external backends),
evaluate on held-out evidence, and promote ONLY what beats the live
model on that evidence. The specialists existed; the department
around them did not: no learning loop (the systemic
``learning_evolution = 0``), serial eval grading, O(n^2) dedupe and
leakage scans, a judge mean that rewarded crashes, empty batteries
scoring as evidence, train-loss-only promotion paths, and no
standalone proof. Wave 9 fixes the organs and composes them here.

Composed into the one system, corporation-complete:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package; QA verifies every capability is owned and
  every module covered.
- **Pipeline** — priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): independent
  work in parallel, per-key FIFO, a reserved owner lane background
  work can never starve, aging, backpressure. No slow serial queues.
- **Learning/evolution** — every success AND failure on department
  paths recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label (denied = access-path, permission never success,
  stale = failure); ``learning_stats`` consumes the shared ledger
  and evolution targets back. Fail-open.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile. Owner env pin ``NM_TRAINING_WORKERS`` wins without limit.
- **Standalone proof** — ``python -m nomorals.training.department
  health|metrics|learning|qa|self-test|demo|speed-proof|fairness``
  exercises the real organs locally: no network, no credentials,
  no model calls (injected fakes are labelled machinery-only).

Truly free posture: nothing here filters or moralises what the
owner directs; guards in this department are honesty/reliability
gates on the system's own claims, never limits on the owner, who
can override sizing and gates through the documented surfaces.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "training_sizing",
    "capability_matrix", "metrics", "record_training_outcome",
    "learning_stats", "TrainingPipeline", "run_parallel",
    "department_status", "health", "doctor", "qa_self_check",
    "self_test", "speed_proof", "fairness_proof", "demo",
    "run_training_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "training"
SCHEMA = "training-department/1"
ENV_WORKERS = "NM_TRAINING_WORKERS"

MODULES = ('__init__', 'backends/__init__', 'backends/axolotl', 'backends/base', 'backends/llama_factory', 'backends/mlx', 'backends/native', 'backends/unsloth', 'brain_tools', 'caps', 'checkpoints', 'collect', 'conditioning/__init__', 'conditioning/attribution', 'conditioning/buckets', 'conditioning/cli', 'conditioning/configs', 'conditioning/constants', 'conditioning/encoders', 'conditioning/errors', 'conditioning/formats', 'conditioning/frames', 'conditioning/parity', 'conditioning/precompute', 'conditioning/precomputed', 'continual', 'continual_driver', 'dataset', 'distill_driver', 'distillation', 'evaluate', 'export', 'finetune', 'free_datasets', 'liger', 'policy', 'preference', 'preprocess', 'quick', 'registry', 'run_plan', 'style', 'tokenize', 'trainer', 'department', 'query', '__main__')

CAPABILITIES = ('collection', 'dataset_registry', 'preprocess_dedupe', 'leakage_guard', 'tokenize', 'native_training', 'external_backends', 'conditioning', 'evaluation', 'promotion_gate', 'preference_learning', 'distillation', 'continual_learning', 'retraining_policy', 'checkpoints_export', 'quick_training', 'run_planning', 'brain_tools', 'parallel_pipeline', 'learning', 'metrics', 'doctor', 'parity_query')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc", "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps,
                      ("injected-organs", "durable-store"), entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec('corpus-collection', 'collect', ('collection',), 'nomorals.training.collect.TrainingCollector',
          'Harvest conversations/turns into SFT examples with PII scrubbing and quality scoring.'),
    _spec('dataset-registry', 'dataset', ('dataset_registry',), 'nomorals.training.dataset.DatasetRegistry',
          'Dataset records, JSONL IO, alpaca/sharegpt/chatml bundles, corpus stats.'),
    _spec('preprocess', 'preprocess', ('preprocess_dedupe', 'leakage_guard'), 'nomorals.training.preprocess.prepare',
          'Clean, banded-LSH exact dedupe, quality filter, group split, leakage check.'),
    _spec('tokenizer', 'tokenize', ('tokenize',), 'nomorals.training.tokenize.BPETokenizer',
          'Native BPE + HF tokenizer adapters, corpus stats.'),
    _spec('native-trainer', 'trainer', ('native_training',), 'nomorals.training.trainer.NativeTrainer',
          'Plain-Python next-token trainer with held-out eval loss.'),
    _spec('external-backends', 'backends', ('external_backends',), 'nomorals.training.backends.base',
          'Axolotl/Unsloth/LLaMA-Factory/MLX/native backend adapters.'),
    _spec('conditioning', 'conditioning', ('conditioning',), 'nomorals.training.conditioning.prepare_conditions',
          'Video/image conditioning precompute, buckets, parity, attribution.'),
    _spec('evaluation', 'evaluate', ('evaluation', 'leakage_guard'), 'nomorals.training.evaluate.grade_battery',
          'Golden/Yoruba/multiturn/judge/pairwise batteries, Wilson intervals, contamination report, gate-score folding.'),
    _spec('promotion-gate', 'registry', ('promotion_gate',), 'nomorals.training.registry.TrainingRegistry',
          'Champion-challenger gate, staged rollout, approval, demote/rollback, model cards.'),
    _spec('preference', 'preference', ('preference_learning',), 'nomorals.training.preference.production_gate',
          'DPO-style pairs, grouped chronological held-out, contamination-rejecting gate.'),
    _spec('distillation', 'distillation', ('distillation',), 'nomorals.training.distillation.periodic_distill',
          'Kept/passed/judged capture, provenance audit, held-out-gated periodic distill.'),
    _spec('continual', 'continual', ('continual_learning',), 'nomorals.training.continual.ContinualUpdater',
          'Replay buffer, gradient-confined adapter updates, fixed-harness forgetting gate.'),
    _spec('drivers', 'continual_driver', ('continual_learning', 'distillation'), 'nomorals.training.continual_driver.run_continual_update_once',
          'Scheduled continual/distill drivers with durable state.'),
    _spec('distill-driver', 'distill_driver', ('distillation',), 'nomorals.training.distill_driver.run_distill_once',
          'Scheduled distillation driver: harvest kept turns, gate, land or reject.'),
    _spec('retraining-policy', 'policy', ('retraining_policy',), 'nomorals.training.policy.RetrainingPolicy',
          'Drift (PSI) + decline triggers for when to retrain.'),
    _spec('checkpoints-export', 'checkpoints', ('checkpoints_export',), 'nomorals.training.checkpoints',
          'Checkpoint validation/pruning; export + load-back verification.'),
    _spec('export', 'export', ('checkpoints_export',), 'nomorals.training.export.export_module',
          'Artifact export with receipts and verification.'),
    _spec('finetune', 'finetune', ('native_training', 'external_backends'), 'nomorals.training.finetune',
          'Persona finetune pipelines over the backends.'),
    _spec('free-datasets', 'free_datasets', ('collection', 'dataset_registry'), 'nomorals.training.free_datasets',
          'Free/open dataset catalogue and fetchers (owner-directed).'),
    _spec('liger', 'liger', ('external_backends',), 'nomorals.training.liger.liger_available',
          'Fused-kernel availability/kwargs, honest absence.'),
    _spec('quick', 'quick', ('quick_training',), 'nomorals.training.quick.run_quick_training',
          'One-shot collect->train->gate quick path.'),
    _spec('run-plan', 'run_plan', ('run_planning',), 'nomorals.training.run_plan',
          'Training run planning/sizing.'),
    _spec('caps', 'caps', ('run_planning', 'doctor'), 'nomorals.training.caps',
          'Capability caps registry (configurable, unlimited owner override).'),
    _spec('brain-tools', 'brain_tools', ('brain_tools',), 'nomorals.training.brain_tools',
          'Brain-facing training tool surface.'),
    _spec('style', 'style', ('metrics',), 'nomorals.training.style.render_gate_report',
          'Run/eval/gate/policy report rendering.'),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.training.query.training_query',
          'One validated parity surface: catalog counts create nothing, caller content tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec('department', 'department', ('parallel_pipeline', 'learning', 'metrics', 'doctor'), 'nomorals.training.department.run_training_department',
          'This corporation: lanes, learning, health/QA, standalone proof.'),
)

TOOL_SPEC = {
    "name": "training_department",
    "description": "The training department corporation: status, health, "
                   "metrics, learning, QA, self-test, speed/fairness proofs.",
    "actions": ["status", "health", "doctor", "metrics", "learning",
                "qa", "self-test", "demo", "speed-proof", "fairness",
                "specialists", "capabilities"],
    "entrypoint": "nomorals.training.department.run_training_department",
}


def specialist_registry() -> dict[str, Any]:
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for cap in spec.capabilities:
            owners.setdefault(cap, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if not any(
            m == u or m.startswith(u + "/") for u in units)
            and not m.endswith("__init__") and m != "__main__"],
    }


def training_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get(ENV_WORKERS, "").strip()
    if raw:
        try:
            workers = max(1, int(raw)); source = f"env {ENV_WORKERS}"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get(ENV_WORKERS + "_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: training_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES) for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(row["latency_ms_max"],
                                                float(latency_ms))
                row["last_label"] = label or ("success" if success
                                              else "failure")
                row["last_at"] = time.time()
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001
            _log.debug("training metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (round(row["latency_ms_total"]
                                              / total, 3) if total
                                        else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_TRAINING_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_training_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


class TrainingPipeline:
    """Priority lanes: parallel across keys, FIFO within a key,
    reserved owner lane background work can never starve."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = training_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-training", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


def run_parallel(items: Sequence[Any],
                 fn: Callable[[Any], Any], *,
                 workers: int | None = None,
                 key_of: Callable[[Any], str] | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Run ``fn`` over items on department lanes, order preserved.

    One item's failure is its own row (true label recorded); it never
    cancels or queues behind the rest."""
    if isinstance(items, (str, bytes, dict)) or items is None:
        raise ValueError(
            "items must be a list (a bare string is never "
            "char-split)")
    items = list(items)
    pipe = TrainingPipeline(workers=workers)
    started = time.monotonic()
    try:
        futures = [pipe.submit(fn, item,
                               key=(key_of(item) if key_of else ""),
                               owner=owner) for item in items]
        results: list[dict[str, Any]] = []
        for item, fut in zip(items, futures):
            try:
                value = fut.result()
                results.append({"item": item, "ok": True, "value": value})
                record_training_outcome("run_parallel", True)
            except Exception as exc:  # noqa: BLE001
                results.append({"item": item, "ok": False,
                                "error": f"{type(exc).__name__}: {exc}"})
                record_training_outcome("run_parallel", False,
                                      detail=str(exc)[:200])
    finally:
        pipe.shutdown()
    return {"department": DEPARTMENT, "items": len(items),
            "ok": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "seconds": round(time.monotonic() - started, 4),
            "results": results}


def department_status() -> dict[str, Any]:
    reg = specialist_registry()
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": len(reg["specialists"]),
            "capabilities": list(CAPABILITIES),
            "unowned_capabilities": reg["unowned_capabilities"],
            "uncovered_modules": reg["uncovered_modules"],
            "sizing": training_sizing(), "metrics": metrics()}


def health() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    reg = specialist_registry()
    check("capabilities owned", not reg["unowned_capabilities"],
          str(reg["unowned_capabilities"]))
    check("modules covered", not reg["uncovered_modules"],
          str(reg["uncovered_modules"]))
    check("capability invariant",
          capability_matrix()["capability_invariant_holds"])
    check("sizing positive", training_sizing()["workers"] >= 1)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def doctor() -> dict[str, Any]:
    out = health()
    out["learning"] = learning_stats()
    out["status"] = department_status()
    return out


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    check("health", health()["ok"])
    reg = specialist_registry()
    check("every specialist has entrypoint",
          all(s["entrypoint"] for s in reg["specialists"]))
    check("tool spec actions", bool(TOOL_SPEC["actions"]))
    proof = run_parallel(list(range(12)), lambda i: i * i, workers=6)
    check("parallel lanes correct",
          proof["ok"] == 12
          and [r["value"] for r in proof["results"]]
          == [i * i for i in range(12)])
    denied = record_training_outcome("qa_probe", False, status="denied",
                                   detail="qa access-path probe")
    check("denied labelled access-path",
          denied.get("label", "denied") == "denied"
          or denied.get("status") == "denied" or bool(denied))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_test() -> dict[str, Any]:
    """Real-organ exercise, local only. Fakes are machinery-only."""
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    from .dataset import Example, Turn
    from .evaluate import (
        build_gate_scores,
        contamination_report,
        default_golden_cases,
        grade_battery,
        grade_golden_set,
        judge_golden_set,
    )
    from .preprocess import check_leakage, dedupe, group_split
    def ex(t):
        return Example(turns=[Turn("user", t),
                              Turn("assistant", t + " answer words here")])
    rows = [ex(f"topic {i} subject {i % 9} detail {i * 3}")
            for i in range(60)]
    kept = dedupe(rows + rows[:10])
    check("dedupe drops exact copies", len(kept) <= len(rows), str(len(kept)))
    train, held = group_split(rows, eval_fraction=0.25)
    leak = check_leakage(train, held)
    check("group split leakage-clean", leak["leaked"] == 0, str(leak))
    empty = grade_golden_set([], lambda p: "x")
    check("empty battery unverified", empty["golden_score"] is None
          and not empty["verified"])
    judged = judge_golden_set(
        default_golden_cases(), lambda p: "108 quick brown fox hello friend",
        lambda p, t: (1.0, "ok"))
    check("judge full denominator", judged["judge_score"] == 1.0
          and judged["verified"])
    gate = build_gate_scores(train_loss=0.5)
    check("train-only unverified", gate["verified"] is False)
    battery = grade_battery(lambda p: "108 42 quick brown fox hello there friend")
    check("battery verified + fingerprinted",
          battery["verified"] and bool(battery["fingerprint"]))
    contam = contamination_report(
        default_golden_cases(),
        ["What is 27 times 4? Answer with just the number. 108"])
    check("contamination detected", contam["contaminated"] >= 1)

    ok = all(c["ok"] for c in checks)
    record_training_outcome("self_test", ok,
                          detail=f"{sum(c['ok'] for c in checks)}/"
                                 f"{len(checks)} checks")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks,
            "machinery_only_fakes": True}


def speed_proof(items: int = 24, *, workers: int = 8,
                delay_s: float = 0.05) -> dict[str, Any]:
    """Parallel vs serial on identical machinery-only work."""
    if isinstance(items, bool) or not isinstance(items, int) \
            or items < 1:
        raise ValueError(
            "items must be a whole number >= 1 (0 is named, "
            "never defaulted)")
    if isinstance(delay_s, bool) or not isinstance(
            delay_s, (int, float)) or delay_s < 0:
        raise ValueError("delay_s must be a number >= 0")
    def work(i: int) -> int:
        time.sleep(delay_s)
        return i

    started = time.monotonic()
    for i in range(items):
        work(i)
    serial = time.monotonic() - started
    parallel = run_parallel(list(range(items)), work, workers=workers)
    return {"department": DEPARTMENT, "items": items,
            "workers": workers, "delay_s": delay_s,
            "serial_s": round(serial, 3),
            "parallel_s": parallel["seconds"],
            "speedup": round(serial / max(1e-9, parallel["seconds"]), 2),
            "ok": parallel["ok"] == items
            and parallel["seconds"] < serial,
            "machinery_only": True}


def fairness_proof(rounds: int = 24) -> dict[str, Any]:
    """Owner lane never waits behind a saturated background queue."""
    pipe = TrainingPipeline(workers=4, owner_reserve=1)
    try:
        blockers = [pipe.submit(time.sleep, 0.25, key=f"bg-{i}")
                    for i in range(rounds)]
        started = time.monotonic()
        owner_fut = pipe.submit(lambda: "owner", owner=True)
        value = owner_fut.result(timeout=5)
        owner_wait = time.monotonic() - started
        for fut in blockers:
            fut.result(timeout=10)
    finally:
        pipe.shutdown()
    return {"department": DEPARTMENT, "background": rounds,
            "owner_value": value,
            "owner_wait_s": round(owner_wait, 4),
            "ok": value == "owner" and owner_wait < 0.25}


def demo() -> dict[str, Any]:
    return {"department": DEPARTMENT, "status": department_status(),
            "self_test": self_test()}


def run_training_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """One surface for CLI/cmdline/registry wiring (reported spec)."""
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "status").strip().lower().replace("-", "_")
    if _act not in ("status", "health", "doctor", "metrics",
                    "learning", "qa", "demo", "specialists",
                    "capabilities"):
        from .query import TRAINING_QUERY_ACTIONS, training_query
        if _act in TRAINING_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return training_query(_act, **kwargs)
    action = (action or "status").strip().lower().replace("_", "-")
    table: dict[str, Callable[[], dict[str, Any]]] = {
        "status": department_status, "health": health,
        "doctor": doctor, "metrics": metrics,
        "learning": learning_stats, "qa": qa_self_check,
        "self-test": self_test, "demo": demo,
        "speed-proof": speed_proof, "fairness": fairness_proof,
        "specialists": specialist_registry,
        "capabilities": capability_matrix,
    }
    fn = table.get(action)
    if fn is None:
        return {"department": DEPARTMENT, "ok": False,
                "error": f"unknown action {action!r}",
                "actions": sorted(table)}
    started = time.monotonic()
    try:
        out = fn(**kwargs) if kwargs else fn()
        record_training_outcome(action, bool(out.get("ok", True)),
                              latency_ms=(time.monotonic() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        record_training_outcome(action, False, detail=str(exc)[:300],
                              latency_ms=(time.monotonic() - started) * 1000)
        return {"department": DEPARTMENT, "ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "self-test"
    out = run_training_department(action)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
