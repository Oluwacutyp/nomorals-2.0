"""Wave 6 worker A: property + triage departments to corporation grade.

Covers the department organs (specialist registry, capability
invariant, profile sizing with owner override, parallel priority
lanes with per-key FIFO + reserved owner lane, learning with true
labels, metrics/health/doctor/QA, standalone proof, speed proof),
the parallel specialist stages, store thread-safety/recovery/
migration, and the learning wiring on the existing surfaces.
Isolated: temp NM_HOME, temp stores, no network/credentials/model.
"""

from __future__ import annotations

import importlib
import json
import os
import threading
import time

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Learning ledger + stores land in a temp home, never real."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    yield


# ---------------------------------------------------------------------------
# Property department
# ---------------------------------------------------------------------------

def test_property_registry_owns_every_capability():
    from nomorals.property import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
    assert len(registry["specialists"]) >= 8
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.property")
        assert spec["capabilities"] and spec["backends"]


def test_property_capability_invariant_and_owner_override(monkeypatch):
    from nomorals.property import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    monkeypatch.setenv("NM_PROPERTY_WORKERS", "64")
    monkeypatch.setenv("NM_PROPERTY_OWNER_RESERVE", "8")
    sizing = dept.property_sizing("termux")
    assert sizing["workers"] == 64  # owner override, unlimited
    assert sizing["owner_reserve"] == 8
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


def test_property_assess_stages_and_failure_label():
    from nomorals.property import department as dept

    out = dept.assess_listing(dept.synthetic_listings(1)[0])
    assert out["ok"] is True
    assert out["scam"]["verdict"]
    assert out["true_cost"]["total_kobo"] > 0
    assert out["value"]["high_kobo"] >= out["value"]["low_kobo"]
    empty = dept.assess_listing("")
    assert empty["ok"] is False
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    shared = stats["shared"]
    assert shared["successes"] >= 1
    assert shared["failures"] >= 1  # empty listing = failure, true label
    assert "evolution_targets" in stats


def test_property_learning_true_labels():
    from nomorals.core.department_learning import classify_outcome
    from nomorals.property import department as dept

    assert classify_outcome(False, "x", "errored") == "errored"
    assert classify_outcome(False, "", "denied") == "denied"
    assert classify_outcome(True, "", "permission") == "permission"
    assert classify_outcome(False, "", "stale") == "stale"
    denied = dept.record_property_outcome(
        "passport", False, detail="owner-only surface",
        status="denied")
    assert denied["label"] == "denied"
    assert denied["success"] is False
    stats = dept.learning_stats()["shared"]
    assert stats["access"]["denied"] >= 1
    # Denied never counts as department failure or success.
    assert stats["failures"] == 0


def test_property_batch_parallel_order_and_isolation():
    from nomorals.property import department as dept

    listings = dept.synthetic_listings(8)
    with dept.PropertyPipeline(workers=4, owner_reserve=1) as pipe:
        batch = pipe.assess_many(
            listings, keys=[f"chat-{i % 3}" for i in range(8)])
        assert len(batch) == 8
        assert all(row["ok"] for row in batch)
        mixed = pipe.assess_many(["", listings[0]])
        assert mixed[0]["ok"] is False
        assert mixed[1]["ok"] is True
        lane_stats = pipe.stats()["lanes"]
        assert lane_stats["workers"] == 4


def test_property_owner_lane_not_starved():
    from nomorals.property import department as dept

    with dept.PropertyPipeline(workers=4, owner_reserve=1) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.5),
                                background=True)
                    for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        result = pipe.submit(lambda: "owner-done",
                             owner=True).result(timeout=5)
        owner_wait = time.perf_counter() - started
        assert result == "owner-done"
        assert owner_wait < 0.3  # never behind the background backlog
        for blocker in blockers:
            blocker.result(timeout=5)  # background not starved either


def test_property_per_key_fifo():
    from nomorals.property import department as dept

    order: list[int] = []
    lock = threading.Lock()

    def job(i: int) -> None:
        time.sleep(0.02 * (3 - i % 3))
        with lock:
            order.append(i)

    with dept.PropertyPipeline(workers=4, owner_reserve=1) as pipe:
        futures = [pipe.submit(lambda i=i: job(i), key="same-chat")
                   for i in range(6)]
        for future in futures:
            future.result(timeout=5)
    assert order == list(range(6))


def test_property_cross_listing_parallel_groups():
    from nomorals.property import department as dept

    out = dept.cross_listing_groups([
        {"source": "jiji", "address": "12 Allen Avenue, Ikeja",
         "price": 3000000},
        {"source": "propertypro", "address": "12, Allen Avenue Ikeja",
         "price": 3000000},
        {"source": "jiji", "address": "4 Adeola Odeku, VI",
         "price": 6000000},
    ])
    assert out["pairs_checked"] == 3
    assert len(out["groups"]) == 2
    big = [g for g in out["groups"] if len(g["listings"]) == 2]
    assert big and big[0]["score"]["sources"] == 2


def test_property_circuit_breaker_retry_fallback():
    from nomorals.property import department as dept

    with dept.PropertyPipeline(workers=2, owner_reserve=1) as pipe:
        attempts = {"n": 0}

        def flaky():
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise RuntimeError("connection timeout")
            return "live"

        assert pipe.run_stage("fetch", "fetcher", flaky,
                              retries=3) == "live"
        assert attempts["n"] == 3

        def dead():
            raise RuntimeError("boom")

        assert pipe.run_stage("fetch", "dead-seam", dead,
                              fallback=lambda: "seeded") == "seeded"
        breaker = pipe.breaker("dead-seam")
        for _ in range(5):
            breaker.record_failure()
        assert breaker.status()["state"] == "open"
        assert pipe.run_stage("fetch", "dead-seam", dead,
                              fallback=lambda: "seeded") == "seeded"
        breaker.reset()  # owner override
        assert breaker.status()["state"] == "closed"


def test_property_doctor_qa_status_and_tool_dispatch():
    from nomorals.property import department as dept

    assert dept.qa_self_check()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.health()["ok"] is True
    status = dept.department_status()
    assert status["registry"]["unowned_capabilities"] == []
    assert status["tool_spec"]["name"] == "property"
    out = dept.run_property_department("health")
    assert out["ok"] is True and out["action"] == "health"
    out = dept.run_property_department(
        "assess", dept.synthetic_listings(1)[0])
    assert out["ok"] is True
    with pytest.raises(ValueError):
        dept.run_property_department("nope")


def test_property_tool_surface_records_learning():
    from nomorals.property import department as dept
    from nomorals.property.tools import run_property

    out = run_property("help")
    assert out["ok"] is True
    with pytest.raises(ValueError):
        run_property("bogus-action")
    actions = dept.metrics()["actions"]
    assert actions["help"]["success"] >= 1
    assert actions["bogus-action"]["failure"] >= 1


def test_property_stores_thread_safe_and_recovery(tmp_path):
    from nomorals.property.cross_listing import PropertyPassportStore
    from nomorals.property.scam import ScamStore
    from nomorals.property.value import ValueStore, estimate_value

    scam = ScamStore(str(tmp_path / "scam.db"))
    values = ValueStore(str(tmp_path / "values.db"))

    def work(i: int) -> None:
        scam.remember(f"hash{i}", f"{i} allen avenue ikeja",
                      "text", 1000 + i)
        estimate_value("2br flat in Surulere", store=values)

    threads = [threading.Thread(target=work, args=(i,))
               for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert scam.find_duplicate("hash3", "")
    assert values.history()

    path = tmp_path / "passports.json"
    path.write_text("{not json")
    store = PropertyPassportStore(str(path))
    assert store.recovered_from_corruption is True
    assert store.corrupt_backup and os.path.exists(
        store.corrupt_backup)
    created = store.create("12 Allen Avenue, Ikeja")
    assert created is not None
    again = PropertyPassportStore(str(path))
    assert again.by_address("12, Allen Avenue Ikeja") is not None
    assert again.status()["passports"] == 1


def test_property_standalone_proof_and_main(capsys):
    from nomorals.property import department as dept

    proof = dept.self_test()
    assert proof["ok"] is True, proof["checks"]
    assert dept.main(["qa"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    importlib.import_module("nomorals.property.__main__")


def test_property_speed_proof_owner_lane():
    from nomorals.property import department as dept

    proof = dept.speed_proof(12, workers=4)
    assert proof["batch_ok"] == 12
    assert proof["owner_result"] == "owner-done"
    assert proof["owner_wait_s_under_saturation"] < 0.3
    assert proof["speedup"] > 2  # I/O-bound lanes beat serial


def test_property_lazy_package_surface():
    import nomorals.property as prop

    assert prop.assess_listing is not None
    assert prop.PropertyPipeline is not None
    assert "assess_listing" in prop.__all__


# ---------------------------------------------------------------------------
# Triage department
# ---------------------------------------------------------------------------

def test_triage_registry_owns_every_capability():
    from nomorals.triage import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
    assert len(registry["specialists"]) >= 9
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.triage")


def test_triage_capability_invariant_and_owner_override(monkeypatch):
    from nomorals.triage import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    monkeypatch.setenv("NM_TRIAGE_WORKERS", "48")
    sizing = dept.triage_sizing("embedded")
    assert sizing["workers"] == 48
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


def test_triage_assess_and_classify_many():
    from nomorals.triage import department as dept

    out = dept.assess_issue(dept.synthetic_issues(1)[0])
    assert out["ok"] is True
    assert out["classification"]["priority"] == "P0"  # crash+data loss
    assert out["urgency"] is not None
    assert dept.assess_issue({})["ok"] is False
    batch = dept.classify_many(dept.synthetic_issues(8))
    assert len(batch) == 8
    assert all(row["priority"] for row in batch)
    # Input order preserved.
    assert [row["number"] for row in batch] == list(range(1, 9))


def test_triage_urgency_duplicates_pr_parallel():
    from nomorals.triage import department as dept

    ranked = dept.urgency_rank(dept.synthetic_issues(8), keep=3)
    assert ranked["ok"] is True
    assert ranked["critical"] >= 1
    assert len(ranked["ranked"]) <= 3
    dups = dept.duplicates_many(dept.synthetic_issues(8))
    assert any(row.get("candidates") for row in dups)
    prs = dept.pr_assess_many([{
        "pr": {"number": 1, "additions": 10, "deletions": 2,
               "changed_files": 1},
        "author": {"login": "demo", "permission": "WRITE"}}])
    assert prs and "state" in prs[0]


def test_triage_repos_parallel_and_denied_label(tmp_path):
    from nomorals.triage import department as dept
    from nomorals.triage.engine import TriageEngine
    from nomorals.triage.store import TriageStore

    def factory(repo: str):
        if repo == "owner/missing":
            return None  # GitHub not connected shape
        store = TriageStore(tmp_path / f"{repo.replace('/', '_')}.json")
        store.track(repo)
        for row in dept.synthetic_issues(3):
            store.upsert_item({**row, "repo": repo})
        return TriageEngine(None, store)

    out = dept.triage_repos(
        ["owner/a", "owner/b", "owner/missing"], factory)
    by_repo = {row["repo"]: row for row in out}
    assert by_repo["owner/a"]["ok"] is True
    assert by_repo["owner/b"]["ok"] is True
    assert by_repo["owner/missing"]["ok"] is False
    assert by_repo["owner/missing"]["label"] == "denied"
    stats = dept.learning_stats()["shared"]
    assert stats["access"]["denied"] >= 1


def test_triage_owner_lane_not_starved_and_per_repo_fifo():
    from nomorals.triage import department as dept

    with dept.TriagePipeline(workers=4, owner_reserve=1) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.5),
                                background=True)
                    for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        result = pipe.submit(lambda: "owner-done",
                             owner=True).result(timeout=5)
        assert result == "owner-done"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)

    order: list[int] = []
    lock = threading.Lock()

    def job(i: int) -> None:
        time.sleep(0.02 * (3 - i % 3))
        with lock:
            order.append(i)

    with dept.TriagePipeline(workers=4, owner_reserve=1) as pipe:
        futures = [pipe.submit(lambda i=i: job(i), key="repo:owner/a")
                   for i in range(6)]
        for future in futures:
            future.result(timeout=5)
    assert order == list(range(6))


def test_triage_circuit_breaker_retry_fallback():
    from nomorals.triage import department as dept

    with dept.TriagePipeline(workers=2, owner_reserve=1) as pipe:
        attempts = {"n": 0}

        def flaky():
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise RuntimeError("rate limit, retry")
            return "model"

        assert pipe.run_stage("classify", "model", flaky,
                              retries=3) == "model"

        def dead():
            raise RuntimeError("boom")

        assert pipe.run_stage("classify", "model-dead", dead,
                              fallback=lambda: "code-rung") == "code-rung"
        breaker = pipe.breaker("model-dead")
        for _ in range(5):
            breaker.record_failure()
        assert breaker.status()["state"] == "open"
        breaker.reset()
        assert breaker.status()["state"] == "closed"


def test_triage_store_recovery_migration_thread_safety(tmp_path):
    from nomorals.triage.store import SCHEMA_VERSION, TriageStore

    # Corrupt file: backed up + flagged, never silently blanked.
    path = tmp_path / "triage.json"
    path.write_text("{broken")
    store = TriageStore(path)
    assert store.recovered_from_corruption is True
    assert store.corrupt_backup and os.path.exists(
        store.corrupt_backup)
    assert store.schema_version == SCHEMA_VERSION

    # v1 file (no schema_version) migrates additively, data kept.
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({
        "repos": ["owner/demo"], "items": {}, "groups": [],
        "candidates": [], "decisions": [], "writes": [],
        "ruled_out": [], "next_decision": 1}))
    migrated = TriageStore(legacy)
    assert migrated.tracked() == ["owner/demo"]
    assert migrated.schema_version == SCHEMA_VERSION
    assert migrated.recovered_from_corruption is False

    # Parallel lanes hammering one store: no lost decisions.
    store2 = TriageStore(tmp_path / "parallel.json")

    def add(i: int) -> None:
        store2.add_decision({"kind": "scope", "question": f"q{i}",
                             "options": ["take"], "status": "open"})

    threads = [threading.Thread(target=add, args=(i,))
               for i in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    decisions = store2.decisions(status="open")
    assert len(decisions) == 24
    assert len({d["id"] for d in decisions}) == 24
    assert all("created_at" in d for d in decisions)
    reloaded = TriageStore(tmp_path / "parallel.json")
    assert len(reloaded.decisions(status="open")) == 24
    assert reloaded.status()["decisions"] == 24


def test_triage_stale_decision_audit(tmp_path):
    from nomorals.triage import department as dept
    from nomorals.triage.store import TriageStore

    store = TriageStore(tmp_path / "triage.json")
    store.add_decision({
        "kind": "scope", "question": "old?", "options": ["take"],
        "status": "open", "created_at": time.time() - 30 * 86400})
    store.add_decision({
        "kind": "scope", "question": "fresh?", "options": ["take"],
        "status": "open"})
    out = dept.audit_stale_decisions(store, max_age_days=14)
    assert len(out["stale"]) == 1
    assert out["stale"][0]["age_days"] >= 29
    stats = dept.learning_stats()["shared"]
    assert stats["failures"] >= 1  # stale = failure, true label


def test_triage_doctor_qa_status_and_tool_dispatch(tmp_path):
    from nomorals.triage import department as dept
    from nomorals.triage.store import TriageStore

    assert dept.qa_self_check()["ok"] is True
    assert dept.doctor()["ok"] is True
    store = TriageStore(tmp_path / "triage.json")
    store.track("owner/demo")
    status = dept.department_status(store)
    assert status["store"]["repos"][0]["repo"] == "owner/demo"
    assert status["tool_spec"]["name"] == "triage"
    assert "classify_batch" in status["tool_spec"]["department_actions"]
    out = dept.run_triage_department("health", store=store)
    assert out["ok"] is True
    out = dept.run_triage_department("classify_batch", "")
    assert out["ok"] is True
    assert len(out["result"]["results"]) == 8
    denied = dept.run_triage_department("stale_decisions")
    assert denied["ok"] is False  # needs store, honest refusal
    with pytest.raises(ValueError):
        dept.run_triage_department("nope")


def test_triage_engine_records_learning(tmp_path):
    from nomorals.triage import department as dept
    from nomorals.triage.engine import TriageEngine
    from nomorals.triage.store import TriageStore

    store = TriageStore(tmp_path / "triage.json")
    store.track("owner/demo")
    for row in dept.synthetic_issues(3):
        store.upsert_item(row)
    engine = TriageEngine(None, store)
    out = engine.triage("owner/demo")
    # Sync fails without a client: recorded errored, not success.
    assert out["synced"]["error"]
    actions = dept.metrics()["actions"]
    assert actions["sync"]["failure"] >= 1
    assert actions["triage"]["failure"] >= 1


def test_triage_standalone_proof_and_main(capsys):
    from nomorals.triage import department as dept

    proof = dept.self_test()
    assert proof["ok"] is True, proof["checks"]
    assert dept.main(["qa"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    importlib.import_module("nomorals.triage.__main__")


def test_triage_speed_proof_owner_lane():
    from nomorals.triage import department as dept

    proof = dept.speed_proof(24, workers=4)
    assert proof["batch_ok"] == 24
    assert proof["owner_result"] == "owner-done"
    assert proof["owner_wait_s_under_saturation"] < 0.3
    assert proof["speedup"] > 2


def test_triage_lazy_package_surface():
    import nomorals.triage as triage

    assert triage.TriageEngine is not None
    assert triage.TriagePipeline is not None
    assert "TriagePipeline" in triage.__all__
    assert "classify_many" in dir(triage)
