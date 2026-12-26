"""Wave-12D: retrieval + careers/reviews complete corporations.

Real behaviour, not existence: spine bug fixes (unicode, duplicate
ids, cache poisoning, short embedder, RRF validation), durable
index/archive/store recovery, careers concurrency losslessness,
analytics truth, monthly order/dedupe, tool registration shape,
CLI verbs, parallel/owner-lane proofs, true-label learning.
Hermetic: tmp paths + isolated NM_HOME, no network/credentials.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from nomorals.careers import department as careers_dept
from nomorals.careers import tools as careers_tools
from nomorals.careers.analytics import (analytics_parallel,
                                        attention_queue, export_csv,
                                        import_rows, pipeline_analytics)
from nomorals.careers.store import Application, CareerStore, careers_path
from nomorals.retrieval import department as retrieval_dept
from nomorals.retrieval import tools as retrieval_tools
from nomorals.retrieval.index import RetrievalIndex
from nomorals.retrieval.spine import (HashEmbedder, Hit, RetrievalSpine,
                                       mmr_rerank, rrf_fuse, tokenize)
from nomorals.reviews import department as reviews_dept
from nomorals.reviews import tools as reviews_tools
from nomorals.reviews.archive import ReviewArchive, build_period_review
from nomorals.reviews.review import (build_monthly_review,
                                     build_weekly_review)

DOCS = [
    {"id": "cats", "text": "cats sleep sixteen hours and groom"},
    {"id": "dogs", "text": "dogs need daily walks and owners"},
    {"id": "quantum", "text": "quantum entanglement links particles"},
    {"id": "baking", "text": "sourdough starter flour water salt"},
]


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    for var in ("NM_RETRIEVAL_INDEX", "NM_REVIEWS_ARCHIVE"):
        monkeypatch.delenv(var, raising=False)


# ── spine bug fixes ──────────────────────────────────────────────────

def test_unicode_tokenize_not_dropped():
    toks = tokenize("Café naïve 猫 cats")
    assert "café" in toks and "猫" in toks and "cat" in toks


def test_duplicate_ids_do_not_collapse_in_hybrid():
    hits = RetrievalSpine().search(
        "cats", [{"id": "a", "text": "cats one"},
                 {"id": "a", "text": "cats two"}], mode="hybrid")
    assert len(hits) == 2
    assert {h.provenance["doc_id"] for h in hits} == {"a"}


def test_embed_cache_cannot_be_poisoned():
    spine = RetrievalSpine()
    vec = spine.embed_docs(["cats"])[0]
    vec[0] = 999.0
    assert spine.embed_docs(["cats"])[0][0] != 999.0


def test_short_embedder_backend_is_named_error():
    class Short:
        name = "short"

        def embed(self, texts):
            return [[1.0, 0.0]]

    with pytest.raises(ValueError, match="misalign"):
        RetrievalSpine(embedder=Short()).embed_docs(["x", "y"])


def test_rrf_validation_and_single_vote():
    with pytest.raises(ValueError):
        rrf_fuse([["a"], ["b"]], weights=[1.0])
    with pytest.raises(ValueError):
        rrf_fuse([["a"]], k=-1)
    fused = rrf_fuse([["a", "a", "b"]])
    assert fused["a"] == pytest.approx(1 / 61)


def test_hash_dim_validation_and_env_fallback(monkeypatch):
    with pytest.raises(ValueError):
        HashEmbedder(dim=0)
    monkeypatch.setenv("NM_RETRIEVAL_HASH_DIM", "0")
    assert HashEmbedder().dim == 512


def test_top_zero_is_unlimited_and_min_score_negative_floor():
    spine = RetrievalSpine()
    docs = [{"id": str(i), "text": "cats"} for i in range(9)]
    assert len(spine.search("cats", docs, top=0)) == 9
    hits = spine.semantic_search(DOCS, "cats", top=4, min_score=-1.0)
    assert len(hits) == 4


def test_mmr_duplicate_keys_are_distinct_hits():
    out = mmr_rerank([Hit("a", "cats", 0.9), Hit("a", "dogs", 0.8),
                      Hit("b", "quantum", 0.7)], top=0)
    assert len(out) == 3


# ── durable index ────────────────────────────────────────────────────

def test_index_crud_search_evaluate_batch(tmp_path):
    index = RetrievalIndex(tmp_path / "idx.json")
    result = index.upsert_many(DOCS + [{"id": "", "text": "bad"}])
    assert result["upserted"] == 4 and len(result["errors"]) == 1
    assert index.search("quantum entanglement")[0]["key"] == "quantum"
    report = index.evaluate({"cats sleep": ["cats"],
                             "quantum": ["quantum"],
                             "unjudged": []}, k=2)
    assert report["recall_at_k"] == 1.0 and report["mrr"] == 1.0
    assert report["scored_queries"] == 2
    batch = index.batch_search(["cats", "", "dogs"], workers=3)
    assert [b["ok"] for b in batch] == [True, False, True]
    assert index.remove("cats") is True
    assert index.get("cats") is None
    assert index.stats()["documents"] == 3


def test_index_recovery_and_migration(tmp_path):
    path = tmp_path / "idx.json"
    path.write_text(json.dumps(
        {"old": {"id": "old", "text": "legacy doc cats"}}))
    index = RetrievalIndex(path)
    assert index.stats()["documents"] == 1
    assert index.migrated_from == 0
    index.upsert({"id": "new", "text": "quantum particles"})
    path.write_text("{corrupt", encoding="utf-8")
    recovered = RetrievalIndex(path)
    assert recovered.stats()["documents"] == 2
    assert recovered.recovered_from_backup is True
    assert recovered.doctor()["ok"] is True


def test_index_concurrent_upserts_lossless(tmp_path):
    index = RetrievalIndex(tmp_path / "idx.json")
    threads = [threading.Thread(
        target=lambda i=i: index.upsert(
            {"id": f"d{i}", "text": f"cats {i}"}))
        for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert index.stats()["documents"] == 20


# ── careers store/analytics ──────────────────────────────────────────

def test_careers_path_honours_nm_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    assert careers_path() == tmp_path / "careers" / "applications.json"


def test_careers_concurrent_adds_lossless(tmp_path):
    store = CareerStore(tmp_path / "c.json")
    threads = [threading.Thread(
        target=lambda i=i: store.add(f"Co{i}", "Engineer"))
        for i in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.list()) == 24


def test_careers_recovery_and_from_dict_truth(tmp_path):
    path = tmp_path / "c.json"
    store = CareerStore(path)
    store.add("Acme", "Engineer")
    path.write_text("{corrupt", encoding="utf-8")
    recovered = CareerStore(path)
    assert len(recovered.list()) == 1
    assert recovered.recovered_from_backup is True
    app = Application.from_dict({
        "id": "x", "company": "c", "role": "r", "stage": "saved",
        "next_action_due": 0, "created_at": "junk",
        "history": [{"stage": "offer", "at": 5}]})
    assert app.stage == "offer"          # history is audit truth
    assert app.next_action_due == 0.0    # 0 is a real timestamp
    assert app.created_at == 0.0         # corrupt numeric, no crash


def test_careers_bulk_analytics_attention_export_import(tmp_path):
    store = CareerStore(tmp_path / "c.json")
    now = time.time()
    result = store.add_many([
        {"company": "Acme", "role": "Engineer", "stage": "interview",
         "source": "referral"},
        {"company": "", "role": "Bad"},
        {"company": "Globex", "role": "Designer", "stage": "applied",
         "source": "board"}])
    assert len(result["added"]) == 2 and len(result["errors"]) == 1
    acme = result["added"][0]["id"]
    store.set_next_action(acme, "prep", now - 3600)
    analytics = pipeline_analytics(store.list(), now=now)
    assert analytics["reached"]["interview"] == 1
    assert analytics["submitted"] == 2
    assert analytics["sources"]["referral"]["interview_rate"] == 1.0
    assert analytics["acceptance_rate"] is None  # no denominator
    parallel = analytics_parallel(store.list() * 6, now=now, workers=4)
    assert parallel["total"] == 12
    assert parallel["reached"]["interview"] == 6
    queue = attention_queue(store, now=now)
    assert queue["needs_attention"] >= 1
    assert "Acme" in export_csv(store)
    imported = import_rows(store, [
        {"company": "acme", "role": "engineer"},
        {"company": "Initech", "role": "PM"}])
    assert len(imported["added"]) == 1
    assert len(imported["skipped_duplicates"]) == 1
    moves = store.move_many([
        {"id": acme, "stage": "offer"},
        {"id": "nope", "stage": "offer"}])
    assert len(moves["moved"]) == 1 and len(moves["errors"]) == 1
    assert store.search("acme")[0].company == "Acme"
    assert store.doctor()["ok"] is True


def test_careers_ambiguous_prefix_named_not_guessed(tmp_path):
    from nomorals.careers.surface import resolve_application

    store = CareerStore(tmp_path / "c.json")
    a = store.add("Acme", "Engineer")
    b = store.add("Globex", "Designer")
    # "app_" prefixes every id: ambiguous, candidates named.
    app, candidates = resolve_application(store, "app_")
    assert app is None and len(candidates) == 2
    app, _ = resolve_application(store, a.id)
    assert app.id == a.id and b.id != a.id


# ── reviews archive/period ───────────────────────────────────────────

def test_monthly_order_and_dedupe():
    now = time.time()
    current = build_weekly_review(now=now)
    older = build_weekly_review(now=now - 14 * 86400)
    monthly = build_monthly_review(weeks=[current, older, current])
    assert monthly.week_count == 2
    assert monthly.weeks[0].week_start < monthly.weeks[1].week_start


def test_archive_roundtrip_trend_period_recovery(tmp_path):
    path = tmp_path / "archive.json"
    archive = ReviewArchive(path)
    now = time.time()
    archive.put_many([build_weekly_review(now=now),
                      build_weekly_review(now=now - 7 * 86400)])
    assert len(archive.weeks()) == 2
    assert archive.trend()["weeks"] == 2
    period = archive.period(weeks=13)
    assert period["ok"] and period["weeks_covered"] == 2
    assert build_period_review([])["ok"] is False  # nothing invented
    rows = archive.list(kind="weekly")
    compared = archive.compare(rows[0]["id"], rows[1]["id"])
    assert "delta_second_minus_first" in compared
    path.write_text("{corrupt", encoding="utf-8")
    recovered = ReviewArchive(path)
    assert recovered.stats()["reviews"] == 2
    assert recovered.recovered_from_backup is True


def test_tick_concurrent_exactly_once(tmp_path):
    from types import SimpleNamespace

    from nomorals.reviews.jobs import run_weekly_review_tick_once

    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=str(home)))
    now = time.time()
    # Seed substance: a kept commitment this week via real ledger.
    from nomorals.commitments.ledger import CommitmentLedger

    ledger = CommitmentLedger(str(home / "data" / "commitments.json"))
    entry = ledger.add(what="ship it", promisee="owner", ts=now)
    ledger.mark_kept(entry.id, "shipped", ts=now)
    results: list[dict] = []
    threads = [threading.Thread(target=lambda: results.append(
        run_weekly_review_tick_once(context=context, now=now)))
        for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    posted = sum(len(r["posted"]) for r in results)
    assert posted == 1
    again = run_weekly_review_tick_once(context=context, now=now)
    assert again["posted"] == [] and "already delivered" in again["skipped"]


# ── tool surfaces + dispatch + CLI ───────────────────────────────────

class _FakeRegistry:
    def __init__(self):
        self.tools = {}
        self.context = None

    def register(self, name, description="", capability=None,
                 parameters=None):
        def deco(fn):
            self.tools[name] = {"fn": fn, "capability": capability,
                                "description": description}
            return fn
        return deco


@pytest.mark.parametrize("tools_mod,names", [
    (retrieval_tools, {"retrieval", "retrieval_department"}),
    (careers_tools, {"careers", "careers_department"}),
    (reviews_tools, {"reviews", "reviews_department"}),
])
def test_tool_registration_shape(tools_mod, names):
    registry = _FakeRegistry()
    tools_mod.register(registry)
    assert set(registry.tools) == names
    for spec in registry.tools.values():
        assert spec["capability"] in ("db.write", "fs.read")
        assert spec["description"]


def test_retrieval_tool_dispatch(tmp_path):
    path = str(tmp_path / "idx.json")
    out = retrieval_tools.run_retrieval_tool(
        "index_upsert_many", path=path, docs=DOCS,
        audience="private")
    assert out["ok"] and out["upserted"] == 4
    out = retrieval_tools.run_retrieval_tool(
        "search", path=path, query="quantum entanglement",
        audience="private")
    assert out["hits"][0]["key"] == "quantum"
    out = retrieval_tools.run_retrieval_tool("bogus")
    assert out["ok"] is False and "search" in out["actions"]


def test_careers_tool_dispatch(tmp_path):
    path = str(tmp_path / "c.json")
    out = careers_tools.run_careers_tool(
        "add", path=path, company="Acme", role="Engineer")
    assert out["ok"]
    out = careers_tools.run_careers_tool(
        "move", path=path, ref="Acme", stage="applied")
    assert out["application"]["stage"] == "applied"
    out = careers_tools.run_careers_tool("board", path=path)
    assert "Acme" in out["board"]
    out = careers_tools.run_careers_tool("analytics", path=path)
    assert out["analytics"]["submitted"] == 1


def test_reviews_tool_dispatch(tmp_path):
    path = str(tmp_path / "archive.json")
    out = reviews_tools.run_reviews_tool("weekly", archive=True,
                                         path=path)
    assert out["ok"] and "Weekly Review" in out["markdown"]
    out = reviews_tools.run_reviews_tool("archive_list", path=path)
    assert out["count"] == 1
    out = reviews_tools.run_reviews_tool("quarterly", path=path)
    assert out["ok"] and out["weeks_covered"] == 1
    out = reviews_tools.run_reviews_tool("job_status", path=path)
    assert out["spec"] == "cron 0 20 * * SUN"


@pytest.mark.parametrize("dept,run_name", [
    (retrieval_dept, "run_retrieval_department"),
    (careers_dept, "run_careers_department"),
    (reviews_dept, "run_reviews_department"),
])
def test_department_corporation(dept, run_name):
    run = getattr(dept, run_name)
    assert dept.capability_matrix()["uncovered"] == []
    assert dept.backend_status()["ok"] is True
    assert dept.health()["ok"] is True
    assert run("capabilities")["uncovered"] == []
    assert run("bogus")["ok"] is False
    qa = dept.qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]
    assert dept.parallel_proof()["ok"] is True
    assert dept.speed_proof()["ok"] is True
    # Owner-unlimited lanes + profile invariant.
    assert dept.resolve_workers(0, items=500) >= 500


def test_cli_verbs(tmp_path, capsys):
    idx = str(tmp_path / "idx.json")
    assert retrieval_dept.main(
        ["index_upsert", "--path", idx, "--id", "x",
         "--text", "cats sleep"]) == 0
    assert retrieval_dept.main(
        ["search", "--path", idx, "--query", "cats"]) == 0
    assert "cats" in capsys.readouterr().out
    cpath = str(tmp_path / "c.json")
    assert careers_dept.main(
        ["add", "--path", cpath, "--company", "Acme",
         "--role", "Engineer"]) == 0
    assert careers_dept.main(["board", "--path", cpath]) == 0
    assert "Acme" in capsys.readouterr().out
    assert reviews_dept.main(["weekly"]) == 0
    assert "Weekly Review" in capsys.readouterr().out
    for dept in (retrieval_dept, careers_dept, reviews_dept):
        assert dept.main(["demo"]) == 0
        assert dept.main(["health"]) == 0


def test_true_label_learning_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "learn-home"))
    retrieval_tools.run_retrieval_tool(
        "search", docs=DOCS, query="cats")
    retrieval_tools.run_retrieval_tool("search", docs=DOCS, query="")
    stats = retrieval_dept.learning_stats()
    shared = stats["shared"]
    assert shared.get("known") is not False or shared.get("calls")
    local = retrieval_dept.metrics()
    assert local["actions"]["tool:search"]["failure"] >= 1
    assert local["actions"]["tool:search"]["success"] >= 1


def test_retrieval_index_audience_canary(tmp_path):
    """Restricted/absent audience never reaches the durable index;
    fs.read department tool never reaches domain verbs."""
    path = str(tmp_path / "canary.json")
    seed = retrieval_tools.run_retrieval_tool(
        "index_upsert", path=path, audience="private",
        doc={"id": "canary", "text": "zqxcanary private note"})
    assert seed["ok"]
    for verb, kw in [
            ("search", {"query": "zqxcanary"}),
            ("index_list", {}), ("index_export", {}),
            ("index_get", {"id": "canary"}),
            ("index_clear", {}), ("index_stats", {}),
            ("batch_search", {"queries": ["zqxcanary"]})]:
        out = retrieval_tools.run_retrieval_tool(
            verb, path=path, **kw)
        assert out["ok"] is False, verb
        assert out["code"] == "audience_restricted", verb
        assert "zqxcanary" not in str(out), verb
    # Model kwargs cannot widen: audience inside kwargs is dropped
    # by the explicit parameter defaulting restricted via register
    # path shape (direct callers opt in by parameter only).
    out = retrieval_tools.run_retrieval_tool(
        "index_list", path=path, audience="restricted")
    assert out["code"] == "audience_restricted"
    # Index untouched by refused clear; owner-private still works.
    out = retrieval_tools.run_retrieval_tool(
        "search", path=path, query="zqxcanary",
        audience="private")
    assert out["hits"] and "zqxcanary" in str(out["hits"])
    # Pure caller-data verb stays available restricted.
    out = retrieval_tools.run_retrieval_tool(
        "search", docs=DOCS, query="quantum")
    assert out["ok"] and out["hits"]


def test_retrieval_department_capability_canary(tmp_path):
    """retrieval_department (fs.read) serves corporation verbs only."""
    class _Ctx:
        loop_ctx = {"context_scope": {"allow_cross_chat": True}}

    class _Reg:
        context = _Ctx()

        def __init__(self):
            self.tools = {}

        def register(self, name, description="", capability=None,
                     parameters=None):
            def deco(fn):
                self.tools[name] = {"fn": fn,
                                    "capability": capability}
                return fn
            return deco

    reg = _Reg()
    retrieval_tools.register(reg)
    dept = reg.tools["retrieval_department"]["fn"]
    assert reg.tools["retrieval_department"]["capability"] == "fs.read"
    for verb in ("index_clear", "index_export", "search",
                 "index_upsert"):
        out = dept(verb, path=str(tmp_path / "x.json"),
                   query="zqxcanary")
        assert out["ok"] is False, verb
        assert out["code"] == "capability_restricted", verb
    assert dept("health")["ok"] is not False
    # Restricted turn through the db.write tool: refused, canary absent.
    reg.context = type("C", (), {"loop_ctx": {
        "context_scope": {"allow_cross_chat": False}}})()
    out = reg.tools["retrieval"]["fn"](
        "index_list", path=str(tmp_path / "x.json"))
    assert out["code"] == "audience_restricted"
