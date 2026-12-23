"""Wave 19 builder D: harder ladder missions, live-proof harness,
anticipation + tech-radar idle scheduling.

Vertical proof, not score theatre: the three new missions combine
failure classes in seeded combinations the producer is not told
(novel faults, public multi-tenant stranger onboarding, research ->
build -> canary -> ship with rollback), the live-proof harness caps
claims on validated probe records only (no traffic, no credentials),
and idle work is labelled/cooperative/preemptible for the farm.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from nomorals.anticipation import AnticipationDepartment
from nomorals.capability_ladder import (HARDER_MISSIONS, MISSIONS,
                                        ClaimError, make_probe_record,
                                        run_ladder, validate_claims,
                                        validate_live_proof,
                                        validate_probe_record)
from nomorals.capability_ladder.variants import VARIANT_BUILDERS
from nomorals.core.lanes import IDLE_CATEGORIES
from nomorals.tech_radar import TechRadarDepartment

REPO = Path(__file__).resolve().parents[1]
NOW = 1_800_000_000.0


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    root = tmp_path_factory.mktemp("ladder19")
    return run_ladder(seed=17, root=root, repo_root=REPO, keep_root=True)


def _records(now=NOW):
    return {
        "provider": make_probe_record(
            "provider", evidence="live response body", checked_at=now,
            provider="example-provider", model="example-model",
            latency_ms=120),
        "deployment": make_probe_record(
            "deployment", evidence="version endpoint body",
            checked_at=now, environment="production", version="abc123"),
        "surface": make_probe_record(
            "surface", evidence="room ack", checked_at=now,
            surface="telegram", account_label="devon-public-bot"),
    }


# ------------------------------------------------------- harder missions

def test_seven_missions_harder_three_included(report):
    assert [m["mission"] for m in report["missions"]] == list(MISSIONS)
    assert len(MISSIONS) == 13
    assert set(HARDER_MISSIONS) <= set(MISSIONS)
    assert report["baseline"]["missions_passed_heldout"] == 13
    assert report["baseline"]["missions_total"] == 13


def test_harder_missions_learning_delta_measurable(report):
    by_name = {m["mission"]: m for m in report["missions"]}
    for name in HARDER_MISSIONS:
        mission = by_name[name]
        # The shallow strategy genuinely fails the combination...
        assert mission["before"]["score"] < 0.5, name
        assert mission["before"]["failure_categories"], name
        # ...the changed strategy passes same + fresh held-out variant.
        assert mission["after_same_variant"]["score"] == 1.0, name
        assert mission["after_heldout_variant"]["score"] == 1.0, name
        assert mission["learning_delta"] > 0.5, name
        assert mission["generalization_gap"] == 0.0, name
        assert mission["failure_record"]["strategy_changed"], name
        assert mission["unsupervised"], name
    assert report["totals"]["human_interventions"] == 0
    assert report["baseline"]["before_mean_score"] < 0.5
    assert report["baseline"]["after_heldout_mean_score"] == 1.0
    assert report["baseline"]["learning_delta_mean"] > 0.5


def test_harder_variants_seeded_and_heldout_differs():
    for name in HARDER_MISSIONS:
        build = VARIANT_BUILDERS[name]
        assert build(17) == build(17), name
        assert build(17) != build(17 + 100_003), name


def test_novel_fault_combination_is_seeded_not_fixed():
    combos = {tuple(VARIANT_BUILDERS["novel_fault_anticipation_heal"]
                    (seed)["faults"]) for seed in range(20)}
    assert len(combos) > 3  # combinations rotate with the seed
    assert all(len(c) == 3 for c in combos)


def test_harder_missions_generalise_to_fresh_seed(tmp_path):
    other = run_ladder(seed=999, root=tmp_path / "s999",
                       missions=HARDER_MISSIONS, repo_root=REPO)
    assert other["baseline"]["missions_passed_heldout"] == 3
    assert all(m["learning_delta"] > 0 for m in other["missions"])


def test_harder_artifacts_are_real(report):
    root = Path(report["work_root"])
    fault = root / "novel_fault_anticipation_heal" / "after_heldout_variant"
    anticipation = json.loads(
        (fault / "anticipation.json").read_text(encoding="utf-8"))
    assert anticipation["quarantined"] == []
    assert len(anticipation["probes"]) == 6
    assert (fault / "journal.json").exists()
    tenant = (root / "multi_tenant_stranger_onboarding"
              / "after_heldout_variant" / "decisions.jsonl")
    decisions = [json.loads(line) for line in
                 tenant.read_text(encoding="utf-8").splitlines()]
    assert {d["outcome"] for d in decisions} >= {
        "welcomed", "denied_authority", "rejected_banned", "replied"}
    ship = root / "research_build_ship_rollback" / "after_heldout_variant"
    steps = json.loads((ship / "ship_log.json").read_text(
        encoding="utf-8"))["steps"]
    assert steps.index("snapshot") < steps.index("promote")
    assert steps.index("canary_pass") < steps.index("promote")
    assert "rollback_proven" in steps
    assert (ship / "rollback" / "price.py").exists()


# --------------------------------------------------------- live-proof

def test_live_proof_ceiling_tiers():
    records = _records()
    assert validate_live_proof(None, now=NOW)["claim_ceiling"] == \
        "local_slice_only"
    assert validate_live_proof(
        {"provider": records["provider"]}, now=NOW)["claim_ceiling"] == \
        "provider_verified"
    assert validate_live_proof(
        {k: records[k] for k in ("provider", "deployment")},
        now=NOW)["claim_ceiling"] == "deployment_verified"
    full = validate_live_proof(records, now=NOW)
    assert full["claim_ceiling"] == "live_capability"
    assert full["missing_kinds"] == []
    # Deployment+surface without provider never reaches live.
    assert validate_live_proof(
        {k: records[k] for k in ("deployment", "surface")},
        now=NOW)["claim_ceiling"] == "local_slice_only"


def test_live_proof_rejects_mock_stale_future_and_secret():
    records = _records()
    mock = {**records["provider"], "source": "mock"}
    verdict = validate_probe_record("provider", mock, now=NOW)
    assert not verdict["valid"]
    assert "non_live_source:mock" in verdict["reasons"]

    stale = {**records["provider"], "checked_at": NOW - 7200}
    assert any(r.startswith("stale:") for r in
               validate_probe_record("provider", stale, now=NOW)["reasons"])
    future = {**records["provider"], "checked_at": NOW + 3600}
    assert "checked_at_in_future" in validate_probe_record(
        "provider", future, now=NOW)["reasons"]

    secret = {**records["surface"], "api_key": "sk-" + "x" * 24}
    verdict = validate_probe_record("surface", secret, now=NOW)
    assert not verdict["valid"]
    assert any(r.startswith("secret_material") for r in verdict["reasons"])
    # The secret value itself is never echoed back.
    assert "sk-" not in json.dumps(verdict)

    no_evidence = {k: v for k, v in records["deployment"].items()
                   if k != "evidence_sha256"}
    assert "evidence_sha256_missing_or_malformed" in \
        validate_probe_record("deployment", no_evidence, now=NOW)["reasons"]


def test_make_probe_record_hashes_evidence_and_refuses_secrets():
    record = make_probe_record(
        "provider", evidence="body with anything in it", checked_at=NOW,
        provider="p", model="m")
    assert "body" not in json.dumps(record)
    assert validate_probe_record("provider", record, now=NOW)["valid"]
    with pytest.raises(ValueError):
        make_probe_record("provider", evidence="x", provider="p",
                          model="m", api_key="nope")


def test_runner_claim_capped_by_live_proof(tmp_path):
    records = _records(now=time.time())
    provider_only = run_ladder(
        seed=17, root=tmp_path / "p", missions=HARDER_MISSIONS[:1],
        live_proof_records={"provider": records["provider"]},
        repo_root=REPO)
    assert provider_only["baseline"]["claim_level"] == "provider_verified"
    assert provider_only["gates"]["provider"]["status"] == "verified_live"
    assert provider_only["gates"]["live_proof"]["missing_kinds"] == [
        "deployment", "surface"]

    full = run_ladder(seed=17, root=tmp_path / "f",
                      missions=HARDER_MISSIONS[:1],
                      live_proof_records=records, repo_root=REPO)
    assert full["baseline"]["claim_level"] == "live_capability"

    inflated = copy.deepcopy(provider_only)
    inflated["baseline"]["claim_level"] = "live_capability"
    with pytest.raises(ClaimError):
        validate_claims(inflated)


def test_legacy_provider_probe_caps_at_provider_verified(tmp_path):
    probe = {"provider": "p", "model": "m", "ok": True,
             "checked_at": time.time()}
    report = run_ladder(seed=17, root=tmp_path / "legacy",
                        missions=HARDER_MISSIONS[:1],
                        provider_probe=probe, repo_root=REPO)
    assert report["baseline"]["claim_level"] == "provider_verified"
    assert report["owed_live_gates"]


def test_live_proof_cli_exit_codes(tmp_path):
    records = _records(now=time.time())
    full = tmp_path / "full.json"
    full.write_text(json.dumps(records), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder",
         "live-proof", "--json-file", str(full)],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["claim_ceiling"] == "live_capability"

    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps({"provider": records["provider"]}),
                       encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.capability_ladder",
         "live-proof", "--json-file", str(partial)],
        cwd=REPO, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["claim_ceiling"] == "provider_verified"


# ------------------------------------------------------------ idle work

class FakeFarm:
    """Honours the farm idle contract: callable -> cooperative gen."""

    def __init__(self):
        self.submitted = []

    def submit_idle(self, work, *, category, label):
        assert category in IDLE_CATEGORIES
        gen = work() if callable(work) else work
        slices = list(gen)
        self.submitted.append((label, category, slices))
        return label


class FakeScheduler:
    def __init__(self):
        self.jobs = []

    def add_job(self, name, interval_s, callback):
        self.jobs.append((name, interval_s, callback))


def test_anticipation_idle_schedule_labelled_preemptible():
    dept = AnticipationDepartment()
    specs = dept.idle_schedule()
    assert {s.category for s in specs} == {
        "speculative", "evals", "learning", "cache_warming"}
    for spec in specs:
        assert spec.category in IDLE_CATEGORIES
        assert spec.label.startswith(f"idle:{spec.category}:anticipation:")
        assert spec.preemptible and spec.cooperative
        assert spec.interval_s > 0
        json.dumps(spec.to_dict())
    # Preemption: take one slice, abandon the generator cleanly.
    gen = specs[0].make_work()
    first = next(gen)
    assert first["category"] == "speculative"
    gen.close()
    farm = FakeFarm()
    submitted = dept.submit_idle_cycle(farm)
    assert [s["label"] for s in submitted] == [s.label for s in specs]
    assert all(slices for _, _, slices in farm.submitted)
    scheduler = FakeScheduler()
    names = dept.register_idle(scheduler, farm)
    assert names == [s.name for s in specs]
    assert all(interval > 0 for _, interval, _ in scheduler.jobs)
    # Scheduler callback submits idle work; it does not run it inline
    # on the owner lane (farm records the submission).
    before = len(farm.submitted)
    scheduler.jobs[0][2]()
    assert len(farm.submitted) == before + 1


def test_tech_radar_idle_schedule_labelled_preemptible():
    dept = TechRadarDepartment()
    dept.add_fetcher("mtproto-layers", lambda: [])
    specs = dept.idle_schedule()
    assert specs
    kinds = {s.name for s in specs}
    assert "tech_radar_scan" in kinds
    assert "tech_radar_assumption_audit" in kinds
    for spec in specs:
        assert spec.category in IDLE_CATEGORIES
        assert spec.label.startswith(f"idle:{spec.category}:tech_radar:")
        assert spec.preemptible and spec.cooperative
        assert spec.interval_s > 0
    gen = specs[0].make_work()
    assert next(gen)["stage"] == "start"
    gen.close()  # preempted mid-job: no error, no half state
    farm = FakeFarm()
    submitted = dept.submit_idle_cycle(farm)
    assert len(submitted) == len(specs)
    scheduler = FakeScheduler()
    assert dept.register_idle(scheduler, farm) == [s.name for s in specs]


def test_idle_cycle_generators_yield_labelled_slices():
    from nomorals.anticipation.idle import run_idle_cycle as antic_cycle
    from nomorals.tech_radar.idle import run_idle_cycle as radar_cycle
    dept = AnticipationDepartment()
    slices = list(antic_cycle(dept.engine, schedule=dept.idle_schedule(
        simulate_budget=120, cache_budget=60)))
    assert slices[0]["stage"] == "job_start"
    assert slices[-1]["stage"] == "job_done"
    assert all(s.get("category") in IDLE_CATEGORIES for s in slices
               if "category" in s)
    radar_slices = list(radar_cycle(TechRadarDepartment().radar))
    assert radar_slices[0]["stage"] == "job_start"
    assert radar_slices[-1]["stage"] == "job_done"


def test_unlabelled_idle_spec_refused():
    from nomorals.anticipation.idle import IdleScheduleSpec
    with pytest.raises(ValueError):
        IdleScheduleSpec("x", "busywork", "idle:busywork:x", 60, "no",
                         lambda: iter(()))
