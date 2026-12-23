"""Wave 17 builder O: tech radar + be-first.  Synthetic feeds only —
no live network anywhere in this file."""
from __future__ import annotations

import pytest

from nomorals.core.lanes import IDLE_CATEGORIES
from nomorals.tech_radar import (Benchmark, GateSpec, Maturity, Signal,
                                 SignalKind, TechRadar,
                                 TechRadarDepartment, Verdict)

NOW = 1_800_000_000.0


def mtproto_signal(**over):
    data = dict(
        name="Telegram MTProto layer 185: bot getParticipants",
        kind="protocol_layer", source="mtproto-layers",
        external_id="layer-185", version="185",
        summary="bot token can list members enumerate participants "
                "of groups and channels",
        capabilities=("list members", "enumerate participants",
                      "member census"),
        departments=("community",), maturity="stable", trust=0.95,
        evidence=("https://core.telegram.org/mtproto",))
    data.update(over)
    return data


def radar_with_prototype(score=0.92, **kw):
    return TechRadar(
        clock=lambda: NOW,
        prototype_fn=lambda signal, ev: {"metrics": {"score": score},
                                         "output": "members listed"},
        **kw)


def test_synthetic_feed_new_mtproto_capability_triggers_prototype_and_gate():
    radar = radar_with_prototype()
    radar.add_fetcher("mtproto-layers", lambda: [mtproto_signal()])
    report = radar.scan()
    assert len(report["new"]) == 1 and not report["errors"]
    assert len(report["prototypes"]) == 1
    prototype = radar.prototypes[report["prototypes"][0]]
    assert prototype.status == "passed" and prototype.gates_passed
    before = [g for g in prototype.gates if g.phase == "before"]
    after = [g for g in prototype.gates if g.phase == "after"]
    assert before and before[0].observed == 0.0      # baseline first
    assert after and after[0].passed and after[0].observed == 0.92
    evaluation = radar.evaluations[prototype.signal_id]
    assert evaluation.verdict is Verdict.ADOPT_CANDIDATE
    assert evaluation.best_department == "community"
    assert evaluation.novelty > 0.5 and evaluation.risk < 0.4
    # Passing gates created a self-provisioning proposal.
    assert len(radar.proposals) == 1
    proposal = next(iter(radar.proposals.values()))
    assert proposal.department == "community" and proposal.rollback
    applied = radar.apply_proposal(proposal.id)
    assert applied.status == "applied"
    assert applied.receipt["mode"] == "recorded_seam"


def test_stale_assumption_flagged_by_contradiction_and_expiry():
    radar = radar_with_prototype()
    # Seeded: "Bot API cannot list group/channel members".
    seeded = {a.statement: a for a in radar.assumptions.all()}
    bot_api = seeded["Telegram Bot API cannot list group/channel members"]
    assert bot_api.status == "active"
    radar.add_fetcher("mtproto-layers", lambda: [mtproto_signal()])
    report = radar.scan()
    assert bot_api.id in report["flagged_assumptions"]
    assert bot_api.status == "contradicted"
    assert "getParticipants" in bot_api.flag_reason
    assert "community member census" in bot_api.flag_reason
    # Expiry path: an old assumption nobody falsified goes stale.
    old = radar.register_assumption(
        "Provider X has no streaming API", domain="providers",
        recorded_at=NOW - 200 * 86400, ttl_days=30,
        designs_built_on=("llm streaming shim",),
        falsified_by=("streaming tokens",))
    flagged = radar.audit_assumptions(now=NOW)
    assert old in flagged and old.status == "stale"
    assert "llm streaming shim" in old.flag_reason


def test_failed_eval_is_not_adopted():
    radar = radar_with_prototype(score=0.1)   # below 0.5 gate
    radar.add_fetcher("mtproto-layers", lambda: [mtproto_signal()])
    report = radar.scan()
    prototype = radar.prototypes[report["prototypes"][0]]
    assert prototype.status == "failed" and not prototype.gates_passed
    assert radar.proposals == {}              # nothing to adopt
    evaluation = radar.evaluations[prototype.signal_id]
    assert evaluation.verdict is Verdict.REJECTED_BY_GATE
    assert any(e["type"] == "adoption_blocked"
               for e in radar.ledger.events())


def test_owner_override_and_veto_are_sovereign():
    applied_via = []
    radar = TechRadar(clock=lambda: NOW,
                      applier=lambda p: applied_via.append(p.id) or
                      {"mode": "provisioned"})
    outcome = radar.ingest(mtproto_signal(), auto_prototype=False)
    signal = outcome["signal"]
    # Force a proposal whose prototype failed its gates.
    prototype = radar.run_prototype(
        signal.id, lambda: {"metrics": {"score": 0.0}})
    assert prototype.status == "failed" and radar.proposals == {}
    # Owner can still invent/force a route: manual proposal via a
    # passing prototype, then veto; and override path on a fresh one.
    good = radar.run_prototype(signal.id,
                               lambda: {"metrics": {"score": 1.0}})
    proposal = next(iter(radar.proposals.values()))
    assert radar.veto_proposal(proposal.id, reason="not now").status == "vetoed"
    radar2 = TechRadar(clock=lambda: NOW)
    radar2.ingest(mtproto_signal(), auto_prototype=False)
    sid = next(iter(radar2.signals))
    radar2.run_prototype(sid, lambda: {"metrics": {"score": 1.0}})
    prop2 = next(iter(radar2.proposals.values()))
    radar2.prototypes[prop2.prototype_id].gates = []   # gates vanished
    with pytest.raises(PermissionError):
        radar2.apply_proposal(prop2.id)
    forced = radar2.apply_proposal(prop2.id, owner_override=True,
                                   reason="owner knows")
    assert forced.status == "owner_override_applied"
    assert forced.receipt["reason"] == "owner knows"


def test_dedupe_and_durable_ledger(tmp_path):
    path = tmp_path / "radar.jsonl"
    radar = radar_with_prototype(ledger_path=path)
    radar.add_fetcher("f", lambda: [mtproto_signal(), mtproto_signal()])
    report = radar.scan()
    assert len(report["new"]) == 1 and report["duplicates"] == 1
    # A fresh organ over the same ledger still dedupes.
    radar2 = radar_with_prototype(ledger_path=path)
    radar2.add_fetcher("f", lambda: [mtproto_signal()])
    report2 = radar2.scan()
    assert report2["new"] == [] and report2["duplicates"] == 1
    assert len(radar2.ledger) > 0


def test_source_error_surfaced_scan_continues():
    radar = radar_with_prototype()

    def broken():
        raise RuntimeError("feed down")

    radar.add_fetcher("broken", broken)
    radar.add_fetcher("ok", lambda: [mtproto_signal()])
    report = radar.scan()
    assert report["errors"] and "feed down" in report["errors"][0]["error"]
    assert len(report["new"]) == 1


def test_be_first_benchmark_gap_invent_prove_surpass():
    radar = TechRadar(clock=lambda: NOW)
    mission = radar.start_mission(
        "enumerate any public group roster as a bot",
        department="community",
        benchmark=Benchmark("best existing scraper", "coverage", 0.60,
                            evidence=("benchmark run 2026-12",)),
        invented_route="bot-token MTProto getParticipants + delta sync",
        margin=0.10, held_out=("group-a", "group-b", "group-c"))
    assert mission.surpass_target == pytest.approx(0.66)
    assert "best existing scraper" in mission.gap
    outcome = radar.invent_signal(mission.id,
                                  capabilities=("list members",))
    assert outcome["signal"].kind is SignalKind.INVENTION
    assert outcome["evaluation"].novelty == 1.0
    # First attempt does not surpass; recorded, not spun.
    radar.prove_mission(mission.id, lambda held: 0.62)
    assert mission.status == "not_yet" and mission.attempts == 1
    # Second attempt beats benchmark + margin on held-out cases.
    radar.prove_mission(mission.id,
                        lambda held: {"score": 0.97})
    assert mission.status == "surpassed"
    assert mission.held_out_score == 0.97


def test_be_first_with_no_precedent_still_invents():
    radar = TechRadar(clock=lambda: NOW)
    mission = radar.start_mission("capability nobody ships yet",
                                  department="core", benchmark=None,
                                  invented_route="invent it",
                                  held_out=(1, 2))
    assert "no precedent" in mission.gap
    radar.prove_mission(mission.id, lambda held: 0.8)
    assert mission.status == "surpassed"


def test_idle_jobs_are_labelled_and_submittable():
    radar = radar_with_prototype()
    radar.add_fetcher("mtproto-layers", lambda: [mtproto_signal()])
    radar.scan(auto_prototype=False)
    radar.start_mission("something new", department="core")
    jobs = radar.idle_jobs()
    assert jobs
    for job in jobs:
        assert job.category in IDLE_CATEGORIES
        assert job.label.startswith(f"idle:{job.category}:tech_radar:")
    kinds = {j.kind for j in jobs}
    assert {"scan", "assumption_audit", "benchmark"} <= kinds

    class FakeFarm:
        def __init__(self):
            self.submitted = []

        def submit_idle(self, work, *, category, label):
            gen = work()
            stages = [step["stage"] for step in gen]
            self.submitted.append((category, label, stages))
            return label

    farm = FakeFarm()
    radar.submit_idle(farm)
    assert len(farm.submitted) == len(jobs)
    assert all(stages[0] == "start" and stages[-1] == "done"
               for _, _, stages in farm.submitted)


def test_custom_gates_before_after_and_missing_metric_fails():
    radar = TechRadar(clock=lambda: NOW)
    outcome = radar.ingest(
        Signal(name="new model", kind=SignalKind.MODEL, source="lab",
               external_id="m1", capabilities=("better reasoning",),
               departments=("llm",), maturity=Maturity.GA, trust=0.9),
        auto_prototype=False)
    specs = [GateSpec("latency", "p95_ms", baseline=900, threshold=500,
                      higher_is_better=False),
             GateSpec("quality", "score", baseline=0.7, threshold=0.8)]
    prototype = radar.run_prototype(
        outcome["signal"].id,
        lambda: {"metrics": {"p95_ms": 320, "score": 0.91}},
        gate_specs=specs)
    assert prototype.status == "passed"
    missing = radar.run_prototype(outcome["signal"].id,
                                  lambda: {"metrics": {}},
                                  gate_specs=specs)
    assert missing.status == "failed"
    assert "missing" in missing.gates[-1].detail


def test_department_facade_health():
    dept = TechRadarDepartment(clock=lambda: NOW)
    dept.add_fetcher("f", lambda: [mtproto_signal()])
    report = dept.scan(auto_prototype=False)
    assert len(report["new"]) == 1
    health = dept.health()
    assert health["signals"] == 1 and health["sources"] == ["f"]
    assert dept.idle_jobs()


def test_small_platform_ux_change_maps_to_devon_surface():
    # Stephanie's example: WhatsApp status long-press right side = 2x.
    # Small UX changes are radar signals, mapped to status surfaces.
    radar = radar_with_prototype()
    radar.add_fetcher("whatsapp-ux", lambda: [dict(
        name="WhatsApp status long-press right side 2x playback speed",
        kind="platform", source="whatsapp-ux",
        external_id="wa-status-2x", version="2026.12",
        summary="status viewing playback speed control long-press "
                "right side doubles speed; status posting controls",
        capabilities=("status playback speed", "status viewing",
                      "status posting controls"),
        departments=("social",), maturity="stable", trust=0.9,
        evidence=("platform changelog",))])
    report = radar.scan()
    assert len(report["new"]) == 1
    evaluation = radar.evaluations[report["new"][0]]
    assert evaluation.best_department == "social"


def test_evolution_velocity_static_is_regression():
    from nomorals.tech_radar.velocity import PRINCIPLE, evolution_velocity
    assert "doesn't even deserve" in PRINCIPLE
    day = 86400.0
    evolving = evolution_velocity(
        [{"at": 0, "score": 0.5}, {"at": 10 * day, "score": 0.7}],
        adoption_lags_days=[2.0, 4.0])
    assert evolving.verdict == "evolving"
    assert evolving.capability_delta_per_day > 0
    assert evolving.adoption_lag_days == 3.0
    static = evolution_velocity(
        [{"at": 0, "score": 0.5}, {"at": 90 * day, "score": 0.5}],
        stale_assumptions=3)
    assert static.verdict == "static_regression"
    assert static.stale_assumptions == 3
