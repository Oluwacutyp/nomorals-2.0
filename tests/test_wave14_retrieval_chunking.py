"""Wave-14 retrieval: ingestion chunking specialist + caps surface.

Hermetic: temp index only, no network, no credentials.
"""

from __future__ import annotations

import pytest

from nomorals.retrieval.caps import RETRIEVAL_CAPS
from nomorals.retrieval.chunking import (
    ChunkingError,
    chunk_document,
    chunk_documents,
    chunk_text,
    parent_id_of,
)
from nomorals.retrieval.index import RetrievalIndex
from nomorals.retrieval.tools import run_retrieval_tool

LONG = "\n\n".join(
    f"Paragraph {i} explains retrieval topic {i} in some detail. "
    f"It also mentions provenance and offsets for citation {i}."
    for i in range(12))


def test_caps_declared_surface_and_zero_semantics():
    assert RETRIEVAL_CAPS
    for env, default, what, protective in RETRIEVAL_CAPS:
        assert env.startswith("NM_RETRIEVAL_")
        assert what and isinstance(protective, bool)


def test_chunk_offsets_are_exact_substrings():
    chunks = chunk_text(LONG, max_chars=220, overlap_chars=60,
                        parent_id="doc")
    assert len(chunks) > 3
    for chunk in chunks:
        assert LONG[chunk.start:chunk.end] == chunk.text
        assert len(chunk.text) <= 220
        assert parent_id_of(chunk.id) == "doc"
    assert [c.index for c in chunks] == list(range(len(chunks)))
    # Coverage: every paragraph is inside at least one chunk.
    for i in range(12):
        assert any(f"topic {i} " in c.text for c in chunks)


def test_chunk_overlap_shares_boundary_text():
    text = " ".join(f"Sentence number {i} carries fact {i}."
                    for i in range(30))
    chunks = chunk_text(text, max_chars=160, overlap_chars=70)
    assert len(chunks) > 2
    assert chunks[1].start < chunks[0].end  # real overlap, not a gap


def test_chunk_unbounded_and_empty():
    assert len(chunk_text(LONG, max_chars=0)) == 1
    assert chunk_text("   \n\n ") == []
    with pytest.raises(ChunkingError):
        chunk_text(123)  # type: ignore[arg-type]


def test_chunk_wall_of_text_hard_splits_within_limit():
    chunks = chunk_text("word " * 500, max_chars=100, overlap_chars=10)
    assert chunks and all(len(c.text) <= 100 for c in chunks)


def test_chunk_document_provenance_and_metadata():
    rows = chunk_document({"id": "manual", "kind": "doc", "text": LONG},
                          max_chars=220, overlap_chars=40)
    assert len(rows) > 1
    assert all(r["parent_id"] == "manual" for r in rows)
    assert all(r["kind"] == "doc" for r in rows)
    assert all(r["chunk_count"] == len(rows) for r in rows)
    with pytest.raises(ChunkingError):
        chunk_document({"text": "no id"})
    with pytest.raises(ChunkingError):
        chunk_document({"id": "x", "text": "  "})


def test_chunk_documents_isolates_bad_rows_in_order():
    out = chunk_documents(
        [{"id": "a", "text": LONG}, {"id": "", "text": "bad"},
         {"id": "b", "text": "short text"}],
        max_chars=220, overlap_chars=40, workers=4)
    assert out["ok"] is False
    assert [e["index"] for e in out["errors"]] == [1]
    parents = [d["parent_id"] for d in out["documents"]]
    assert parents == sorted(parents, key=lambda p: "ab".index(p))
    assert out["chunks"] == len(out["documents"]) > 2


def test_index_chunked_upsert_searchable_by_passage(tmp_path):
    index = RetrievalIndex(tmp_path / "index.json")
    result = index.upsert_many(
        [{"id": "manual", "text": LONG}], chunk=True, chunk_chars=220,
        chunk_overlap=40)
    assert result["ok"] and result["chunked"] and result["upserted"] > 3
    hits = index.search("provenance offsets citation 7", top=3)
    assert hits and parent_id_of(hits[0]["key"]) == "manual"
    stored = index.get(hits[0]["key"])
    assert stored["parent_id"] == "manual"
    assert LONG[stored["chunk_start"]:stored["chunk_end"]] \
        == stored["text"]


def test_index_unchunked_ids_unchanged(tmp_path):
    index = RetrievalIndex(tmp_path / "index.json")
    result = index.upsert_many([{"id": "a", "text": "alpha beta"}])
    assert result["ok"] and index.get("a") is not None


def test_chunk_tool_verb():
    out = run_retrieval_tool("chunk", text=LONG, id="doc",
                             chunk_chars=220, chunk_overlap=40)
    assert out["ok"] and out["count"] > 3
    assert all(c["parent_id"] == "doc" for c in out["chunks"])
    bad = run_retrieval_tool("chunk", docs=[{"text": "no id"}])
    assert bad["ok"] is False and bad["errors"]
