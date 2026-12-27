"""Wave 48 latency: 31ms-class honest ping, latency budgets with
deadline propagation, deadline-aware lanes, hedged multi-route
requests, no-timeout-weakness fallback, timeout root-fix audit,
profile-aware widths with capability invariant.
Stdlib-only module; fake routes/clocks; no network."""
from __future__ import annotations

import ast
import asyncio
import time
from pathlib import Path

import pytest

from nomorals.core.latency import (
    CAPABILITY_INVARIANTS,
    KNOWN_PROFILES,
    PING_TARGET_MS,
    AllRoutesFailed,
    CancellationToken,
    DeadlineExceeded,
    DeadlineLaneQueue,
    LatencyBudget,
    RollingLatency,
    RouteLatencyTracker,
    ahedged_call,
    audit_source,
    audit_summary,
    audit_tree,
    classify_timeout_incident,
    format_ms,
    health,
    hedged_call,
    ping_breakdown,
    profile_latency_tuning,
    qa_self_check,
    run_deadline_aware,
)

BASE = 1_700_000_000.0


# ── honest ping breakdown ───────────────────────────────────────────

def test_ping_31ms_class_judges_controllable_only():
    ping = ping_breakdown(
        arrived=BASE, meta={"received_at": BASE + 0.400,
                            "process_at": BASE + 0.410},
        composed_at=BASE + 0.428, sent_at=BASE + 0.430)
    assert ping.verdict == "31ms-class"
    assert ping.controllable_ms == pytest.approx(28.0, abs=0.01)
    assert ping.segments["transit"] == pytest.approx(400.0, abs=0.01)
    assert ping.segments["queue"] == pytest.approx(10.0, abs=0.01)
    assert ping.total_ms == pytest.approx(430.0, abs=0.01)
    assert ping.dominant_stage == "process"
    rendered = ping.render()
    assert "31ms-class" in rendered and "not Devon's budget" in rendered


def test_ping_over_target_names_dominant_stage():
    ping = ping_breakdown(
        arrived=BASE, meta={"received_at": BASE + 0.010,
                            "process_at": BASE + 0.500},
        composed_at=BASE + 0.510)
    assert ping.verdict == "over-target"
    assert ping.dominant_stage == "queue"  # waited, did not run


def test_ping_missing_stamps_never_invented():
    ping = ping_breakdown(arrived=BASE)
    assert ping.verdict == "unmeasurable"
    assert ping.controllable_ms is None
    assert set(ping.missing) == {"receipt", "processing", "composed",
                                 "sent"}
    assert "not stamped" in ping.render()
    assert "unmeasurable" in ping.render()


def test_ping_zero_stamps_mean_not_stamped():
    ping = ping_breakdown(arrived=0, meta={"received_at": 0,
                                           "process_at": 0})
    assert ping.missing == ["arrival", "receipt", "processing",
                            "composed", "sent"]


def test_ping_clock_skew_reported_not_clamped():
    ping = ping_breakdown(
        arrived=BASE + 5.0,  # platform clock ahead of ours
        meta={"received_at": BASE, "process_at": BASE + 0.005},
        composed_at=BASE + 0.020)
    assert ping.skew == ["transit"]
    assert ping.segments["transit"] < 0
    assert "clock skew" in ping.render()
    # controllable segment is still honestly judged
    assert ping.verdict == "31ms-class"


def test_format_ms():
    assert format_ms(None) == "—"
    assert format_ms(31) == "31ms"
    assert format_ms(1500) == "1.5s"
    assert format_ms(120_000) == "2.0m"


# ── latency budget ──────────────────────────────────────────────────

class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_budget_remaining_and_expiry_with_fake_clock():
    clock = FakeClock()
    budget = LatencyBudget(total_ms=1000, clock=clock)
    clock.now += 0.25
    assert budget.elapsed_ms() == pytest.approx(250)
    assert budget.remaining_ms() == pytest.approx(750)
    assert not budget.expired()
    clock.now += 1.0
    assert budget.expired()
    with pytest.raises(DeadlineExceeded) as exc:
        budget.check("provider")
    assert exc.value.stage == "provider"
    assert "switch strategy" in str(exc.value)


def test_budget_child_never_outlives_parent():
    clock = FakeClock()
    budget = LatencyBudget(total_ms=1000, clock=clock)
    clock.now += 0.8  # 200ms left
    child = budget.child(cap_ms=5000, label="provider")
    assert child.total_ms == pytest.approx(200)
    assert child.parent_label == budget.label
    frac = budget.child(fraction=0.5)
    assert frac.total_ms == pytest.approx(100)
    clock.now += 0.3
    with pytest.raises(DeadlineExceeded):
        budget.child(label="too-late")


def test_budget_rejects_unbounded_or_invalid():
    for bad in (0, -5, float("inf")):
        with pytest.raises(ValueError):
            LatencyBudget(total_ms=bad)
    with pytest.raises(ValueError):
        LatencyBudget(total_ms=100, allocations={"a": 0.8, "b": 0.8})


def test_budget_stage_verdict():
    budget = LatencyBudget(total_ms=1000)
    verdict = budget.stage_verdict("queue", 250)  # allowance 100ms
    assert verdict["within"] is False
    assert verdict["over_by_ms"] == pytest.approx(150)
    assert budget.stage_verdict("unknown-stage", 5)["within"] is None


def test_budget_header_propagation_capped():
    clock = FakeClock()
    budget = LatencyBudget(total_ms=800, clock=clock, label="chat")
    headers = budget.headers()
    assert headers["x-deadline-remaining-ms"] == "800.0"
    rebuilt = LatencyBudget.from_headers(headers, cap_ms=300,
                                         clock=clock)
    assert rebuilt.total_ms == 300  # local cap wins over peer claim
    with pytest.raises(DeadlineExceeded):
        LatencyBudget.from_headers(
            {"x-deadline-remaining-ms": "0"}, cap_ms=300, clock=clock)
    garbage = LatencyBudget.from_headers(
        {"x-deadline-remaining-ms": "soon"}, cap_ms=300, clock=clock)
    assert garbage.total_ms == 300


# ── rolling latency + route tracker ─────────────────────────────────

def test_rolling_percentiles_and_over_target():
    rolling = RollingLatency(target_ms=31)
    for ms in range(1, 101):
        rolling.record(ms)
    summary = rolling.summary()
    assert summary["p50_ms"] == 50
    assert summary["p95_ms"] == 95
    assert summary["p99_ms"] == 99
    assert summary["over_target_fraction"] == pytest.approx(0.69)
    with pytest.raises(ValueError):
        rolling.record(-1)


def test_tracker_hedge_delay_from_measured_tail():
    tracker = RouteLatencyTracker()
    budget = LatencyBudget(total_ms=10_000)
    assert tracker.hedge_delay_ms("tg", budget) == pytest.approx(5000,
                                                                 rel=0.01)
    for ms in [100] * 19 + [900]:
        tracker.record("tg", ms)
    # p95 of that window is 100ms: hedge at the tail, not half budget
    assert tracker.hedge_delay_ms("tg", budget) == pytest.approx(100)
    # but never so late the hedge has no budget left
    tight = LatencyBudget(total_ms=110)
    assert tracker.hedge_delay_ms("tg", tight) <= 110 * 0.8 + 1


def test_tracker_ranks_measured_fast_first_unknown_last():
    tracker = RouteLatencyTracker()
    for ms in [500] * 10:
        tracker.record("slow", ms)
    for ms in [50] * 10:
        tracker.record("fast", ms)
    assert tracker.rank_routes(["slow", "unknown", "fast"]) == [
        "fast", "slow", "unknown"]


# ── hedged requests ─────────────────────────────────────────────────

def test_hedge_second_route_wins_and_loser_cancelled():
    seen_tokens = {}

    def slow(token):
        seen_tokens["slow"] = token
        time.sleep(0.4)
        return "slow"

    def fast(token):
        return "fast"

    result = hedged_call([("slow", slow), ("fast", fast)],
                         budget=LatencyBudget(total_ms=3000),
                         hedge_after_ms=20, idempotent=True)
    assert result.value == "fast"
    assert result.route == "fast" and result.hedged
    assert result.elapsed_ms < 300
    outcomes = {a.route: a.outcome for a in result.attempts}
    assert outcomes == {"slow": "cancelled", "fast": "won"}
    assert seen_tokens["slow"].cancelled


def test_hedge_not_launched_when_first_is_fast():
    launched = []

    def first(token):
        return "first"

    def second(token):
        launched.append(True)
        return "second"

    result = hedged_call([("a", first), ("b", second)],
                         budget=LatencyBudget(total_ms=3000),
                         hedge_after_ms=500, idempotent=True)
    assert result.value == "first" and not result.hedged
    assert launched == []


def test_hedge_fast_failure_launches_next_immediately():
    def boom(token):
        raise RuntimeError("route down")

    def ok(token):
        return "ok"

    started = time.monotonic()
    result = hedged_call([("boom", boom), ("ok", ok)],
                         budget=LatencyBudget(total_ms=3000),
                         hedge_after_ms=5000, idempotent=True)
    assert result.value == "ok"
    assert time.monotonic() - started < 1.0  # did not wait out delay
    assert result.attempts[0].outcome == "failed"
    assert "route down" in result.attempts[0].error


def test_hedge_refuses_non_idempotent_without_key():
    calls = []
    routes = [("a", lambda t: calls.append(1)),
              ("b", lambda t: calls.append(2))]
    with pytest.raises(ValueError, match="idempotency"):
        hedged_call(routes, budget=LatencyBudget(total_ms=1000))
    assert calls == []  # refused before anything launched
    # with a key, every route presents the same one
    keys = []
    result = hedged_call(
        [("a", lambda t: keys.append(t.idempotency_key) or "done")],
        budget=LatencyBudget(total_ms=1000),
        idempotency_key="pay-123")
    assert result.value == "done" and keys == ["pay-123"]


def test_hedge_budget_expiry_carries_ledger():
    def stuck(token):
        time.sleep(0.5)
        return "late"

    with pytest.raises(DeadlineExceeded) as exc:
        hedged_call([("stuck", stuck)],
                    budget=LatencyBudget(total_ms=40))
    assert exc.value.attempts[0].outcome == "expired"
    assert exc.value.attempts[0].route == "stuck"


def test_hedge_all_fail_raises_with_causes():
    def boom(msg):
        def route(token):
            raise RuntimeError(msg)
        return route

    with pytest.raises(AllRoutesFailed) as exc:
        hedged_call([("a", boom("a down")), ("b", boom("b down"))],
                    budget=LatencyBudget(total_ms=3000),
                    hedge_after_ms=10, idempotent=True)
    assert len(exc.value.causes) == 2
    assert "a down" in str(exc.value)


def test_hedge_records_tracker_evidence():
    tracker = RouteLatencyTracker()
    hedged_call([("only", lambda t: "x")],
                budget=LatencyBudget(total_ms=1000), tracker=tracker)
    assert tracker.stats("only")["samples"] == 1


def test_ahedged_call_cancels_loser():
    cancelled = []

    async def slow(token):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return "slow"

    async def fast(token):
        return "fast"

    result = asyncio.run(ahedged_call(
        [("slow", slow), ("fast", fast)],
        budget=LatencyBudget(total_ms=3000), hedge_after_ms=20,
        idempotent=True))
    assert result.value == "fast" and result.hedged
    assert cancelled == [True]


# ── no-timeout-weakness execution ───────────────────────────────────

def test_timeout_switches_to_disclosed_fallback():
    def stuck(token):
        time.sleep(0.5)
        return "live"

    outcome = run_deadline_aware(
        [("stuck", stuck)], budget=LatencyBudget(total_ms=40),
        fallback="cached-value", fallback_label="last known answer")
    assert outcome.value == "cached-value"
    assert outcome.degraded and outcome.source == "fallback"
    assert "stale" in outcome.notice
    assert outcome.attempts[0].outcome == "expired"


def test_clean_route_is_not_degraded():
    outcome = run_deadline_aware(
        [("live", lambda t: "fresh")],
        budget=LatencyBudget(total_ms=1000), fallback="cached")
    assert outcome.value == "fresh" and not outcome.degraded
    assert outcome.notice == "" and outcome.source == "live"


def test_no_fallback_failure_still_carries_ledger():
    def boom(token):
        raise RuntimeError("down")

    with pytest.raises(AllRoutesFailed):
        run_deadline_aware([("a", boom)],
                           budget=LatencyBudget(total_ms=1000))


# ── deadline-aware lanes ────────────────────────────────────────────

def _budget_ms(ms, clock):
    return LatencyBudget(total_ms=ms, clock=clock)


def test_interactive_never_waits_behind_background():
    clock = FakeClock()
    queue_ = DeadlineLaneQueue()
    now = clock.now
    queue_.submit("bg-1", lane="background",
                  budget=_budget_ms(60_000, clock), est_ms=100, now=now)
    queue_.submit("bg-2", lane="background",
                  budget=_budget_ms(60_000, clock), est_ms=100, now=now)
    queue_.submit("owner-ping", lane="interactive",
                  budget=_budget_ms(31, clock), est_ms=5, now=now)
    assert queue_.pop_next(now).job_id == "owner-ping"


def test_edf_inside_lane_and_aging_prevents_starvation():
    clock = FakeClock()
    queue_ = DeadlineLaneQueue(aging_ms_per_s=250)
    now = clock.now
    queue_.submit("far", lane="standard",
                  budget=_budget_ms(10_000, clock), est_ms=100, now=now)
    queue_.submit("near", lane="standard",
                  budget=_budget_ms(500, clock), est_ms=100, now=now)
    assert [j.job_id for j in queue_.peek_order(now)] == ["near", "far"]
    assert queue_.pop_next(now).job_id == "near"
    # after waiting long, the far job's effective deadline pulls
    # ahead of a freshly submitted nearer one: aging, not starvation
    later = now + 40  # far waited 40s -> 10s of aging credit
    queue_.submit("fresh-near", lane="standard",
                  budget=LatencyBudget(total_ms=500,
                                       clock=lambda: later),
                  est_ms=100, now=later)
    order = [j.job_id for j in queue_.peek_order(later)]
    assert order[0] == "far"


def test_assess_predicts_miss_and_names_strategy():
    clock = FakeClock()
    queue_ = DeadlineLaneQueue()
    now = clock.now
    queue_.submit("comfy", lane="standard",
                  budget=_budget_ms(5000, clock), est_ms=100, now=now)
    queue_.submit("tight", lane="standard",
                  budget=_budget_ms(150, clock), est_ms=100, now=now)
    queue_.submit("late-owner", lane="interactive",
                  budget=_budget_ms(50, clock), est_ms=100, now=now)
    queue_.submit("late-bg", lane="background",
                  budget=_budget_ms(50, clock), est_ms=100, now=now)
    actions = {v["job_id"]: v["action"] for v in queue_.assess(now)}
    assert actions == {"comfy": "run", "tight": "hedge",
                       "late-owner": "escalate",
                       "late-bg": "shed_candidate"}


def test_shed_only_background_and_disclosed():
    clock = FakeClock()
    queue_ = DeadlineLaneQueue()
    now = clock.now
    queue_.submit("late-owner", lane="interactive",
                  budget=_budget_ms(10, clock), est_ms=100, now=now)
    queue_.submit("late-bg", lane="background",
                  budget=_budget_ms(10, clock), est_ms=100, now=now)
    queue_.submit("ok-bg", lane="background",
                  budget=_budget_ms(5000, clock), est_ms=100, now=now)
    shed = queue_.shed(now)
    assert [j.job_id for j in shed] == ["late-bg"]
    assert len(queue_) == 2  # owner job kept however late
    assert queue_.stats(now)["shed_total"] == 1


def test_plan_predicts_who_lands_late():
    clock = FakeClock()
    queue_ = DeadlineLaneQueue()
    now = clock.now
    for i in range(3):
        queue_.submit(f"job-{i}", lane="standard",
                      budget=_budget_ms(250, clock), est_ms=100, now=now)
    plan = queue_.plan(workers=1, now=now)
    assert [row["miss_ms"] for row in plan] == [0, 0, 50]
    plan2 = queue_.plan(workers=3, now=now)
    assert all(row["miss_ms"] == 0 for row in plan2)


def test_lane_validation():
    queue_ = DeadlineLaneQueue()
    with pytest.raises(ValueError):
        queue_.submit("x", lane="vip",
                      budget=LatencyBudget(total_ms=100), est_ms=1)


# ── timeout root-fix audit ──────────────────────────────────────────

PLANTED = '''
import requests, subprocess, time

def fetch(url):
    return requests.get(url)                      # unbounded

def bounded(url, budget):
    return requests.get(url, timeout=budget.remaining_ms() / 1000)

def forever(url):
    return requests.get(url, timeout=None)        # explicit

def hiding(url):
    return requests.get(url, timeout=3600)        # oversized

def child():
    return subprocess.run(["ls"])                 # unbounded

def swallow(fn):
    try:
        fn()
    except TimeoutError:
        pass                                      # swallowed

async def blocker():
    time.sleep(1)                                 # blocking in async

def retry_forever(fn):
    while True:
        try:
            return fn()
        except Exception:
            time.sleep(1)                         # unbounded retry

def dict_reads(event, queues):
    a = event.get("detail")
    b = queues.get("key")
    return a, b
'''


def test_audit_finds_planted_shapes():
    findings = audit_source(PLANTED, path="planted.py")
    kinds = [f.kind for f in findings]
    assert kinds.count("unbounded_wait") == 2  # requests + subprocess
    assert "explicit_unbounded" in kinds
    assert "oversized_timeout" in kinds
    assert "swallowed_timeout" in kinds
    assert "blocking_in_async" in kinds
    assert "unbounded_retry" in kinds
    summary = audit_summary(findings)
    assert summary["clean"] is False
    assert summary["by_severity"]["high"] >= 3


def test_audit_no_false_positives_on_bounded_or_dict_reads():
    clean = '''
import requests, subprocess

def ok(url, future, thread, queue, event):
    a = requests.get(url, timeout=5)
    b = subprocess.run(["ls"], timeout=10)
    c = future.result(timeout=2)
    thread.join(3)
    d = queue.get(timeout=1)
    e = event.get("detail")
    f = {"queue": 1}.get("queue")
    return a, b, c, d, e, f
'''
    assert audit_source(clean) == []


def test_audit_remediation_is_root_fix_never_bigger_number():
    for finding in audit_source(PLANTED):
        text = finding.remediation.lower()
        assert "increase the timeout" not in text
        assert "raise the timeout" not in text
        assert finding.root_cause and finding.evidence


def test_audit_unparseable_source_reported_not_crash():
    findings = audit_source("def broken(:\n")
    assert findings[0].kind == "unparseable"


def test_audit_tree_bounded(tmp_path):
    (tmp_path / "a.py").write_text(
        "import requests\nrequests.get('x')\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    findings = audit_tree(tmp_path)
    assert len(findings) == 1
    assert findings[0].path.endswith("a.py")


def test_classify_incident_queue_is_root_cause():
    verdict = classify_timeout_incident(
        {"queue": 900, "provider": 80, "compose": 20},
        budget_ms=500, error="TimeoutError")
    assert verdict["root_cause"] == "queue"
    assert verdict["share"] == pytest.approx(0.9)
    assert verdict["over_by_ms"] == 500
    assert "fix the queue" in verdict["actions"][0]


def test_classify_incident_without_evidence_is_unmeasurable():
    verdict = classify_timeout_incident({}, budget_ms=500)
    assert verdict["root_cause"] == "unmeasurable"
    assert "instrument" in verdict["actions"][0]


# ── profile-aware, capability invariant ─────────────────────────────

def test_capability_and_ping_target_invariant_across_profiles():
    for pressure in ("normal", "heavy"):
        caps = [profile_latency_tuning(k, pressure=pressure)["capability"]
                for k in KNOWN_PROFILES]
        assert all(c == CAPABILITY_INVARIANTS for c in caps)
        targets = {profile_latency_tuning(k, pressure=pressure)
                   ["ping_target_ms"] for k in KNOWN_PROFILES}
        assert targets == {PING_TARGET_MS}


def test_widths_scale_and_pressure_shrinks_background_only():
    termux = profile_latency_tuning("termux")
    station = profile_latency_tuning("workstation")
    assert (station["widths"]["standard_workers"]
            > termux["widths"]["standard_workers"])
    heavy = profile_latency_tuning("workstation", pressure="heavy")
    assert (heavy["widths"]["background_workers"]
            < station["widths"]["background_workers"])
    assert (heavy["widths"]["interactive_workers"]
            == station["widths"]["interactive_workers"] >= 1)
    for kind in KNOWN_PROFILES:
        widths = profile_latency_tuning(kind, pressure="heavy")["widths"]
        assert widths["interactive_workers"] >= 1
        assert widths["hedge_max_attempts"] >= 2  # hedging everywhere


def test_unknown_profile_falls_back_disclosed():
    tune = profile_latency_tuning("mainframe")
    assert tune["profile"] == "pc"
    assert "unknown profile" in tune["profile_note"]
    with pytest.raises(ValueError):
        profile_latency_tuning("pc", pressure="crushing")


# ── layering + self-proof ───────────────────────────────────────────

def test_module_is_stdlib_only_core_leaf():
    source = (Path(__file__).parent.parent
              / "nomorals" / "core" / "latency.py")
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import breaks leaf rule"
            imported.add((node.module or "").split(".")[0])
    assert "nomorals" not in imported
    assert imported <= {
        "__future__", "ast", "asyncio", "inspect", "math", "queue",
        "threading", "time", "collections", "dataclasses", "pathlib",
        "typing"}


def test_cancellation_token_contract():
    token = CancellationToken(idempotency_key="k1")
    assert not token.cancelled
    token.cancel("route b won")
    assert token.cancelled and token.reason == "route b won"
    with pytest.raises(DeadlineExceeded):
        token.raise_if_cancelled()


def test_qa_self_check_and_health():
    result = qa_self_check()
    assert result["ok"], result["checks"]
    assert health()["ping_target_ms"] == PING_TARGET_MS
