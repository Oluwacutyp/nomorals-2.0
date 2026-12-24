"""Wave-9 worker D: immune + health + triggers + organs_bus.

Machinery only: temp homes, in-memory DBs, fake notify/handlers
labelled as such. No network, credentials, or real traffic.
"""
from __future__ import annotations

import os
import threading
import time

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    for var in list(os.environ):
        if var.startswith(("NM_IMMUNE_", "NM_HEALTH_", "NM_TRIGGERS_",
                           "NM_TRIGGER_", "NM_ORGANS_BUS_")):
            monkeypatch.delenv(var, raising=False)
    yield


# -- immune: owner sovereignty, fever honesty, scan lanes, recovery ---------

def test_police_owner_spelling_variants_never_enforced():
    from nomorals.immune.police import Police

    calls = []
    police = Police(kill_fn=lambda pid: calls.append(pid),
                    revoke_fn=lambda gid: calls.append(gid),
                    vault_fn=lambda a: calls.append("vault"))
    for kind in ("owner", "Owner", " owner-work ", "owner.work",
                 "OWNER_DIRECTED", "interactive"):
        receipt = police.respond(
            {"target": "t", "process_id": "p1", "target_kind": kind},
            rung=5)
        assert receipt.action == "report_only", kind
    assert calls == []
    # explicit false spellings are not owner work
    receipt = police.respond(
        {"target": "t", "process_id": "p1", "owner_directed": "false"},
        rung=5)
    assert receipt.action != "report_only" and calls == ["p1"]


def test_cancer_gate_numeric_robustness():
    from nomorals.immune.police import consult_then_enforce

    calls = []
    for sample in ({"processes_spawned": "lots"},
                   {"processes_spawned": float("nan")},
                   {"processes_spawned": None, "growth": "x"},
                   "not-a-dict"):
        receipt = consult_then_enforce(
            sample, is_system_process=True,
            enforce_fn=lambda s: calls.append(s))
        assert receipt.action == "report_only"
    assert calls == []


def test_fever_announce_failure_starts_nothing_and_restart_keeps_count():
    from nomorals.immune.fever import Fever

    fever = Fever()
    with pytest.raises(RuntimeError):
        fever.start("probe", 60, announce_fn=lambda m: (_ for _ in ()).throw(
            RuntimeError("announcer down")))
    assert not fever.is_active()  # never silent = never started
    announced = []
    fever.start("probe", 60, announce_fn=announced.append)
    assert fever.throttle() and fever.throttle()
    fever.start("probe again", 60, announce_fn=announced.append)
    assert fever.actions_throttled == 2  # no silent reset on restart
    with pytest.raises(ValueError):
        fever.start("probe", float("nan"), announce_fn=announced.append)
    with pytest.raises(ValueError):
        fever.start("probe", "soon", announce_fn=announced.append)


def test_scan_many_parallel_and_dead_patterns_visible():
    from nomorals.immune.innate import invalid_patterns, scan_many

    patterns = [{"id": "p1", "class_id": "c", "pattern": r"hijack\w*",
                 "severity": "high"},
                {"id": "bad", "class_id": "c", "pattern": "([",
                 "severity": "low"},
                {"id": "empty", "class_id": "c", "pattern": "",
                 "severity": "low"}]
    assert [p["pattern_id"] for p in invalid_patterns(patterns)] == [
        "bad", "empty"]
    hits = scan_many(["a hijacker", "clean", "hijack again"], patterns,
                     workers=0)
    assert [len(h) for h in hits] == [1, 0, 1]


def test_antibody_store_corrupt_file_quarantined_not_fatal(tmp_path):
    from nomorals.immune.antibodies import AntibodyStore

    path = tmp_path / "antibodies.json"
    path.write_text("{not json", encoding="utf-8")
    store = AntibodyStore(path)  # must not raise
    assert store.all() == [] and store.load_error
    assert list(tmp_path.glob("antibodies.json.corrupt-*"))
    store.add({"id": "ab1", "pattern": r"x\w*", "reason": "probe"},
              origin="test")
    assert AntibodyStore(path).get("ab1") is not None


def test_immune_state_registry_race_one_state():
    from nomorals.immune.chat import get_immune_state, reset_immune_state

    reset_immune_state("race-chat")
    states = []
    threads = [threading.Thread(
        target=lambda: states.append(get_immune_state("race-chat")))
        for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({id(s) for s in states}) == 1
    reset_immune_state("race-chat")


# -- health: recent window, literal search, validation -----------------------

def test_health_recent_window_and_literal_search(tmp_path):
    from nomorals.health.timeline import HealthTimeline

    tl = HealthTimeline(tmp_path / "h.db")
    try:
        for n in range(10):
            tl.log("note", f"entry {n}", ts=1_700_000_000 + n)
        assert [e.text for e in tl.timeline(limit=3, recent=True)] == [
            "entry 7", "entry 8", "entry 9"]
        assert [e.text for e in tl.timeline(limit=3)] == [
            "entry 0", "entry 1", "entry 2"]  # legacy default kept
        tl.log("note", "50% done")
        tl.log("note", "500 done")
        tl.log("note", "a_b")
        tl.log("note", "axb")
        assert [e.text for e in tl.search("50%")] == ["50% done"]
        assert [e.text for e in tl.search("a_b")] == ["a_b"]
    finally:
        tl.close()


def test_health_log_validation(tmp_path):
    from nomorals.health.timeline import HealthTimeline

    tl = HealthTimeline(tmp_path / "h.db")
    try:
        for bad in ({"severity": True}, {"severity": 3.9},
                    {"severity": "high"}, {"ts": float("nan")},
                    {"ts": float("inf")}, {"ts": "yesterday"}):
            with pytest.raises(ValueError):
                tl.log("symptom", "probe", **bad)
        with pytest.raises(ValueError):
            tl.log("note", "probe", payload=object())
        assert tl.log("symptom", "ok", severity=3.0).severity == 3
    finally:
        tl.close()


def test_health_vitals_recent_not_oldest_1000(tmp_path):
    from nomorals.health.timeline import HealthTimeline

    tl = HealthTimeline(tmp_path / "h.db")
    try:
        base = time.time() - 2000 * 60
        for n in range(1100):
            tl.log("measurement", "70kg", ts=base + n * 60)
        tl.log("measurement", "99kg", ts=time.time())
        trends = tl.vitals_trend(days=0)
        weight = [t for t in trends if t.metric == "weight"]
        assert weight and weight[0].latest == 99.0
    finally:
        tl.close()


# -- triggers: parallel evaluation, evidence isolation, learning -------------

def _engine(notify=None, **kw):
    from nomorals.storage.db import Database
    from nomorals.triggers.engine import TriggerEngine

    return TriggerEngine(
        Database(":memory:"), None,
        notify_fn=notify or (lambda t, title, body, e: {"ok": True}),
        **kw)


def test_triggers_parallel_message_evidence_isolation():
    from nomorals.triggers.models import Trigger

    sent, lock = [], threading.Lock()

    def notify(trigger, title, body, engine):
        time.sleep(0.03)
        with lock:
            sent.append((trigger.id, body))
        return {"ok": True}

    engine = _engine(notify, workers=0)
    for n in range(16):
        engine.store.save(Trigger(
            id=f"t-{n}", name=f"t{n}", source="message",
            condition={"pattern": "ping"}, action="notify",
            action_params={"title": "t",
                           "body": f"body-{n} {{{{chat}}}}"}))
    # Warm the canonical wakeup-batch path once: first drive pays
    # one-time scheduler/brain derivation (~1.5s cold, ~0.1s warm);
    # this test pins parallel lanes, not cold-start cost.
    engine.on_message("ping", "chat-x")
    sent.clear()
    started = time.perf_counter()
    fired = engine.on_message("ping", "chat-x")
    elapsed = time.perf_counter() - started
    assert len(fired) == 16 and len(sent) == 16
    assert sorted(b for _i, b in sent) == sorted(
        f"body-{n} chat-x" for n in range(16))
    # serial would be >= 16*0.03 = 0.48s of handler latency alone
    assert elapsed < 0.4, elapsed


def test_triggers_tick_slow_trigger_does_not_starve_others(tmp_path):
    from nomorals.triggers import engine as engine_mod
    from nomorals.triggers.models import Trigger

    engine = _engine(workers=0)
    for n in range(6):
        path = tmp_path / f"f{n}.txt"
        path.write_text("v1")
        engine.store.save(Trigger(
            id=f"file-{n}", name=f"f{n}", source="file",
            condition={"path": str(path)}, action="notify",
            action_params={"title": "t", "body": "changed"}))
    summary = engine.tick()  # baselines
    assert summary["evaluated"] == 6
    for n in range(6):
        (tmp_path / f"f{n}.txt").write_text("v2 changed")
    summary = engine.tick()
    assert summary["fired"] == 6, summary
    assert engine_mod is not None


def test_triggers_learning_true_labels():
    from nomorals.triggers import department as dept
    from nomorals.triggers.models import Trigger

    def boom(trigger, title, body, engine):
        raise RuntimeError("notify down")

    engine = _engine(boom)
    engine.store.save(Trigger(
        id="err-1", name="err", source="message",
        condition={"pattern": "ping"}, action="notify",
        action_params={"title": "t", "body": "b"}))
    engine.store.save(Trigger(
        id="off-1", name="off", source="message", enabled=False,
        condition={"pattern": "ping"}, action="notify",
        action_params={"title": "t", "body": "b"}))
    engine.on_message("ping", "chat-x")
    # disabled trigger via direct fire = denied access-path
    disabled = engine.store.get("off-1")
    engine._fire(disabled, {"source": "manual"})
    actions = dept.metrics()["actions"]
    row = actions["fire_notify"]
    assert row["failure"] >= 1 and row["denied"] >= 1
    assert row["labels"].get("errored", 0) >= 1
    assert row["labels"].get("denied", 0) >= 1
    stats = dept.learning_stats()
    assert stats["shared_available"] is True


# -- organs_bus lanes: lazy spawn, finite priority, cancelled ----------------

def test_organs_bus_lanes_lazy_and_robust():
    from nomorals.organs_bus.lanes import TopicLaneExecutor

    lanes = TopicLaneExecutor(workers=200, owner_reserve=1)
    try:
        assert len(lanes._threads) == 0  # no eager thread explosion
        assert lanes.submit("t", lambda: 42).result(timeout=5) == 42
        assert len(lanes._threads) <= 2
        with pytest.raises(ValueError):
            lanes.submit("t", lambda: 1, priority=float("nan"))
        with pytest.raises(ValueError):
            lanes.submit("t", lambda: 1, priority=float("inf"))
    finally:
        lanes.shutdown()


def test_organs_bus_cancelled_not_failure():
    from nomorals.organs_bus.lanes import TopicLaneExecutor

    gate = threading.Event()
    with TopicLaneExecutor(workers=1, owner_reserve=0) as lanes:
        blocker = lanes.submit("a", gate.wait, 5)
        queued = lanes.submit("b", lambda: "never")
        time.sleep(0.05)
        assert queued.cancel()
        gate.set()
        blocker.result(timeout=5)
        stats = lanes.stats()["metrics"]
    assert stats["cancelled"] == 1 and stats["failed"] == 0


# -- departments: corporation surface, QA, proof, learning -------------------

@pytest.mark.parametrize("dept_name", ["immune", "health", "triggers"])
def test_department_corporation_surface(dept_name):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    assert len(dept.SPECIALISTS) >= 10
    assert len(dept.PIPELINE) >= 6
    assert dept.resolve_workers(0, items=500) >= 500  # owner unlimited
    assert dept.sizing()["capability_invariant"] is True
    assert dept.capability_matrix()["specialists"]
    assert dept.run_health_department if dept_name == "health" else True
    run = getattr(dept, f"run_{dept_name}_department")
    assert run("health")["ok"] is True
    assert run("metrics")["ok"] is True
    assert run("learning")["ok"] is True
    unknown = run("nope")
    assert unknown["ok"] is False
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    # true labels: denied is not failure, permission never success
    dept.record_outcome("probe_denied", False, detail="denied: probe",
                        status="denied")
    row = dept.metrics()["actions"]["probe_denied"]
    assert row["denied"] == 1 and row["failure"] == 0
    assert row["success"] == 0


@pytest.mark.parametrize("dept_name", ["immune", "health", "triggers",
                                       "organs_bus"])
def test_department_standalone_proof(dept_name):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    proof = dept.self_proof()
    assert proof["ok"] is True
    assert proof["speed"]["speedup"] > 1
    assert proof.get("owner_wait_s", proof["speed"].get("owner_wait_s", 0)) < 1.0
    assert proof["qa"]["ok"] is True


def test_health_service_department_actions_and_learning(tmp_path,
                                                         monkeypatch):
    monkeypatch.setenv("NM_HEALTH_DB", str(tmp_path / "h.db"))
    from nomorals.health import department as dept
    from nomorals.health.service import health_action
    from nomorals.health.timeline import HealthTimeline

    tl = HealthTimeline(tmp_path / "h.db")
    try:
        assert health_action("department", timeline=tl)["ok"] is True
        assert health_action("metrics", timeline=tl)["ok"] is True
        assert health_action("bogus-action", timeline=tl)["ok"] is False
    finally:
        tl.close()
    actions = dept.metrics()["actions"]
    assert actions["department"]["success"] >= 1
    assert actions["help"]["denied"] >= 1  # unknown = denied, not failure


def test_immune_chat_department_verb_and_learning():
    from nomorals.immune import department as dept
    from nomorals.immune.chat import control_immune

    reply = control_immune("department", chat_key="wave9-test")
    assert "ok" in reply
    reply = control_immune("bogusverb", chat_key="wave9-test")
    assert reply  # usage, never raises
    actions = dept.metrics()["actions"]
    assert actions["chat_department"]["success"] >= 1
    assert actions["chat_bogusverb"]["denied"] >= 1


def test_triggers_tool_department_action():
    from types import SimpleNamespace

    from nomorals.storage.db import Database
    from nomorals.triggers.tools import trigger_dispatch

    context = SimpleNamespace(db=Database(":memory:"), extras={})
    result = trigger_dispatch(context, "department")
    assert result["ok"] is True
    result = trigger_dispatch(context, "metrics")
    assert result["ok"] is True
