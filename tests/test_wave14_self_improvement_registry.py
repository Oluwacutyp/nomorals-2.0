"""Wave-14 self_improvement experiments: registry/lineage/champion."""

from __future__ import annotations

import json

from nomorals.self_improvement.experiments import registry
from nomorals.self_improvement.experiments.registry import (
    ExperimentRegistry,
)


def _registry(tmp_path):
    reg = ExperimentRegistry(tmp_path / "experiments.json")
    reg.create_experiment("voice", metric="score")
    return reg


def test_lineage_champion_and_persistence(tmp_path):
    reg = _registry(tmp_path)
    parent = reg.start_run("voice", params={"lr": 0.01},
                           dataset_id="d1", dataset_hash="abc",
                           seed=7)
    reg.finish_run(parent.run_id, metrics={"score": 0.80})
    child = reg.start_run("voice", params={"lr": 0.005},
                          dataset_id="d1", seed=7,
                          parent_run_id=parent.run_id)
    reg.finish_run(child.run_id, metrics={"score": 0.85})
    assert [r.run_id for r in reg.lineage(child.run_id)] == [
        parent.run_id, child.run_id]
    assert reg.compare("voice", child.run_id)["verdict"] == \
        "challenger_wins"
    assert reg.crown_champion("voice", child.run_id)["crowned"]
    reopened = ExperimentRegistry(reg.path)
    assert reopened.best_run("voice").run_id == child.run_id
    assert reopened.stats()["verified_runs"] == 2
    assert registry.REGISTRY_SCHEMA == 1


def test_unverified_and_failed_never_champion(tmp_path):
    reg = _registry(tmp_path)
    good = reg.start_run("voice")
    reg.finish_run(good.run_id, metrics={"score": 0.5})
    reg.crown_champion("voice", good.run_id)
    unmeasured = reg.start_run("voice")
    reg.finish_run(unmeasured.run_id)  # completed, unverified
    assert not reg.get_run(unmeasured.run_id).verified
    assert reg.compare("voice", unmeasured.run_id)["verdict"] == \
        "unverified"
    assert not reg.crown_champion("voice", unmeasured.run_id)[
        "crowned"]
    failed = reg.start_run("voice")
    reg.finish_run(failed.run_id, error="trainer crashed")
    assert reg.get_run(failed.run_id).status == "failed"
    assert reg.best_run("voice").run_id == good.run_id
    forced = reg.crown_champion("voice", unmeasured.run_id,
                                force=True)
    assert forced["crowned"] and forced["forced"]


def test_v0_migration_and_corrupt_quarantine(tmp_path):
    path = tmp_path / "experiments.json"
    path.write_text(json.dumps([
        {"run_id": "legacy1", "experiment": "old",
         "metrics": {"score": 0.4}, "status": "completed",
         "verified": True}]), encoding="utf-8")
    reg = ExperimentRegistry(path)
    assert reg.get_run("legacy1") is not None
    assert any("migrated" in item for item in reg.recovery)
    assert json.loads(path.read_text())["schema"] == 1
    path.write_text("{corrupt", encoding="utf-8")
    rebuilt = ExperimentRegistry(path)
    assert rebuilt.runs() == []
    assert any("quarantined" in item for item in rebuilt.recovery)
    assert any("corrupt" in p.name for p in tmp_path.iterdir())
