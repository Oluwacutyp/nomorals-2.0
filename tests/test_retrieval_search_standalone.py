"""Queue #8 retrieval+search standalone: spine fixes, status honesty,
brain tools, CLI/chat surfaces, caps knobs."""
import os
from types import SimpleNamespace

import pytest

from nomorals.retrieval.spine import (
    RetrievalSpine, adapt_corpus, adapt_library, mmr_rerank, Hit)


DOCS = [
    {"id": "cats", "text": "cats sleep sixteen hours and groom themselves",
     "kind": "animal"},
    {"id": "dogs", "text": "dogs need daily walks and loyal owners",
     "kind": "animal"},
    {"id": "quantum", "text": "quantum entanglement links particles"},
    {"id": "baking", "text": "sourdough starter flour water salt patience"},
]


def test_adapt_library_hybrid_no_longer_raises():
    class Lib:
        def search(self, q, top=10):
            return [{"book_slug": "b1", "chapter": 1,
                     "text": "hello world cats", "score": 2.0},
                    {"book_slug": "b1", "chapter": 2,
                     "text": "hello dogs world", "score": 1.0}]

    hits = RetrievalSpine().search("hello world", adapt_library(Lib()),
                                   mode="hybrid", top=5)
    # Both passages survive: keys are passage-unique, not book-collapsed.
    assert {h.key for h in hits} == {"b1#1", "b1#2"}


def test_adapt_corpus_and_dict_corpus():
    class Corpus:
        def ask(self, q, top=5, mode="keyword", **kw):
            return SimpleNamespace(passages=[
                {"work": "w1", "section": "s1", "snippet": "cats sleep",
                 "score": 1.0}])

    hits = RetrievalSpine().search("cats", adapt_corpus(Corpus()),
                                   mode="keyword")
    assert hits and hits[0].key == "w1#s1"
    hits = RetrievalSpine().search(
        "cats", {"search": lambda q, top=10: [{"text": "cats sleep",
                                               "score": 1.0}]},
        mode="hybrid")
    assert hits


def test_relevance_floor_kills_pollution():
    hits = RetrievalSpine().search("quantum entanglement", DOCS,
                                   mode="hybrid", top=10)
    keys = [h.key for h in hits]
    assert keys[0] == "quantum"
    assert len(keys) < len(DOCS)  # no top-K-of-anything filler


def test_multi_corpus_keys_namespaced():
    hits = RetrievalSpine().search(
        "cats", [[{"id": "1", "text": "cats sleep"}],
                 [{"id": "1", "text": "cats run fast"}]], mode="keyword")
    assert len({h.key for h in hits}) == 2
    assert all("corpus" in h.provenance for h in hits)


def test_semantic_provenance_preserved():
    hits = RetrievalSpine().search("cats sleep", DOCS, mode="semantic",
                                   top=1)
    assert hits[0].provenance.get("kind") == "animal"


def test_mmr_relevance_normalized():
    # Fused-scale scores (~0.03) must not let diversity swamp relevance.
    items = [Hit(key="a", text="cats dogs", score=0.033),
             Hit(key="b", text="cats dogs", score=0.032),
             Hit(key="c", text="quantum physics", score=0.010)]
    out = mmr_rerank(items, top=2, lambda_=0.6)
    assert out[0].key == "a"


def test_embedder_shapes():
    class MemEmbedder:  # memory Embedder shape
        name = "mem"
        def embed(self, text):
            return [1.0, 0.0]
        def embed_many(self, texts):
            return [[1.0, 0.0] for _ in texts]

    spine = RetrievalSpine(embedder=MemEmbedder())
    assert spine.embed_docs(["x", "y"]) == [[1.0, 0.0], [1.0, 0.0]]


def test_search_status_honest(monkeypatch):
    for name in ("NM_TAVILY_API_KEY", "TAVILY_API_KEY", "NM_SEARXNG_URL"):
        monkeypatch.delenv(name, raising=False)
    from nomorals.search.status import search_status, render_search_status

    status = search_status()
    tavily = next(r for r in status["web_backends"]
                  if r["name"] == "web_tavily")
    assert tavily["configured"] is False
    assert "NM_TAVILY_API_KEY" in tavily["key_env"]
    rendered = render_search_status(status)
    assert "web_tavily" in rendered and "fusion default" in rendered
    # No secret values anywhere in the report.
    monkeypatch.setenv("NM_TAVILY_API_KEY", "secret-value-123")
    status2 = search_status()
    assert "secret-value-123" not in str(status2)
    tavily2 = next(r for r in status2["web_backends"]
                   if r["name"] == "web_tavily")
    assert tavily2["configured"] is True


def test_federated_fusion_env_and_validation(monkeypatch):
    from nomorals.search.federated import federated_search
    from nomorals.search.errors import SearchError

    monkeypatch.setenv("NM_SEARCH_FUSION", "bogus")
    with pytest.raises(SearchError):
        federated_search("cats", adapters={})


def test_brain_tools_register():
    from nomorals.tools.federated_search import register

    tools = {}

    class FakeRegistry:
        context = None

        def register(self, name, description="", capability=None):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert {"federated_search", "search_status", "retrieve"} <= set(tools)
    status = tools["search_status"]()
    assert "web_backends" in status


def test_wisdom_rrf_delegates_identical_scores():
    from nomorals.wisdom.hybrid import weighted_rrf

    fused = weighted_rrf([["a", "b"], ["b", "a"]], weights=[2.0, 1.0])
    # Historic formula: weight/(60+rank) 1-based.
    assert fused["a"] == pytest.approx(2.0 / 61 + 1.0 / 62)
    assert fused["b"] == pytest.approx(2.0 / 62 + 1.0 / 61)


def test_type_aware_lane_wired():
    from nomorals.memory.hybrid import hybrid_search

    hits = hybrid_search(
        "find the person I met",
        vector_fn=lambda q, l: [("x1", "project alpha"),
                                ("p1", "person ada")],
        bm25_fn=lambda q, l: [("x1", "project alpha")],
        entities={"p1": "person", "x1": "project"})
    assert hits[0].id == "p1"


def test_default_fanout_excludes_osint(monkeypatch):
    from nomorals.search.federated import federated_search
    from nomorals.search.model import SearchResult

    class Fake:
        name = "memory"
        result_type = "memory"
        def probe(self):
            return None
        def search(self, q, *, limit, since=None, before=None):
            return [SearchResult(query=q, title="t", snippet="s",
                                 source="memory", type="memory",
                                 raw_score=1.0)]
    monkeypatch.delenv("NM_SEARCH_FANOUT", raising=False)
    resp = federated_search("cats", adapters={"memory": Fake()})
    assert not any(n.startswith("osint_")
                   for n in resp.sources_searched)
    assert not any(n.startswith("osint_") for n in resp.sources_skipped)


def test_context_free_federated_search():
    from nomorals.search.federated import federated_search

    resp = federated_search("cats", sources=["web_tavily"])
    assert "web_tavily" in resp.sources_skipped  # no key, honest skip


def test_freshness_params_real():
    from nomorals.tools.web import _engine_url

    assert "df=w" in _engine_url("duckduckgo", "cats", "w")
    assert "tf=pw" in _engine_url("brave", "cats", "w")
    assert "age-lt10080" in _engine_url("bing", "cats", "w")
    assert "df=" not in _engine_url("duckduckgo", "cats", "")
