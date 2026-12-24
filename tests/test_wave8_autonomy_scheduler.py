"""Wave 8: autonomy + scheduler departments to complete corporations.

Pins the wave-8 bug fixes and honesty invariants: parallel lane
dispatch with hung isolation and owner reserve, claim-lease fencing,
not_verified never recorded verified, budget reservations, weakness
fix-memory honesty, facade backend honesty, missed-fire counts,
migration preservation, canonical-engine lease heartbeat /
declared failure / sync timeout / run_now fencing (wave 16:
retired off the legacy engine), department organs and
tool surfaces. Fakes + temp stores only; deterministic where the
clock is injectable.
"""
from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import threading
import time
import warnings
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    yield


def _db():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = None
    return conn


# -- autonomy unified scheduler ----------------------------------------------

def _unified(tmp_path, **kw):
    from nomorals.autonomy.unified import UnifiedScheduler
    kw.setdefault("workers", 8)
    kw.setdefault("owner_reserve", 2)
    return UnifiedScheduler(Path(tmp_path) / "q.json", **kw)


def test_unified_parallel_dispatch_beats_serial(tmp_path):
    sched = _unified(tmp_path)
    done: list[str] = []
    lock = threading.Lock()
    inflight = [0]
    peak = [0]

    def slow(mission, step):
        with lock:
            inflight[0] += 1
            peak[0] = max(peak[0], inflight[0])
        time.sleep(0.1)
        with lock:
            inflight[0] -= 1
            done.append(mission["id"])
        return "ok"

    sched.register_handler("slow", slow)
    ids = [sched.schedule_mission({
        "goal": f"m{i}", "plan": [{"name": "slow", "handler": "slow"}]})
        for i in range(12)]
    started = time.perf_counter()
    results = sched.run_due()
    elapsed = time.perf_counter() - started
    sched.close()
    # Structural proof first (wave-31 precedent): handlers really
    # overlapped across the worker lanes — peak in-flight, not a
    # wall-clock bound a loaded shared box can break (0.78s vs a
    # 0.7s bound in the wave-32 campaign, peak still 8/8 workers).
    assert peak[0] >= 6, f"dispatch did not parallelise: peak {peak[0]}"
    # And it still beats the serial shape: 12 x 0.1 = 1.2s.
    assert elapsed < 1.2, f"parallel dispatch took {elapsed:.2f}s"
    assert [r["id"] for r in results] == ids  # deterministic order
    assert all(r["status"] == "done" for r in results)
    assert len(done) == 12


def test_unified_hung_mission_wedges_only_its_lane(tmp_path):
    sched = _unified(tmp_path)
    release = threading.Event()
    finished: list[str] = []

    def hung(mission, step):
        release.wait(timeout=5)
        return "ok"

    def fast(mission, step):
        finished.append(mission["id"])
        return "ok"

    sched.register_handler("hung", hung)
    sched.register_handler("fast", fast)
    sched.schedule_mission({
        "goal": "hung", "priority": "background",
        "plan": [{"name": "hung", "handler": "hung"}]})
    for i in range(6):
        sched.schedule_mission({
            "goal": f"fast{i}",
            "plan": [{"name": "fast", "handler": "fast"}]})
    outcome: dict = {}
    runner = threading.Thread(
        target=lambda: outcome.update(results=sched.run_due()))
    runner.start()
    deadline = time.time() + 3
    while len(finished) < 6 and time.time() < deadline:
        time.sleep(0.01)
    assert len(finished) == 6  # fast work done despite the hang
    release.set()
    runner.join(timeout=5)
    sched.close()
    assert all(r["status"] == "done" for r in outcome["results"])


def test_unified_owner_direct_bypasses_budget_and_rhythm(tmp_path):
    from nomorals.autonomy.budget import BudgetGovernor
    from nomorals.autonomy.rhythm import OwnerRhythm

    gov = BudgetGovernor(daily_token_ceiling=1)
    gov.track_spend("research", tokens=10)
    rhythm = OwnerRhythm(quiet_start=0, quiet_end=23)
    sched = _unified(tmp_path, budget=gov, rhythm=rhythm)
    sched.register_handler("echo", lambda m, s: "ok")
    ambient = sched.schedule_mission({
        "goal": "ambient", "organ": "research", "priority": "ambient",
        "plan": [{"name": "echo", "handler": "echo"}]})
    owner = sched.schedule_mission({
        "goal": "owner", "organ": "research",
        "priority": "owner-direct",
        "plan": [{"name": "echo", "handler": "echo"}]})
    results = {r["id"]: r for r in sched.run_due()}
    sched.close()
    assert results[ambient]["status"] == "deferred"
    assert results[owner]["status"] == "done"


def test_unified_empty_plan_and_criteria_not_verified(tmp_path):
    sched = _unified(tmp_path)
    sched.register_handler("plain", lambda m, s: "ok")
    sched.register_handler(
        "verified", lambda m, s: {"ok": True, "verified": True})
    empty = sched.schedule_mission({"goal": "empty", "plan": []})
    unverified = sched.schedule_mission({
        "goal": "criteria", "verification_criteria": ["eval green"],
        "plan": [{"name": "plain", "handler": "plain"}]})
    verified = sched.schedule_mission({
        "goal": "criteria met", "verification_criteria": ["eval green"],
        "plan": [{"name": "verified", "handler": "verified"}]})
    results = {r["id"]: r for r in sched.run_due()}
    sched.close()
    assert results[empty]["status"] == "not_verified"
    assert results[unverified]["status"] == "not_verified"
    assert results[verified]["status"] == "done"
    stored = {m["id"]: m for m in
              json.loads((Path(tmp_path) / "q.json").read_text())
              ["missions"]}
    assert stored[empty]["status"] == "not_verified"


def test_unified_declared_failure_and_retry(tmp_path):
    sched = _unified(tmp_path)
    attempts = {"n": 0}

    def flaky(mission, step):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return {"ok": False, "error": "boom"}
        return "ok"

    sched.register_handler("flaky", flaky)
    mid = sched.schedule_mission({
        "goal": "flaky",
        "metadata": {"max_attempts": 2, "retry_delay_s": 0.01},
        "plan": [{"name": "flaky", "handler": "flaky"}]})
    first = sched.run_due()[0]
    assert first["status"] == "retry_scheduled"
    time.sleep(0.05)
    second = [r for r in sched.run_due() if r["id"] == mid][0]
    sched.close()
    assert second["status"] == "done"
    assert attempts["n"] == 2


def test_unified_handler_false_fails_and_missing_defers(tmp_path):
    sched = _unified(tmp_path)
    sched.register_handler("no", lambda m, s: False)
    failed = sched.schedule_mission({
        "goal": "declared no",
        "plan": [{"name": "no", "handler": "no"}]})
    missing = sched.schedule_mission({
        "goal": "no handler",
        "plan": [{"name": "ghost", "handler": "ghost"}]})
    results = {r["id"]: r for r in sched.run_due()}
    sched.close()
    assert results[failed]["status"] == "failed"
    assert results[missing]["status"] == "deferred"
    stored = {m["id"]: m for m in
              json.loads((Path(tmp_path) / "q.json").read_text())
              ["missions"]}
    assert stored[missing]["status"] == "pending"
    assert stored[missing]["attempts"] == 0  # claim attempt refunded


def test_unified_duplicate_id_refused_and_corrupt_quarantined(tmp_path):
    sched = _unified(tmp_path)
    sched.schedule_mission({"id": "fixed", "goal": "a", "plan": []})
    with pytest.raises(ValueError):
        sched.schedule_mission({"id": "fixed", "goal": "b", "plan": []})
    sched.close()

    queue = Path(tmp_path) / "bad.json"
    queue.write_text("{not json")
    from nomorals.autonomy.unified import UnifiedScheduler
    broken = UnifiedScheduler(queue)
    assert broken.load_error
    assert broken.quarantined_path is not None
    assert Path(broken.quarantined_path).read_text() == "{not json"
    broken.close()


def test_unified_two_stacks_claim_fencing(tmp_path):
    queue = Path(tmp_path) / "q.json"
    from nomorals.autonomy.unified import UnifiedScheduler
    a = UnifiedScheduler(queue, workers=2, owner_reserve=1)
    b = UnifiedScheduler(queue, workers=2, owner_reserve=1)
    ran: list[str] = []
    release = threading.Event()

    def slow(mission, step):
        release.wait(timeout=5)
        ran.append(mission["id"])
        return "ok"

    a.register_handler("slow", slow)
    b.register_handler("slow", slow)
    mid = a.schedule_mission({
        "goal": "once", "plan": [{"name": "slow", "handler": "slow"}]})
    outcome: dict = {}
    runner = threading.Thread(
        target=lambda: outcome.update(a=a.run_due()))
    runner.start()
    time.sleep(0.3)  # a claims and is inside the handler
    b_results = [r for r in b.run_due() if r["id"] == mid]
    assert b_results and b_results[0]["status"] == "deferred"
    release.set()
    runner.join(timeout=5)
    a.close()
    b.close()
    assert ran == [mid]  # exactly one execution across stacks


def test_unified_cancel_running_lands_cancelled(tmp_path):
    sched = _unified(tmp_path)
    release = threading.Event()
    started = threading.Event()

    def slow(mission, step):
        started.set()
        release.wait(timeout=5)
        return "ok"

    sched.register_handler("slow", slow)
    mid = sched.schedule_mission({
        "goal": "cancel me",
        "plan": [{"name": "slow", "handler": "slow"}]})
    outcome: dict = {}
    runner = threading.Thread(
        target=lambda: outcome.update(results=sched.run_due()))
    runner.start()
    assert started.wait(timeout=3)
    assert sched.cancel_mission(mid) is True
    release.set()
    runner.join(timeout=5)
    sched.close()
    result = [r for r in outcome["results"] if r["id"] == mid][0]
    assert result["status"] == "cancelled"


def test_unified_tick_failure_backoff(tmp_path):
    sched = _unified(tmp_path)
    calls = {"n": 0}

    def bad():
        calls["n"] += 1
        return {"ok": False, "error": "organ sick"}

    now = time.time()
    sched.register_organ_tick("sick", bad, interval=60,
                              start_now=now - 120)
    first = sched.run_due(now=now)
    tick = [r for r in first if r["kind"] == "tick"][0]
    assert tick["status"] == "failed"
    assert tick["failures"] == 1
    assert tick["backoff_s"] == 120  # interval * 2^1
    # Not due again at the plain interval — backoff holds it.
    again = sched.run_due(now=now + 61)
    assert [r for r in again if r["kind"] == "tick"] == []
    sched.close()
    assert calls["n"] == 1


# -- coordinator / budget / idle ----------------------------------------------

def test_coordinator_backoff_counts_down_and_probes(tmp_path):
    from nomorals.autonomy.coordinator import IdleCoordinator
    coord = IdleCoordinator(tmp_path)
    for _ in range(3):
        coord._record_fail("research", "boom", "c1")
    assert coord._backoff_skip("research") == 1
    coord._consume_backoff_skip("research")
    assert coord._backoff_skip("research") == 0  # probe runs again
    coord._record_fail("research", "boom", "c2")
    assert coord._backoff_skip("research") == 2  # longer re-arm
    coord._record_ok("research", 0.1, "c3")
    assert coord._backoff_skip("research") == 0
    assert coord._health("research")["failures"] == 0


def test_coordinator_budget_plan_sums_to_budget(tmp_path):
    from nomorals.autonomy.coordinator import IdleCoordinator
    coord = IdleCoordinator(tmp_path)
    plan = coord._budget_plan(_db(), total=60.0)
    assert sum(plan.values()) == pytest.approx(60.0, abs=0.6)
    assert all(v > 0 for v in plan.values())


def test_budget_sanitization_and_owner_override():
    from nomorals.autonomy.budget import BudgetGovernor
    gov = BudgetGovernor(daily_token_ceiling=100)
    gov.track_spend("a", tokens=-50)          # not a refund
    gov.track_spend("a", tokens=math.nan)     # does not poison
    gov.track_spend("a", tokens=math.inf)
    assert gov.spent()["tokens"] == 0
    gov.track_spend("a", tokens=100)
    assert gov.check("a")["allowed"] is False
    assert gov.check("a", priority="owner-direct")["allowed"] is True
    assert gov.check("a", force=True)["owner_override"] is True
    unlimited = BudgetGovernor(daily_token_ceiling=0)  # 0 = unlimited
    unlimited.track_spend("a", tokens=10**9)
    assert unlimited.check("a")["allowed"] is True


def test_budget_reservations_prevent_parallel_overspend():
    from nomorals.autonomy.budget import BudgetGovernor
    gov = BudgetGovernor(daily_token_ceiling=100)
    r1 = gov.reserve("a", tokens=80)
    assert r1["reservation_id"]
    r2 = gov.reserve("b", tokens=80)
    assert r2["allowed"] is False and r2["reservation_id"] is None
    assert gov.commit_reservation(r1["reservation_id"], tokens=70)
    r3 = gov.reserve("b", tokens=30)
    assert r3["reservation_id"]
    assert gov.release_reservation(r3["reservation_id"])
    assert gov.reserve("b", tokens=30)["reservation_id"]


def test_idle_activity_monotonic_and_stale_inhibitor_pruned():
    from nomorals.autonomy import idle as idle_mod
    db = _db()
    now = time.time()
    idle_mod.note_activity(db, ts=now + 10_000)  # future clamped
    assert idle_mod.last_activity_ts(db) <= time.time() + 1
    first = idle_mod.last_activity_ts(db)
    idle_mod.note_activity(db, ts=first - 5000)  # out-of-order older
    assert idle_mod.last_activity_ts(db) == first
    idle_mod.inhibit_idle(db, "crashed-holder", "training")
    db.execute("UPDATE autonomy_inhibitors SET ts = ?",
               (now - 100_000,))
    db.commit()
    assert idle_mod.inhibitors(db) == []  # stale lease pruned on read
    assert not idle_mod.idle_inhibited(db)


# -- weakness honesty -----------------------------------------------------------

def test_weakness_fix_memory_requires_evidence_or_force():
    from nomorals.autonomy import weakness as weak
    db = _db()
    wid = weak.report_weakness(db, "tool_failure", "flaky")
    for _ in range(weak.FAILURE_THRESHOLD):
        weak.report_weakness(db, "tool_failure", "flaky")
    weak.resolve_weakness(db, wid, "claimed", fix="add retry")
    assert weak.recall_fix(db, "tool_failure", "flaky") is None
    wid2 = weak.report_weakness(db, "tool_failure", "flaky2")
    for _ in range(weak.FAILURE_THRESHOLD):
        weak.report_weakness(db, "tool_failure", "flaky2")
    weak.resolve_weakness(db, wid2, "fixed", fix="add retry",
                          verified=True, evidence="eval 50/50 green")
    assert weak.recall_fix(db, "tool_failure", "flaky2") is not None
    # Recurrence proposes the memorized fix; never auto-resolves.
    wid3 = weak.report_weakness(db, "tool_failure", "flaky2")
    for _ in range(weak.FAILURE_THRESHOLD):
        weak.report_weakness(db, "tool_failure", "flaky2")
    status = db.execute(
        "SELECT status FROM weaknesses WHERE id = ?",
        (wid3,)).fetchone()[0]
    assert status == "proposed"
    # Resolved cases do not resurrect via record_proposal.
    assert weak.record_proposal(db, wid2, "again") is False
    assert weak.record_proposal(db, wid2, "owner says so",
                                force=True) is True


def test_presence_candidate_dedupe_and_delivery_fencing():
    from nomorals.autonomy import presence as pres
    db = _db()
    pres.ensure_schema(db)
    first = pres.queue_candidate(db, "insight", "same title")
    second = pres.queue_candidate(db, "insight", "same title")
    assert first == second  # deduped while queued
    sid = pres.surface(db, "insight", "hello")["surface_id"]
    assert sid
    # Unverified delivery (None) is not delivered; returns to pending.
    out = pres.deliver_pending_surfaces(
        db, notify_fn=lambda k, t, d: None, force=True)
    assert out["delivered"] == 0 and out["unverified"] == 1
    assert pres.pending_surfaces(db)
    # Verified delivery lands exactly once.
    sent: list = []
    out = pres.deliver_pending_surfaces(
        db, notify_fn=lambda k, t, d: sent.append(t) or True,
        force=True)
    assert out["delivered"] == 1 and len(sent) == 1
    out = pres.deliver_pending_surfaces(
        db, notify_fn=lambda k, t, d: sent.append(t) or True,
        force=True)
    assert out["delivered"] == 0 and len(sent) == 1
    # Delivered surfaces do not resurrect without owner force.
    assert pres.mark_surface(db, sid, "pending") is False
    assert pres.mark_surface(db, sid, "pending", force=True) is True


# -- scheduler view / facade / ensure -------------------------------------------

def test_view_interval_zero_refused_and_missed_counts(tmp_path):
    from nomorals.scheduler.unified_scheduler import (
        UnifiedJob, UnifiedScheduler)
    with pytest.raises(ValueError):
        UnifiedJob(job_id="bad", kind="interval",
                   recurrence={"type": "interval", "spec": 0})
    now = 1_700_000_000.0
    view = UnifiedScheduler(Path(tmp_path) / "v.json", backfill_cap=5)
    view.add_job(UnifiedJob(
        job_id="hourly", kind="interval",
        recurrence={"type": "interval", "spec": 3600, "anchor": now},
        missed_policy="backfill", jitter_frac=0.0,
        last_run=now, next_run=now + 3600, created_at=now), now=now)
    verdict = view.due_jobs(now=now + 3600 * 30, mode="claim")[0]
    assert verdict["missed_count"] == 5
    assert verdict["truncated"] == -1
    assert verdict["truncated_unknown"] is True
    assert view.mark_fired("hourly", claim_token="stale") is False
    assert view.mark_fired("hourly", now=now + 3600 * 30,
                           claim_token=verdict["claim_token"]) is True


def test_view_due_oldest_first(tmp_path):
    from nomorals.scheduler.unified_scheduler import (
        UnifiedJob, UnifiedScheduler)
    now = 1_700_000_000.0
    view = UnifiedScheduler(Path(tmp_path) / "v.json")
    for jid, offset in (("newer", 300), ("older", 100), ("mid", 200)):
        view.add_job(UnifiedJob(
            job_id=jid, kind="interval",
            recurrence={"type": "interval", "spec": 3600,
                        "anchor": now},
            jitter_frac=0.0, last_run=now - 3600,
            next_run=now + offset, created_at=now - 3600), now=now - 3600)
    due = view.due_jobs(now=now + 400)
    assert [d["job"].job_id for d in due] == ["older", "mid", "newer"]


def test_facade_backend_honesty():
    from nomorals.scheduler.facade import SchedulerFacade
    facade = SchedulerFacade(backend="agent")
    with pytest.raises(RuntimeError):
        facade.due_jobs()
    assert facade.health()["ok"] is False
    with pytest.raises(RuntimeError):
        facade.add_job(object())
    # Parser refuses hot loops and impossible cron by name.
    kind, details = facade.parse_spec("every 0s")
    assert kind == "unknown" and details.get("error")
    kind, details = facade.parse_spec("cron 0 0 31 2 *")
    assert kind == "unknown" and details.get("error")


def test_ensure_payload_reconciliation():
    from nomorals.scheduler.ensure import ensure_job

    class Registrar:
        def __init__(self):
            self.jobs = {}

        def list_jobs(self):
            return [dict(j) for j in self.jobs.values()]

        def add(self, name, spec, payload_kind, payload, **kw):
            self.jobs[name] = {"id": name, "name": name, "spec": spec,
                               "payload_kind": payload_kind,
                               "payload": dict(payload)}
            return dict(self.jobs[name])

        def remove(self, name):
            return self.jobs.pop(name, None) is not None

    reg = Registrar()
    ensure_job(reg, "job", "every 1h", "tool", {"tool": "t", "v": 1})
    same = ensure_job(reg, "job", "every 1h", "tool",
                      {"tool": "t", "v": 1})
    assert same["status"] == "unchanged"
    changed = ensure_job(reg, "job", "every 1h", "tool",
                         {"tool": "t", "v": 2})
    assert changed["status"] == "updated"
    assert reg.jobs["job"]["payload"]["v"] == 2


# -- canonical engine (wave 16: retired off the legacy engine) -------------------

def _canonical_sched(tool_fn, **kw):
    from types import SimpleNamespace

    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(), extras={},
        tools=SimpleNamespace(
            call=lambda tool, capabilities=None, **args: tool_fn(tool)))
    sched = Scheduler(ctx, **kw)
    sched.notifier = SimpleNamespace(
        publish=lambda *a, **k: {"delivered": True})
    return sched, db


def _due(db, job):
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                   (time.time() - 1, job["id"]))


def test_canonical_declared_failure_journals_failed():
    from types import SimpleNamespace

    sched, db = _canonical_sched(
        lambda tool: SimpleNamespace(ok=False, value={"ok": False},
                                     error="declared no"),
        max_concurrent=4)
    job = sched.add("t-no", "every 1h", "tool", {"tool": "no"})
    _due(db, job)
    sched.tick()
    runs = sched.recent_runs(job["id"])
    sched.stop()
    assert runs and runs[0]["status"] == "failed"
    assert runs[0]["ok"] is False


def test_canonical_sync_handler_timeout_abandoned():
    from types import SimpleNamespace

    def slow(tool):
        time.sleep(2)
        return SimpleNamespace(ok=True, value="late", error=None)

    sched, db = _canonical_sched(slow, max_concurrent=4)
    job = sched.add("t-slow", "every 1h", "tool", {"tool": "slow"},
                    run_timeout_s=0.1)
    _due(db, job)
    started = time.perf_counter()
    sched.tick()
    elapsed = time.perf_counter() - started
    runs = sched.recent_runs(job["id"])
    sched.stop()
    assert elapsed < 1.0  # timeout enforced, thread abandoned
    assert runs and runs[0]["status"] == "abandoned"


def test_canonical_run_now_claim_fencing():
    from types import SimpleNamespace

    release = threading.Event()
    started = threading.Event()
    runs: list[int] = []

    def slow(tool):
        runs.append(1)
        started.set()
        release.wait(timeout=5)
        return SimpleNamespace(ok=True, value="ok", error=None)

    sched, db = _canonical_sched(slow, max_concurrent=4)
    job = sched.add("t-manual", "every 1h", "tool", {"tool": "slow"},
                    overlap_policy="skip")
    outcome: dict = {}
    runner = threading.Thread(
        target=lambda: outcome.update(first=sched.run_now(job["id"])))
    runner.start()
    assert started.wait(timeout=3)
    # Second manual firing is claim-fenced while the first is in
    # flight: it does not start a second worker.
    second = sched.run_now(job["id"])
    assert second["ok"] is False
    assert len(runs) == 1
    release.set()
    runner.join(timeout=5)
    assert outcome["first"]["ok"] is True
    sched.stop()


def test_canonical_lease_heartbeat_renews_claim():
    from types import SimpleNamespace

    release = threading.Event()
    started = threading.Event()

    def slow(tool):
        started.set()
        release.wait(timeout=5)
        return SimpleNamespace(ok=True, value="ok", error=None)

    sched, db = _canonical_sched(slow, max_concurrent=4,
                                 claim_stale_after_s=0.3)
    job = sched.add("t-lease", "every 1h", "tool", {"tool": "slow"},
                    overlap_policy="skip")
    _due(db, job)
    runner = threading.Thread(target=sched.tick)
    runner.start()
    assert started.wait(timeout=3)
    row1 = db.query_one(
        "SELECT firing_claim FROM schedule_jobs WHERE id = ?",
        (job["id"],))
    time.sleep(0.6)  # past the stale horizon; heartbeat must renew
    row2 = db.query_one(
        "SELECT firing_claim FROM schedule_jobs WHERE id = ?",
        (job["id"],))
    assert row1["firing_claim"] and row2["firing_claim"]
    stamp1 = float(str(row1["firing_claim"]).rsplit(":", 1)[1])
    stamp2 = float(str(row2["firing_claim"]).rsplit(":", 1)[1])
    assert stamp2 > stamp1
    release.set()
    runner.join(timeout=5)
    sched.stop()


# -- departments + tools -----------------------------------------------------------

def test_autonomy_department_organ():
    from nomorals.autonomy import department as dept
    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert dept.capability_matrix()["capability_invariant_holds"]
    assert dept.qa_self_check()["ok"]
    assert dept.health()["ok"]
    assert dept.self_test()["ok"]
    landed = dept.record_autonomy_outcome(
        "wave8_probe", False, detail="boom", status="errored")
    assert landed.get("recorded")
    stats = dept.learning_stats()
    assert stats["shared_available"]


def test_scheduler_department_organ_and_verdict():
    from nomorals.scheduler import department as dept
    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert dept.capability_matrix()["capability_invariant_holds"]
    assert dept.qa_self_check()["ok"]
    assert dept.health()["ok"]
    assert dept.self_test()["ok"]
    census = dept.duplication_census()
    assert {"canonical", "deprecated_legacy", "timing_views",
            "autonomy_unified"} <= set(census)
    verdict = dept.deprecated_deletion_verdict()
    assert verdict["deletable_now"] is False
    # Wave 16: test imports, lazy exports and injected seams are
    # retired; the one remaining blocker is per-owner-machine
    # live-row proof.
    assert len(verdict["blockers"]) == 1
    assert "live" in verdict["blockers"][0]


def test_department_speed_proofs():
    from nomorals.autonomy import department as auto_dept
    from nomorals.scheduler import department as sched_dept
    auto = auto_dept.speed_proof(missions=16, workers=8)
    # Structural parallelism (peak in-flight), not lane<serial
    # wall clock, which a loaded box breaks while dispatch is
    # still genuinely parallel. Timings stay reported.
    assert auto["lane_peak_inflight"] >= 4
    assert auto["serial_peak_inflight"] <= 1
    assert auto["lane_s"] > 0 and auto["serial_s"] > 0
    assert auto["owner_done_under_saturation"] is True
    sched = sched_dept.speed_proof(jobs=24, workers=8)
    assert sched["lane_peak_inflight"] >= 4
    assert sched["serial_peak_inflight"] <= 1
    assert sched["lane_s"] > 0 and sched["serial_s"] > 0
    assert sched["owner_wait_s"] < 0.5
    assert sched["short_jobs_done_despite_hung"] == 8


def test_department_tools_register_and_answer():
    from nomorals.tools import autonomy_department, scheduler_department

    class FakeRegistry:
        def __init__(self):
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    registry = FakeRegistry()
    autonomy_department.register(registry)
    scheduler_department.register(registry)
    assert set(registry.tools) == {"autonomy_department",
                                   "scheduler_department"}
    for tool in registry.tools.values():
        assert tool("health")["ok"] is True
        assert tool("metrics")["ok"] is True
        assert tool("learning")["ok"] is True
        assert tool("qa")["ok"] is True
        assert tool("bogus")["ok"] is False


def test_department_mains(capsys):
    from nomorals.autonomy import department as auto_dept
    from nomorals.scheduler import department as sched_dept
    assert auto_dept.main(["qa"]) == 0
    assert sched_dept.main(["qa"]) == 0
    assert sched_dept.main(["census"]) == 0
    capsys.readouterr()
