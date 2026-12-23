"""Wave-8 agency: AGI spine hardening + department organ.

Machinery-only: in-memory stores, fake handlers/fetchers labelled as
such. No network, credentials, or model calls.
"""
import time

import pytest

from nomorals.agency import department as dept
from nomorals.agency.adapters import AgencyAuthority
from nomorals.agency.checker import Checker
from nomorals.agency.deliberation import DeliberationLoop, score
from nomorals.agency.digestion import Claim, digest
from nomorals.agency.domains import cluster_news
from nomorals.agency.followthrough import PlanTracker, WaitRecord
from nomorals.agency.initiatives import (
    Initiative, InitiativeStore, StaleInitiativeLease)
from nomorals.agency.rotation import (
    RotationScheduler, SystemSlot, WorkResult)
from nomorals.agency.views import now_view, reconciled_agenda, why_view
from nomorals.storage.db import Database

NOW = 1_800_000_000.0


def _store():
    return InitiativeStore(Database(":memory:"))


def _init(store, **kw):
    base = dict(outcome="task", objective="obj", next_action="work")
    base.update(kw)
    return store.create(Initiative(**base), now=kw.pop("now", NOW)
                        if "now" in kw else NOW)


# -- initiatives: invariant, fencing, terminal, unverified -------------------

def test_validate_rejects_bad_status_and_nonfinite():
    store = _store()
    with pytest.raises(ValueError):
        store.create(Initiative(outcome="x", next_action="y",
                                status="weird"), now=NOW)
    with pytest.raises(ValueError):
        store.create(Initiative(outcome="x", next_action="y",
                                benefit=float("nan")), now=NOW)
    with pytest.raises(ValueError):
        store.create(Initiative(outcome=" ", next_action="y"), now=NOW)


def test_advance_can_clear_next_action_to_blocker_only():
    store = _store()
    it = _init(store)
    out = store.advance(it.id, next_action="", blocker="waiting on owner",
                        now=NOW)
    assert out.next_action == "" and out.blocker
    with pytest.raises(ValueError):  # clearing everything breaks invariant
        store.advance(it.id, next_action="", blocker="", now=NOW)


def test_terminal_is_not_repeatable_or_flippable():
    store = _store()
    it = _init(store)
    store.complete(it.id, stop_reason="delivered")
    with pytest.raises(ValueError):
        store.complete(it.id, stop_reason="again")
    with pytest.raises(ValueError):
        store.cancel(it.id, stop_reason="flip")
    with pytest.raises(ValueError):
        store.advance(it.id, next_action="more", now=NOW)


def test_unverified_completion_is_labelled_unverified():
    store = _store()
    it = _init(store)
    done = store.complete(it.id, stop_reason="delivered",
                          verification={"receipt": "x"})
    assert done.verification["verification_status"] == "unverified"
    agenda = reconciled_agenda(store, now=NOW)
    assert agenda["closed_loops"] == []
    assert len(agenda["unverified_completed"]) == 1
    assert why_view(store, it.id)["receipt"] is None


def test_save_fenced_against_intervening_claim():
    store = _store()
    it = _init(store)
    stale = store.get(it.id)
    token = store.claim(it.id, owner="worker-b", lease_s=600, now=NOW)
    assert token
    stale.next_action = "stale overwrite"
    with pytest.raises(StaleInitiativeLease):
        store._save(stale, snapshot=store._lease_snapshot(
            Initiative(outcome="x")))  # snapshot of unleased read
    assert store.get(it.id).lease_owner == "worker-b"


def test_claim_rejects_empty_owner_and_bad_lease():
    store = _store()
    it = _init(store)
    with pytest.raises(ValueError):
        store.claim(it.id, owner="", now=NOW)
    with pytest.raises(ValueError):
        store.claim(it.id, owner="a", lease_s=0, now=NOW)


def test_dedupe_merge_keeps_newest_evidence_and_urgency():
    store = _store()
    a = _init(store, dedupe_key="k", evidence="old " * 900, priority=0.2)
    b = _init(store, dedupe_key="k", evidence="FRESH-SIGHTING",
              priority=0.9, deadline=NOW + 100)
    assert a.id == b.id
    merged = store.get(a.id)
    assert "FRESH-SIGHTING" in merged.evidence
    assert merged.priority == 0.9 and merged.deadline == NOW + 100


def test_boot_reconcile_does_not_clear_fresh_claim():
    store = _store()
    it = _init(store)
    store.claim(it.id, owner="dead", lease_s=10, now=NOW - 100)
    # Fresh claim lands after expiry, before boot sweep reads it.
    store.claim(it.id, owner="alive", lease_s=600, now=NOW)
    report = store.boot_reconcile(now=NOW)
    assert report["leases_recovered"] == 0
    assert store.get(it.id).lease_owner == "alive"


# -- deliberation: aging, starvation, dependencies, exploration --------------

def test_aging_counts_waiting_without_review_time():
    old = Initiative(outcome="old", next_action="w", benefit=0.0,
                     created_at=NOW - 30 * 86400)
    fresh = Initiative(outcome="fresh", next_action="w", benefit=0.0,
                       created_at=NOW)
    assert score(old, now=NOW) > score(fresh, now=NOW) + 5


def test_starvation_reservation_beats_fresh_high_benefit():
    store = _store()
    old = store.create(Initiative(
        outcome="ancient", objective="o", next_action="w", benefit=0.0,
        priority=0.1, created_at=NOW - 7 * 86400), now=NOW - 7 * 86400)
    for i in range(6):
        _init(store, outcome=f"hot{i}", benefit=100.0, priority=1.0)
    chosen = DeliberationLoop(store).choose(now=NOW, capacity=2)
    assert old.id in {c.id for c in chosen}


def test_dependencies_gate_selection_until_completed():
    store = _store()
    dep = _init(store, outcome="dep")
    child = _init(store, outcome="child", benefit=100.0,
                  dependencies=[dep.id])
    chosen = DeliberationLoop(store).choose(now=NOW, capacity=5)
    assert child.id not in {c.id for c in chosen}
    assert dep.id in {c.id for c in chosen}
    store.complete(dep.id, stop_reason="delivered")
    chosen = DeliberationLoop(store).choose(now=NOW, capacity=5)
    assert child.id in {c.id for c in chosen}


def test_exploration_fills_idle_capacity():
    store = _store()
    for i in range(4):
        _init(store, outcome=f"explore{i}", kind="exploration")
    chosen = DeliberationLoop(store).choose(now=NOW, capacity=4)
    assert len(chosen) == 4  # share bounds competition, not idle lanes


def test_stop_stale_skips_leased_and_standing():
    store = _store()
    leased = _init(store, outcome="leased", kind="evidence_opportunity",
                   deadline=NOW - 10)
    store.claim(leased.id, owner="w", lease_s=600, now=NOW)
    standing = store.create(Initiative(
        outcome="standing", kind="standing", objective="o",
        next_action="w", created_at=NOW - 90 * 86400),
        now=NOW - 90 * 86400)
    stopped = DeliberationLoop(store).stop_stale(now=NOW)
    assert stopped == []
    assert store.get(leased.id).status == "active"
    assert store.get(standing.id).status == "active"


def test_explain_names_dependency_and_blocker_reasons():
    store = _store()
    dep = _init(store, outcome="dep")
    _init(store, outcome="child", dependencies=[dep.id])
    _init(store, outcome="blocked", blocker="owner approval")
    rows = {r["outcome"]: r for r in
            DeliberationLoop(store).explain(now=NOW)}
    assert not rows["child"]["executable"]
    assert "dependencies" in rows["child"]["reason"]
    assert "blocked" in rows["blocked"]["reason"]


# -- rotation fairness ---------------------------------------------------------

def test_rotation_newcomer_does_not_monopolise():
    sched = RotationScheduler()
    sched.register(SystemSlot(name="old"))
    for _ in range(20):
        sched.record_result("old", WorkResult(useful=True, cost=1.0),
                            now=NOW)
    sched.register(SystemSlot(name="new"))
    assert sched.slot("new").virtual_time == \
        sched.slot("old").virtual_time


def test_rotation_allocation_never_exceeds_or_strands_budget():
    sched = RotationScheduler()
    sched.register(SystemSlot(name="only"))
    alloc = sched.allocate_cycle(total_budget=600.0)
    assert alloc["only"] == pytest.approx(600.0)
    many = RotationScheduler()
    for i in range(30):  # floors alone exceed budget
        many.register(SystemSlot(name=f"s{i}", min_share=0.05))
    alloc = many.allocate_cycle(total_budget=100.0)
    assert sum(alloc.values()) == pytest.approx(100.0)


def test_rotation_urgent_bounded_and_bypasses_cooldown():
    sched = RotationScheduler()
    sched.register(SystemSlot(name="urgent", cooldown_after_empty=1,
                              cooldown_s=3600))
    sched.register(SystemSlot(name="calm"))
    sched.record_result("urgent", WorkResult(useful=False), now=NOW)
    picks = [sched.next_system(runnable={"urgent", "calm"},
                               urgent={"urgent"}, now=NOW)
             for _ in range(6)]
    assert picks[0] == "urgent"  # cooldown bypassed for urgency
    assert "calm" in picks  # but preemption is bounded


def test_claim_work_renewal_and_stale_complete_refused():
    sched = RotationScheduler(claim_ttl_s=10, dedupe_ttl_s=100)
    assert sched.claim_work("k", owner="a", now=NOW)
    assert sched.claim_work("k", owner="a", now=NOW + 5)  # renew own
    assert not sched.claim_work("k", owner="b", now=NOW + 6)
    assert not sched.complete_work("k", owner="a", now=NOW + 100)
    assert sched.claim_work("k", owner="b", now=NOW + 100)


# -- checker / authority / views / misc organs --------------------------------

def test_checker_vacuous_claims_fail_closed():
    checker = Checker()
    assert not checker.verify("news", {},
                              adapters={"news": type("A", (), {
                                  "clusters": lambda s: []})()}).passed
    assert not checker.verify("planner", {}, adapters={
        "planner": type("A", (), {
            "pending_graphs": lambda s: []})()}).passed
    assert not checker.verify("impossible", {"claim_id": "nope"},
                              adapters={"impossible": type("A", (), {
                                  "queue_list": lambda s: []})()}).passed


def test_authority_never_raises_and_rejects_bad_spend():
    class Boom:
        def check(self, *a, **k):
            raise RuntimeError("gradient down")
    auth = AgencyAuthority(gradient=Boom(),
                           mandate_check=lambda *a, **k: type(
                               "D", (), {"ok": True, "reason": ""})())
    assert not auth.check("social.post").allowed
    assert not auth.can_spend(-5)
    assert not auth.can_spend(float("nan"))
    assert auth.can_spend(10)


def test_now_view_expired_lease_is_not_running():
    store = _store()
    it = _init(store, blocker="b")
    store.claim(it.id, owner="dead", lease_s=10, now=NOW - 100)
    view = now_view(store, now=NOW)
    assert view["running"] == [] and view["queued"] >= 0


def test_followthrough_validation_and_authority_deny():
    tracker = PlanTracker(authority=lambda a, c: 1 / 0)
    assert tracker.may_act("x") is False
    with pytest.raises(ValueError):
        tracker.wait_for(WaitRecord(correlation_id="c", trigger="t",
                                    next_review_at=NOW + 100,
                                    expires_at=NOW))
    tracker.wait_for(WaitRecord(correlation_id="c", trigger="t",
                                next_review_at=NOW, expires_at=NOW + 10),
                     now=NOW)
    assert len(tracker.due_waits(NOW + 5)) == 1
    assert tracker.due_waits(NOW + 20) == []  # expired, not due


def test_cluster_news_unicode_and_untitled():
    items = [{"title": "Москва новости"}, {"title": "北京新闻"},
             {"title": ""}, {"title": ""}]
    assert len(cluster_news(items)) == 4


def test_digest_batch_dedupe():
    claims = [Claim(text="same fact", source="a", observed_at=NOW),
              Claim(text="Same fact!", source="b", observed_at=NOW)]
    out = digest("src", claims, now=NOW)
    assert len(out.knowledge_delta) == 1


# -- department organ -----------------------------------------------------------

def test_department_registry_covers_every_module():
    registry = dept.specialist_registry()
    assert registry["uncovered_modules"] == []
    assert registry["unowned_capabilities"] == []
    assert dept.capability_matrix()["capability_invariant_holds"]


def test_department_health_qa_learning():
    assert dept.health()["ok"]
    assert dept.qa_self_check()["ok"]
    stats = dept.learning_stats()
    assert stats["shared_available"]


def test_department_self_test_machinery_only():
    result = dept.self_test()
    assert result["ok"] and result["machinery_only"]
    assert result["unverified_completed"] >= 6


def test_department_speed_and_fairness_proofs():
    speed = dept.speed_proof(initiatives=16, workers=8, handler_s=0.05)
    assert speed["ok"], speed
    assert speed["owner_wait_s"] < 0.25
    fairness = dept.fairness_proof()
    assert fairness["ok"] and fairness["ancient_chosen"]


def test_execute_parallel_denied_and_checker_paths():
    store = _store()
    _init(store, outcome="denied-task", objective="deals")
    _init(store, outcome="ok-task", objective="news")

    def handler(it):
        if it.objective == "deals":
            return {"denied": True, "blocker": "no mandate"}
        return {"ok": True, "stop_reason": "delivered",
                "verification": {"clusters": 0}}

    class FakeNews:
        def clusters(self):
            return []
    result = dept.execute_parallel(store, handler, capacity=4, now=NOW)
    by_obj = {r["objective"]: r["result"] for r in result["results"]}
    assert by_obj["deals"] == "denied"
    assert by_obj["news"] == "completed_unverified"
    # Checker-verified path on a fresh store.
    store2 = _store()
    _init(store2, outcome="news-task", objective="news")
    result2 = dept.execute_parallel(
        store2, handler, capacity=2, now=NOW,
        checker=Checker())
    # No adapters wired into checker -> rejected, stays active.
    assert result2["results"][0]["result"] == "checker_rejected"


def test_tool_surface_registers():
    from nomorals.tools.agency_department import register
    captured = {}

    class Registry:
        def register(self, name, **kw):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco
    register(Registry())
    out = captured["agency_department"](action="qa")
    assert out["ok"]
    assert captured["agency_department"](action="bogus")["ok"] is False
