"""Wave 15 worker A: autonomy UnifiedScheduler -> AutonomyQueueClient.

The autonomy queue is a CLIENT of the canonical
``nomorals.agents.scheduler.Scheduler``: budget/rhythm/priority
semantics stay local, firing/claim truth moves to canonical
``schedule_jobs`` rows when a canonical scheduler is injected/wired.
Proofs use the REAL canonical Scheduler (two instances over one DB
file = two stacks/processes) and the real budget governor; no fakes
for the claim path.
"""
from __future__ import annotations

import json
import threading
import time
import warnings
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    yield


def _canonical(tmp_path, **kw):
    """A real canonical Scheduler over a shared DB file. Each call is
    a separate instance (separate stack/process) on the same table."""
    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database

    db = Database(str(Path(tmp_path) / "canonical.db"))
    db.migrate()
    ctx = SimpleNamespace(
        db=db,
        tools=SimpleNamespace(
            call=lambda *a, **k: SimpleNamespace(ok=True, value="ok",
                                                 error=None)),
        settings=SimpleNamespace(), extras={})
    kw.setdefault("min_interval_s", 0)
    kw.setdefault("retry_delay_floor_s", 0)
    sched = Scheduler(ctx, **kw)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    return sched


def _client(tmp_path, canonical=None, **kw):
    from nomorals.autonomy.unified import AutonomyQueueClient

    kw.setdefault("workers", 8)
    kw.setdefault("owner_reserve", 2)
    return AutonomyQueueClient(Path(tmp_path) / "q.json",
                               canonical_scheduler=canonical, **kw)


def _mission(goal="m", **extra):
    return {"goal": goal,
            "plan": [{"name": "work", "handler": "work"}], **extra}


# ── rename / alias ───────────────────────────────────────────────────

def test_rename_and_deprecated_alias(tmp_path):
    from nomorals.autonomy.unified import (AutonomyQueueClient,
                                           UnifiedScheduler)

    assert issubclass(UnifiedScheduler, AutonomyQueueClient)
    with pytest.warns(DeprecationWarning, match="AutonomyQueueClient"):
        legacy = UnifiedScheduler(Path(tmp_path) / "legacy.json")
    legacy.register_handler("work", lambda m, s: "ok")
    legacy.schedule_mission(_mission())
    assert legacy.run_due()[0]["status"] == "done"
    legacy.close()
    # Standalone mode is honest about its claim truth.
    client = _client(tmp_path)
    assert client.canonical_status()["claim_truth"] == "local-lease"
    client.close()


# ── canonical submission + lifecycle ─────────────────────────────────

def test_mission_submitted_claimed_and_retired_canonically(tmp_path):
    from nomorals.autonomy.unified import canonical_job_name

    canonical = _canonical(tmp_path)
    client = _client(tmp_path, canonical)
    runs = []
    client.register_handler("work", lambda m, s: runs.append(m["id"]) or "ok")
    mission_id = client.schedule_mission(_mission())

    row = canonical._find(canonical_job_name("mission", mission_id))
    assert row is not None, "mission was not submitted to canonical queue"
    assert not row["enabled"], "claim row must not self-fire"
    assert row["routine"] and row["overlap_policy"] == "skip"
    payload = json.loads(row["payload"])
    assert payload["tool"] == "__unified_scheduler_tick__"
    assert payload["args"]["mission_id"] == mission_id
    record = client.get_mission(mission_id)
    assert record["canonical_job_id"] == row["id"]
    assert client.canonical_status()["claim_truth"] == "canonical"

    results = client.run_due()
    assert [r["status"] for r in results] == ["done"]
    assert runs == [mission_id]
    # Terminal mission retires its canonical row; no litter.
    assert canonical._find(canonical_job_name("mission", mission_id)) is None
    assert client.run_due() == []
    client.close()


def test_attach_reconciles_standalone_missions_and_ticks(tmp_path):
    """Crash-replay / late wiring: work scheduled standalone becomes
    canonical-claimed when the canonical scheduler is attached."""
    from nomorals.autonomy.unified import canonical_job_name

    client = _client(tmp_path)
    client.register_handler("work", lambda m, s: "ok")
    mission_id = client.schedule_mission(_mission())
    client.register_organ_tick("heartbeat", lambda: "ok", 1800,
                               start_now=time.time() - 3600)
    canonical = _canonical(tmp_path)
    summary = client.attach_canonical_scheduler(canonical)
    assert summary["attached"] and not summary["errors"]
    assert set(summary["submitted"]) == {
        f"mission:{mission_id}", "tick:heartbeat"}
    assert canonical._find(canonical_job_name("mission", mission_id))
    assert canonical._find(canonical_job_name("tick", "heartbeat"))
    statuses = {r.get("id") or r.get("name"): r["status"]
                for r in client.run_due()}
    assert statuses == {mission_id: "done", "heartbeat": "ok"}
    client.close()


def test_cancel_retires_canonical_row(tmp_path):
    from nomorals.autonomy.unified import canonical_job_name

    canonical = _canonical(tmp_path)
    client = _client(tmp_path, canonical)
    mission_id = client.schedule_mission(_mission())
    assert canonical._find(canonical_job_name("mission", mission_id))
    assert client.cancel_mission(mission_id)
    assert canonical._find(canonical_job_name("mission", mission_id)) is None
    client.close()


# ── exactly-once under concurrency ───────────────────────────────────

def test_exactly_once_missions_across_stacks(tmp_path):
    """4 stacks (own canonical instance + own client, shared queue
    file + shared canonical DB) race run_due over 20 missions:
    every mission executes exactly once."""
    producer = _client(tmp_path, _canonical(tmp_path))
    ids = [producer.schedule_mission(_mission(f"m{i}")) for i in range(20)]
    producer.close()

    counts: Counter = Counter()
    lock = threading.Lock()

    def work(mission, step):
        time.sleep(0.02)
        with lock:
            counts[mission["id"]] += 1
        return "ok"

    clients = []
    for _ in range(4):
        client = _client(tmp_path, _canonical(tmp_path))
        client.register_handler("work", work)
        clients.append(client)
    barrier = threading.Barrier(len(clients))
    all_results: list[dict] = []

    def race(client):
        barrier.wait(timeout=10)
        all_results.extend(client.run_due())

    threads = [threading.Thread(target=race, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    for c in clients:
        c.close()

    assert counts == Counter({mid: 1 for mid in ids}), counts
    done = [r for r in all_results if r["status"] == "done"]
    assert sorted(r["id"] for r in done) == sorted(ids)
    # Every canonical row retired after its terminal firing.
    canonical = _canonical(tmp_path)
    assert [j for j in canonical.list_jobs()
            if j["name"].startswith("autonomy mission ")] == []


def test_exactly_once_tick_slot_across_stacks(tmp_path):
    """Organ ticks previously had only an in-process overlap guard:
    two stacks double-fired them. Canonical claim + recorded slot
    make one slot fire once, concurrent AND sequential."""
    counts: Counter = Counter()
    lock = threading.Lock()

    def tick_fn():
        time.sleep(0.05)
        with lock:
            counts["heartbeat"] += 1
        return "ok"

    clients = []
    for _ in range(3):
        client = _client(tmp_path, _canonical(tmp_path))
        client.register_organ_tick(
            "heartbeat", tick_fn, 1800, start_now=time.time() - 3600)
        clients.append(client)
    barrier = threading.Barrier(len(clients))
    results: list[dict] = []

    def race(client):
        barrier.wait(timeout=10)
        results.extend(client.run_due())

    threads = [threading.Thread(target=race, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    # Sequential passes on every stack: slot already fired canonically.
    for client in clients:
        results.extend(client.run_due())
        client.close()

    assert counts["heartbeat"] == 1, counts
    oks = [r for r in results if r["status"] == "ok"]
    assert len(oks) == 1


# ── crash replay ─────────────────────────────────────────────────────

def test_crash_replay_stale_canonical_claim_is_stolen(tmp_path):
    """Holder crashed mid-firing: live canonical claim defers (no
    double-fire), stale claim is stolen and the mission replays
    exactly once."""
    from nomorals.autonomy.unified import canonical_job_name

    canonical_a = _canonical(tmp_path, claim_stale_after_s=60)
    client_a = _client(tmp_path, canonical_a)
    mission_id = client_a.schedule_mission(_mission())
    row = canonical_a._find(canonical_job_name("mission", mission_id))
    # Stack A claims then dies: no release, no completion.
    dead_token = canonical_a._claim_job(row["id"])
    assert dead_token
    client_a.close()

    runs = []
    canonical_b = _canonical(tmp_path, claim_stale_after_s=60)
    client_b = _client(tmp_path, canonical_b)
    client_b.register_handler(
        "work", lambda m, s: runs.append(m["id"]) or "ok")
    # Live claim: defer, never double-fire, never drop.
    result = client_b.run_due()[0]
    assert result["status"] == "deferred"
    assert "canonical" in result["reason"]
    assert runs == []
    assert client_b.get_mission(mission_id)["status"] == "pending"

    # Crash ages past the stale window: replay steals the claim.
    canonical_b.db.execute(
        "UPDATE schedule_jobs SET firing_claim = ? WHERE id = ?",
        (f"{dead_token}:{time.time() - 3600:.3f}", row["id"]))
    result = client_b.run_due()[0]
    assert result["status"] == "done"
    assert runs == [mission_id]
    client_b.close()


def test_crash_replay_running_mission_with_dead_local_lease(tmp_path):
    """Queue file left 'running' by a killed stack + stale canonical
    claim: a fresh stack replays the mission once (at-least-once)."""
    canonical = _canonical(tmp_path, claim_stale_after_s=60)
    client = _client(tmp_path, canonical, claim_ttl_s=60)
    mission_id = client.schedule_mission(_mission())
    client.close()

    queue = Path(tmp_path) / "q.json"
    data = json.loads(queue.read_text())
    data["missions"][0].update(
        status="running", claim_token="dead-stack:abc",
        claimed_at=time.time() - 3600, attempts=1)
    queue.write_text(json.dumps(data))
    from nomorals.autonomy.unified import canonical_job_name
    row = canonical._find(canonical_job_name("mission", mission_id))
    canonical.db.execute(
        "UPDATE schedule_jobs SET firing_claim = ? WHERE id = ?",
        (f"dead:{time.time() - 3600:.3f}", row["id"]))

    runs = []
    fresh = _client(tmp_path, _canonical(tmp_path, claim_stale_after_s=60),
                    claim_ttl_s=60)
    fresh.register_handler(
        "work", lambda m, s: runs.append(m["id"]) or "ok")
    assert fresh.run_due()[0]["status"] == "done"
    assert runs == [mission_id]
    fresh.close()


def test_long_firing_lease_renewal_prevents_steal(tmp_path):
    """A firing longer than the claim TTL renews both leases: a
    second stack cannot steal and double-fire live work."""
    canonical_a = _canonical(tmp_path, claim_stale_after_s=0.6)
    client_a = _client(tmp_path, canonical_a, claim_ttl_s=0.6)
    started = threading.Event()
    release = threading.Event()
    runs: list[str] = []

    def slow(mission, step):
        runs.append(mission["id"])
        started.set()
        release.wait(timeout=10)
        return "ok"

    client_a.register_handler("work", slow)
    mission_id = client_a.schedule_mission(_mission())
    outcome: list[dict] = []
    thread = threading.Thread(
        target=lambda: outcome.extend(client_a.run_due()))
    thread.start()
    assert started.wait(timeout=10)
    time.sleep(1.4)  # > 2x TTL: without renewal the claim is stale

    client_b = _client(tmp_path, _canonical(tmp_path,
                                            claim_stale_after_s=0.6),
                       claim_ttl_s=0.6)
    client_b.register_handler("work", slow)
    result_b = client_b.run_due()
    assert [r["status"] for r in result_b] == ["deferred"], result_b
    release.set()
    thread.join(timeout=10)
    assert [r["status"] for r in outcome] == ["done"]
    assert runs == [mission_id]
    client_a.close()
    client_b.close()


# ── budget / governor / owner semantics stay ─────────────────────────

def test_budget_gate_defers_without_claiming_then_fires_once(tmp_path):
    from nomorals.autonomy.budget import BudgetGovernor

    budget = BudgetGovernor(daily_seconds_ceiling=10)
    budget.track_spend("scheduler", seconds=20)  # ceiling reached
    client = _client(tmp_path, _canonical(tmp_path), budget=budget)
    runs = []
    client.register_handler(
        "work", lambda m, s: runs.append(m["id"]) or "ok")
    mission_id = client.schedule_mission(
        _mission(organ="scheduler", priority="scheduled"))
    result = client.run_due()[0]
    assert result["status"] == "deferred"
    assert runs == []
    # Deferred by the gate: canonical row kept, claim not consumed.
    from nomorals.autonomy.unified import canonical_job_name
    canonical = client.canonical_scheduler
    row = canonical._find(canonical_job_name("mission", mission_id))
    assert row is not None and not row.get("firing_claim")
    budget.reset()
    assert client.run_due()[0]["status"] == "done"
    assert runs == [mission_id]
    client.close()


def test_owner_direct_and_unlimited_budget_never_gated(tmp_path):
    from nomorals.autonomy.budget import BudgetGovernor

    # 0 = unlimited ceilings; owner-direct bypasses even a spent one.
    budget = BudgetGovernor(daily_seconds_ceiling=0,
                            daily_token_ceiling=0)
    budget.track_spend("scheduler", seconds=10_000, tokens=10_000)
    client = _client(tmp_path, _canonical(tmp_path), budget=budget)
    client.register_handler("work", lambda m, s: "ok")
    client.schedule_mission(_mission(organ="scheduler"))
    assert client.run_due()[0]["status"] == "done"

    spent = BudgetGovernor(daily_seconds_ceiling=1)
    spent.track_spend("scheduler", seconds=100)
    owner = _client(tmp_path, _canonical(tmp_path), budget=spent)
    owner.register_handler("work", lambda m, s: "ok")
    owner.schedule_mission(_mission(organ="scheduler",
                                    priority="owner-direct"))
    assert owner.run_due()[0]["status"] == "done"
    # Owner force likewise.
    owner.schedule_mission(_mission(organ="scheduler"))
    assert owner.run_due(force=True)[0]["status"] == "done"
    client.close()
    owner.close()


def test_priority_aging_no_starvation_with_canonical(tmp_path):
    """Aged background work is promoted (never above owner-direct)
    and every due firing runs — canonical claiming does not
    serialize or starve the lanes."""
    client = _client(tmp_path, _canonical(tmp_path), aging_s=60)
    order: list[str] = []
    lock = threading.Lock()

    def work(mission, step):
        with lock:
            order.append(mission["goal"])
        return "ok"

    client.register_handler("work", work)
    now = time.time()
    client.schedule_mission(_mission("owner", priority="owner-direct",
                                     due_at=now))
    client.schedule_mission(_mission("fresh", priority="scheduled",
                                     due_at=now))
    client.schedule_mission(_mission("aged", priority="ambient",
                                     due_at=now - 3600))
    results = client.run_due(now=now)
    assert [r["status"] for r in results] == ["done"] * 3
    # Deterministic result order: owner first, aged ambient promoted
    # ahead of fresh scheduled by aging.
    goals = [client.get_mission(r["id"])["goal"] for r in results]
    assert goals == ["owner", "aged", "fresh"], goals
    assert sorted(order) == ["aged", "fresh", "owner"]
    client.close()


def test_retry_keeps_canonical_row_then_retires(tmp_path):
    client = _client(tmp_path, _canonical(tmp_path))
    attempts = {"n": 0}

    def flaky(mission, step):
        attempts["n"] += 1
        return {"ok": attempts["n"] > 1, "error": "first fails"}

    client.register_handler("work", flaky)
    mission_id = client.schedule_mission(_mission(
        metadata={"max_attempts": 2, "retry_delay_s": 0}))
    first = client.run_due()[0]
    assert first["status"] == "retry_scheduled"
    from nomorals.autonomy.unified import canonical_job_name
    assert client.canonical_scheduler._find(
        canonical_job_name("mission", mission_id)) is not None
    second = client.run_due()[0]
    assert second["status"] == "done"
    assert attempts["n"] == 2
    assert client.canonical_scheduler._find(
        canonical_job_name("mission", mission_id)) is None
    client.close()


def test_canonical_unavailable_defers_never_executes_unfenced(tmp_path):
    """Attached but broken canonical: firing defers with the error
    recorded — never executes without claim fencing, never drops."""
    class Broken:
        min_interval_s = 0
        claim_stale_after_s = 60

        def ensure_job(self, *a, **k):
            raise RuntimeError("canonical db down")

    client = _client(tmp_path, Broken())
    runs = []
    client.register_handler(
        "work", lambda m, s: runs.append(m["id"]) or "ok")
    mission_id = client.schedule_mission(_mission())
    assert client.get_mission(mission_id)["canonical_error"]
    result = client.run_due()[0]
    assert result["status"] == "deferred"
    assert "canonical" in result["reason"]
    assert runs == []
    assert client.get_mission(mission_id)["status"] == "pending"
    assert client.canonical_status()["errors"]
    # Canonical heals: same mission fires exactly once.
    client.attach_canonical_scheduler(_canonical(tmp_path))
    assert client.run_due()[0]["status"] == "done"
    assert runs == [mission_id]
    client.close()


# ── wiring ───────────────────────────────────────────────────────────

def test_wiring_resolves_canonical_from_extras_and_context_db(tmp_path):
    from nomorals.autonomy.wiring import build_stack

    canonical = _canonical(tmp_path)
    ctx = SimpleNamespace(extras={"scheduler": canonical}, db=None,
                          settings=SimpleNamespace())
    stack = build_stack(tmp_path / "home1", context=ctx)
    assert stack.canonical_scheduler is canonical
    assert stack.scheduler.canonical_scheduler is canonical
    assert stack.scheduler.canonical_status()["claim_truth"] == "canonical"
    stack.scheduler.close()

    # No extras: a claim-client Scheduler over context.db (never
    # started) still fences through the shared table.
    from nomorals.storage.db import Database
    db = Database(str(Path(tmp_path) / "ctx.db"))
    db.migrate()
    ctx2 = SimpleNamespace(extras={}, db=db, settings=SimpleNamespace())
    stack2 = build_stack(tmp_path / "home2", context=ctx2)
    assert stack2.canonical_scheduler is not None
    assert stack2.scheduler.canonical_status()["attached"]
    stack2.scheduler.close()

    # No context at all: standalone, honest local-lease truth.
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        stack3 = build_stack(tmp_path / "home3")
    assert stack3.canonical_scheduler is None
    assert stack3.scheduler.canonical_status()["claim_truth"] == "local-lease"
    stack3.scheduler.close()
