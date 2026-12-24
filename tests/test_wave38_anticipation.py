"""Wave 38 evolution production binding: persistent journal/
state across restarts, real ladder-ledger velocity, scheduler
registration, corrupt records named never dropped."""
import json
from pathlib import Path

import pytest

from nomorals.agents.partner.evolution_binding import (
    EVOLUTION_IDLE_JOB, bind_production_evolution)
from nomorals.capability_ladder.evolution import ledger_path


def _seed_ledger(tmp_path, scores=(0.5, 0.55, 0.6), corrupt=False):
    path = ledger_path(tmp_path / "ladder")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{
        "recorded_at": 1700000000 + i * 86400 * 7,
        "capability_score": score, "missions_total": 10,
        "mission_scores": {"m": score},
        "claim_level": "local_slice_only",
    } for i, score in enumerate(scores)]
    text = "\n".join(json.dumps(r) for r in rows)
    if corrupt:
        text += "\n{not json"
    path.write_text(text + "\n", encoding="utf-8")
    return tmp_path / "ladder"


def test_cycle_persists_and_rebinds(tmp_path):
    ladder = _seed_ledger(tmp_path, corrupt=True)
    prod = bind_production_evolution(
        tmp_path, ladder_state_dir=ladder)
    out = prod.run_cycle(seed=1, count=54)
    assert out["ladder_entries"] == 3
    assert out["ledger_corrupt"] and \
        out["ledger_corrupt"][0]["line"] == 4
    assert out["velocity"]["ok"]
    assert out["persisted"]["journal_entries"] >= 3
    state_keys = set(prod.loop.state)
    journal_len = len(prod.loop.journal)
    # restart: same loop, seq + samples + applied survive
    prod2 = bind_production_evolution(
        tmp_path, ladder_state_dir=ladder)
    assert set(prod2.loop.state) == state_keys
    assert len(prod2.loop.journal) == journal_len
    assert len(prod2.loop.foresight_samples) == 1
    assert prod2.health()["velocity_bound"] is True
    assert prod2.health()["corrupt_journal_lines"] == []
    # rollback of a pre-restart applied change still exact
    applied = list(prod2.loop._applied)
    if applied:
        out = prod2.rollback_change(applied[0])
        assert out["ok"] and out["rolled_back"]
        prod3 = bind_production_evolution(
            tmp_path, ladder_state_dir=ladder)
        assert applied[0] not in prod3.loop._applied


def test_absent_ledger_is_empty_not_invented(tmp_path):
    prod = bind_production_evolution(
        tmp_path, ladder_state_dir=tmp_path / "nope")
    out = prod.feed_velocity()
    assert out["ladder_entries"] == 0
    assert out["ledger"]["ledger_exists"] is False
    assert out["report"]["samples"] == 0 or \
        out["report"].get("verdict")


def test_corrupt_state_refuses_amnesia(tmp_path):
    prod = bind_production_evolution(tmp_path)
    prod.persist()
    state = Path(tmp_path) / "evolution_loop" / "state.json"
    state.write_text("{broken", encoding="utf-8")
    with pytest.raises(RuntimeError, match="amnesia"):
        bind_production_evolution(tmp_path)


def test_corrupt_journal_lines_named(tmp_path):
    prod = bind_production_evolution(tmp_path)
    prod.run_cycle(seed=2, count=54, apply_teaching=False)
    journal = Path(tmp_path) / "evolution_loop" / "journal.jsonl"
    with open(journal, "a", encoding="utf-8") as fh:
        fh.write("{broken line\n")
    prod2 = bind_production_evolution(tmp_path)
    lines = journal.read_text(encoding="utf-8").splitlines()
    assert prod2.corrupt_journal_lines == [len(lines)]
    assert prod2.health()["journal_entries"] >= 1


def test_idle_schedule_spec_runs_cycle(tmp_path):
    ladder = _seed_ledger(tmp_path)
    prod = bind_production_evolution(
        tmp_path, ladder_state_dir=ladder)
    specs = prod.idle_schedule(interval_s=3600)
    assert len(specs) == 1
    spec = specs[0]
    assert spec.name == EVOLUTION_IDLE_JOB
    assert spec.category == "learning"
    assert spec.preemptible and spec.cooperative
    slices = list(spec.make_work())
    assert slices[0]["stage"] == "job_start"
    assert slices[-1]["stage"] == "cycle_done"
    assert slices[-1]["ladder_entries"] == 3
    # cycle persisted through the idle path too
    prod2 = bind_production_evolution(
        tmp_path, ladder_state_dir=ladder)
    assert len(prod2.loop.foresight_samples) == 1
