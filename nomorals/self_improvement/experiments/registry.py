"""Experiment-registry department: lineage for every training run.

The pipeline trains and promotes; until now the *experiment*
record — which dataset, which parameters, which seed, which
parent run, what measured result — lived scattered across mission
state and run metadata.  This registry is the durable experiment
ledger: experiments with runs, full lineage (dataset id/hash,
params, seed, parent), champion/challenger comparison on a named
metric, and best-run queries.  Atomic-write JSON with schema
version, v0 migration, and corrupt-file quarantine + rebuild
(recovery reported, never silent) — the same state contract as
the rest of the corporation.

Honesty: a run with no measured metric is ``unverified`` and can
never become champion by default; the owner may force a champion
(``force=True``) and that force is recorded, never flattered as
a measured win.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

__all__ = [
    "REGISTRY_SCHEMA",
    "Experiment",
    "ExperimentRegistry",
    "ExperimentRun",
]

REGISTRY_SCHEMA = 1
RUN_STATUSES = ("pending", "running", "completed", "failed",
                "skipped")


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome("self_improvement", action, success,
                       detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


@dataclass
class ExperimentRun:
    """One measured (or honestly unmeasured) experiment run."""

    run_id: str
    experiment: str
    params: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    dataset_id: str = ""
    dataset_hash: str = ""
    seed: Optional[int] = None
    parent_run_id: str = ""
    status: str = "pending"
    verified: bool = False
    error: str = ""
    created_at_s: float = field(default_factory=time.time)
    finished_at_s: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable run record."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExperimentRun":
        """Rebuild from a stored record, tolerating extra keys."""
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Experiment:
    """A named experiment: objective metric + champion pointer."""

    name: str
    metric: str = "score"
    maximize: bool = True
    champion_run_id: str = ""
    champion_forced: bool = False
    created_at_s: float = field(default_factory=time.time)
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable experiment record."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Experiment":
        """Rebuild from a stored record, tolerating extra keys."""
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


class ExperimentRegistry:
    """Durable experiment ledger (atomic JSON, schema, recovery)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._experiments: dict[str, Experiment] = {}
        self._runs: dict[str, ExperimentRun] = {}
        self.recovery: list[str] = []
        self._load()

    # -- persistence --------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            quarantine = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                self.path.rename(quarantine)
            except OSError:
                pass
            self.recovery.append(
                f"corrupt registry quarantined to {quarantine.name}: "
                f"{exc}; rebuilt empty")
            _record("experiment_registry_recover", False,
                    detail=self.recovery[-1], status="errored")
            return
        if isinstance(raw, list):  # v0: bare run list
            for row in raw:
                if isinstance(row, dict) and row.get("run_id"):
                    run = ExperimentRun.from_dict(row)
                    self._runs[run.run_id] = run
                    self._experiments.setdefault(
                        run.experiment,
                        Experiment(name=run.experiment))
            self.recovery.append(
                f"migrated v0 registry ({len(self._runs)} runs) "
                f"to schema {REGISTRY_SCHEMA}")
            self._save_locked()
            return
        if isinstance(raw, dict):
            for row in raw.get("experiments") or []:
                exp = Experiment.from_dict(row)
                self._experiments[exp.name] = exp
            for row in raw.get("runs") or []:
                run = ExperimentRun.from_dict(row)
                self._runs[run.run_id] = run

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": REGISTRY_SCHEMA,
            "experiments": [e.to_dict() for e in
                            self._experiments.values()],
            "runs": [r.to_dict() for r in self._runs.values()],
        }
        tmp = self.path.with_name(f"{self.path.name}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.path)  # atomic write

    # -- experiments / runs ---------------------------------------------
    def create_experiment(self, name: str, *, metric: str = "score",
                          maximize: bool = True,
                          description: str = "") -> Experiment:
        """Create (or return) a named experiment."""
        with self._lock:
            existing = self._experiments.get(name)
            if existing is not None:
                return existing
            experiment = Experiment(name=name, metric=metric,
                                    maximize=maximize,
                                    description=description)
            self._experiments[name] = experiment
            self._save_locked()
            return experiment

    def start_run(self, experiment: str, *,
                  params: Optional[dict[str, Any]] = None,
                  dataset_id: str = "", dataset_hash: str = "",
                  seed: Optional[int] = None,
                  parent_run_id: str = "") -> ExperimentRun:
        """Open a run with full lineage; status ``running``."""
        self.create_experiment(experiment)
        run = ExperimentRun(
            run_id=uuid.uuid4().hex[:16], experiment=experiment,
            params=dict(params or {}), dataset_id=dataset_id,
            dataset_hash=dataset_hash, seed=seed,
            parent_run_id=parent_run_id, status="running")
        with self._lock:
            self._runs[run.run_id] = run
            self._save_locked()
        return run

    def finish_run(self, run_id: str, *,
                   metrics: Optional[dict[str, float]] = None,
                   error: str = "") -> ExperimentRun:
        """Close a run: measured metrics verify it; error fails it.

        A run finished with no metrics and no error is
        ``completed`` but ``verified=False`` — never flattered.
        """
        with self._lock:
            run = self._runs[run_id]
            run.metrics = {k: float(v)
                           for k, v in (metrics or {}).items()}
            run.error = error
            run.finished_at_s = time.time()
            if error:
                run.status = "failed"
                run.verified = False
            else:
                run.status = "completed"
                run.verified = bool(run.metrics)
            self._save_locked()
        _record("experiment_run", run.status == "completed"
                and run.verified,
                detail=f"{run.experiment}/{run_id} "
                       f"status={run.status} "
                       f"verified={run.verified}",
                status=None if run.status == "completed"
                else "errored")
        return run

    def get_run(self, run_id: str) -> Optional[ExperimentRun]:
        """Look up a run by id."""
        with self._lock:
            return self._runs.get(run_id)

    def runs(self, experiment: str = "") -> list[ExperimentRun]:
        """All runs (optionally one experiment), oldest first."""
        with self._lock:
            rows = [r for r in self._runs.values()
                    if not experiment or r.experiment == experiment]
        return sorted(rows, key=lambda r: r.created_at_s)

    def lineage(self, run_id: str) -> list[ExperimentRun]:
        """Ancestor chain root-first (cycle-safe)."""
        chain: list[ExperimentRun] = []
        seen: set[str] = set()
        current = self.get_run(run_id)
        while current is not None and current.run_id not in seen:
            seen.add(current.run_id)
            chain.append(current)
            current = (self.get_run(current.parent_run_id)
                       if current.parent_run_id else None)
        return list(reversed(chain))

    # -- champion / challenger -------------------------------------------
    def best_run(self, experiment: str) -> Optional[ExperimentRun]:
        """Best verified completed run on the experiment metric."""
        exp = self._experiments.get(experiment)
        if exp is None:
            return None
        candidates = [r for r in self.runs(experiment)
                      if r.status == "completed" and r.verified
                      and exp.metric in r.metrics]
        if not candidates:
            return None
        return (max if exp.maximize else min)(
            candidates, key=lambda r: r.metrics[exp.metric])

    def compare(self, experiment: str, challenger_run_id: str
                ) -> dict[str, Any]:
        """Champion vs challenger on the metric, honestly labelled."""
        exp = self._experiments.get(experiment)
        challenger = self.get_run(challenger_run_id)
        if exp is None or challenger is None:
            return {"ok": False, "error": "unknown experiment/run"}
        champion = (self.get_run(exp.champion_run_id)
                    if exp.champion_run_id else None)
        metric = exp.metric
        result: dict[str, Any] = {
            "experiment": experiment, "metric": metric,
            "maximize": exp.maximize,
            "champion": champion.to_dict() if champion else None,
            "challenger": challenger.to_dict(),
            "challenger_verified": challenger.verified
            and metric in challenger.metrics,
        }
        if not result["challenger_verified"]:
            result.update(verdict="unverified",
                          detail="challenger has no measured "
                                 f"{metric}; never a win")
            return result
        if champion is None or metric not in champion.metrics:
            result.update(verdict="challenger_wins",
                          detail="no measured champion")
            return result
        delta = challenger.metrics[metric] - champion.metrics[metric]
        if not exp.maximize:
            delta = -delta
        result["delta"] = delta
        result["verdict"] = ("challenger_wins" if delta > 0 else
                             "champion_holds" if delta < 0 else "tie")
        return result

    def crown_champion(self, experiment: str, run_id: str, *,
                       force: bool = False) -> dict[str, Any]:
        """Crown a champion: measured win, or recorded owner force."""
        verdict = self.compare(experiment, run_id)
        if not verdict.get("ok", True) and "error" in verdict:
            return verdict
        wins = verdict.get("verdict") in ("challenger_wins", "tie")
        if not wins and not force:
            _record("experiment_champion", False,
                    detail=f"{experiment}/{run_id} "
                           f"{verdict.get('verdict')}",
                    status="denied")
            return {**verdict, "crowned": False}
        with self._lock:
            exp = self._experiments[experiment]
            exp.champion_run_id = run_id
            exp.champion_forced = bool(force and not wins)
            self._save_locked()
        _record("experiment_champion", wins,
                detail=f"{experiment} champion={run_id} "
                       f"forced={exp.champion_forced}",
                status=None if wins else "denied")
        return {**verdict, "crowned": True,
                "forced": exp.champion_forced}

    def stats(self) -> dict[str, Any]:
        """Registry status: counts, champions, recovery."""
        with self._lock:
            return {
                "path": str(self.path), "schema": REGISTRY_SCHEMA,
                "experiments": {
                    name: {"metric": e.metric,
                           "champion_run_id": e.champion_run_id,
                           "champion_forced": e.champion_forced}
                    for name, e in self._experiments.items()},
                "runs": len(self._runs),
                "verified_runs": sum(1 for r in self._runs.values()
                                     if r.verified),
                "failed_runs": sum(1 for r in self._runs.values()
                                   if r.status == "failed"),
                "recovery": list(self.recovery),
            }
