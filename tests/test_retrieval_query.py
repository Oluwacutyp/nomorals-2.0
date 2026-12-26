"""Wave 275: retrieval parity query."""
import json
import os

import pytest

from nomorals.retrieval.query import (
    format_retrieval_query, retrieval_is_write, retrieval_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_RETRIEVAL_INDEX", raising=False)
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = retrieval_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 9
    actions = retrieval_query("actions", home=home, limit=2)
    assert actions["total"] == 36 and len(actions["items"]) == 2
    assert "Retrieval actions" in format_retrieval_query(actions)
    specialists = retrieval_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 9 and specialists["has_more"]
    caps = retrieval_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    assert "Retrieval:" in format_retrieval_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert retrieval_is_write("upsert")
    assert retrieval_is_write("proof")
    assert not retrieval_is_write("documents")
    assert not retrieval_is_write(123)


def test_missing_index_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = retrieval_query("documents", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    docs = retrieval_query("documents", home=home, **WHO)
    assert docs["ok"] and docs["total"] == 0
    assert docs["store_state"] == "missing"
    store = retrieval_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    found = retrieval_query("search", home=home,
                            query="quantum", **WHO)
    assert found["ok"] and found["total"] == 0
    missing = retrieval_query("document", home=home,
                              doc_id="nope", **WHO)
    assert missing["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_upsert_search_document_remove_roundtrip(tmp_path):
    home = str(tmp_path / "home")
    saved = retrieval_query(
        "upsert_many", home=home,
        docs=[{"id": "cats", "text": "cats sleep and groom"},
              {"id": "quantum",
               "text": "quantum entanglement links particles"}],
        **WHO)
    assert saved["ok"] and saved["upserted"] == 2
    docs = retrieval_query("documents", home=home, limit=1, **WHO)
    assert docs["total"] == 2 and docs["has_more"]
    one = retrieval_query("document", home=home,
                          doc_id="cats", **WHO)
    assert one["ok"] and "sleep" in one["document"]["text"]
    found = retrieval_query("search", home=home,
                            query="quantum entanglement",
                            top=0, min_score=0, **WHO)
    assert found["ok"] and found["items"][0]["key"] == "quantum"
    batch = retrieval_query("batch_search", home=home,
                            queries=["cats", "quantum"],
                            workers=0, **WHO)
    assert batch["ok"] and len(batch["results"]) == 2
    assert batch["results"][0]["hits"]
    exported = retrieval_query("export", home=home, **WHO)
    assert len(exported["export"]["documents"]) == 2
    removed = retrieval_query("remove", home=home,
                              doc_id="cats", **WHO)
    assert removed["ok"] and removed["removed"] is True
    again = retrieval_query("remove", home=home,
                            doc_id="cats", **WHO)
    assert again["error_kind"] == "not_found"
    dumped = json.dumps(docs)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_caller_corpus_tokenize_chunk_embed_fuse_rerank(tmp_path):
    home = str(tmp_path / "home")
    found = retrieval_query(
        "search", home=home, query="quantum",
        docs=[{"id": "a", "text": "quantum particles"},
              {"id": "b", "text": "sourdough flour"}],
        top=0, **WHO)
    assert found["ok"] and found["corpus"] == "caller"
    assert found["items"][0]["key"] == "a"
    tokens = retrieval_query("tokenize", home=home,
                             text="Cats sleep!", **WHO)
    assert tokens["ok"] and tokens["total"] >= 2
    chunks = retrieval_query("chunk", home=home,
                             text="one two three four five",
                             chunk_chars=0, chunk_overlap=0,
                             **WHO)
    assert chunks["ok"] and chunks["total"] == 1
    embedded = retrieval_query("embed", home=home,
                               texts=["cats", "dogs"], **WHO)
    assert embedded["ok"] and embedded["dimensions"] > 0
    assert len(embedded["vectors"]) == 2
    fused = retrieval_query("fuse", home=home,
                            rankings=[["a", "b"], ["b", "a"]],
                            k=60, **WHO)
    assert fused["ok"] and fused["total"] == 2
    reranked = retrieval_query(
        "rerank", home=home,
        items=[{"key": "a", "text": "cats sleep", "score": 0.9},
               {"key": "b", "text": "dogs walk", "score": 0.8}],
        top=0, mmr_lambda=0, **WHO)
    assert reranked["ok"] and reranked["total"] == 2
    assert not os.path.exists(tmp_path / "home")


def test_evaluate_and_caps_and_backends(tmp_path):
    home = str(tmp_path / "home")
    retrieval_query("upsert", home=home, doc_id="cats",
                    text="cats sleep sixteen hours", **WHO)
    report = retrieval_query(
        "evaluate", home=home,
        qrels={"cats sleep": ["cats"]}, k=2, **WHO)
    assert report["ok"]
    assert report["evaluation"]["recall_at_k"] == 1.0
    caps = retrieval_query("caps", home=home, **WHO)
    assert caps["ok"] and caps["total"] >= 2
    assert all(c["zero"] == "unlimited" for c in caps["items"])
    backends = retrieval_query("backends", home=home, **WHO)
    assert backends["ok"]
    assert str(tmp_path / "home") not in json.dumps(backends)


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = retrieval_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 9
    health = retrieval_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = retrieval_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = retrieval_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = retrieval_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = retrieval_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 5


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        retrieval_query(123, home=home),
        retrieval_query("bogus", home=home),
        retrieval_query("search", home=home, query=123, **WHO),
        retrieval_query("search", home=home, query="x",
                        diversify="false", **WHO),
        retrieval_query("batch_search", home=home,
                        queries="cats", **WHO),
        retrieval_query("upsert_many", home=home,
                        docs="cats", **WHO),
        retrieval_query("embed", home=home, texts="cats", **WHO),
        retrieval_query("fuse", home=home, rankings="ab", **WHO),
        retrieval_query("evaluate", home=home,
                        qrels={"q": "cats"}, **WHO),
        retrieval_query("search", home=home, query="x",
                        top=True, **WHO),
        retrieval_query("search", home=home, query="x",
                        top=-1, **WHO),
        retrieval_query("outcome_record", home=home, name="x",
                        success="false", latency_ms=0, **WHO),
        retrieval_query("status", home="  "),
        retrieval_query("status", home=home, bogus_field=1),
        retrieval_query("documents", home=home,
                        tenant_id="a/b", owner_id="o"),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    recorded = retrieval_query("outcome_record", home=home,
                               name="wave275", success=False,
                               latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True


def test_corrupt_and_symlink_index_never_emptied(tmp_path):
    home = tmp_path / "home"
    index_dir = home / "retrieval"
    index_dir.mkdir(parents=True)
    index = index_dir / "index.json"
    index.write_text("{corrupt", encoding="utf-8")
    store = retrieval_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    docs = retrieval_query("documents", home=str(home), **WHO)
    assert docs["error_kind"] == "unavailable"
    write = retrieval_query("upsert", home=str(home), doc_id="x",
                            text="y", **WHO)
    assert write["error_kind"] == "unavailable"
    assert index.read_text(encoding="utf-8") == "{corrupt"
    # Caller-corpus search is independent of the damaged index.
    found = retrieval_query(
        "search", home=str(home), query="quantum",
        docs=[{"id": "a", "text": "quantum particles"}], **WHO)
    assert found["ok"]
    index.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}", encoding="utf-8")
    index.symlink_to(target)
    refused = retrieval_query("documents", home=str(home), **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"


def test_command_dispatch_and_proof(tmp_path):
    home = str(tmp_path / "home")
    plain = retrieval_query("command", home=home,
                            text="retrieval status", **WHO)
    assert plain["ok"] and plain["action"] == "status"
    search = retrieval_query(
        "command", home=home,
        text="/retrieval search quantum cats", **WHO)
    assert search["ok"] and search["action"] == "search"
    dispatched = retrieval_query("dispatch", home=home,
                                 text="documents", **WHO)
    assert dispatched["ok"] and dispatched["action"] == "documents"
    bogus = retrieval_query("command", home=home,
                            text="retrieval frobnicate", **WHO)
    assert not bogus["ok"]
    proof = retrieval_query("proof", home=home, **WHO)
    assert proof["ok"] and "proof" in proof
