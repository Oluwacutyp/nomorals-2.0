"""Wave-6 matching + family departments: corporation contract.

Matching: package surface preserved, specialists/health/QA, parallel
mechanism pipeline (verified, error-isolated), keyed per-store lanes
(multi-group curation/feedback), candidate index (cache, search,
migration, corrupt quarantine), run ledger, true-labelled learning
on success AND failure (chat + department), standalone proof.

Family: closed allowlist unchanged, scope isolation (owner-private
vs group vs visible-to-actor — no leaks in board/search/digests/
exports/learning/health), claimed role ignored, revoked cut, child
kid-safe, digest cache scope-keying, integrity quarantine, parallel
per-person lanes, standalone proof.
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import nomorals.family as family_pkg
import nomorals.family.__main__ as family_main
import nomorals.matching as matching_pkg
import nomorals.matching.__main__ as matching_main
from nomorals.family import (
    SPECIALISTS as FAMILY_SPECIALISTS,
)
from nomorals.family import (
    TOOL_SPEC as FAMILY_TOOL_SPEC,
)
from nomorals.family import (
    DigestCache,
    Household,
    audit_digest,
    export_household,
    family_health,
    integrity_check,
    kid_safe_scan_many,
    locale_matrix,
    locales,
    member_digests,
    members,
    policy,
    registry,
    roles,
    safety,
    search_visible,
    shared_board,
    store,
    validate_export,
)
from nomorals.family import department as family_dept
from nomorals.family import (
    department_tool_spec as family_tool_spec,
)
from nomorals.family import (
    learning_stats as family_learning,
)
from nomorals.family import (
    metrics as family_metrics,
)
from nomorals.family import (
    parallel_map as family_parallel_map,
)
from nomorals.family import (
    qa_self_check as family_qa,
)
from nomorals.family import (
    record_outcome as family_record,
)
from nomorals.family import (
    resolve_workers as family_workers,
)
from nomorals.family import (
    run_department_action as family_action,
)
from nomorals.family import (
    self_proof as family_proof,
)
from nomorals.family.registry import FAMILY_TOOL_NAMES, family_registry
from nomorals.matching import (
    MECHANISMS,
    Candidate,
    CandidateIndex,
    DailyBatchStore,
    MatchRunLedger,
    Questionnaire,
    add_candidates_many,
    batches,
    chat,
    curate_many,
    explain_many,
    failures,
    feedback_many,
    keyed_parallel_map,
    match_many,
    matching_health,
    parallel_map,
    questionnaire,
    resolve_workers,
    run_mechanism,
    score_many,
    stable,
    stable_match,
    tools,
    verify_many,
    verify_stable,
)
from nomorals.matching import (
    SPECIALISTS as MATCHING_SPECIALISTS,
)
from nomorals.matching import (
    TOOL_SPEC as MATCHING_TOOL_SPEC,
)
from nomorals.matching import department as matching_dept
from nomorals.matching import (
    department_tool_spec as matching_tool_spec,
)
from nomorals.matching import (
    learning_stats as matching_learning,
)
from nomorals.matching import (
    metrics as matching_metrics,
)
from nomorals.matching import (
    qa_self_check as matching_qa,
)
from nomorals.matching import (
    record_outcome as matching_record,
)
from nomorals.matching import (
    run_department_action as matching_action,
)
from nomorals.matching import (
    self_proof as matching_proof,
)

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def test_matching_surface_preserved():
    assert matching_pkg.Candidate is batches.Candidate
    assert matching_pkg.stable_match is stable.stable_match
    assert matching_pkg.Questionnaire is questionnaire.Questionnaire
    assert matching_main.main is matching_dept.main
    for name in ("curate_daily", "mmr_rerank", "explain_pick",
                 "stable_match_capacities", "roommate_match",
                 "top_trading_cycles", "serial_dictatorship",
                 "optimal_assignment", "verify_roommate_stable",
                 "DealBreaker", "Question", "SECTIONS",
                 "IMPORTANCE_WEIGHTS"):
        assert name in matching_pkg.__all__
    assert chat.control_match is not None
    assert tools.register is not None
    assert failures.failure_count() >= 0


def test_matching_specialists_health_qa():
    assert {"curation", "mechanisms", "verification", "preferences",
            "deal-breakers", "chat-surface", "tool-surface",
            "index", "run-ledger", "pipeline",
            "corporation"} <= set(MATCHING_SPECIALISTS)
    health = matching_health()
    assert health["department"] == "matching"
    assert health["status"] == "ok"
    assert health["surfaces"] == ["gig", "community", "learning"]
    assert set(health["mechanisms"]) == set(MECHANISMS)
    assert "run" in health["chat_verbs"]
    qa = matching_qa()
    assert qa["ok"], qa["checks"]


def test_matching_lanes_order_keyed_owner(monkeypatch):
    assert parallel_map(lambda n: n * n, range(40), workers=8) == \
        [n * n for n in range(40)]
    captured = parallel_map(lambda n: 1 // n, [2, 0, 1], workers=3,
                            capture_errors=True)
    assert captured[0] == 0 and captured[1]["ok"] is False
    seen: list[tuple[str, int]] = []
    keyed = keyed_parallel_map(
        lambda item: seen.append(item) or item,
        [("a", i) for i in range(4)] + [("b", i) for i in range(4)],
        key=lambda item: item[0], workers=2)
    assert len(keyed) == 8
    assert [n for k, n in seen if k == "a"] == list(range(4))
    assert [n for k, n in seen if k == "b"] == list(range(4))
    assert resolve_workers(0, items=500) >= 500  # owner unlimited
    monkeypatch.setenv("NM_MATCHING_WORKERS", "7")
    assert resolve_workers() == 7
    monkeypatch.setenv("NM_MATCHING_WORKERS", "0")
    assert resolve_workers(items=64) >= 64


def _prefs(ids, others, shift):
    return {who: others[(i + shift) % len(others):]
            + others[:(i + shift) % len(others)]
            for i, who in enumerate(ids)}


def test_matching_mechanisms_verified():
    props = [f"p{i}" for i in range(8)]
    revs = [f"r{i}" for i in range(8)]
    jobs = [
        {"mechanism": "stable", "proposers": props, "reviewers": revs,
         "proposer_prefs": _prefs(props, revs, 1),
         "reviewer_prefs": _prefs(revs, props, 2)},
        {"mechanism": "capacities", "proposers": props,
         "reviewers": revs[:4],
         "proposer_prefs": _prefs(props, revs[:4], 1),
         "reviewer_prefs": _prefs(revs[:4], props, 0),
         "capacities": {r: 2 for r in revs[:4]}},
        {"mechanism": "roommates", "pool": props,
         "prefs": _prefs(props, props, 1)},
        {"mechanism": "ttc", "agents": props[:3],
         "endowments": {props[i]: f"i{i}" for i in range(3)},
         "prefs": {props[0]: ["i1", "i0", "i2"],
                   props[1]: ["i0", "i1", "i2"],
                   props[2]: ["i2", "i0", "i1"]}},
        {"mechanism": "draft", "agents": props[:3], "items": revs[:3],
         "prefs": {p: revs[:3] for p in props[:3]}, "seed": 3},
        {"mechanism": "assign",
         "scores": {"a": {"x": 9, "y": 1}, "b": {"x": 8, "y": 7}}},
        {"mechanism": "bogus"},
    ]
    out = match_many(jobs, workers=4)
    assert out["ok_count"] == 6 and out["failed"] == 1  # bogus isolated
    assert out["results"][0]["stable"] is True
    assert out["results"][0]["blocking_pairs"] == 0
    assert out["results"][1]["matched"] == 8
    assert out["results"][5]["result"] == {"a": "x", "b": "y"}
    with pytest.raises(ValueError):
        run_mechanism({"mechanism": "nope"})
    # Verification catches a planted unstable result.
    planted = verify_many([{
        "result": {"p0": "r1", "p1": "r0"},
        "proposer_prefs": {"p0": ["r0", "r1"], "p1": ["r0", "r1"]},
        "reviewer_prefs": {"r0": ["p0", "p1"], "r1": ["p0", "p1"]}}])
    assert planted["failed"] == 1
    # Specialist truth agrees with the pipeline verdict.
    result = stable_match(props, revs, _prefs(props, revs, 1),
                          _prefs(revs, props, 2))
    ok, blockers = verify_stable(result, _prefs(props, revs, 1),
                                 _prefs(revs, props, 2))
    assert ok and not blockers


def test_matching_score_explain_dealbreakers():
    cands = [
        Candidate(candidate_id="c1", title="Python gig",
                  tags=("python",), quality=0.9,
                  attributes={"budget": 500}),
        {"candidate_id": "c2", "title": "Design gig",
         "tags": ["design"], "quality": 0.9,
         "attributes": {"budget": 50}},
        {"title": "no id"},
    ]
    out = score_many(cands, {"python": 5.0}, dealbreakers=[
        {"name": "budget-floor", "attribute": "budget",
         "predicate": "ge", "value": 100}])
    assert out["results"][0]["candidate_id"] == "c1"
    assert out["results"][0]["passes_dealbreakers"] is True
    by_id = {r.get("candidate_id"): r for r in out["results"]}
    assert by_id["c2"]["failed_dealbreakers"] == ["budget-floor"]
    assert out["failed"] == 1  # id-less candidate, isolated
    explained = explain_many(cands[:2], {"python": 5.0})
    assert explained["ok_count"] == 2
    assert "Python gig" in explained["results"][0]["explanation"]


def test_matching_multi_group_curation(tmp_path):
    groups = 6
    add_jobs, curate_jobs = [], []
    for g in range(groups):
        db = str(tmp_path / f"g{g}.db")
        surface = ("gig", "community", "learning")[g % 3]
        add_jobs.append({
            "db_path": db, "surface": surface,
            "candidates": [
                {"candidate_id": f"g{g}-c{i}", "title": f"Pick {i}",
                 "tags": ["python" if i % 2 else "design"],
                 "quality": 0.4 + (i % 5) / 10}
                for i in range(12)]})
        curate_jobs.append({
            "db_path": db, "surface": surface, "owner": f"owner-{g}",
            "preferences": {"python": 5.0}, "n": 4, "seed": 9,
            "now": 1_700_000_000.0})
    added = add_candidates_many(add_jobs)
    assert added["failed"] == 0
    curated = curate_many(curate_jobs)
    assert curated["failed"] == 0
    assert all(len(r["batch"]) == 4 for r in curated["results"])
    # Same store again: stored batch is stable all day.
    again = curate_many(curate_jobs)
    assert [r["batch"] for r in again["results"]] == \
        [r["batch"] for r in curated["results"]]
    feedback = feedback_many([
        {"db_path": job["db_path"], "surface": job["surface"],
         "owner": job["owner"],
         "candidate_id": curated["results"][g]["batch"][0],
         "liked": True}
        for g, job in enumerate(curate_jobs)])
    assert feedback["failed"] == 0
    # Empty pool is a failed item under its true label.
    empty = curate_many([{"db_path": str(tmp_path / "empty.db"),
                          "surface": "gig", "owner": "o"}])
    assert empty["failed"] == 1
    # Specialist store agrees.
    store0 = DailyBatchStore(str(tmp_path / "g0.db"))
    assert len(store0.candidates("gig")) == 12


def test_matching_index_and_ledger(tmp_path):
    index = CandidateIndex(tmp_path / "index.json")
    cands = [{"candidate_id": f"c{i}", "title": f"Python role {i}",
              "tags": ["python"], "quality": 0.5 + i / 100}
             for i in range(10)]
    first = index.refresh("gig", cands)
    second = index.refresh("gig", cands)
    assert first["cache_hits"] == 0 and second["cache_hits"] == 10
    index.refresh("community", cands[:3])  # same ids, other surface
    assert index.search("python role 3")["count"] >= 1
    assert index.search(tag="python", surface="gig")["count"] == 10
    dupes = index.duplicates()
    assert len(dupes["cross_surface"]) == 3
    index.save()
    reloaded = CandidateIndex(tmp_path / "index.json")
    assert reloaded.stats()["entries"] == 13
    (tmp_path / "index.json").write_text("{corrupt", encoding="utf-8")
    recovered = CandidateIndex(tmp_path / "index.json")
    assert recovered.recovery
    assert any(p.name.startswith("index.json.corrupt-")
               for p in tmp_path.iterdir())
    # Legacy v0 plain shape migrates.
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps(
        {"gig\x1fc1": {"surface": "gig", "candidate_id": "c1",
                       "title": "Old", "tags": [], "quality": 0.5,
                       "attributes": {}}}), encoding="utf-8")
    migrated = CandidateIndex(legacy)
    assert migrated.stats()["entries"] == 1
    assert any("migrated" in r for r in migrated.recovery)

    ledger = MatchRunLedger(tmp_path / "ledger.json")
    props = [f"p{i}" for i in range(5)]
    revs = [f"r{i}" for i in range(5)]
    out = match_many([
        {"mechanism": "stable", "surface": "gig", "proposers": props,
         "reviewers": revs, "proposer_prefs": _prefs(props, revs, 1),
         "reviewer_prefs": _prefs(revs, props, 1)}], ledger=ledger)
    assert out["failed"] == 0 and len(ledger.runs) == 1
    assert ledger.runs[0]["stable"] is True
    assert "proposer_prefs" not in json.dumps(ledger.runs)
    ledger.save()
    assert MatchRunLedger(tmp_path / "ledger.json").stats()["runs"] == 1
    assert ledger.stats()["by_mechanism"]["stable"]["ok"] == 1


def test_matching_learning_true_labels(tmp_path):
    ctx = SimpleNamespace(
        matching_batch_store=DailyBatchStore(str(tmp_path / "b.db")),
        matching_questionnaire=Questionnaire(
            owner="o", db_path=str(tmp_path / "q.db")),
        matching_owner="o", matching_surface="gig")
    before = matching_metrics()["actions"].copy()
    reply = chat.control_match("add c1 | Python gig | python", context=ctx)
    assert "registered" in reply
    reply = chat.control_match("daily gig 3", context=ctx)
    assert "Python gig" in reply
    reply = chat.control_match("remove missing", context=ctx)
    assert "no candidate" in reply
    reply = chat.control_match("bogusverb", context=ctx)
    assert "/match" in reply
    actions = matching_metrics()["actions"]
    assert actions["chat_add"]["success"] > \
        before.get("chat_add", {}).get("success", 0)
    assert actions["chat_daily"]["success"] >= 1
    assert actions["chat_remove"]["failure"] >= 1
    assert actions["chat_unknown"]["denied"] >= 1
    matching_record("wave6_probe", False, detail="failure teaches")
    matching_record("wave6_probe", False, status="denied",
                    detail="denied slice")
    probe = matching_metrics()["actions"]["wave6_probe"]
    assert probe["failure"] >= 1 and probe["denied"] >= 1
    stats = matching_learning()
    assert stats["department"] == "matching"
    assert "shared" in stats and "evolution_targets" in stats


def test_matching_tool_spec_and_dispatcher():
    spec = matching_tool_spec()
    assert spec == MATCHING_TOOL_SPEC
    assert "match_many" in spec["department_actions"]
    assert matching_action("health")["ok"] is True
    assert matching_action("specialists")["result"] is \
        MATCHING_SPECIALISTS
    out = matching_action("score_many", candidates=[
        {"candidate_id": "c1", "title": "T", "tags": [],
         "quality": 0.5}])
    assert out["ok_count"] == 1
    with pytest.raises(ValueError):
        matching_action("nope")


def test_matching_standalone_proof():
    proof = matching_proof(groups=6, candidates=15, match_jobs=8,
                           match_size=16)
    assert proof["ok"] is True
    assert proof["speed"]["curate_batches_equal"] is True
    assert proof["speed"]["match_results_equal"] is True
    assert proof["all_stable_verified"] is True
    assert proof["qa"]["ok"] is True


# ---------------------------------------------------------------------------
# Family
# ---------------------------------------------------------------------------

def _household(tmp_path: Path) -> Household:
    household = Household(tmp_path / "fam")
    household.add_person(actor_id="owner1", actor_role="owner",
                         person_id="owner1", display_name="Owner",
                         role="owner")
    for pid, role in (("adult1", "adult"), ("teen1", "teen"),
                      ("kid1", "child")):
        household.add_person(actor_id="owner1", actor_role="owner",
                             person_id=pid, display_name=pid.title(),
                             role=role)
    reg = family_registry(tmp_path / "fam")
    for member in household.list_members(actor_role="owner"):
        pid, role = member["person_id"], member["role"]
        for i in range(4):
            reg.call("family_item_put", actor_id=pid, actor_role=role,
                     person_id=pid, item_id=f"{pid}-item{i}",
                     kind="note",
                     title=f"{pid} {'shared' if i % 2 else 'private'} "
                           f"note {i}",
                     body=f"secret body {pid} {i}",
                     visibility="shared" if i % 2 else "private")
    return household


def test_family_surface_and_allowlist_unchanged():
    assert family_pkg.Household is members.Household
    assert family_pkg.PerPersonStore is store.PerPersonStore
    assert family_main.main is family_dept.main
    assert family_pkg.locales is locales
    assert family_pkg.policy is policy
    assert family_pkg.registry is registry
    assert family_pkg.roles is roles
    assert family_pkg.safety is safety
    # The closed allowlist is exactly what it was: department
    # actions are owner-side and never family-facing tools.
    assert set(FAMILY_TOOL_NAMES) == {
        "family_audit_list", "family_item_delete", "family_item_get",
        "family_item_list", "family_item_put", "family_item_share",
        "family_kid_check", "family_person_add", "family_person_list",
        "family_person_revoke"}
    assert not any("department" in name or "digest" in name
                   or "export" in name for name in FAMILY_TOOL_NAMES)
    assert set(policy.FAMILY_CAPABILITIES) == {
        "family.profile", "family.item", "family.share",
        "family.audit", "family.safety"}


def test_family_no_absolute_imports():
    family_dir = ROOT / "nomorals" / "family"
    for path in sorted(family_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                assert not mod.startswith("nomorals."), \
                    f"{path.name}: absolute import {mod}"
                assert "vault" not in mod


def test_family_specialists_health_qa(tmp_path):
    assert {"roster", "audit", "per-person-store", "roles", "policy",
            "tool-registry", "kid-safety", "locales",
            "scope-pipeline", "export", "integrity", "pipeline",
            "corporation"} <= set(FAMILY_SPECIALISTS)
    health = family_health()
    assert health["department"] == "family"
    assert health["status"] == "ok"
    assert health["scopes"] == ["owner-private", "group"]
    household = _household(tmp_path)
    health = family_health(household)
    assert health["household"]["members"] == 4
    assert health["household"]["by_role"]["owner"] == 1
    # Health carries counts only — no names, titles or bodies.
    blob = json.dumps(health)
    assert "secret body" not in blob and "private note" not in blob
    qa = family_qa()
    assert qa["ok"], qa["checks"]
    assert locale_matrix()["default"] == "ng"
    assert locale_matrix()["count"] >= 7


def test_family_scope_isolation(tmp_path):
    household = _household(tmp_path)
    reg = family_registry(tmp_path / "fam")
    # Peer-private denied; shared readable; claimed role ignored.
    with pytest.raises(PermissionError):
        reg.call("family_item_get", actor_id="adult1",
                 actor_role="adult", person_id="owner1",
                 item_id="owner1-item0")
    assert reg.call("family_item_get", actor_id="adult1",
                    actor_role="adult", person_id="owner1",
                    item_id="owner1-item1")["visibility"] == "shared"
    with pytest.raises(PermissionError):
        reg.call("family_audit_list", actor_id="adult1",
                 actor_role="owner")
    with pytest.raises(LookupError):
        reg.call("family_department_digest", actor_id="owner1",
                 actor_role="owner")
    # Group board private-free even for the owner.
    for actor in ("owner1", "adult1", "kid1"):
        board = shared_board(household, actor)
        assert board["scope"] == "group" and board["count"] > 0
        assert all(it["visibility"] == "shared"
                   for it in board["items"])
        assert "private note" not in json.dumps(board["items"])
    # Search: peer cannot find private; owner can; group cannot.
    assert search_visible(household, "adult1",
                          "owner1 private note")["count"] == 0
    assert search_visible(household, "owner1",
                          "owner1 private note")["count"] >= 1
    assert search_visible(household, "owner1", "private",
                          scope="group")["count"] == 0
    hits = search_visible(household, "owner1", "secret body")
    assert hits["count"] > 0
    assert all("body" not in hit for hit in hits["hits"])
    # Digests: counts only, scope-correct totals.
    owner_digest = member_digests(household, "owner1")
    peer_digest = member_digests(household, "adult1")
    assert owner_digest["scope"] == "owner-private"
    assert peer_digest["scope"] == "visible-to-actor"
    owner_total = sum(d["visible_items"]
                      for d in owner_digest["digests"])
    peer_total = sum(d["visible_items"]
                     for d in peer_digest["digests"])
    assert owner_total == 16 and peer_total == 10  # own 4 + shared 6
    assert "secret" not in json.dumps(owner_digest["digests"])
    # Non-member / revoked actors refused everywhere.
    with pytest.raises(PermissionError):
        shared_board(household, "stranger")
    household.revoke_person(actor_id="owner1", actor_role="owner",
                            person_id="teen1", reason="test")
    with pytest.raises(PermissionError):
        member_digests(household, "teen1")
    peer_after = member_digests(household, "adult1")
    assert all(d["person_id"] != "teen1"
               for d in peer_after["digests"])
    owner_after = member_digests(household, "owner1")
    teen = next(d for d in owner_after["digests"]
                if d["person_id"] == "teen1")
    assert teen["status"] == "revoked" and teen["visible_items"] == 4


def test_family_digest_cache_scope_keyed(tmp_path):
    household = _household(tmp_path)
    cache = DigestCache()
    owner_first = member_digests(household, "owner1", cache=cache)
    peer_first = member_digests(household, "adult1", cache=cache)
    # Peer's digests are NOT served from the owner's cache entries.
    assert not any(d.get("cache_hit") for d in peer_first["digests"])
    owner_again = member_digests(household, "owner1", cache=cache)
    assert all(d.get("cache_hit") for d in owner_again["digests"])
    assert sum(d["visible_items"] for d in owner_first["digests"]) > \
        sum(d["visible_items"] for d in peer_first["digests"])
    # Changed bytes invalidate: add an item, digest recomputes.
    reg = family_registry(tmp_path / "fam")
    reg.call("family_item_put", actor_id="adult1", actor_role="adult",
             person_id="adult1", item_id="adult1-new", kind="note",
             title="new shared", body="x", visibility="shared")
    owner_third = member_digests(household, "owner1", cache=cache)
    adult = next(d for d in owner_third["digests"]
                 if d["person_id"] == "adult1")
    assert adult["visible_items"] == 5 and not adult["cache_hit"]


def test_family_exports_and_integrity(tmp_path):
    household = _household(tmp_path)
    group_export = export_household(household, "adult1", scope="group")
    assert validate_export(group_export)["ok"]
    assert all(it["visibility"] == "shared"
               for it in group_export["items"])
    assert "audit" not in group_export
    assert "private note" not in json.dumps(group_export)
    with pytest.raises(PermissionError):
        export_household(household, "adult1", scope="owner-private")
    owner_export = export_household(household, "owner1",
                                    scope="owner-private")
    assert len(owner_export["items"]) == 16
    assert owner_export["audit"]
    planted = json.loads(json.dumps(group_export))
    planted["items"].append({"id": "x", "owner_id": "owner1",
                             "visibility": "private"})
    assert not validate_export(planted)["ok"]
    assert not validate_export({"schema": 99})["ok"]
    digest = audit_digest(household, "owner1")
    assert digest["entries"] > 0
    with pytest.raises(PermissionError):
        audit_digest(household, "adult1")
    integrity = integrity_check(household)
    assert integrity["ok"] and integrity["items"] == 16
    victim = tmp_path / "fam" / "adult1" / "items.json"
    victim.write_text("{corrupt", encoding="utf-8")
    broken = integrity_check(household)
    assert not broken["ok"]
    repaired = integrity_check(household, repair=True)
    assert repaired["quarantined"]
    assert any(p.name.startswith("items.json.corrupt-")
               for p in (tmp_path / "fam" / "adult1").iterdir())
    # Roster/audit untouched by repair.
    assert (tmp_path / "fam" / "members.json").is_file()
    assert (tmp_path / "fam" / "audit.jsonl").is_file()


def test_family_kid_safe_and_lanes(monkeypatch):
    scan = kid_safe_scan_many(["hello family", "casino night"],
                              role="child")
    assert scan["refused"] == 1
    assert scan["results"][1]["text"] == ""
    teen = kid_safe_scan_many(["casino night"], role="teen")
    assert teen["results"][0]["allowed"] is True
    assert "casino" not in teen["results"][0]["text"]
    adult = kid_safe_scan_many(["casino night"], role="adult")
    assert adult["results"][0]["text"] == "casino night"
    assert adult["results"][0]["flags"]
    assert family_parallel_map(lambda n: n + 1, range(20),
                               workers=4) == list(range(1, 21))
    captured = family_parallel_map(lambda n: 1 // n, [1, 0],
                                   workers=2, capture_errors=True)
    assert captured[1]["ok"] is False
    assert "error" not in captured[1]  # type only, never a message
    assert family_workers(0, items=500) >= 500
    monkeypatch.setenv("NM_FAMILY_WORKERS", "6")
    assert family_workers() == 6


def test_family_learning_cannot_leak(tmp_path):
    # No free-text detail parameter exists to leak through.
    params = inspect.signature(family_record).parameters
    assert "detail" not in params
    outcome = family_record("wave6_probe", False, count=3,
                            error_type="PermissionError",
                            status="denied")
    detail = str(outcome.get("detail") or "")
    assert "owner1" not in detail and "secret" not in detail
    household = _household(tmp_path)
    reg = family_registry(tmp_path / "fam")
    with pytest.raises(PermissionError):
        reg.call("family_item_get", actor_id="adult1",
                 actor_role="adult", person_id="owner1",
                 item_id="owner1-item0")
    reg.call("family_item_get", actor_id="adult1", actor_role="adult",
             person_id="owner1", item_id="owner1-item1")
    actions = family_metrics()["actions"]
    assert actions["family_item_get"]["denied"] >= 1
    assert actions["family_item_get"]["success"] >= 1
    blob = json.dumps(family_metrics())
    assert "owner1" not in blob and "secret" not in blob
    stats = family_learning()
    assert stats["department"] == "family"
    assert "secret" not in json.dumps(stats["local"])


def test_family_tool_spec_and_dispatcher(tmp_path):
    spec = family_tool_spec()
    assert spec == FAMILY_TOOL_SPEC
    assert "never" in spec["warning"]
    assert family_action("health")["ok"] is True
    assert family_action("specialists")["result"] is FAMILY_SPECIALISTS
    household = _household(tmp_path)
    board = family_action("shared_board", household=household,
                          actor_id="adult1")
    assert board["scope"] == "group"
    with pytest.raises(ValueError):
        family_action("shared_board")  # needs household + actor
    with pytest.raises(ValueError):
        family_action("nope", household=household, actor_id="owner1")


def test_family_standalone_proof():
    proof = family_proof(members=10, items_per=6)
    assert proof["ok"] is True
    assert proof["speed"]["digest_counts_equal"] is True
    assert proof["peer_private_hits"] == 0
    assert proof["owner_export_items"] > proof["group_export_items"]
    assert proof["qa"]["ok"] is True
