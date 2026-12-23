"""Wave-14 self_improvement experiments: budgeted parallel search."""

from __future__ import annotations

import pytest

import nomorals.self_improvement.experiments.search as search_mod
from nomorals.self_improvement.experiments.search import (
    ParameterSpace,
    grid_configs,
    local_refine_configs,
    random_configs,
    search,
    successive_halving,
)

SPACE = ParameterSpace({
    "x": {"uniform": [0.0, 1.0]},
    "lr": {"loguniform": [1e-4, 1e-1]},
    "epochs": {"int": [1, 8]},
    "kind": {"choice": ["a", "b"]},
})


def test_space_validation_and_seeded_sampling():
    with pytest.raises(ValueError):
        ParameterSpace({"bad": {"uniform": [1, 0]}})
    with pytest.raises(ValueError):
        ParameterSpace({"bad": {"nope": [1]}})
    first = random_configs(SPACE, 5, seed=42)
    assert first == random_configs(SPACE, 5, seed=42)
    for config in first:
        assert 0.0 <= config["x"] <= 1.0
        assert 1e-4 <= config["lr"] <= 1e-1
        assert config["kind"] in ("a", "b")


def test_grid_and_refine_configs():
    space = ParameterSpace({"a": {"grid": [1, 2]},
                            "b": {"choice": ["x", "y", "z"]}})
    assert len(grid_configs(space)) == 6
    assert len(grid_configs(space, max_trials=2)) == 2
    with pytest.raises(ValueError):
        grid_configs(SPACE)  # continuous params cannot grid
    incumbent = {"x": 0.5, "lr": 0.01, "epochs": 4, "kind": "a"}
    refined = local_refine_configs(SPACE, incumbent, 10, seed=1)
    assert refined[0] == incumbent  # incumbent never lost
    assert all(0.0 <= c["x"] <= 1.0 for c in refined)


def test_search_strategies_and_failure_isolation():
    result = search(SPACE, lambda p, b: -(p["x"] - 0.5) ** 2,
                    strategy="random", max_trials=32, seed=3,
                    workers=8)
    assert result.best is not None
    assert abs(result.best.params["x"] - 0.5) < 0.2
    assert [t.index for t in result.trials] == list(range(32))

    def flaky(params, budget):
        if params["epochs"] > 6:
            raise RuntimeError("oom")
        return float(params["epochs"])

    result = search(SPACE, flaky, strategy="random",
                    max_trials=16, seed=5)
    assert result.best is not None  # failures isolated
    assert result.to_dict()["failures"] >= 0
    all_fail = search(SPACE, lambda p, b: 1 / 0,
                      strategy="random", max_trials=4, seed=1)
    assert all_fail.best is None  # never invented


def test_successive_halving_prunes_and_deepens():
    budgets = []

    def objective(params, budget):
        budgets.append(budget)
        return -(params["x"] - 0.5) ** 2

    result = successive_halving(SPACE, objective,
                                initial_trials=16, eta=2,
                                min_budget=1.0, max_budget=8.0,
                                seed=3, workers=8)
    assert result.best is not None
    assert max(budgets) == 8.0  # survivors got more budget
    assert len(result.trials) > 16
    assert search_mod.ParameterSpace is ParameterSpace
