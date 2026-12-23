"""Wave-14 tier0_rollback: package specialists, plan, journal
integrity/compaction, dependency gating, retry/watchdog, export."""

from __future__ import annotations

import json
import threading
import time

import pytest

import nomorals.tier0_rollback.corporation
import nomorals.tier0_rollback.engine
import nomorals.tier0_rollback.journal
import nomorals.tier0_rollback.lanes
import nomorals.tier0_rollback.planning
import nomorals.tier0_rollback.registry
import nomorals.tier0_rollback.state
import nomorals.tier0_rollback.supervision
from nomorals import tier0_rollback as t


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    t.clear_registry()
    yield
    t.clear_registry()


def test_specialists_map_to_real_modules():
    for spec in t.SPECIALISTS.values():
        assert spec["module"].startswith("nomorals.tier0_rollback.")
    assert t.health()["specialists"] is t.SPECIALISTS


def test_validation_rejects_string_depends_and_names():
    with pytest.raises(TypeError):
        t.record_promotion("x", lambda: None, depends_on="base")
    with pytest.raises(TypeError):
        t.record_promotion("x", lambda: None, metadata=[("a", 1)])
    with pytest.raises(TypeError):
        t.rollback_many("x")
    with pytest.raises(TypeError):
        t.resolve_workers(1.5)
    with pytest.raises(ValueError):
        t.rollback("x", timeout=-1)


def test_rerecord_while_rolling_back_refused_unless_forced():
    started = threading.Event()
    release = threading.Event()

    def slow():
        started.set()
        release.wait(5)

    t.record_promotion("slow", slow)
    thread = threading.Thread(target=lambda: t.rollback("slow"))
    thread.start()
    assert started.wait(5)
    with pytest.raises(RuntimeError, match="rolling back"):
        t.record_promotion("slow", lambda: None)
    assert t.stuck_rollbacks(older_than_s=0)
    release.set()
    thread.join(5)
    assert t.promotion_status("slow")["status"] == "rolled_back"
    assert t.promotion_status("slow")["rollback_started_at"] is None


def test_plan_graph_and_audit_name_cycles_and_missing():
    t.record_promotion("a", lambda: None, depends_on=["b", "ghost"])
    t.record_promotion("b", lambda: None, depends_on=["a"])
    graph = t.dependency_graph()
    assert graph["missing_dependencies"] == ["ghost"]
    assert graph["cycles"]
    plan = t.rollback_plan(["a", "b", "nope"])
    assert plan["unknown"] == ["nope"]
    assert plan["cycles"] and not plan["ok"]
    audit = t.promotion_audit()
    assert not audit["ok"] and audit["problems"]


def test_batch_blocks_base_when_dependent_fails():
    order = []
    t.record_promotion("base", lambda: order.append("base"))

    def boom():
        raise RuntimeError("dependent stuck")

    t.record_promotion("top", boom, depends_on=["base"])
    results = {r["name"]: r for r in t.rollback_many(["base", "top"])}
    assert results["top"]["status"] == "rollback_failed"
    assert results["base"]["status"] == "blocked"
    assert order == []  # base never rolled under a failed dependent
    assert t.promotion_status("base")["status"] == "active"
    forced = {r["name"]: r
              for r in t.rollback_many(["base"], force=True)}
    assert forced["base"]["status"] == "rolled_back"


def test_cascade_refuses_when_dependent_fails():
    t.record_promotion("base", lambda: None)

    def boom():
        raise RuntimeError("no")

    t.record_promotion("top", boom, depends_on=["base"])
    with pytest.raises(RuntimeError, match="cascade"):
        t.rollback("base", cascade=True)
    assert t.promotion_status("base")["status"] == "active"


def test_journal_checksum_verify_and_compact(tmp_path, monkeypatch):
    journal = tmp_path / "journal.jsonl"
    monkeypatch.setenv("NM_TIER0_JOURNAL_PATH", str(journal))
    t.record_promotion("kept", lambda: None)
    t.record_promotion("gone", lambda: None)
    t.rollback("gone")
    verdict = t.verify_journal()
    assert verdict["ok"] and verdict["events"] == 3
    assert verdict["unsigned_legacy_events"] == 0
    # Tamper: checksum must catch it.
    lines = journal.read_text().splitlines()
    row = json.loads(lines[0])
    row["name"] = "forged"
    journal.write_text(json.dumps(row) + "\n" + "\n".join(lines[1:]) + "\n")
    assert not t.verify_journal()["ok"]
    journal.write_text("\n".join(lines) + "\n")
    t._forget("kept")
    t._forget("gone")
    compacted = t.compact_journal()
    assert compacted["ok"] and compacted["events_after"] == 2
    assert compacted["backup"]
    recovery = t.recover()
    assert [o["name"] for o in recovery["orphans"]] == ["kept"]
    assert t.verify_journal()["ok"]
    assert t.journal_stats()["schema"] == t.JOURNAL_SCHEMA


def test_retry_backoff_and_final_failure_label():
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transient")

    t.record_promotion("flaky", flaky)
    record = t.rollback_with_retry("flaky", attempts=5,
                                   backoff_s=0.001)
    assert record["status"] == "rolled_back"
    assert attempts["n"] == 3

    def always():
        raise ValueError("permanent")

    t.record_promotion("bad", always)
    with pytest.raises(ValueError):
        t.rollback_with_retry("bad", attempts=2, backoff_s=0.001)
    assert t.metrics()["actions"]["rollback_with_retry"]["failure"] >= 1


def test_prune_export_and_forget(tmp_path):
    t.record_promotion("done", lambda: None)
    t.rollback("done")
    t.record_promotion("live", lambda: None)
    snapshot = t.export_registry(str(tmp_path / "export.json"))
    assert snapshot["schema"] == 1
    assert (tmp_path / "export.json").is_file()
    pruned = t.prune_registry()
    assert pruned["removed"] == ["done"]
    assert t.promotion_status("live")["status"] == "active"
    assert t.forget_promotion("live") is True
    assert t.forget_promotion("live") is False
    assert t.recover()["orphans"] == []


def test_qa_proof_and_cli_actions():
    assert t.qa_self_check()["ok"]
    proof = t.self_proof()
    assert proof["ok"] and all(proof["checks"].values())
    assert proof["journal"]["verify_ok"]
    for action in ("health", "plan", "audit", "metrics",
                   "specialists", "verify-journal"):
        assert t.main([action]) == 0
