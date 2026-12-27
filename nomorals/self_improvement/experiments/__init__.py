"""Experiments department of self_improvement.

The corporation around training runs: :class:`ExperimentRegistry`
(durable experiment/run lineage, champion/challenger, honest
unverified), hyperparameter search (grid / seeded random / local
refine / successive halving on parallel lanes, explicit budget),
and the regression guard (:class:`RegressionSuite` golden cases,
forgetting index, canary promote/hold/rollback with owner force
recorded as force).  Composed into the one system: outcomes
record into department learning, health/QA/standalone proof in
``nomorals.self_improvement.department`` cover this package.
"""

from .registry import (
    REGISTRY_SCHEMA,
    Experiment,
    ExperimentRegistry,
    ExperimentRun,
)
from .regression import (
    SUITE_SCHEMA,
    CanaryDecision,
    GoldenCase,
    RegressionReport,
    RegressionSuite,
    canary_decision,
)
from .search import (
    ParameterSpace,
    SearchResult,
    Trial,
    grid_configs,
    local_refine_configs,
    random_configs,
    successive_halving,
)
from .search import (
    search as run_search,
)

__all__ = [
    "REGISTRY_SCHEMA",
    "SUITE_SCHEMA",
    "CanaryDecision",
    "Experiment",
    "ExperimentRegistry",
    "ExperimentRun",
    "GoldenCase",
    "ParameterSpace",
    "RegressionReport",
    "RegressionSuite",
    "SearchResult",
    "Trial",
    "canary_decision",
    "grid_configs",
    "local_refine_configs",
    "random_configs",
    "run_search",
    "successive_halving",
]
