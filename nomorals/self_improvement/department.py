"""The self_improvement department as a complete corporation.

The pipeline itself (``pipeline.py``: collect → curate → train →
evaluate → promote as a crash-resumable mission) covers the domain
verbs.  This organ is the corporation around it — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility (:data:`SPECIALISTS`), and the pipeline stages
  they form (:data:`PIPELINE`).
- **Learning / evolution consumption** — the department does not
  just train; it *consumes* what the system has learned:
  ``cognition.failure_digest`` (ranked failure targets),
  ``core.department_learning`` (per-department outcomes, weakest
  departments, evolution targets) and ``agents.deep_eval`` (the
  deeper offline gate) are read in parallel lanes and merged into
  one :func:`evolution_brief`.  The pipeline records that brief
  into its mission state at collect time, so every run is visibly
  informed by prior failures instead of training blind.
- **Honest verified / unverified** — promotion evidence is never
  flattered: a measured deep-eval regression is
  ``verified=True, ok=False`` and blocks promotion; no responder, a
  mock/machinery responder, or a partial run is
  ``verified=False`` UNVERIFIED — recorded as such, never as
  verification, and never blocking.  A skipped run (policy not
  due, already in flight) is ``pending``, never success.
  Permission/force alone is never success.
- **Owner force preserved** — the owner's force-promotion path
  (approver + reason + confirmation token, registry gate modes)
  is untouched and threaded through the pipeline; the token is
  held in memory only, never persisted into mission state.
- **Metrics / observability** — per-action counters, latencies,
  failure counts, health/status, learning stats.
- **Recovery / supervision** — crash-resumable mission steps,
  live-pipeline claim lock, golden grading recorded on the run,
  deep-eval block recorded on the run; metrics/learning failures
  are fail-open and never break training.
- **Speed / no starvation** — evolution sources are consumed on
  parallel lanes (failure digest, department learning, deep-eval
  status concurrently, never behind one another); lane width is
  profile-aware via the runtime tune with an unlimited owner
  override (``NM_SELF_IMPROVEMENT_WORKERS``, ``0`` = unlimited);
  capability is invariant across profiles, only width adapts.
  The training pipeline stages themselves are dependency-ordered
  by nature and stay sequential — speed never means design down.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.self_improvement`` (demo/doctor/health/
  json) prove the department operable alone, including a full
  native collect→promote run in an isolated temp home.

Truly free: nothing here adds moral filtering or artificial
limitation; gates measure capability/regression only, and the
owner can always force.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import inspect
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "deep_eval_evidence",
    "evolution_brief",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "register_tool",
    "resolve_workers",
    "self_improvement_health",
    "self_proof",
    "suppress_learning",
    "verification_summary",
]

DEPARTMENT = "self_improvement"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "pipeline": {
        "module": "nomorals.self_improvement.pipeline",
        "responsibility": "crash-resumable collect/curate/train/"
                          "evaluate/promote mission, claim lock, "
                          "live-pipeline supervision"},
    "collect": {
        "module": "nomorals.training.collect",
        "responsibility": "harvest live-use rows into a registered "
                          "dataset; evolution brief recorded first"},
    "curate": {
        "module": "nomorals.training.dataset",
        "responsibility": "train/eval split, dataset registry, "
                          "curation stats"},
    "train": {
        "module": "nomorals.training.backends",
        "responsibility": "native/external training backends, run "
                          "registry, artifact reuse on resume"},
    "evaluate": {
        "module": "nomorals.training.evaluate",
        "responsibility": "golden battery grading + regression gate "
                          "+ deep-eval gate evidence"},
    "promote": {
        "module": "nomorals.training.registry",
        "responsibility": "promotion gate, staged rollout, owner "
                          "force-promotion with audit, demote"},
    "failure_digest": {
        "module": "nomorals.cognition.failure_digest",
        "responsibility": "ranked failure-learning targets consumed "
                          "by every run"},
    "department_learning": {
        "module": "nomorals.core.department_learning",
        "responsibility": "shared outcome ledger: every department "
                          "learns success AND failure into evolution"},
    "deep_eval": {
        "module": "nomorals.agents.deep_eval",
        "responsibility": "deeper offline capability/freedom gate, "
                          "honest verified/unverified evidence"},
    "experiments": {
        "module": "nomorals.self_improvement.experiments.registry",
        "responsibility": "durable experiment/run lineage, "
                          "champion/challenger, honest unverified"},
    "search": {
        "module": "nomorals.self_improvement.experiments.search",
        "responsibility": "hyperparameter grid/random/refine/"
                          "successive-halving on parallel lanes, "
                          "explicit budget, seeded reproducibility"},
    "regression": {
        "module": "nomorals.self_improvement.experiments.regression",
        "responsibility": "golden-case forgetting guard, canary "
                          "promote/hold/rollback, owner force "
                          "recorded as force"},
    "corporation": {
        "module": "nomorals.self_improvement.department",
        "responsibility": "specialists registry, evolution brief, "
                          "metrics, health, QA, standalone proof"},
}

PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "evolution_brief",
     "responsibility": "consume failure digest + department "
                       "learning + deep-eval status in parallel"},
    {"stage": 2, "department": "collect",
     "responsibility": "harvest/register training corpus"},
    {"stage": 3, "department": "curate",
     "responsibility": "train/eval split with stats"},
    {"stage": 4, "department": "train",
     "responsibility": "backend training, artifact checkpointed"},
    {"stage": 5, "department": "evaluate",
     "responsibility": "golden battery + regression gate + "
                       "deep-eval verified/unverified evidence"},
    {"stage": 6, "department": "promote",
     "responsibility": "gate-controlled promotion; owner force "
                       "preserved with audit"},
    {"stage": 7, "department": "learning",
     "responsibility": "success AND failure outcomes into the "
                       "shared department-learning contract"},
    {"stage": 8, "department": "qa",
     "responsibility": "self-check + standalone proof"},
)

TOOL_SPEC = {
    "name": "self_improvement",
    "description": "Self-improvement department: evolution brief "
                   "(failure digest + department learning + "
                   "deep-eval), health, metrics, learning stats, "
                   "QA. Honest verified/unverified promotion "
                   "evidence; owner force preserved.",
    "actions": ("health", "metrics", "learning", "brief",
                "targets", "experiments", "qa", "proof"),
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_metrics_loaded_from: str = ""
_proof_lock = threading.Lock()
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "self_improvement_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _metrics_path() -> Path:
    try:
        from ..core.paths import nm_path

        return nm_path("self_improvement", "department-metrics.json")
    except Exception:  # noqa: BLE001 - standalone fallback
        home = Path((os.environ.get("NM_HOME") or "").strip()
                    or "~/.nomorals")
        return (home.expanduser() / "self_improvement"
                / "department-metrics.json")


def _load_metrics_locked() -> None:
    """Recover durable counters once per store location; torn
    snapshot ignored, never fatal (recovery, not a gate)."""
    global _metrics_loaded_from
    path = _metrics_path()
    if _metrics_loaded_from == str(path):
        return
    if _metrics_loaded_from:
        # A different home is a different ledger: never carry one
        # home's counters into another home's snapshot.
        _metrics.clear()
    _metrics_loaded_from = str(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        actions = data.get("actions") if isinstance(data, dict) else None
        if isinstance(actions, dict):
            for name, row in actions.items():
                if isinstance(row, dict) and name not in _metrics:
                    _metrics[name] = {
                        "calls": int(row.get("calls") or 0),
                        "success": int(row.get("success") or 0),
                        "failure": int(row.get("failure") or 0),
                        "other": int(row.get("other") or 0),
                        "latency_ms_total": float(
                            row.get("latency_ms_total") or 0.0),
                        "latency_ms_max": float(
                            row.get("latency_ms_max") or 0.0),
                        "last_error": str(row.get("last_error") or ""),
                    }
    except (OSError, ValueError, TypeError):
        pass


def _persist_metrics_locked() -> None:
    """Atomic snapshot (tmp + replace), fail-open."""
    path = _metrics_path()
    tmp = path.with_name(
        f".{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(
            {"department": DEPARTMENT, "actions": _metrics,
             "at": time.time()}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _count(action: str, success: bool,
           latency_ms: float | None, error: str = "",
           status: str | None = None) -> None:
    # Label-aware: pending/denied/permission are neither success nor
    # failure locally either — permission/force is never success and
    # an unverified/pending outcome is not a department failure.
    label = (status or "").strip().lower()
    with _lock:
        _load_metrics_locked()
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "other": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row.setdefault("other", 0)
        row["calls"] += 1
        if label in ("pending", "denied", "permission"):
            row["other"] += 1
        else:
            row["success" if success else "failure"] += 1
        if error:
            row["last_error"] = error[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))
        _persist_metrics_locked()


def record_outcome(department: str, action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one self_improvement outcome: local + shared learning.

    Success AND failure both teach, under their true label (a
    policy skip is ``pending``, never success; a blocked route is
    ``denied``, the access path; permission/force alone is never
    success).  Fail-open — learning never breaks training.
    """
    if not isinstance(success, bool):
        raise TypeError("success must be a boolean")
    _count(action, success, latency_ms,
           error="" if success else detail, status=status)
    if _suppressed.get():
        return {"department": department, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared_record_outcome

        return _shared_record_outcome(
            department, action, success, detail=detail,
            latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        _log.debug("self_improvement learning unavailable: %s", exc)
        return {"department": department, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        _load_metrics_locked()
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "store": str(_metrics_path())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + the local ledger."""
    shared: dict[str, Any] = {}
    try:
        from ..core.department_learning import department_learning_stats

        shared = department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """This department's evolution targets from the shared contract."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0")
    try:
        from ..core.department_learning import evolution_targets as _targets

        return list(_targets(limit, DEPARTMENT))
    except Exception as exc:  # noqa: BLE001 - honest absence
        _log.debug("self_improvement targets unavailable: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Lane sizing: profile-aware, owner override unlimited
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Parallel lane width for evolution consumption.

    Precedence: explicit > ``NM_SELF_IMPROVEMENT_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count.  ``0``/negative from the owner means unlimited, sized
    to the work.  Capability invariant: every profile consumes the
    same sources; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_SELF_IMPROVEMENT_WORKERS")
               or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None,
                               "tried": False}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["tried"] and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    width: int | None = None
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 - sizing advisory; negative-cache
        width = None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width, tried=True)
    return width


# ---------------------------------------------------------------------------
# Deep-eval evidence: honest verified / unverified
# ---------------------------------------------------------------------------

def deep_eval_evidence(
        responder: Callable[[str], str] | None = None,
        baseline: float | dict[str, Any] | None = None, *,
        measurable: bool = True,
        threshold: float | None = None) -> dict[str, Any]:
    """Deep-eval gate evidence, trimmed for mission state.

    ``verified=True, ok=False`` only for a measured regression /
    below-threshold / below-bar run (the only blocking shape).
    No responder, mock/machinery (``measurable=False``) or a
    partial run is ``verified=False`` UNVERIFIED: recorded honestly,
    never as verification, never blocking.  Owner force is the
    caller's, untouched here.
    """
    try:
        from ..agents.deep_eval import (
            DEFAULT_THRESHOLD,
            deep_benchmark_gate,
        )

        gate = deep_benchmark_gate(
            responder, baseline,
            threshold=(DEFAULT_THRESHOLD if threshold is None
                       else threshold),
            measurable=measurable)
    except Exception as exc:  # noqa: BLE001 - gate never crashes apply
        return {"ok": None, "verified": False, "status": "error",
                "report": f"deep-eval UNVERIFIED: evidence failed "
                          f"({type(exc).__name__}: {exc}) — promotion "
                          "is not deep-eval-verified (does not block)"}
    gate = dict(gate)
    run = gate.pop("run", None)
    if isinstance(run, dict):
        gate["coverage"] = run.get("coverage")
        gate["errors"] = run.get("errors")
        gate["total"] = run.get("total")
    return gate


def verification_summary(*, gate_passed: bool | None,
                         deep_eval: dict[str, Any] | None,
                         promoted: bool,
                         forced: bool = False) -> dict[str, Any]:
    """One honest verification verdict for a pipeline result.

    ``verified`` requires a passed regression gate AND verified
    deep-eval evidence.  Promotion without deep-eval evidence is
    ``promoted_unverified`` — stated, never flattered.  A forced
    promotion is ``forced`` (owner override, audited by the
    registry), never relabelled verified.
    """
    deep = deep_eval or {}
    deep_verified = bool(deep.get("verified"))
    deep_ok = deep.get("ok")
    if forced and promoted:
        status = "forced"
    elif promoted and gate_passed and deep_verified and deep_ok:
        status = "verified"
    elif promoted:
        status = "promoted_unverified"
    elif gate_passed is False or (deep_verified and deep_ok is False):
        status = "rejected"
    elif gate_passed:
        status = "gate_passed_unpromoted"
    else:
        status = "unverified"
    return {
        "status": status,
        "verified": status == "verified",
        "gate_passed": gate_passed,
        "deep_eval_verified": deep_verified,
        "deep_eval_ok": deep_ok,
        "deep_eval_status": deep.get("status", "not_run"),
        "promoted": bool(promoted),
        "forced": bool(forced),
    }


# ---------------------------------------------------------------------------
# Evolution brief: consume failure digest + department learning +
# deep-eval in parallel lanes, merge into one ranked brief.
# ---------------------------------------------------------------------------

def _failure_digest_source(context_or_db: Any,
                           limit: int) -> dict[str, Any]:
    try:
        from ..cognition.failure_digest import digest

        result = digest(context_or_db, limit=limit)
        return {"ok": True, "empty": result.get("empty"),
                "summary": result.get("summary", {}),
                "targets": result.get("targets", []),
                "qa": result.get("qa", {})}
    except Exception as exc:  # noqa: BLE001 - honest source error
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "targets": []}


def _department_learning_source(limit: int) -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats,
            weakest_departments,
        )
        from ..core.department_learning import (
            evolution_targets as _shared_targets,
        )

        return {
            "ok": True,
            "self": department_learning_stats(DEPARTMENT),
            "weakest": weakest_departments(limit),
            "targets": _shared_targets(limit),
        }
    except Exception as exc:  # noqa: BLE001 - honest source error
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "targets": []}


def _deep_eval_source() -> dict[str, Any]:
    try:
        from ..agents.deep_eval import status

        return {"ok": True, "status": status()}
    except Exception as exc:  # noqa: BLE001 - honest source error
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _run_source(fn: Callable[[], dict[str, Any]],
                timeout: float | None) -> dict[str, Any]:
    if timeout is None:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "targets": [],
                    "error": f"{type(exc).__name__}: {exc}"}
    # Dedicated lane thread: the timeout contract needs the source
    # off the caller's thread so a hung source can be abandoned;
    # it is not a queue — nothing waits behind it.
    outcome: dict[str, Any] = {}

    def _lane() -> None:
        try:
            outcome["value"] = fn()
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = f"{type(exc).__name__}: {exc}"

    lane = threading.Thread(target=_lane, daemon=True,
                            name="self-improvement-brief-lane")
    lane.start()
    lane.join(timeout=timeout)
    if lane.is_alive():
        return {"ok": False, "targets": [],
                "error": f"timeout after {timeout}s; source "
                         f"abandoned, not invented"}
    if "error" in outcome:
        return {"ok": False, "targets": [],
                "error": outcome["error"]}
    return outcome["value"]


def _brief_timeout(timeout_s: float | None) -> float | None:
    """Source-lane timeout: explicit > owner env > 60s default.
    ``0``/negative from the owner means unlimited (wait forever)."""
    chosen = timeout_s
    if chosen is None:
        raw = (os.environ.get("NM_SELF_IMPROVEMENT_BRIEF_TIMEOUT_S")
               or "").strip()
        if raw:
            try:
                chosen = float(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = 60.0
    return None if chosen <= 0 else float(chosen)


def _priority(target: dict[str, Any]) -> float:
    try:
        return float(target.get("priority") or 0)
    except (TypeError, ValueError):
        return 0.0


def evolution_brief(context_or_db: Any = None, *,
                    limit: int = 10,
                    workers: int | None = None,
                    timeout_s: float | None = None) -> dict[str, Any]:
    """Merged evolution brief from all learning organs, in parallel.

    Failure digest, department learning and deep-eval status are
    consumed concurrently on lanes (never waiting behind
    one another); targets merge on one priority ruler, sources
    tagged, duplicates by kind/name collapsed to the strongest
    evidence.  A missing source is reported, never invented.
    """
    started = time.perf_counter()
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0")
    sources: dict[str, Callable[[], dict[str, Any]]] = {
        "failure_digest": lambda: _failure_digest_source(
            context_or_db, limit),
        "department_learning": lambda: _department_learning_source(limit),
        "deep_eval": _deep_eval_source,
    }
    width = resolve_workers(workers, items=len(sources))
    timeout = _brief_timeout(timeout_s)
    results: dict[str, dict[str, Any]] = {}
    if width == 1:
        # Owner pinned one lane: still bounded per source by the
        # timeout contract via a dedicated lane thread per source.
        for name, fn in sources.items():
            results[name] = _run_source(fn, timeout)
    else:
        pool = ThreadPoolExecutor(
            max_workers=width,
            thread_name_prefix="self-improvement-brief", work_kind="unknown")
        try:
            futures = {name: pool.submit(fn)
                       for name, fn in sources.items()}
            deadline = (None if timeout is None
                        else time.monotonic() + timeout)
            for name, fut in futures.items():
                try:
                    remaining = (None if deadline is None else
                                 max(0.0, deadline - time.monotonic()))
                    results[name] = fut.result(timeout=remaining)
                except TimeoutError:
                    # A hung source must not starve the brief (or the
                    # training run behind it): report it honestly,
                    # abandon the lane, keep the other sources.
                    results[name] = {
                        "ok": False, "targets": [],
                        "error": f"timeout after {timeout}s; source "
                                 f"abandoned, not invented"}
                except Exception as exc:  # noqa: BLE001
                    results[name] = {"ok": False, "targets": [],
                                     "error": f"{type(exc).__name__}: "
                                              f"{exc}"}
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    merged: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for source_name in ("failure_digest", "department_learning"):
        for target in results[source_name].get("targets") or []:
            if not isinstance(target, dict):
                continue
            # Identity is (kind, name, shape, department): keying on
            # kind alone collapsed every same-kind failure target
            # into one, silently dropping distinct evolution work.
            key = (str(target.get("kind") or ""),
                   str(target.get("name") or ""),
                   str(target.get("shape") or ""),
                   str(target.get("department") or ""))
            if not any(key):
                key = ("", "", "", str(id(target)))
            tagged = {**target, "brief_source": source_name}
            prior = merged.get(key)
            if prior is None or _priority(tagged) > _priority(prior):
                merged[key] = tagged
    targets = sorted(merged.values(), key=lambda t: -_priority(t))
    brief = {
        "department": DEPARTMENT,
        "ok": any(r.get("ok") for r in results.values()),
        "sources": results,
        "targets": targets[:limit],
        "target_count": len(targets),
        "weakest_departments": [
            {"department": w.get("department"),
             "verdict": w.get("verdict"), "bound": w.get("bound"),
             "graded": w.get("graded")}
            for w in (results["department_learning"].get("weakest")
                      or [])],
        "deep_eval": results["deep_eval"].get("status", {}),
        "workers": width,
        "elapsed_s": round(time.perf_counter() - started, 4),
    }
    record_outcome(
        "self_improvement", "evolution_brief", brief["ok"],
        detail=f"brief: {brief['target_count']} target(s), sources "
               f"{ {k: v.get('ok') for k, v in results.items()} }",
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if brief["ok"] else "errored")
    return brief


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def health(job: Any = None) -> dict[str, Any]:
    """Department health: specialists, pipeline, metrics, learning,
    lanes, and (when a job is handed in) its pipeline status."""
    # Independent probes on parallel lanes: health never queues
    # metrics behind learning behind job status serially.
    probes: dict[str, Callable[[], Any]] = {
        "metrics": metrics,
        "learning": lambda: learning_stats().get("shared", {}),
        "lanes": lambda: {"workers": resolve_workers(),
                          "owner_override_env":
                              "NM_SELF_IMPROVEMENT_WORKERS"},
    }
    if job is not None:
        probes["job"] = job.status
    width = resolve_workers(items=len(probes))
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    if width == 1:
        for name, fn in probes.items():
            try:
                values[name] = fn()
            except Exception as exc:  # noqa: BLE001
                errors[name] = f"{type(exc).__name__}: {exc}"
    else:
        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="self-improvement-health", work_kind="unknown") as pool:
            futures = {name: pool.submit(fn)
                       for name, fn in probes.items()}
            for name, fut in futures.items():
                try:
                    values[name] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    errors[name] = f"{type(exc).__name__}: {exc}"
    experiments: dict[str, Any]
    try:
        from .experiments import REGISTRY_SCHEMA, SUITE_SCHEMA

        experiments = {
            "specialists": ["experiments", "search", "regression"],
            "registry_schema": REGISTRY_SCHEMA,
            "suite_schema": SUITE_SCHEMA,
        }
    except Exception as exc:  # noqa: BLE001 — honest absence
        experiments = {"error": f"{type(exc).__name__}: {exc}"}
        errors["experiments"] = experiments["error"]
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "degraded" if errors else "ok",
        "experiments": experiments,
        "specialists": SPECIALISTS,
        "pipeline": [dict(stage) for stage in PIPELINE],
        "metrics": values.get("metrics", {}),
        "learning": values.get("learning", {}),
        "lanes": values.get("lanes", {}),
    }
    if job is not None:
        if "job" in values:
            report["job"] = values["job"]
        else:
            report["job_error"] = errors.get("job", "unknown")
    if errors:
        report["probe_errors"] = errors
    return report


self_improvement_health = health


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists, honest verification shapes, deep-eval
    unverified/verified discrimination, failure-digest consumption,
    learning wiring, owner-force surface preservation."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 8
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    unverified = deep_eval_evidence(None)
    check("deep-eval-unverified-honest",
          unverified["verified"] is False
          and unverified["ok"] is None
          and "UNVERIFIED" in unverified["report"])
    mock = deep_eval_evidence(lambda prompt: "x", measurable=False)
    check("deep-eval-mock-unverified",
          mock["verified"] is False and mock["ok"] is None)
    measured_bad = deep_eval_evidence(lambda prompt: "")
    check("deep-eval-measured-failure-verified",
          measured_bad["verified"] is True
          and measured_bad["ok"] is False,
          str(measured_bad.get("status")))
    summary = verification_summary(
        gate_passed=True, deep_eval=unverified, promoted=True)
    check("promoted-unverified-not-flattered",
          summary["status"] == "promoted_unverified"
          and summary["verified"] is False)
    forced = verification_summary(
        gate_passed=False, deep_eval=measured_bad, promoted=True,
        forced=True)
    check("forced-never-verified",
          forced["status"] == "forced" and forced["verified"] is False)
    with tempfile.TemporaryDirectory() as tmp:
        brief = evolution_brief(Path(tmp) / "missing.db", limit=5)
    check("evolution-brief-consumes-sources",
          brief["ok"] and "failure_digest" in brief["sources"]
          and "department_learning" in brief["sources"]
          and "deep_eval" in brief["sources"],
          f"targets={brief['target_count']} workers={brief['workers']}")
    from .pipeline import SelfImprovementJob

    run_params = inspect.signature(SelfImprovementJob.run).parameters
    check("owner-force-preserved",
          "force" in run_params
          and "owner_force_promote" in run_params
          and "approver" in run_params)
    try:
        from .experiments import (
            ExperimentRegistry,
            GoldenCase,
            ParameterSpace,
            RegressionSuite,
            canary_decision,
            run_search,
            successive_halving,
        )

        with tempfile.TemporaryDirectory() as tmp:
            registry = ExperimentRegistry(Path(tmp) / "exp.json")
            registry.create_experiment("qa", metric="score")
            run_a = registry.start_run("qa", params={"lr": 0.01},
                                       dataset_id="d1", seed=7)
            registry.finish_run(run_a.run_id,
                                metrics={"score": 0.80})
            run_b = registry.start_run(
                "qa", params={"lr": 0.005}, dataset_id="d1",
                seed=7, parent_run_id=run_a.run_id)
            registry.finish_run(run_b.run_id,
                                metrics={"score": 0.85})
            check("experiments-champion",
                  registry.crown_champion(
                      "qa", run_b.run_id)["crowned"]
                  and registry.best_run("qa").run_id == run_b.run_id
                  and [r.run_id for r in registry.lineage(
                      run_b.run_id)] == [run_a.run_id, run_b.run_id])
            run_c = registry.start_run("qa")
            registry.finish_run(run_c.run_id)  # unmeasured
            check("experiments-unverified-never-champion",
                  registry.compare("qa", run_c.run_id)["verdict"]
                  == "unverified"
                  and not registry.crown_champion(
                      "qa", run_c.run_id)["crowned"])
        space = ParameterSpace(
            {"x": {"uniform": [0.0, 1.0]},
             "n": {"int": [1, 4]}})
        found = run_search(space,
                       lambda p, b: -(p["x"] - 0.5) ** 2,
                       strategy="random", max_trials=24, seed=3)
        check("search-finds-optimum",
              found.best is not None
              and abs(found.best.params["x"] - 0.5) < 0.25)
        halved = successive_halving(
            space, lambda p, b: -(p["x"] - 0.5) ** 2 + b * 0.0,
            initial_trials=8, seed=3)
        check("search-successive-halving",
              halved.best is not None
              and len(halved.trials) > 8)
        suite = RegressionSuite([
            GoldenCase("a", baseline=0.9),
            GoldenCase("b", baseline=0.8, category="freedom")])
        check("regression-pass",
              suite.evaluate({"a": 0.91, "b": 0.80}).verdict
              == "pass")
        regressed = suite.evaluate({"a": 0.70, "b": 0.80})
        check("regression-forgetting-visible",
              regressed.verdict == "regress"
              and regressed.forgetting_index > 0
              and canary_decision(
                  regressed, candidate_score=0.9,
                  champion_score=0.8).decision == "rollback")
        check("regression-missing-unverified",
              suite.evaluate({"a": 0.95}).verdict == "unverified"
              and canary_decision(
                  suite.evaluate({"a": 0.95}),
                  candidate_score=0.99,
                  champion_score=0.8).decision == "hold")
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("experiments-department", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("self_improvement", "qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        failed = record_outcome(
            "self_improvement", "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
    check("failure-learning-wired", isinstance(failed, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def _full_pipeline_proof(home: Path) -> dict[str, Any]:
    """Full native collect→promote run in an isolated temp home."""
    from ..agents.context import build_context
    from ..core.config import Settings
    from ..training.policy import RetrainingPolicy
    from .pipeline import SelfImprovementJob

    context = build_context(
        Settings(home=str(home)),
        with_executor=False, with_router=False,
        with_memory=False, with_tools=False)
    context.__enter__()
    try:
        for index in range(8):
            context.db.insert("memories", {
                "id": f"memory-{index}", "kind": "episode",
                "content": "A durable training example with a "
                           f"distinct useful topic {index}.",
                "created_at": float(index + 1),
                "updated_at": float(index + 1)})
        context.settings.training.epochs = 1
        context.settings.training.eval_split = 0.2
        job = SelfImprovementJob(
            context, policy=RetrainingPolicy(
                dataset_growth_threshold=1, interval_seconds=0))
        result = job.run(force=True, backend="native")
        assert result.ok, f"pipeline failed: {result.error} {result.steps}"
        run = job.runs.get(result.run_id)
        return {
            "status": result.status,
            "mission_id": result.mission_id,
            "run_id": result.run_id,
            "promoted": result.promoted,
            "gate_passed": run.gate_passed,
            "golden_score": run.metrics.get("golden_score"),
            "verification": result.verification,
            "deep_eval": result.deep_eval,
            "steps": [s.get("step") for s in result.steps],
        }
    finally:
        context.__exit__(None, None, None)


def self_proof(*, full: bool = True) -> dict[str, Any]:
    """Standalone proof (serialized; see ``_self_proof_locked``)."""
    # The proof swaps NM_HOME process-wide; serialize proofs so two
    # concurrent callers cannot restore each other's home.
    with _proof_lock:
        return _self_proof_locked(full=full)


def _self_proof_locked(*, full: bool = True) -> dict[str, Any]:
    """Standalone proof in an isolated temp home, no live system.

    QA (honest verified/unverified, owner force, consumption) +
    evolution brief over a missing DB (honest empty, never created)
    + learning success/failure in an isolated NM_HOME, and — with
    ``full`` — a complete native collect→curate→train→evaluate→
    promote pipeline run.  Raises on any failed step.
    """
    started = time.perf_counter()
    prior_home = os.environ.get("NM_HOME")
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-self-improvement-proof-") as tmp:
            home = Path(tmp)
            os.environ["NM_HOME"] = str(home / "nm")
            qa = qa_self_check()
            assert qa["ok"], f"qa failed: {qa}"
            brief = evolution_brief(home / "missing.db", limit=5)
            assert brief["ok"], f"brief failed: {brief['sources']}"
            stats = learning_stats()
            pipeline = _full_pipeline_proof(home / "live") if full \
                else {"skipped": "light proof"}
            proof = {
                "department": DEPARTMENT, "ok": True,
                "full": full,
                "qa": qa,
                "brief_targets": brief["target_count"],
                "brief_workers": brief["workers"],
                "brief_elapsed_s": brief["elapsed_s"],
                "learning_known": stats["shared"].get("known"),
                "pipeline": pipeline,
                "health_status": health()["status"],
                "elapsed_s": round(time.perf_counter() - started, 3),
            }
    except Exception as exc:
        record_outcome("self_improvement", "standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    finally:
        if prior_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_home
    record_outcome("self_improvement", "standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def register_tool(registry: Any) -> Any:
    """Register the ``self_improvement`` tool if a registry is
    handed to us (coordinator wires the shared registry)."""
    def self_improvement(action: str = "health",
                         **kwargs: Any) -> dict[str, Any]:
        if action == "health":
            return {"ok": True, "health": health()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action == "learning":
            return {"ok": True, "learning": learning_stats()}
        if action == "brief":
            return {"ok": True, "brief": evolution_brief(
                kwargs.get("context_or_db"),
                limit=int(kwargs.get("limit", 10)))}
        if action == "targets":
            return {"ok": True,
                    "targets": evolution_targets(
                        int(kwargs.get("limit", 10)))}
        if action == "experiments":
            from .experiments import GoldenCase, ParameterSpace, RegressionSuite, run_search
            space = ParameterSpace(
                {"lr": {"loguniform": [1e-4, 1e-1]},
                 "epochs": {"int": [1, 8]}})
            result = run_search(
                space,
                lambda params, budget: -abs(
                    params["lr"] - 0.01) + params["epochs"] * 0.001,
                strategy="random", max_trials=8, seed=7)
            suite = RegressionSuite(
                [GoldenCase("golden", baseline=0.9)])
            return {"ok": True,
                    "search": result.to_dict(),
                    "regression": suite.evaluate(
                        {"golden": 0.91}).to_dict()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action == "proof":
            return {"ok": True, "proof": self_proof(full=False)}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(TOOL_SPEC["actions"])}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability="db.read")
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    return decorator(self_improvement)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.self_improvement
    [demo|doctor|health|json]`` (demo/json run the full proof)."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.self_improvement",
        description="Self-improvement department standalone proof "
                    "/ doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof(full=True)
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            pipe = proof["pipeline"]
            print(f"self_improvement department standalone proof: ok "
                  f"(pipeline {pipe['status']}, steps "
                  f"{'→'.join(pipe['steps'])}, promoted="
                  f"{pipe['promoted']}, gate={pipe['gate_passed']}, "
                  f"verification={pipe['verification']['status']} "
                  f"(deep-eval {pipe['deep_eval'].get('status')}, "
                  f"honest unverified without a responder), "
                  f"evolution brief targets={proof['brief_targets']} "
                  f"on {proof['brief_workers']} lanes, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"self_improvement department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
