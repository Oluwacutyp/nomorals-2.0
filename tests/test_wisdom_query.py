"""Wave 125: wisdom_query composition over WisdomKeeper."""
from types import SimpleNamespace

from nomorals.tools.wisdom import format_wisdom_query, wisdom_query


class _Keeper:
    def status(self):
        return {"corpus": {"ingested": 12, "works": 20}}

    def traditions(self):
        return [{"tradition": f"t{i}", "works": []}
                for i in range(12)]

    def seeds(self):
        return [{"id": f"s{i}", "name": f"Seed {i}"}
                for i in range(6)]

    def ask(self, query, top=5, tradition="", mode="keyword"):
        rows = [SimpleNamespace(
            work=f"Work {i}", section=f"ch {i}",
            snippet=f"passage {i}", url=f"https://x/{i}",
            canon_status="canon") for i in range(top)]
        return SimpleNamespace(synthesis="synth", passages=rows)

    def read_work(self, work, chapter=None, page=1):
        if work == "nope":
            raise ValueError("unknown work")
        return {"title": work, "text": "hello", "page": page}

    def digest(self, slug):
        return {"slug": slug, "passages": ["a"]} \
            if slug == "bible-kjv" else None


class _Organ:
    def synthesize(self, query, top=5):
        return {"query": query, "by_tradition": {},
                "cross_links": [], "synthesis": "fused"}

    def recent_digests(self, limit=5):
        return [{"slug": f"d{i}"} for i in range(limit)]

    def queue_ingest(self, url, title, tradition=""):
        return 7


def test_status_and_traditions_paged():
    out = wisdom_query("status")
    assert out["ok"] and "ask" in out["actions"]
    assert "Wisdom ready" in format_wisdom_query(out)
    k = _Keeper()
    p1 = wisdom_query("traditions", limit=5, keeper=k)
    p2 = wisdom_query("traditions", limit=5, offset=5, keeper=k)
    assert p1["has_more"] and p1["total"] == 12
    assert not {r["tradition"] for r in p1["traditions"]} & \
        {r["tradition"] for r in p2["traditions"]}
    assert "t0" in format_wisdom_query(p1)


def test_seeds_and_corpus():
    k = _Keeper()
    out = wisdom_query("seeds", limit=4, keeper=k)
    assert out["ok"] and out["count"] == 4 and out["has_more"]
    corpus = wisdom_query("corpus", keeper=k)
    assert corpus["ok"] and corpus["ingested"] == 12


def test_ask_paged_provenance():
    k = _Keeper()
    p1 = wisdom_query("ask", query="creation", limit=3, keeper=k)
    p2 = wisdom_query("ask", query="creation", limit=3,
                      offset=3, keeper=k)
    assert p1["synthesis"] == "synth" and p1["has_more"]
    assert p1["passages"][0]["canon"] == "canon"
    assert not {r["work"] for r in p1["passages"]} & \
        {r["work"] for r in p2["passages"]}
    assert "Work 0" in format_wisdom_query(p1)


def test_read_digest_synthesize_brief():
    k, o = _Keeper(), _Organ()
    assert wisdom_query("read", work="thomas",
                        keeper=k)["text"] == "hello"
    bad = wisdom_query("read", work="nope", keeper=k)
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    assert wisdom_query("digest", slug="bible-kjv",
                        keeper=k)["ok"]
    assert not wisdom_query("digest", slug="x", keeper=k)["ok"]
    syn = wisdom_query("synthesize", query="soul", keeper=k,
                       organ=o)
    assert syn["ok"] and syn["synthesis"] == "fused"
    brief = wisdom_query("brief", limit=2, keeper=k, organ=o)
    assert brief["ok"] and brief["count"] == 2


def test_ingest_delegates():
    out = wisdom_query("ingest", url="https://x/t",
                       title="Text", organ=_Organ())
    assert out["ok"] and out["queued_id"] == 7


def test_validation_before_corpus():
    assert wisdom_query("nope")["error_kind"] == "bad_input"
    assert not wisdom_query("ask")["ok"]
    assert not wisdom_query("ask", query="x", mode="nope")["ok"]
    assert not wisdom_query("traditions", limit=True)["ok"]
    assert not wisdom_query("read")["ok"]
    assert not wisdom_query("digest")["ok"]
    assert not wisdom_query("ingest", url="ftp://x",
                            title="t")["ok"]
    assert not wisdom_query("sources", sub="nope")["ok"]


def test_empty_corpus_and_upstream_named():
    class Empty(_Keeper):
        def status(self):
            return {"corpus": {"ingested": 0}}
    out = wisdom_query("ask", query="x", keeper=Empty())
    assert not out["ok"] and out["error_kind"] == "unavailable"

    class Boom(_Keeper):
        def traditions(self):
            raise RuntimeError("corpus down")
    out = wisdom_query("traditions", keeper=Boom())
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "corpus down" in out["error"]
