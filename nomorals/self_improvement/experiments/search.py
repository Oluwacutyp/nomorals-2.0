"""Hyperparameter-search department: budgeted, parallel, honest.

Self-improvement that only ever trains one configuration is not
searching.  This department owns the search strategies around the
pipeline: grid, seeded random (uniform / log-uniform / choice /
int), local refinement around the incumbent, and successive
halving (cheap rounds prune, survivors get more budget).  Trials
evaluate on parallel lanes sized by the department's
profile-aware ``resolve_workers`` (owner override unlimited,
capability invariant); results keep trial order, one crashing
trial never sinks the search (its failure is recorded under its
true label), and the budget is explicit: ``max_trials`` /
``budget_s`` are owner-set with no ceiling (0 = unlimited).

Determinism: a seed fully determines the sampled configurations,
so a search is reproducible and auditable.
"""

from __future__ import annotations

import itertools
import math
import random
import threading
import time
from ...core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "ParameterSpace",
    "SearchResult",
    "Trial",
    "grid_configs",
    "local_refine_configs",
    "random_configs",
    "search",
    "successive_halving",
]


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
class Trial:
    """One evaluated configuration with its measured outcome."""

    index: int
    params: dict[str, Any]
    score: Optional[float] = None
    ok: bool = False
    error: str = ""
    elapsed_s: float = 0.0
    budget: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable trial record."""
        return {"index": self.index, "params": dict(self.params),
                "score": self.score, "ok": self.ok,
                "error": self.error,
                "elapsed_s": round(self.elapsed_s, 4),
                "budget": self.budget}


@dataclass
class SearchResult:
    """A finished search: every trial, the best, the budget truth."""

    trials: list[Trial] = field(default_factory=list)
    maximize: bool = True
    strategy: str = ""
    elapsed_s: float = 0.0

    @property
    def best(self) -> Optional[Trial]:
        """Best successful trial, or None (never invented)."""
        ok = [t for t in self.trials
              if t.ok and t.score is not None]
        if not ok:
            return None
        return (max if self.maximize else min)(
            ok, key=lambda t: t.score)  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable search report."""
        best = self.best
        return {"strategy": self.strategy,
                "maximize": self.maximize,
                "trials": [t.to_dict() for t in self.trials],
                "trial_count": len(self.trials),
                "failures": sum(1 for t in self.trials if not t.ok),
                "best": best.to_dict() if best else None,
                "elapsed_s": round(self.elapsed_s, 4)}


class ParameterSpace:
    """Declared search space: name -> spec dict.

    Specs: ``{"choice": [...]}``, ``{"uniform": [lo, hi]}``,
    ``{"loguniform": [lo, hi]}``, ``{"int": [lo, hi]}``,
    ``{"grid": [...]}`` (grid values; also sampled as choice).
    Unknown specs are loud errors at declaration time.
    """

    def __init__(self, specs: dict[str, dict[str, Any]]) -> None:
        for name, spec in specs.items():
            kinds = [k for k in spec
                     if k in ("choice", "uniform", "loguniform",
                              "int", "grid")]
            if len(kinds) != 1:
                raise ValueError(
                    f"parameter {name!r}: exactly one of "
                    f"choice/uniform/loguniform/int/grid required, "
                    f"got {sorted(spec)}")
            kind = kinds[0]
            values = spec[kind]
            if kind in ("uniform", "loguniform", "int"):
                lo, hi = values
                if hi < lo or (kind == "loguniform" and lo <= 0):
                    raise ValueError(
                        f"parameter {name!r}: bad range {values!r}")
            elif not values:
                raise ValueError(
                    f"parameter {name!r}: empty {kind} values")
        self.specs = dict(specs)

    def sample(self, rng: random.Random) -> dict[str, Any]:
        """One random configuration from the space."""
        config: dict[str, Any] = {}
        for name, spec in self.specs.items():
            if "choice" in spec:
                config[name] = rng.choice(list(spec["choice"]))
            elif "grid" in spec:
                config[name] = rng.choice(list(spec["grid"]))
            elif "uniform" in spec:
                lo, hi = spec["uniform"]
                config[name] = rng.uniform(lo, hi)
            elif "loguniform" in spec:
                lo, hi = spec["loguniform"]
                config[name] = math.exp(
                    rng.uniform(math.log(lo), math.log(hi)))
            else:
                lo, hi = spec["int"]
                config[name] = rng.randint(int(lo), int(hi))
        return config

    def grid(self) -> list[dict[str, Any]]:
        """Full cartesian grid (choice/grid/int-range values)."""
        axes: list[tuple[str, list[Any]]] = []
        for name, spec in self.specs.items():
            if "choice" in spec:
                axes.append((name, list(spec["choice"])))
            elif "grid" in spec:
                axes.append((name, list(spec["grid"])))
            elif "int" in spec:
                lo, hi = spec["int"]
                axes.append((name, list(range(int(lo), int(hi) + 1))))
            else:
                raise ValueError(
                    f"parameter {name!r} is continuous; grid "
                    f"search needs choice/grid/int specs")
        return [dict(zip([a[0] for a in axes], combo))
                for combo in itertools.product(
                    *[a[1] for a in axes])]


def grid_configs(space: ParameterSpace,
                 *, max_trials: int = 0) -> list[dict[str, Any]]:
    """Grid configurations, owner-capped only when asked."""
    configs = space.grid()
    return configs[:max_trials] if max_trials > 0 else configs


def random_configs(space: ParameterSpace, count: int,
                   *, seed: Optional[int] = None
                   ) -> list[dict[str, Any]]:
    """Seeded random configurations (reproducible search)."""
    rng = random.Random(seed)
    return [space.sample(rng) for _ in range(max(0, int(count)))]


def local_refine_configs(space: ParameterSpace,
                         incumbent: dict[str, Any], count: int,
                         *, seed: Optional[int] = None,
                         scale: float = 0.25) -> list[dict[str, Any]]:
    """Perturb the incumbent: exploit around the current best.

    Continuous params move by ``scale`` of their range (clamped);
    choices flip with probability ``scale``.  The incumbent
    itself is always first, so refinement can never lose it.
    """
    rng = random.Random(seed)
    configs = [dict(incumbent)]
    for _ in range(max(0, int(count) - 1)):
        config = dict(incumbent)
        for name, spec in space.specs.items():
            if name not in config:
                continue
            if "uniform" in spec or "loguniform" in spec:
                lo, hi = spec.get("uniform") or spec["loguniform"]
                span = (hi - lo) * scale
                config[name] = min(
                    hi, max(lo, config[name]
                            + rng.uniform(-span, span)))
            elif "int" in spec:
                lo, hi = spec["int"]
                step = max(1, int((hi - lo) * scale))
                config[name] = min(
                    hi, max(lo, config[name]
                            + rng.randint(-step, step)))
            elif rng.random() < scale:
                values = list(spec.get("choice")
                              or spec.get("grid") or [])
                if values:
                    config[name] = rng.choice(values)
        configs.append(config)
    return configs


def _lane_width(workers: Optional[int], items: int) -> int:
    try:
        from ..department import resolve_workers

        return resolve_workers(workers, items=items)
    except Exception:  # noqa: BLE001 — sizing is advisory
        return max(1, min(items, 8))


def _evaluate(configs: Sequence[dict[str, Any]],
              objective: Callable[[dict[str, Any], float], float],
              *, budget: float, workers: Optional[int],
              start_index: int = 0) -> list[Trial]:
    """Evaluate configs on parallel lanes, order preserved."""
    def run_one(index: int, params: dict[str, Any]) -> Trial:
        started = time.perf_counter()
        try:
            score = float(objective(dict(params), budget))
            return Trial(index=index, params=dict(params),
                         score=score, ok=True, budget=budget,
                         elapsed_s=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001 — isolated failure
            return Trial(index=index, params=dict(params),
                         ok=False, budget=budget,
                         error=f"{type(exc).__name__}: {exc}",
                         elapsed_s=time.perf_counter() - started)

    width = _lane_width(workers, len(configs))
    if width == 1 or len(configs) <= 1:
        return [run_one(start_index + i, c)
                for i, c in enumerate(configs)]
    with ThreadPoolExecutor(
            max_workers=width,
            thread_name_prefix="self-improvement-search", work_kind="unknown") as pool:
        futures = [pool.submit(run_one, start_index + i, c)
                   for i, c in enumerate(configs)]
        return [f.result() for f in futures]


def search(space: ParameterSpace,
           objective: Callable[[dict[str, Any], float], float],
           *, strategy: str = "random", max_trials: int = 16,
           seed: Optional[int] = None, maximize: bool = True,
           workers: Optional[int] = None,
           budget_s: float = 0.0,
           incumbent: Optional[dict[str, Any]] = None
           ) -> SearchResult:
    """Run a budgeted search; every trial's outcome is recorded.

    ``objective(params, budget) -> score``.  Strategies:
    ``grid``, ``random``, ``refine`` (needs ``incumbent``).
    ``budget_s>0`` stops launching new rounds after the deadline
    (owner-set; 0 = unlimited).  Failure of every trial is a
    recorded failure, never a fabricated best.
    """
    started = time.perf_counter()
    if strategy == "grid":
        configs = grid_configs(space, max_trials=max_trials)
    elif strategy == "refine":
        if incumbent is None:
            raise ValueError("refine strategy needs an incumbent")
        configs = local_refine_configs(
            space, incumbent, max_trials, seed=seed)
    elif strategy == "random":
        configs = random_configs(space, max_trials, seed=seed)
    else:
        raise ValueError(f"unknown search strategy {strategy!r}")
    trials = _evaluate(configs, objective, budget=1.0,
                       workers=workers)
    result = SearchResult(trials=trials, maximize=maximize,
                          strategy=strategy,
                          elapsed_s=time.perf_counter() - started)
    if budget_s > 0 and result.elapsed_s > budget_s:
        _record("experiment_search_budget", False,
                detail=f"{strategy} exceeded budget_s={budget_s}",
                status="errored")
    best = result.best
    _record("experiment_search", best is not None,
            detail=f"{strategy} trials={len(trials)} "
                   f"best={best.score if best else None}",
            status=None if best is not None else "errored")
    return result


def successive_halving(
        space: ParameterSpace,
        objective: Callable[[dict[str, Any], float], float],
        *, initial_trials: int = 16, eta: int = 2,
        min_budget: float = 1.0, max_budget: float = 16.0,
        seed: Optional[int] = None, maximize: bool = True,
        workers: Optional[int] = None) -> SearchResult:
    """Successive halving: cheap rounds prune, survivors deepen.

    Each round evaluates survivors at ``budget``, keeps the top
    ``1/eta``, multiplies budget by ``eta`` until ``max_budget``.
    The objective receives the budget (epochs, rows, seconds —
    its own meaning).  All rounds' trials are in the result.
    """
    started = time.perf_counter()
    if eta < 2:
        raise ValueError("eta must be >= 2")
    configs = random_configs(space, initial_trials, seed=seed)
    budget = float(min_budget)
    all_trials: list[Trial] = []
    index = 0
    lock = threading.Lock()
    while configs:
        trials = _evaluate(configs, objective, budget=budget,
                           workers=workers, start_index=index)
        with lock:
            index += len(trials)
        all_trials.extend(trials)
        ok = [t for t in trials if t.ok and t.score is not None]
        if not ok or budget >= max_budget or len(ok) == 1:
            break
        ok.sort(key=lambda t: t.score, reverse=maximize)  # type: ignore[arg-type]
        keep = max(1, len(ok) // eta)
        configs = [t.params for t in ok[:keep]]
        budget = min(float(max_budget), budget * eta)
    result = SearchResult(trials=all_trials, maximize=maximize,
                          strategy="successive_halving",
                          elapsed_s=time.perf_counter() - started)
    best = result.best
    _record("experiment_search", best is not None,
            detail=f"successive_halving trials={len(all_trials)} "
                   f"best={best.score if best else None}",
            status=None if best is not None else "errored")
    return result
