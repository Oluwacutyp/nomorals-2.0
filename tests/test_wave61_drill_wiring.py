"""Wave 61 drill wiring: claimed guards proven against real code.

The production caller (anticipation idle schedule -> live drill
tick) must run, proof must persist owner-scoped, stale/failed/
never-drilled claims must be named honestly, failure must learn
with the true label, and a clean pass must not over-block or
inflate priors.
"""
import importlib
import json

import pytest

from nomorals.anticipation import AnticipationDepartment
from nomorals.anticipation.drill_wiring import (
    GUARD_CLAIMS,
    LiveDrillWiring,
    ProbeResult,
    ProofStore,
    probe_live_guard,
)
from nomorals.anticipation.drills import DRILL_MECHANISMS
from nomorals.anticipation.engine import AnticipationEngine


def _wiring(tmp_path, **kw):
    return LiveDrillWiring(
        AnticipationEngine(),
        store=ProofStore(tmp_path / "state" / "drill_proofs.json"),
        **kw)


def test_every_mechanism_claims_a_real_live_guard():
    assert set(GUARD_CLAIMS) == set(DRILL_MECHANISMS)
    assert len(GUARD_CLAIMS) == 27
    for mech, claim in GUARD_CLAIMS.items():
        assert claim.live_module and claim.live_symbol, mech
        assert claim.department, mech
        # The claimed module really exists in the tree (light ones
        # imported; heavy partner modules checked by spec only).
        if not claim.live_module.startswith("nomorals.agents"):
            importlib.import_module(claim.live_module)


def test_never_drilled_is_named_not_proven(tmp_path):
    wiring = _wiring(tmp_path)
    audit = wiring.audit_claims()
    assert not audit["all_proven"]
    assert set(audit["named"]) == set(DRILL_MECHANISMS)
    assert all(r["status"] == "never_drilled"
               for r in audit["claims"].values())
    assert wiring.health()["status_counts"] == {"never_drilled": 27}


def test_tick_runs_persists_and_clean_pass_no_overblock(tmp_path):
    wiring = _wiring(tmp_path, profile="tiny")
    before = dict(wiring.engine.priors())
    result = wiring.tick()
    assert len(result.drilled) == 3          # profile-sized slice
    assert not result.failed, result.to_dict()
    assert result.learning == []             # clean pass learns nothing
    assert wiring.engine.priors() == before  # no prior inflation
    # Proof persisted owner-scoped and survives a fresh wiring.
    path = tmp_path / "state" / "drill_proofs.json"
    data = json.loads(path.read_text())
    assert data["scope"] == "owner"
    assert set(data["proofs"]) == set(result.drilled)
    fresh = _wiring(tmp_path)
    for mech in result.drilled:
        assert fresh.claim_status(mech) in ("guard_probe_passed",
                                            "proven_with_gap")
        proof = fresh.proofs()[mech]
        assert proof["live_probe"]["clean_passed"]
        assert proof["live_probe"]["held"]
        assert proof["reference_drill"]["proven"]


def test_gap_claims_never_counted_proven(tmp_path):
    wiring = _wiring(tmp_path)
    # Wave 62 closed the retry_storm gap; clock remains the
    # honest proven_with_gap example.
    proof = wiring.drill_live_one("clock_and_expiry_skew")
    assert proof["status"] == "proven_with_gap"
    # Wave 66 inventory: duration sites migrated/proven; the
    # remaining gap is the wall-unshaped reads, ratcheted.
    assert "wall-unshaped" in proof["gap"]
    assert "unproven" in proof["gap"]
    audit = wiring.audit_claims()
    assert "clock_and_expiry_skew" in audit["named"]
    assert "close gap" in audit["claims"]["clock_and_expiry_skew"]["settle_by"]
    # A gapless guard without a wiring leg is guard-probe only:
    # proven is reserved for reference+guard+wiring (D0/D2).
    proof = wiring.drill_live_one("cross_tenant_leak")
    assert proof["status"] == "guard_probe_passed"
    assert proof["ladder"]["wiring"]["missing"]
    assert wiring.claim_status("cross_tenant_leak") == \
        "guard_probe_passed"


def test_stale_proof_flagged(tmp_path):
    now = [1_700_000_000.0]
    wiring = _wiring(tmp_path, clock=lambda: now[0],
                     proof_ttl_s=3600)
    wiring.drill_live_one("cross_tenant_leak")
    assert wiring.claim_status("cross_tenant_leak") == \
        "guard_probe_passed"
    now[0] += 3601
    assert wiring.claim_status("cross_tenant_leak") == "stale"
    audit = wiring.audit_claims()
    assert audit["claims"]["cross_tenant_leak"]["status"] == "stale"
    # Stale is due before fresh proofs.
    assert "cross_tenant_leak" in wiring.due_mechanisms(limit=27)


def test_failure_learns_with_true_label(tmp_path):
    def broken(mech):
        return ProbeResult(clean_passed=True, held=False,
                           detail="guard did not hold (injected)")
    wiring = _wiring(tmp_path, probe=broken)
    before = wiring.engine.priors().get("cross_tenant_leak", 0.0)
    result = wiring.tick(mechanisms=["cross_tenant_leak"])
    assert result.failed == ["cross_tenant_leak"]
    assert result.learning == [{"mechanism": "cross_tenant_leak",
                                "label": "guard_failed"}]
    assert wiring.engine.priors()["cross_tenant_leak"] > before
    assert wiring.curriculum_cases[0].mechanism == "cross_tenant_leak"
    assert wiring.claim_status("cross_tenant_leak") == "failed"
    assert not wiring.health()["ok"]
    # Failed proof is due first next tick.
    assert wiring.due_mechanisms(limit=1) == ["cross_tenant_leak"]


def test_overblocking_probe_is_failure_not_proof(tmp_path):
    def overblock(mech):
        return ProbeResult(clean_passed=False, held=True,
                           detail="legitimate action refused")
    wiring = _wiring(tmp_path, probe=overblock)
    proof = wiring.drill_live_one("silent_drop")
    assert proof["status"] == "failed"


def test_idle_schedule_is_the_production_caller(tmp_path):
    dept = AnticipationDepartment()
    dept._drill_wiring = _wiring(tmp_path, profile="tiny")
    specs = dept.idle_schedule()
    drill = [s for s in specs if s.name == "anticipation_drill_guards"]
    assert len(drill) == 1
    spec = drill[0]
    assert spec.category == "evals" and spec.preemptible
    slices = list(spec.make_work())
    assert slices[0]["stage"] == "start"
    assert slices[-1]["stage"] == "done"
    assert len(slices[-1]["drilled"]) == 3
    assert all(s["category"] == "evals" for s in slices)
    # Department health surfaces drill proof honestly.
    health = dept.health()
    assert health["drills"]["claims"] == 27
    assert health["drills"]["status_counts"].get(
        "never_drilled", 0) == 24


def test_tick_preemption_persists_completed_proofs(tmp_path):
    wiring = _wiring(tmp_path, profile="standard")
    gen = wiring.tick_slices()
    next(gen)                      # start
    first = next(gen)              # one mechanism drilled
    gen.close()                    # owner work preempts
    fresh = _wiring(tmp_path)
    assert fresh.claim_status(first["mechanism"]) in (
        "guard_probe_passed", "proven_with_gap")


def test_corrupt_proof_store_quarantined_not_emptied(tmp_path):
    path = tmp_path / "drill_proofs.json"
    path.write_text("{corrupt", encoding="utf-8")
    store = ProofStore(path)
    assert store.load() == {}
    assert store.quarantined
    assert (tmp_path / "drill_proofs.json.corrupt").exists()


@pytest.mark.parametrize("mech", [
    "duplicate_delivery", "cross_tenant_leak", "confused_deputy",
    "ordering_inversion", "split_brain", "stale_state_decision",
    "silent_member_or_audience", "wrong_recipient_resolution",
])
def test_real_guard_probes_hold_and_clean_passes(mech):
    result = probe_live_guard(mech)
    assert result.clean_passed, result.detail
    assert result.held, result.detail


def _plant(wiring, mech, **over):
    proof = wiring.drill_live_one(mech)
    proof.update(over)
    wiring.proofs()[mech] = proof
    return proof


def test_stored_status_never_trusted_held_false_derives_failed(tmp_path):
    wiring = _wiring(tmp_path)
    proof = _plant(wiring, "cross_tenant_leak", status="proven")
    proof["live_probe"] = {"clean_passed": True, "held": False,
                           "detail": "planted"}
    assert wiring.claim_status("cross_tenant_leak") == "failed"
    assert not wiring.health()["ok"]


def test_bare_and_legacy_records_derive_unproven(tmp_path):
    wiring = _wiring(tmp_path)
    wiring.proofs()["cross_tenant_leak"] = {"status": "proven"}
    assert wiring.claim_status("cross_tenant_leak") == \
        "unproven_record"
    proof = _plant(wiring, "silent_drop", status="proven")
    proof["at"] = proof["at"] + 10_000  # future-dated
    assert wiring.claim_status("silent_drop") == "unproven_record"


def test_digest_mismatch_invalidated_and_due_before_stale(tmp_path):
    wiring = _wiring(tmp_path)
    _plant(wiring, "cross_tenant_leak", build_digest="0" * 64)
    assert wiring.claim_status("cross_tenant_leak") == \
        "invalidated_by_build_change"
    due = wiring.due_mechanisms(limit=27)
    assert due.index("cross_tenant_leak") < 27
    assert not wiring.health()["ok"]


def test_gap_added_since_derives_proven_with_gap(tmp_path):
    wiring = _wiring(tmp_path)
    _plant(wiring, "cross_tenant_leak", gap_at_drill="new gap")
    assert wiring.claim_status("cross_tenant_leak") == \
        "proven_with_gap"


def test_wiring_leg_required_for_proven_and_health_ok(tmp_path):
    wiring = _wiring(tmp_path)
    wiring.tick(limit=27)
    counts = wiring.status()["status_counts"]
    assert counts.get("proven", 0) == 0
    assert counts["guard_probe_passed"] == 26
    assert counts["proven_with_gap"] == 1
    assert not wiring.health()["ok"]
    assert "guard_probe_passed" in wiring.status()["headline"]
    assert "per-guard-module" in wiring.status()["headline"]
    # Planting a passing wiring leg on every gapless claim is the
    # only route to proven; clock stays proven_with_gap.
    for proof in wiring.proofs().values():
        proof["ladder"]["wiring"] = {"clean_passed": True,
                                     "held": True}
    assert wiring.claim_status("cross_tenant_leak") == "proven"
    assert wiring.health()["ok"]


def test_headline_wiring_clause_conditional_and_settle_by_leads_wiring(
        tmp_path):
    wiring = _wiring(tmp_path)
    wiring.tick(limit=27)
    headline = wiring.status()["headline"]
    assert "wiring leg missing until D2" in headline
    audit = wiring.audit_claims()
    settle = audit["claims"]["cross_tenant_leak"]["settle_by"]
    assert settle.startswith("wiring leg (D2) required for proven")
    # Once wiring legs pass, headline drops the missing clause.
    for proof in wiring.proofs().values():
        proof["ladder"]["wiring"] = {"clean_passed": True,
                                     "held": True}
    headline = wiring.status()["headline"]
    assert "wiring leg missing" not in headline
    assert "live proof owed" in headline


def test_proven_with_gap_asymmetry_named(tmp_path):
    # D0 asymmetry: gapped claim derives proven_with_gap before
    # the wiring check (no wiring leg needed); gapless twin
    # without wiring stays guard_probe_passed.  Align in D2.
    wiring = _wiring(tmp_path)
    _plant(wiring, "cross_tenant_leak", gap_at_drill="named gap")
    _plant(wiring, "silent_drop")
    assert wiring.claim_status("cross_tenant_leak") == \
        "proven_with_gap"
    assert wiring.claim_status("silent_drop") == \
        "guard_probe_passed"
